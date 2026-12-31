"""The investigation's store: an append-only event log and the tables it projects.

One SQLite file per workspace (`<session>/workspace/inquiry.sqlite`). Every
change is a transaction (`transact`): a caller's function emits typed events,
each applied at once by a pure function (`_APPLY`) to the projection tables,
so the rest of the transaction reads what it just wrote; the transaction is
one graph revision, recorded with its idempotency key, and a key seen before
applies nothing. Messages for the page go to an outbox in the same
transaction and are delivered after it commits; a crash between the two
redelivers, which is safe because the outbox only tells, it never applies.

`replay()` empties the projections and applies the log again; `snapshot()`
is every projection as plain rows, so a test can say the two agree. Cached
cards, pending intakes and counters are not projections: they are rebuilt or
lost freely.

All SQL is here (`SQL` and the schema), in the subset a server database
would also take: `ON CONFLICT ... DO UPDATE`, explicit keys, no JSON
functions in queries, timestamps written by Python, placeholders from one
`Dialect`, `BEGIN IMMEDIATE` only in `transact`. No other module of the
investigation imports sqlite3.

**Lenses** (schema 4). An incognito chat reasons without earlier chats'
interpretations, and what it records stays its own until the person
promotes it: every node carries a `lens` (None for the shared graph, else the
chat's id), and nothing joins two lenses (`actions._edge` refuses such an
edge). A reader sees one lens (`Reader.lens`; `InquiryStore.view(lens)` is
the store as one lens sees it, writes included), and every row keyed by a
node -- edges, links, assessments, summaries, proposals, consults -- is that
node's. Evidence, cohorts, mappings and preferences are facts and computed
results, the same in every lens. `transact(..., lens=)` stamps the lens on
the nodes it creates, in the event itself, so `replay()` rebuilds lenses;
promotion moves a node to the shared graph (`node.rehomed`) and never copies
it.

**Cohort proposals** (schema 6). A cohort keeps a bounded profile of what it
is (`cohorts.profileOf`), and a relation suggested from two profiles is a row
of `cohort_proposals` (`cohort.proposed`, `cohort.proposal_decided`), never a
`cohort_relationships` row: only a person's declaration is one.

SQLite's WAL mode is used only on a local disk (`_journalMode`): its shared
memory does not work across a network filesystem, where the plain rollback
journal is used instead. A copy of the file is taken with the backup API
(`backup`), never by copying bytes.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import RULE_VERSION, SCHEMA_VERSION
from ._text import canonical, digest

#: Paths on which SQLite's WAL is not safe (network and removable mounts).
NETWORK_PREFIXES = ("/Volumes/", "/net/", "/mnt/", "/media/", "//", "\\\\")
BUSY_TIMEOUT_MS = 30_000
#: A snapshot after this many events or seconds since the last (and on close); this many kept.
SNAPSHOT_EVERY_EVENTS = 200
SNAPSHOT_EVERY_S = 900
SNAPSHOT_KEEP = 5


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def newId(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


@dataclass(frozen=True)
class Dialect:
    """What differs between databases, for the few places it shows."""

    name: str = "sqlite"
    param: str = "?"

    def q(self, sql: str) -> str:
        return sql if self.param == "?" else sql.replace("?", self.param)


SQLITE = Dialect()

SCHEMA_1 = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS revisions (
  revision INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, actor_json TEXT NOT NULL,
  basis_json TEXT NOT NULL, rule_version TEXT NOT NULL, schema_version INTEGER NOT NULL, at TEXT NOT NULL,
  events INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS event_log (
  seq INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL, event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_events_revision ON event_log(revision, seq);
CREATE TABLE IF NOT EXISTS outbox (
  id TEXT PRIMARY KEY, revision INTEGER NOT NULL, topic TEXT NOT NULL, payload_json TEXT NOT NULL,
  delivered_at TEXT);
CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox(delivered_at, revision);
CREATE TABLE IF NOT EXISTS nodes (
  id TEXT PRIMARY KEY, node_type TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, kind TEXT,
  state TEXT, props_json TEXT NOT NULL, by_json TEXT NOT NULL, version INTEGER NOT NULL, pinned INTEGER NOT NULL,
  frozen INTEGER NOT NULL, created_rev INTEGER NOT NULL, updated_rev INTEGER NOT NULL, created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL, retired_rev INTEGER);
CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(node_type, retired_rev);
CREATE TABLE IF NOT EXISTS claims (
  node_id TEXT PRIMARY KEY REFERENCES nodes(id), normalized TEXT NOT NULL, relation TEXT NOT NULL,
  subject TEXT NOT NULL, object TEXT NOT NULL, direction TEXT NOT NULL, scope_json TEXT NOT NULL,
  scope_fp TEXT NOT NULL, identity_fp TEXT NOT NULL, tokens TEXT NOT NULL, required_tier TEXT NOT NULL,
  modality TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_claims_identity ON claims(identity_fp);
CREATE TABLE IF NOT EXISTS aliases (
  alias_id TEXT PRIMARY KEY, canonical_id TEXT NOT NULL, revision INTEGER NOT NULL, rationale_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edges (
  id TEXT PRIMARY KEY, src TEXT NOT NULL REFERENCES nodes(id), dst TEXT NOT NULL REFERENCES nodes(id),
  relation TEXT NOT NULL, scope_json TEXT NOT NULL, validation TEXT NOT NULL, rule_id TEXT,
  created_rev INTEGER NOT NULL, retired_rev INTEGER, UNIQUE(src, dst, relation));
CREATE INDEX IF NOT EXISTS idx_edges_out ON edges(src, relation, retired_rev);
CREATE INDEX IF NOT EXISTS idx_edges_in ON edges(dst, relation, retired_rev);
CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY, execution_ref TEXT NOT NULL UNIQUE, dataset TEXT, dataset_revision INTEGER,
  function TEXT NOT NULL, label TEXT, tier TEXT NOT NULL, analysis_fp TEXT NOT NULL, independence_group TEXT NOT NULL,
  unit TEXT, n_replicates INTEGER, cohort_ready INTEGER NOT NULL, record_json TEXT NOT NULL,
  readouts_json TEXT NOT NULL, validity TEXT NOT NULL, validity_detail_json TEXT NOT NULL, created_rev INTEGER NOT NULL,
  updated_rev INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_evidence_fp ON evidence(analysis_fp, validity);
CREATE INDEX IF NOT EXISTS idx_evidence_dataset ON evidence(dataset, validity);
CREATE TABLE IF NOT EXISTS links (
  id TEXT PRIMARY KEY, evidence_id TEXT NOT NULL REFERENCES evidence(id), claim_id TEXT NOT NULL REFERENCES nodes(id),
  role TEXT NOT NULL, scope_fp TEXT NOT NULL, feature TEXT, readout_json TEXT NOT NULL, rule_version TEXT NOT NULL,
  created_rev INTEGER NOT NULL, retired_rev INTEGER, UNIQUE(evidence_id, claim_id, rule_version));
CREATE INDEX IF NOT EXISTS idx_links_claim ON links(claim_id, retired_rev);
CREATE TABLE IF NOT EXISTS rules (
  id TEXT PRIMARY KEY, conclusion TEXT NOT NULL REFERENCES nodes(id), kind TEXT NOT NULL, operator TEXT NOT NULL,
  rule_version TEXT NOT NULL, review TEXT NOT NULL, accepted_cycle INTEGER NOT NULL, created_rev INTEGER NOT NULL,
  retired_rev INTEGER);
CREATE TABLE IF NOT EXISTS premises (
  rule_id TEXT NOT NULL REFERENCES rules(id), premise TEXT NOT NULL REFERENCES nodes(id), role TEXT NOT NULL,
  PRIMARY KEY (rule_id, premise, role));
CREATE INDEX IF NOT EXISTS idx_premises ON premises(premise);
CREATE TABLE IF NOT EXISTS assessments (
  claim_id TEXT NOT NULL, scope_fp TEXT NOT NULL, revision INTEGER NOT NULL, evidence_set_hash TEXT NOT NULL,
  status TEXT NOT NULL, ceiling TEXT, reasons_json TEXT NOT NULL, detail_json TEXT NOT NULL,
  rule_version TEXT NOT NULL, current INTEGER NOT NULL, PRIMARY KEY (claim_id, scope_fp, revision));
CREATE INDEX IF NOT EXISTS idx_assessments_current ON assessments(claim_id, current);
CREATE TABLE IF NOT EXISTS summaries (
  question_id TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL, summary_json TEXT NOT NULL,
  source_hash TEXT NOT NULL, current INTEGER NOT NULL, PRIMARY KEY (question_id, revision));
CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY, question_id TEXT NOT NULL, revision INTEGER NOT NULL, analysis_fp TEXT NOT NULL,
  rank INTEGER NOT NULL, score REAL NOT NULL, proposal_json TEXT NOT NULL, state TEXT NOT NULL, plan_run TEXT,
  created_rev INTEGER NOT NULL, updated_rev INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_proposals_question ON proposals(question_id, state);
CREATE TABLE IF NOT EXISTS finding_links (
  finding_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cards (
  key TEXT PRIMARY KEY, subject_type TEXT NOT NULL, subject_id TEXT NOT NULL, level TEXT NOT NULL,
  role TEXT NOT NULL, source_hash TEXT NOT NULL, generator_version TEXT NOT NULL, chars INTEGER NOT NULL,
  content_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intakes (
  id TEXT PRIMARY KEY, text TEXT NOT NULL, by_json TEXT NOT NULL, payload_json TEXT NOT NULL, state TEXT NOT NULL,
  created_at TEXT NOT NULL);
"""

SCHEMA_2 = """
CREATE TABLE IF NOT EXISTS mappings (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, canonical TEXT NOT NULL, aliases_json TEXT NOT NULL,
  protein_json TEXT NOT NULL, gene_json TEXT NOT NULL, parent TEXT, extra_json TEXT NOT NULL,
  confidence REAL NOT NULL, provenance TEXT NOT NULL, source TEXT NOT NULL, seed_version TEXT,
  created_rev INTEGER NOT NULL, retired_rev INTEGER);
CREATE TABLE IF NOT EXISTS mapping_aliases (alias TEXT NOT NULL, kind TEXT NOT NULL, mapping_id TEXT NOT NULL,
  PRIMARY KEY (alias, kind, mapping_id));
CREATE TABLE IF NOT EXISTS cohorts (
  dataset TEXT PRIMARY KEY, identity_fp TEXT NOT NULL, label TEXT NOT NULL, source TEXT, sample_column TEXT,
  sample_ids_fp TEXT NOT NULL, sample_ids_json TEXT NOT NULL, n_samples INTEGER NOT NULL, modality TEXT NOT NULL,
  measurement TEXT NOT NULL, measured_json TEXT NOT NULL, created_rev INTEGER NOT NULL, updated_rev INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cohort_relationships (
  id TEXT PRIMARY KEY, a TEXT NOT NULL, b TEXT NOT NULL, matchedness TEXT NOT NULL, basis TEXT NOT NULL,
  confidence REAL NOT NULL, evidence_json TEXT NOT NULL, decided_by_json TEXT NOT NULL, created_rev INTEGER NOT NULL,
  retired_rev INTEGER, UNIQUE(a, b));
CREATE TABLE IF NOT EXISTS consults (
  id TEXT PRIMARY KEY, question_id TEXT, trigger TEXT NOT NULL, subject_id TEXT, fingerprint TEXT NOT NULL,
  state TEXT NOT NULL, payload_json TEXT NOT NULL, created_rev INTEGER NOT NULL, answered_rev INTEGER,
  feedback_id TEXT, cooldown_until INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_consults_fp ON consults(fingerprint, state);
CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value_json TEXT NOT NULL, by_json TEXT NOT NULL,
  revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS identifiability (
  question_id TEXT PRIMARY KEY, dataset TEXT, verdict TEXT NOT NULL, detail_json TEXT NOT NULL,
  source_hash TEXT NOT NULL, revision INTEGER NOT NULL);
"""

SCHEMA_3 = """
CREATE TABLE IF NOT EXISTS metrics (name TEXT NOT NULL, labels_json TEXT NOT NULL, value REAL NOT NULL,
  at TEXT NOT NULL, PRIMARY KEY (name, labels_json));
"""

SCHEMA_4 = """
ALTER TABLE nodes ADD COLUMN lens TEXT;
CREATE INDEX IF NOT EXISTS idx_nodes_lens ON nodes(lens, node_type, retired_rev);
ALTER TABLE intakes ADD COLUMN lens TEXT;
"""

SCHEMA_5 = """
CREATE TABLE IF NOT EXISTS exclusions (
  id TEXT PRIMARY KEY, dataset TEXT, target_kind TEXT NOT NULL, target_json TEXT NOT NULL, reason TEXT NOT NULL,
  criterion_json TEXT NOT NULL, evidence_ref TEXT, approved INTEGER NOT NULL, by_json TEXT NOT NULL, note TEXT,
  created_rev INTEGER NOT NULL, lifted_rev INTEGER, lift_json TEXT);
CREATE INDEX IF NOT EXISTS idx_exclusions_dataset ON exclusions(dataset, lifted_rev);
"""

#: A cohort's profile (what similarity compares) and the relations proposed
#: from it, which a person decides; a proposal is never a relationship.
SCHEMA_6 = """
ALTER TABLE cohorts ADD COLUMN profile_json TEXT NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS cohort_proposals (
  id TEXT PRIMARY KEY, a TEXT NOT NULL, b TEXT NOT NULL, proposed TEXT NOT NULL, score REAL NOT NULL,
  features_json TEXT NOT NULL, detail_json TEXT NOT NULL, state TEXT NOT NULL, consult_id TEXT,
  decided_by_json TEXT NOT NULL, created_rev INTEGER NOT NULL, decided_rev INTEGER);
CREATE INDEX IF NOT EXISTS idx_cohort_proposals_pair ON cohort_proposals(a, b, state);
"""

#: `(version, schema)`, applied in order on `PRAGMA user_version`. A breaking
#: change to a projection is a new version whose projections are rebuilt by
#: `replay()`; the event log is never rewritten.
MIGRATIONS = [(1, SCHEMA_1), (2, SCHEMA_2), (3, SCHEMA_3), (4, SCHEMA_4), (5, SCHEMA_5), (6, SCHEMA_6)]

#: The lens a reader sees every lens through (a replay, a change of study
#: context, a promotion). A chat's id is never this.
ALL = "*"
#: The events that make a node, which carry the lens it is made in.
CREATES = ("question.created", "claim.created", "prediction.created", "unknown.created", "assumption.created",
           "decision.created", "contribution.created", "investigation.created", "objective.created",
           "opportunity.created", "task.created", "lesson.created", "resource.created", "profile.created")


def named(lens) -> bool:
    """Whether `lens` is one incognito chat's (not the shared graph, not ALL)."""
    return lens is not None and lens != ALL

#: The tables events project into, with their sort keys (for `snapshot`).
PROJECTIONS = {
    "nodes": "id", "claims": "node_id", "aliases": "alias_id", "edges": "id", "evidence": "id", "links": "id",
    "rules": "id", "premises": "rule_id, premise, role", "assessments": "claim_id, scope_fp, revision",
    "summaries": "question_id, revision", "proposals": "id", "finding_links": "finding_id", "mappings": "id",
    "mapping_aliases": "alias, kind, mapping_id", "cohorts": "dataset", "cohort_relationships": "id",
    "consults": "id", "preferences": "key", "identifiability": "question_id", "exclusions": "id",
    "cohort_proposals": "id",
}
#: Kept beside the projections and never replayed.
DERIVED = ("cards", "intakes", "metrics")
_JSON = re.compile(r"_json$")


class StoreError(RuntimeError):
    """The store refused a change (a stale revision, an unknown event)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _journalMode(path) -> str:
    """`WAL` on a local disk, `DELETE` on a network, removable or synced
    (Dropbox, iCloud, OneDrive) folder, or as `SCIMAPPRO_INQUIRY_WAL`
    (`1`/`0`) says."""
    forced = os.environ.get("SCIMAPPRO_INQUIRY_WAL", "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return "WAL"
    if forced in ("0", "false", "no", "off"):
        return "DELETE"
    text = str(path)
    if text == ":memory:":
        return "MEMORY"
    if text.startswith(NETWORK_PREFIXES) or ".nfs" in text or "Dropbox" in text or "CloudStorage" in text:
        return "DELETE"
    return "WAL"


def _row(cursor, row) -> dict:
    out = {}
    for (name, *_), value in zip(cursor.description, row):
        if _JSON.search(name):
            out[name[:-5]] = json.loads(value) if value is not None else None
        else:
            out[name] = value
    return out


def _dump(value) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


class Reader:
    """Queries over the projections; the store and an open transaction share them."""

    _db: sqlite3.Connection
    dialect: Dialect = SQLITE
    #: The lens reads see: None (the shared graph), an incognito chat's id, or ALL.
    lens = None

    def _lensed(self, column: str = "lens") -> tuple:
        """`(sql, args)`: the condition that keeps a row in this reader's lens."""
        if self.lens == ALL:
            return "", ()
        if self.lens is None:
            return f" AND {column} IS NULL", ()
        return f" AND {column} = ?", (self.lens,)

    def _ofLens(self, column: str) -> tuple:
        """`(sql, args)`: `column` (a node id) names a node in this reader's lens."""
        if self.lens == ALL:
            return "", ()
        inner, args = self._lensed("lens")
        return f" AND {column} IN (SELECT id FROM nodes WHERE 1 = 1{inner})", args

    def _all(self, sql: str, args=()) -> list:
        cursor = self._db.execute(self.dialect.q(sql), tuple(args))
        rows = cursor.fetchall()
        return [_row(cursor, r) for r in rows]

    def _one(self, sql: str, args=()) -> dict | None:
        found = self._all(sql, args)
        return found[0] if found else None

    def _value(self, sql: str, args=(), default=None):
        row = self._db.execute(self.dialect.q(sql), tuple(args)).fetchone()
        return row[0] if row and row[0] is not None else default

    # -- revisions -------------------------------------------------------------------------------

    def revision(self) -> int:
        return int(self._value("SELECT MAX(revision) FROM revisions", default=0))

    def revisions(self, since: int = 0, until: int | None = None) -> list:
        rows = self._all("SELECT * FROM revisions WHERE revision > ? AND revision <= ? ORDER BY revision",
                         (since, until if until is not None else 2**62))
        for row in rows:
            row["types"] = [r["event_type"] for r in self._all(
                "SELECT event_type FROM event_log WHERE revision = ? ORDER BY seq", (row["revision"],))]
        return rows

    def events(self, since: int = 0, *, types=None) -> list:
        rows = self._all("SELECT * FROM event_log WHERE revision > ? ORDER BY seq", (since,))
        return [r for r in rows if not types or r["event_type"] in types]

    def seen(self, key: str) -> int | None:
        return self._value("SELECT revision FROM revisions WHERE idempotency_key = ?", (key,))

    # -- nodes, claims, edges --------------------------------------------------------------------

    def node(self, node_id: str) -> dict | None:
        """A node in this reader's lens (a node of another lens is not there)."""
        where, args = self._lensed()
        found = self._one("SELECT * FROM nodes WHERE id = ?" + where, (node_id, *args))
        if found is None:
            alias = self._value("SELECT canonical_id FROM aliases WHERE alias_id = ?", (node_id,))
            if alias:
                found = self._one("SELECT * FROM nodes WHERE id = ?" + where, (alias, *args))
        return found

    def nodeRow(self, node_id: str) -> dict | None:
        """A node whatever its lens (promotion, the store's own rules)."""
        return self._one("SELECT * FROM nodes WHERE id = ?", (node_id,))

    def nodes(self, nodeType: str | None = None, *, retired: bool = False) -> list:
        where, lensArgs = self._lensed()
        sql = "SELECT * FROM nodes WHERE 1 = 1" + where
        args: list = list(lensArgs)
        if nodeType:
            sql += " AND node_type = ?"
            args.append(nodeType)
        if not retired:
            sql += " AND retired_rev IS NULL"
        return self._all(sql + " ORDER BY created_rev, id", args)

    def claim(self, node_id: str) -> dict | None:
        node = self.node(node_id)
        if node is None or node["node_type"] != "claim":
            return None
        fields = self._one("SELECT * FROM claims WHERE node_id = ?", (node["id"],)) or {}
        return {**fields, **node}

    def claims(self, *, retired: bool = False) -> list:
        where, args = self._lensed("n.lens")
        rows = self._all("SELECT c.*, n.* FROM claims c JOIN nodes n ON n.id = c.node_id WHERE 1 = 1"
                         + ("" if retired else " AND n.retired_rev IS NULL") + where + " ORDER BY n.created_rev, n.id",
                         args)
        return rows

    def claimsByIdentity(self, fingerprint: str) -> list:
        where, args = self._lensed("n.lens")
        return self._all("SELECT c.*, n.* FROM claims c JOIN nodes n ON n.id = c.node_id "
                         "WHERE c.identity_fp = ? AND n.retired_rev IS NULL" + where, (fingerprint, *args))

    def aliasOf(self, node_id: str) -> str | None:
        return self._value("SELECT canonical_id FROM aliases WHERE alias_id = ?", (node_id,))

    def edges(self, *, src=None, dst=None, relation=None, retired: bool = False) -> list:
        sql, args = "SELECT * FROM edges WHERE 1 = 1", []
        for column, value in (("src", src), ("dst", dst), ("relation", relation)):
            if value is not None:
                sql += f" AND {column} = ?"
                args.append(value)
        if not retired:
            sql += " AND retired_rev IS NULL"
        where, lensArgs = self._ofLens("src")                  # an edge never joins two lenses
        return self._all(sql + where + " ORDER BY created_rev, id", [*args, *lensArgs])

    def edgesFrom(self, node_id: str, relation: str | None = None) -> list:
        return self.edges(src=node_id, relation=relation)

    def edgesTo(self, node_id: str, relation: str | None = None) -> list:
        return self.edges(dst=node_id, relation=relation)

    def edge(self, src: str, dst: str, relation: str) -> dict | None:
        return self._one("SELECT * FROM edges WHERE src = ? AND dst = ? AND relation = ?", (src, dst, relation))

    def rulesFor(self, conclusion: str) -> list:
        rules = self._all("SELECT * FROM rules WHERE conclusion = ? AND retired_rev IS NULL ORDER BY id",
                          (conclusion,))
        for rule in rules:
            rule["premises"] = self._all("SELECT premise, role FROM premises WHERE rule_id = ? ORDER BY premise",
                                         (rule["id"],))
        return rules

    def conclusionsOf(self, premise: str) -> list:
        return [r["conclusion"] for r in self._all(
            "SELECT DISTINCT r.conclusion FROM premises p JOIN rules r ON r.id = p.rule_id "
            "WHERE p.premise = ? AND r.retired_rev IS NULL ORDER BY r.conclusion", (premise,))]

    def questionsOf(self, claim_id: str) -> list:
        """The questions that ask about `claim_id`, directly or through a parent question."""
        found, stack = [], [e["src"] for e in self.edgesTo(claim_id, "motivates")]
        while stack:
            node_id = stack.pop()
            node = self.node(node_id)
            if node is None or node_id in found:
                continue
            if node["node_type"] == "question":
                found.append(node_id)
                stack.extend(e["src"] for e in self.edgesTo(node_id, "decomposes_into"))
        return sorted(found)

    def claimsOf(self, question_id: str) -> list:
        return [e["dst"] for e in self.edgesFrom(question_id, "motivates")
                if (self.node(e["dst"]) or {}).get("node_type") == "claim"]

    def alternativesOf(self, claim_id: str) -> list:
        out = {e["dst"] for e in self.edgesFrom(claim_id, "alternative_to")}
        out |= {e["src"] for e in self.edgesTo(claim_id, "alternative_to")}
        return sorted(out)

    # -- evidence ---------------------------------------------------------------------------------

    def evidence(self, evidence_id: str) -> dict | None:
        return self._one("SELECT * FROM evidence WHERE id = ?", (evidence_id,))

    def evidenceByRef(self, ref: str) -> dict | None:
        return self._one("SELECT * FROM evidence WHERE execution_ref = ?", (ref,))

    def evidenceByFingerprint(self, fingerprint: str, *, validity: str | None = "valid") -> list:
        if validity is None:
            return self._all("SELECT * FROM evidence WHERE analysis_fp = ? ORDER BY created_rev", (fingerprint,))
        return self._all("SELECT * FROM evidence WHERE analysis_fp = ? AND validity = ? ORDER BY created_rev",
                         (fingerprint, validity))

    def evidenceList(self, *, dataset: str | None = None, validity: str | None = None) -> list:
        sql, args = "SELECT * FROM evidence WHERE 1 = 1", []
        if dataset is not None:
            sql += " AND dataset = ?"
            args.append(dataset)
        if validity is not None:
            sql += " AND validity = ?"
            args.append(validity)
        return self._all(sql + " ORDER BY created_rev, id", args)

    def links(self, *, claim: str | None = None, evidence: str | None = None, retired: bool = False) -> list:
        sql, args = "SELECT * FROM links WHERE 1 = 1", []
        if claim is not None:
            sql += " AND claim_id = ?"
            args.append(claim)
        if evidence is not None:
            sql += " AND evidence_id = ?"
            args.append(evidence)
        if not retired:
            sql += " AND retired_rev IS NULL"
        where, lensArgs = self._ofLens("claim_id")
        return self._all(sql + where + " ORDER BY created_rev, id", [*args, *lensArgs])

    # -- assessments, summaries, proposals --------------------------------------------------------

    def assessment(self, claim_id: str, scope_fp: str | None = None) -> dict | None:
        if scope_fp is None:
            return self._one("SELECT * FROM assessments WHERE claim_id = ? AND current = 1 "
                             "ORDER BY revision DESC, scope_fp", (claim_id,))
        return self._one("SELECT * FROM assessments WHERE claim_id = ? AND scope_fp = ? AND current = 1",
                         (claim_id, scope_fp))

    def assessments(self, claim_id: str, *, history: bool = False) -> list:
        if history:
            return self._all("SELECT * FROM assessments WHERE claim_id = ? ORDER BY revision, scope_fp",
                             (claim_id,))
        return self._all("SELECT * FROM assessments WHERE claim_id = ? AND current = 1 ORDER BY scope_fp",
                         (claim_id,))

    def assessmentAt(self, claim_id: str, scope_fp: str, revision: int) -> dict | None:
        return self._one("SELECT * FROM assessments WHERE claim_id = ? AND scope_fp = ? AND revision <= ? "
                         "ORDER BY revision DESC", (claim_id, scope_fp, revision))

    def status(self, claim_id: str) -> str:
        found = self.assessment(claim_id)
        return found["status"] if found else "untested"

    def summary(self, question_id: str) -> dict | None:
        return self._one("SELECT * FROM summaries WHERE question_id = ? AND current = 1", (question_id,))

    def summaryAt(self, question_id: str, revision: int) -> dict | None:
        return self._one("SELECT * FROM summaries WHERE question_id = ? AND revision <= ? ORDER BY revision DESC",
                         (question_id, revision))

    def proposals(self, question_id: str | None = None, *, state: str | None = None) -> list:
        sql, args = "SELECT * FROM proposals WHERE 1 = 1", []
        if question_id is not None:
            sql += " AND question_id = ?"
            args.append(question_id)
        if state is not None:
            sql += " AND state = ?"
            args.append(state)
        where, lensArgs = self._ofLens("question_id")
        return self._all(sql + where + " ORDER BY revision DESC, rank", [*args, *lensArgs])

    def proposal(self, proposal_id: str) -> dict | None:
        return self._one("SELECT * FROM proposals WHERE id = ?", (proposal_id,))

    def findingLink(self, finding_id: str) -> dict | None:
        return self._one("SELECT * FROM finding_links WHERE finding_id = ?", (finding_id,))

    # -- multimodal (schema 2) -------------------------------------------------------------------

    def mappings(self, kind: str | None = None, *, retired: bool = False) -> list:
        sql, args = "SELECT * FROM mappings WHERE 1 = 1", []
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        if not retired:
            sql += " AND retired_rev IS NULL"
        return self._all(sql + " ORDER BY kind, canonical", args)

    def mapping(self, mapping_id: str) -> dict | None:
        return self._one("SELECT * FROM mappings WHERE id = ?", (mapping_id,))

    def mappingsByAlias(self, alias: str, kind: str | None = None) -> list:
        sql = ("SELECT m.* FROM mapping_aliases a JOIN mappings m ON m.id = a.mapping_id "
               "WHERE a.alias = ? AND m.retired_rev IS NULL")
        args = [alias]
        if kind:
            sql += " AND a.kind = ?"
            args.append(kind)
        return self._all(sql + " ORDER BY m.source DESC, m.confidence DESC, m.id", args)

    def exclusion(self, exclusion_id: str) -> dict | None:
        return self._one("SELECT * FROM exclusions WHERE id = ?", (exclusion_id,))

    def exclusions(self, *, dataset: str | None = None) -> list:
        """What was set aside, oldest first: lifted ones too (they say when)."""
        if dataset is None:
            return self._all("SELECT * FROM exclusions ORDER BY created_rev, id")
        return self._all("SELECT * FROM exclusions WHERE dataset = ? ORDER BY created_rev, id", (dataset,))

    def cohort(self, dataset: str) -> dict | None:
        return self._one("SELECT * FROM cohorts WHERE dataset = ?", (dataset,))

    def cohorts(self) -> list:
        return self._all("SELECT * FROM cohorts ORDER BY created_rev, dataset")

    def relationship(self, a: str, b: str) -> dict | None:
        a, b = sorted((a, b))
        return self._one("SELECT * FROM cohort_relationships WHERE a = ? AND b = ? AND retired_rev IS NULL", (a, b))

    def relationships(self) -> list:
        return self._all("SELECT * FROM cohort_relationships WHERE retired_rev IS NULL ORDER BY a, b")

    def cohortProposal(self, proposal_id: str) -> dict | None:
        return self._one("SELECT * FROM cohort_proposals WHERE id = ?", (proposal_id,))

    def cohortProposals(self, a: str | None = None, b: str | None = None, *, state: str | None = None) -> list:
        """Relations proposed between cohorts (of the pair `a`, `b` when named), oldest first."""
        sql, args = "SELECT * FROM cohort_proposals WHERE 1 = 1", []
        if a is not None and b is not None:
            sql += " AND a = ? AND b = ?"
            args += sorted((a, b))
        if state is not None:
            sql += " AND state = ?"
            args.append(state)
        return self._all(sql + " ORDER BY created_rev, id", args)

    def consults(self, *, state: str | None = None, question_id: str | None = None) -> list:
        sql, args = "SELECT * FROM consults WHERE 1 = 1", []
        if state:
            sql += " AND state = ?"
            args.append(state)
        if question_id:
            sql += " AND question_id = ?"
            args.append(question_id)
        if self.lens != ALL:
            # A consult about no question (a cohort's matchedness) is a fact every lens is asked.
            where, lensArgs = self._ofLens("question_id")
            sql += f" AND (question_id IS NULL OR (1 = 1{where}))"
            args.extend(lensArgs)
        return self._all(sql + " ORDER BY created_rev, id", args)

    def consult(self, consult_id: str) -> dict | None:
        return self._one("SELECT * FROM consults WHERE id = ?", (consult_id,))

    def consultByFingerprint(self, fingerprint: str) -> dict | None:
        return self._one("SELECT * FROM consults WHERE fingerprint = ? ORDER BY created_rev DESC", (fingerprint,))

    def preference(self, key: str):
        found = self._one("SELECT * FROM preferences WHERE key = ?", (key,))
        return found["value"] if found else None

    def preferences(self) -> dict:
        return {r["key"]: r["value"] for r in self._all("SELECT * FROM preferences ORDER BY key")}

    def identifiability(self, question_id: str) -> dict | None:
        return self._one("SELECT * FROM identifiability WHERE question_id = ?", (question_id,))

    # -- derived (not replayed) ------------------------------------------------------------------

    def card(self, key: str) -> dict | None:
        return self._one("SELECT * FROM cards WHERE key = ?", (key,))

    def published(self, revision: int, topic: str = "inquiry.revision") -> dict | None:
        """What a revision told the page (its outbox payload), delivered or not."""
        found = self._one("SELECT * FROM outbox WHERE revision = ? AND topic = ? ORDER BY id", (int(revision), topic))
        return found["payload"] if found else None

    def eventCount(self) -> int:
        return int(self._value("SELECT COUNT(*) FROM event_log", default=0))

    def intake(self, intake_id: str) -> dict | None:
        where, args = self._lensed()
        return self._one("SELECT * FROM intakes WHERE id = ?" + where, (intake_id, *args))


class Transaction(Reader):
    """One graph revision in the making: `emit` applies at once, `publish` tells after commit."""

    def __init__(self, store: "InquiryStore", revision: int, at: str, lens=None):
        self._db = store._db
        self.store = store
        self.revision_ = revision
        self.at = at
        self.lens = lens
        self.emitted: list = []
        self.published: list = []
        self._seq = int(self._value("SELECT MAX(seq) FROM event_log", default=0))

    @property
    def number(self) -> int:
        """The revision this transaction will commit as."""
        return self.revision_

    def emit(self, eventType: str, payload: dict) -> dict:
        apply = _APPLY.get(eventType)
        if apply is None:
            raise StoreError("unknown_event", f"no event type {eventType!r}")
        if eventType in CREATES and named(self.lens):
            payload.setdefault("lens", self.lens)          # in the log, so a replay makes it in the same lens
        self._seq += 1
        event = {"seq": self._seq, "event_id": f"evt_{self.revision_}_{len(self.emitted) + 1}",
                 "revision": self.revision_, "event_type": eventType, "payload": payload, "at": self.at}
        self._db.execute(self.dialect.q("INSERT INTO event_log (seq, event_id, revision, event_type, payload_json, at) "
                                        "VALUES (?, ?, ?, ?, ?, ?)"),
                         (event["seq"], event["event_id"], self.revision_, eventType, _dump(payload), self.at))
        lens, self.lens = self.lens, ALL                    # the rules apply across lenses
        try:
            apply(self, payload)
        finally:
            self.lens = lens
        self.emitted.append(event)
        return event

    def publish(self, topic: str, payload: dict) -> None:
        outbox_id = f"ob_{self.revision_}_{len(self.published) + 1}"
        self._db.execute(self.dialect.q("INSERT INTO outbox (id, revision, topic, payload_json, delivered_at) "
                                        "VALUES (?, ?, ?, ?, NULL)"),
                         (outbox_id, self.revision_, topic, _dump(payload)))
        self.published.append({"id": outbox_id, "topic": topic, "payload": payload})

    def x(self, sql: str, args=()) -> None:
        self._db.execute(self.dialect.q(sql), tuple(args))


class InquiryStore(Reader):
    """The investigation of one workspace."""

    _open: dict = {}
    _openLock = threading.Lock()

    def __init__(self, path, *, wal: bool | None = None):
        self.path = Path(path) if str(path) != ":memory:" else path
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False,
                                   isolation_level=None)
        mode = ("WAL" if wal else "DELETE") if wal is not None else _journalMode(path)
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        self.journalMode = str(self._db.execute(f"PRAGMA journal_mode = {mode}").fetchone()[0]).upper()
        self.counters: dict = {}
        self.listeners: list = []
        self._migrate()
        self.lastSnapshot = {"events": self.eventCount(), "at": time.monotonic()}

    @classmethod
    def of(cls, session) -> "InquiryStore":
        """The store of `session`'s workspace, opened once per process."""
        path = (Path(session.root) / "workspace" / "inquiry.sqlite").resolve()
        with cls._openLock:
            store = cls._open.get(path)
            if store is None or store._db is None:
                store = cls(path)
                cls._open[path] = store
            return store

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                try:
                    self._db.close()
                finally:
                    self._db = None
        with self._openLock:
            for key, value in list(self._open.items()):
                if value is self:
                    del self._open[key]

    # -- schema -----------------------------------------------------------------------------------

    def _migrate(self) -> None:
        with self._lock:
            version = int(self._db.execute("PRAGMA user_version").fetchone()[0])
            for number, schema in MIGRATIONS:
                if number <= version:
                    continue
                self._db.executescript(schema)
                self._db.execute(f"PRAGMA user_version = {number}")
            self._db.execute(self.dialect.q("INSERT INTO meta (key, value) VALUES ('schema_version', ?) "
                                            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"),
                             (str(SCHEMA_VERSION),))
            # Schema 4 changed what merging two claims does (a link both cite, a finding's link):
            # a log that holds a merge is applied again under the rule of today.
            if 0 < version < 4 and Reader._value(self, "SELECT COUNT(*) FROM event_log WHERE event_type = ?",
                                                 ("claim.aliased",), 0):
                self.replay()

    def view(self, lens) -> "Reader":
        """The store as `lens` sees it (None: the shared graph, which is the
        store itself; an incognito chat's id; ALL), its writes made there."""
        return self if lens is None else LensView(self, lens)

    @property
    def base(self) -> "InquiryStore":
        return self

    def userVersion(self) -> int:
        with self._lock:
            return int(self._db.execute("PRAGMA user_version").fetchone()[0])

    # -- reading, under the lock -------------------------------------------------------------------

    def _all(self, sql, args=()):
        with self._lock:
            return Reader._all(self, sql, args)

    def _value(self, sql, args=(), default=None):
        with self._lock:
            return Reader._value(self, sql, args, default)

    # -- writing -----------------------------------------------------------------------------------

    def transact(self, key: str, fn, *, actor: dict | None = None, basis: dict | None = None,
                 ifRevision: int | None = None, lens=None):
        """Run `fn(tx)` as one revision; `(result, revision)`, or `(None, None)`
        when `key` was applied before. `ifRevision` refuses (`conflict`) when
        the graph moved on since the caller read it. `lens`: the transaction
        reads that lens and makes its nodes there; a chat's key is its own."""
        if named(lens):
            key = f"lens:{lens}:{key}"
            basis = {**(basis or {}), "lens": lens}
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if Reader._value(self, "SELECT revision FROM revisions WHERE idempotency_key = ?", (key,)):
                    self._db.execute("ROLLBACK")
                    self._count("idempotent_skips")
                    return None, None
                current = int(Reader._value(self, "SELECT MAX(revision) FROM revisions", default=0))
                if ifRevision is not None and int(ifRevision) != current:
                    raise StoreError("conflict", f"the investigation moved on to revision {current} since "
                                                 f"revision {ifRevision}; reload and try again")
                tx = Transaction(self, current + 1, now(), lens=lens)
                result = fn(tx)
                if not tx.emitted:
                    self._db.execute("ROLLBACK")
                    return result, None
                tx.x("INSERT INTO revisions (revision, idempotency_key, actor_json, basis_json, rule_version, "
                     "schema_version, at, events) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (tx.number, key, _dump(actor or {}), _dump(basis or {}), RULE_VERSION, SCHEMA_VERSION, tx.at,
                      len(tx.emitted)))
                self._db.execute("COMMIT")
            except BaseException:
                try:
                    self._db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        self._count("commits")
        self._notify()
        return result, tx.number

    def _notify(self) -> None:
        for listener in list(self.listeners):
            try:
                listener(self)
            except Exception:  # noqa: BLE001 -- a listener never undoes a commit
                pass

    def undelivered(self) -> list:
        return self._all("SELECT * FROM outbox WHERE delivered_at IS NULL ORDER BY revision, id")

    def delivered(self, ids) -> None:
        with self._lock:
            for outbox_id in ids:
                self._db.execute(self.dialect.q("UPDATE outbox SET delivered_at = ? WHERE id = ?"), (now(), outbox_id))
        self._count("outbox_delivered", len(list(ids)))

    # -- derived tables (outside the log) -----------------------------------------------------------

    def keepCard(self, key: str, *, subject_type: str, subject_id: str, level: str, role: str, source_hash: str,
                 generator_version: str, content: dict) -> None:
        text = _dump(content)
        with self._lock:
            self._db.execute(self.dialect.q(
                "INSERT INTO cards (key, subject_type, subject_id, level, role, source_hash, generator_version, "
                "chars, content_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE "
                "SET source_hash = excluded.source_hash, content_json = excluded.content_json, "
                "chars = excluded.chars, created_at = excluded.created_at"),
                (key, subject_type, subject_id, level, role, source_hash, generator_version, len(text), text, now()))

    def dropCards(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM cards")

    def keepIntake(self, intake_id: str, text: str, by: dict, payload: dict, state: str = "open", *,
                   lens=None) -> None:
        with self._lock:
            self._db.execute(self.dialect.q(
                "INSERT INTO intakes (id, text, by_json, payload_json, state, created_at, lens) VALUES (?, ?, ?, ?, ?, "
                "?, ?) ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json, state = excluded.state"),
                (intake_id, text, _dump(by), _dump(payload), state, now(), lens if named(lens) else None))

    def dropIntakes(self, lens: str) -> None:
        """Forget a retired lens's pending intakes (derived, never replayed)."""
        with self._lock:
            self._db.execute(self.dialect.q("DELETE FROM intakes WHERE lens = ?"), (lens,))

    def _count(self, name: str, n: int = 1) -> None:
        self.counters[name] = self.counters.get(name, 0) + n

    def count(self, name: str, n: int = 1) -> None:
        self._count(name, n)

    def maxCounter(self, name: str, value) -> None:
        self.counters[name] = max(self.counters.get(name, 0), value)

    def keepMetrics(self) -> None:
        stamp = now()
        with self._lock:
            for name, value in sorted(self.counters.items()):
                self._db.execute(self.dialect.q(
                    "INSERT INTO metrics (name, labels_json, value, at) VALUES (?, '{}', ?, ?) "
                    "ON CONFLICT(name, labels_json) DO UPDATE SET value = excluded.value, at = excluded.at"),
                    (name, float(value), stamp))

    def metrics(self) -> dict:
        kept = {r["name"]: r["value"] for r in self._all("SELECT name, value FROM metrics ORDER BY name")}
        return {**kept, **self.counters}

    # -- replay, snapshot, backup ---------------------------------------------------------------------

    def logRows(self) -> dict:
        """The log itself: every revision and every event, in order (for an export)."""
        return {"revisions": self._all("SELECT * FROM revisions ORDER BY revision"),
                "events": self._all("SELECT * FROM event_log ORDER BY seq")}

    def importLog(self, revisions: list, events: list) -> int:
        """Append an exported log to an empty store and project it; the revision."""
        with self._lock:
            if self.revision():
                raise StoreError("conflict", "an investigation is imported only into an empty store")
            unknown = sorted({e["event_type"] for e in events} - set(_APPLY))
            if unknown:
                raise StoreError("unknown_event", f"the export holds events this version cannot apply: {unknown}")
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for row in revisions:
                    self._db.execute(self.dialect.q(
                        "INSERT INTO revisions (revision, idempotency_key, actor_json, basis_json, rule_version, "
                        "schema_version, at, events) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"),
                        (row["revision"], row["idempotency_key"], _dump(row.get("actor") or {}),
                         _dump(row.get("basis") or {}), row["rule_version"], row["schema_version"], row["at"],
                         row["events"]))
                for row in events:
                    self._db.execute(self.dialect.q(
                        "INSERT INTO event_log (seq, event_id, revision, event_type, payload_json, at) VALUES "
                        "(?, ?, ?, ?, ?, ?)"),
                        (row["seq"], row["event_id"], row["revision"], row["event_type"], _dump(row["payload"]),
                         row["at"]))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return self.replay()

    def snapshot(self) -> dict:
        """Every projection, as sorted plain rows."""
        out = {}
        for table, order in PROJECTIONS.items():
            out[table] = self._all(f"SELECT * FROM {table} ORDER BY {order}")
        out["revision"] = self.revision()
        return out

    def replay(self) -> int:
        """Empty every projection and apply the log again, in order; returns the revision."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute("PRAGMA defer_foreign_keys = ON")
                for table in reversed(list(PROJECTIONS)):
                    self._db.execute(f"DELETE FROM {table}")
                self._db.execute("DELETE FROM cards")
                events = Reader._all(self, "SELECT * FROM event_log ORDER BY seq")
                byRevision: dict = {}
                for event in events:
                    byRevision.setdefault(event["revision"], []).append(event)
                for revision in sorted(byRevision):
                    batch = byRevision[revision]
                    tx = Transaction(self, revision, batch[0]["at"], lens=ALL)
                    for event in batch:
                        apply = _APPLY.get(event["event_type"])
                        if apply is None:
                            raise StoreError("unknown_event", f"the log holds {event['event_type']!r}, which this "
                                                              "version cannot apply")
                        apply(tx, event["payload"])
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        self._count("replays")
        return self.revision()

    def backup(self, dest, *, pages: int = 256, sleep: float = 0.05) -> Path:
        """A consistent copy at `dest`, through SQLite's backup API."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_suffix(dest.suffix + ".part")
        if partial.exists():
            partial.unlink()
        target = sqlite3.connect(str(partial))
        try:
            with self._lock:
                self._db.backup(target, pages=pages, sleep=sleep)
        finally:
            target.close()
        os.replace(partial, dest)
        return dest

    def quickCheck(self) -> str:
        with self._lock:
            return str(self._db.execute("PRAGMA quick_check").fetchone()[0])

    def snapshotBackup(self, folder=None, *, keep: int = SNAPSHOT_KEEP, package: str = "") -> dict:
        """A consistent copy (the backup API, never a byte copy) and its
        manifest in `folder` (default: `snapshots/` beside the store); the
        oldest beyond `keep` are removed."""
        import hashlib

        folder = Path(folder) if folder else Path(self.path).parent / "snapshots"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        revision = self.revision()
        dest = folder / f"inquiry-{stamp}-r{revision}.sqlite"
        self.backup(dest)
        digest_ = hashlib.sha256(dest.read_bytes()).hexdigest()
        manifest = {"path": dest.name, "revision": revision, "schema_version": SCHEMA_VERSION,
                    "user_version": self.userVersion(), "rule_version": RULE_VERSION, "package": package,
                    "sha256": digest_, "events": self.eventCount(), "at": now(),
                    "restore": f"copy {dest} over the study's record while Plexora is closed"}
        side = dest.with_suffix(".json")
        side.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        kept = sorted(folder.glob("inquiry-*.sqlite"))
        for old in kept[:-keep] if keep and len(kept) > keep else []:
            old.unlink(missing_ok=True)
            old.with_suffix(".json").unlink(missing_ok=True)
        self._count("snapshots")
        self.lastSnapshot = {"events": manifest["events"], "at": time.monotonic()}
        return {**manifest, "file": str(dest)}

    @staticmethod
    def restore(path, backup) -> dict:
        """Replace the store at `path` with `backup` (checked against its
        manifest's sha256); the current file is kept as `.before-restore`.
        Returns `{revision, replayed_equal, before}`."""
        import hashlib

        backup = Path(backup)
        side = backup.with_suffix(".json")
        if side.is_file():
            manifest = json.loads(side.read_text(encoding="utf-8"))
            if hashlib.sha256(backup.read_bytes()).hexdigest() != manifest.get("sha256"):
                raise StoreError("conflict", f"{backup.name} does not match its manifest; it was changed or damaged")
        path = Path(path)
        with InquiryStore._openLock:
            held = InquiryStore._open.pop(path.resolve(), None)
        if held is not None:
            held.close()
        before = None
        if path.exists():
            before = path.with_name(path.name + ".before-restore")
            os.replace(path, before)
            for suffix in ("-wal", "-shm"):
                stray = path.with_name(path.name + suffix)
                if stray.exists():
                    os.replace(stray, before.with_name(before.name + suffix))
        source = sqlite3.connect(str(backup))
        target = sqlite3.connect(str(path))
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        store = InquiryStore(path)
        try:
            check = store.quickCheck()
            snap = store.snapshot()
            store.replay()
            equal = store.snapshot() == snap
            return {"revision": store.revision(), "replayed_equal": equal, "quick_check": check,
                    "before": str(before) if before else None}
        finally:
            store.close()


# -- applying events ------------------------------------------------------------------------------------
#
# Each function is pure in the sense that matters for replay: it reads only
# its payload, the transaction's revision and time, and the projections, and
# writes only projections.


class LensView(Reader):
    """The store as one lens sees it: reads filtered to the lens, writes
    (`transact`, `keepIntake`) made in it; everything else is the store's."""

    def __init__(self, store: "InquiryStore", lens):
        self.store = store
        self.lens = lens
        self.dialect = store.dialect

    @property
    def _db(self):
        return self.store._db

    @property
    def base(self) -> "InquiryStore":
        return self.store

    def _all(self, sql, args=()):
        with self.store._lock:
            return Reader._all(self, sql, args)

    def _value(self, sql, args=(), default=None):
        with self.store._lock:
            return Reader._value(self, sql, args, default)

    def view(self, lens) -> Reader:
        return self.store.view(lens)

    def transact(self, key: str, fn, **options):
        options.setdefault("lens", self.lens)
        return self.store.transact(key, fn, **options)

    def keepIntake(self, *args, **options) -> None:
        options.setdefault("lens", self.lens)
        self.store.keepIntake(*args, **options)

    def __getattr__(self, name):
        return getattr(self.store, name)


def _node(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO nodes (id, node_type, title, text, kind, state, props_json, by_json, version, pinned, frozen, "
         "created_rev, updated_rev, created_at, updated_at, retired_rev, lens) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, "
         "?, ?, ?, ?, NULL, ?)",
         (payload["id"], payload["type"], str(payload.get("title") or payload.get("text") or "")[:300],
          str(payload.get("text") or ""), payload.get("kind"), payload.get("state"), _dump(payload.get("props") or {}),
          _dump(payload.get("by") or {}), tx.number, tx.number, tx.at, tx.at, payload.get("lens")))
    claim = payload.get("claim")
    if claim is not None:
        tx.x("INSERT INTO claims (node_id, normalized, relation, subject, object, direction, scope_json, scope_fp, "
             "identity_fp, tokens, required_tier, modality) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
             (payload["id"], claim["normalized"], claim["relation"], claim.get("subject") or "",
              claim.get("object") or "", claim.get("direction") or "unknown", _dump(claim.get("scope") or {}),
              claim["scope_fp"], claim["identity_fp"], " ".join(claim.get("tokens") or ()),
              claim.get("required_tier") or "descriptive", claim.get("modality") or ""))


def _nodeUpdated(tx: Transaction, payload: dict) -> None:
    node = tx.node(payload["id"])
    if node is None:
        raise StoreError("not_found", f"no node {payload['id']!r}")
    fields = payload.get("fields") or {}
    props = {**(node.get("props") or {}), **(fields.get("props") or {})}
    for drop in fields.get("drop_props") or ():
        props.pop(drop, None)
    tx.x("UPDATE nodes SET title = ?, text = ?, kind = ?, state = ?, props_json = ?, pinned = ?, frozen = ?, "
         "version = version + ?, updated_rev = ?, updated_at = ?, retired_rev = ? WHERE id = ?",
         (str(fields.get("title", node["title"]))[:300], fields.get("text", node["text"]),
          fields.get("kind", node["kind"]), fields.get("state", node["state"]), _dump(props),
          int(fields.get("pinned", node["pinned"])), int(fields.get("frozen", node["frozen"])),
          1 if any(k in fields for k in ("title", "text", "kind")) else 0, tx.number, tx.at,
          tx.number if fields.get("retired") else (None if fields.get("retired") is False else node["retired_rev"]),
          node["id"]))
    claim = payload.get("claim")
    if claim is not None:
        tx.x("UPDATE claims SET normalized = ?, relation = ?, subject = ?, object = ?, direction = ?, scope_json = ?, "
             "scope_fp = ?, identity_fp = ?, tokens = ?, required_tier = ?, modality = ? WHERE node_id = ?",
             (claim["normalized"], claim["relation"], claim.get("subject") or "", claim.get("object") or "",
              claim.get("direction") or "unknown", _dump(claim.get("scope") or {}), claim["scope_fp"],
              claim["identity_fp"], " ".join(claim.get("tokens") or ()), claim.get("required_tier") or "descriptive",
              claim.get("modality") or "", node["id"]))


def _aliased(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO aliases (alias_id, canonical_id, revision, rationale_json) VALUES (?, ?, ?, ?)",
         (payload["alias"], payload["canonical"], tx.number, _dump(payload.get("rationale") or {})))
    tx.x("UPDATE nodes SET retired_rev = ?, updated_rev = ?, updated_at = ? WHERE id = ?",
         (tx.number, tx.number, tx.at, payload["alias"]))
    for link in tx.links(claim=payload["alias"]):
        # Evidence both claims cite is cited once: the canonical's link stands, the alias's is retired.
        clash = tx._value("SELECT id FROM links WHERE evidence_id = ? AND claim_id = ? AND rule_version = ?",
                          (link["evidence_id"], payload["canonical"], link["rule_version"]))
        if clash:
            tx.x("UPDATE links SET retired_rev = ? WHERE id = ?", (tx.number, link["id"]))
        else:
            tx.x("UPDATE links SET claim_id = ? WHERE id = ?", (payload["canonical"], link["id"]))
    tx.x("UPDATE finding_links SET claim_id = ?, revision = ? WHERE claim_id = ?",
         (payload["canonical"], tx.number, payload["alias"]))
    for edge in tx.edges(src=payload["alias"]) + tx.edges(dst=payload["alias"]):
        src = payload["canonical"] if edge["src"] == payload["alias"] else edge["src"]
        dst = payload["canonical"] if edge["dst"] == payload["alias"] else edge["dst"]
        if src == dst or tx.edge(src, dst, edge["relation"]) is not None:
            tx.x("UPDATE edges SET retired_rev = ? WHERE id = ?", (tx.number, edge["id"]))
        else:
            tx.x("UPDATE edges SET src = ?, dst = ? WHERE id = ?", (src, dst, edge["id"]))
    # The rules go with the edges: an open doubt held the merged claim down, and it holds the claim it became one with.
    # A rule that would now rest on its own conclusion is retired.
    canonical, alias = payload["canonical"], payload["alias"]
    tx.x("UPDATE rules SET conclusion = ? WHERE conclusion = ? AND retired_rev IS NULL", (canonical, alias))
    tx.x("UPDATE OR IGNORE premises SET premise = ? WHERE premise = ?", (canonical, alias))
    tx.x("DELETE FROM premises WHERE premise = ?", (alias,))
    tx.x("UPDATE rules SET retired_rev = ? WHERE retired_rev IS NULL AND conclusion = ? AND id IN "
         "(SELECT rule_id FROM premises WHERE premise = ?)", (tx.number, canonical, canonical))


def _edgeAdded(tx: Transaction, payload: dict) -> None:
    existing = tx.edge(payload["src"], payload["dst"], payload["relation"])
    if existing is not None:
        tx.x("UPDATE edges SET retired_rev = NULL, scope_json = ?, validation = ? WHERE id = ?",
             (_dump(payload.get("scope") or {}), payload.get("validation") or "asserted", existing["id"]))
        return
    tx.x("INSERT INTO edges (id, src, dst, relation, scope_json, validation, rule_id, created_rev, retired_rev) "
         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)",
         (payload["id"], payload["src"], payload["dst"], payload["relation"], _dump(payload.get("scope") or {}),
          payload.get("validation") or "asserted", payload.get("rule_id"), tx.number))


def _edgeRetired(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE edges SET retired_rev = ? WHERE id = ?", (tx.number, payload["id"]))


def _ruleAdded(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO rules (id, conclusion, kind, operator, rule_version, review, accepted_cycle, created_rev, "
         "retired_rev) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)",
         (payload["id"], payload["conclusion"], payload["kind"], payload.get("operator") or "all",
          payload.get("rule_version") or RULE_VERSION, payload.get("review") or "asserted",
          int(bool(payload.get("accepted_cycle"))), tx.number))
    for premise in payload.get("premises") or ():
        tx.x("INSERT INTO premises (rule_id, premise, role) VALUES (?, ?, ?)",
             (payload["id"], premise["premise"], premise.get("role") or "premise"))


def _ruleRetired(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE rules SET retired_rev = ? WHERE id = ?", (tx.number, payload["id"]))


def _evidenceRegistered(tx: Transaction, payload: dict) -> None:
    r = payload
    tx.x("INSERT INTO evidence (id, execution_ref, dataset, dataset_revision, function, label, tier, analysis_fp, "
         "independence_group, unit, n_replicates, cohort_ready, record_json, readouts_json, validity, validity_detail_json, "
         "created_rev, updated_rev) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
         (r["id"], r["execution_ref"], r.get("dataset"), r.get("dataset_revision"), r["function"], r.get("label"),
          r["tier"], r["analysis_fp"], r["independence_group"], r.get("unit"), r.get("n_replicates"),
          int(bool(r.get("cohort_ready"))), _dump(r.get("record") or {}), _dump(r.get("readouts") or []),
          r.get("validity") or "valid", _dump(r.get("validity_detail") or {}), tx.number, tx.number))


def _evidenceValidity(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE evidence SET validity = ?, validity_detail_json = ?, updated_rev = ? WHERE id = ?",
         (payload["validity"], _dump(payload.get("detail") or {}), tx.number, payload["id"]))


def _linked(tx: Transaction, payload: dict) -> None:
    # A link kept from earlier rules (its id is the result's and the claim's) becomes one of these rules.
    version = payload.get("rule_version") or RULE_VERSION
    tx.x("UPDATE links SET rule_version = ? WHERE id = ? AND rule_version <> ?", (version, payload["id"], version))
    tx.x("INSERT INTO links (id, evidence_id, claim_id, role, scope_fp, feature, readout_json, rule_version, "
         "created_rev, retired_rev) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL) ON CONFLICT(evidence_id, claim_id, "
         "rule_version) DO UPDATE SET role = excluded.role, readout_json = excluded.readout_json, retired_rev = NULL, "
         "feature = excluded.feature, scope_fp = excluded.scope_fp",
         (payload["id"], payload["evidence_id"], payload["claim_id"], payload["role"], payload["scope_fp"],
          payload.get("feature"), _dump(payload.get("readout") or {}), version, tx.number))


def _unlinked(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE links SET retired_rev = ? WHERE id = ?", (tx.number, payload["id"]))


def _assessed(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE assessments SET current = 0 WHERE claim_id = ? AND scope_fp = ?",
         (payload["claim_id"], payload["scope_fp"]))
    tx.x("INSERT INTO assessments (claim_id, scope_fp, revision, evidence_set_hash, status, ceiling, reasons_json, "
         "detail_json, rule_version, current) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1) ON CONFLICT(claim_id, scope_fp, "
         "revision) DO UPDATE SET status = excluded.status, reasons_json = excluded.reasons_json, "
         "detail_json = excluded.detail_json, evidence_set_hash = excluded.evidence_set_hash, "
         "ceiling = excluded.ceiling, current = 1",
         (payload["claim_id"], payload["scope_fp"], tx.number, payload["evidence_set_hash"], payload["status"],
          payload.get("ceiling"), _dump(payload.get("reasons") or []), _dump(payload.get("detail") or {}),
          payload.get("rule_version") or RULE_VERSION))


def _summarised(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE summaries SET current = 0 WHERE question_id = ?", (payload["question_id"],))
    tx.x("INSERT INTO summaries (question_id, revision, state, summary_json, source_hash, current) "
         "VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT(question_id, revision) DO UPDATE SET state = excluded.state, "
         "summary_json = excluded.summary_json, source_hash = excluded.source_hash, current = 1",
         (payload["question_id"], tx.number, payload["state"], _dump(payload.get("summary") or {}),
          payload["source_hash"]))


def _proposalsComputed(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE proposals SET state = 'stale', updated_rev = ? WHERE question_id = ? AND state = 'open'",
         (tx.number, payload["question_id"]))
    for rank, item in enumerate(payload.get("proposals") or ()):
        tx.x("INSERT INTO proposals (id, question_id, revision, analysis_fp, rank, score, proposal_json, state, "
             "plan_run, created_rev, updated_rev) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', NULL, ?, ?)",
             (item["id"], payload["question_id"], tx.number, item.get("analysis_fp") or "", rank,
              float(item.get("score") or 0.0), _dump(item), tx.number, tx.number))


def _proposalState(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE proposals SET state = ?, plan_run = COALESCE(?, plan_run), updated_rev = ? WHERE id = ?",
         (payload["state"], payload.get("plan_run"), tx.number, payload["id"]))


def _proposalsStale(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE proposals SET state = 'stale', updated_rev = ? WHERE question_id = ? AND state = 'open'",
         (tx.number, payload["question_id"]))


def _findingLinked(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO finding_links (finding_id, claim_id, revision) VALUES (?, ?, ?) ON CONFLICT(finding_id) "
         "DO UPDATE SET claim_id = excluded.claim_id, revision = excluded.revision",
         (payload["finding_id"], payload["claim_id"], tx.number))


def _marker(tx: Transaction, payload: dict) -> None:
    """Events that record a fact for the history and change no projection."""


def _rehomed(tx: Transaction, payload: dict) -> None:
    """A node moved to another lens (promotion: to the shared graph)."""
    tx.x("UPDATE nodes SET lens = ?, updated_rev = ?, updated_at = ? WHERE id = ?",
         (payload.get("lens"), tx.number, tx.at, payload["id"]))


def _mappingAdded(tx: Transaction, payload: dict) -> None:
    m = payload
    tx.x("INSERT INTO mappings (id, kind, canonical, aliases_json, protein_json, gene_json, parent, extra_json, "
         "confidence, provenance, source, seed_version, created_rev, retired_rev) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
         "?, ?, ?, NULL) ON CONFLICT(id) DO UPDATE SET aliases_json = excluded.aliases_json, protein_json = "
         "excluded.protein_json, gene_json = excluded.gene_json, parent = excluded.parent, extra_json = "
         "excluded.extra_json, confidence = excluded.confidence, provenance = excluded.provenance, source = "
         "excluded.source, seed_version = excluded.seed_version, retired_rev = NULL",
         (m["id"], m["kind"], m["canonical"], _dump(m.get("aliases") or []), _dump(m.get("protein") or []),
          _dump(m.get("gene") or []), m.get("parent"), _dump(m.get("extra") or {}), float(m.get("confidence") or 0),
          m.get("provenance") or "", m.get("source") or "seed", m.get("seed_version"), tx.number))
    tx.x("DELETE FROM mapping_aliases WHERE mapping_id = ?", (m["id"],))
    names = {m["canonical"], *(m.get("aliases") or ()), *(m.get("protein") or ()), *(m.get("gene") or ())}
    for alias in sorted({_aliasKey(n) for n in names if n}):
        tx.x("INSERT INTO mapping_aliases (alias, kind, mapping_id) VALUES (?, ?, ?) ON CONFLICT(alias, kind, "
             "mapping_id) DO NOTHING", (alias, m["kind"], m["id"]))


def _aliasKey(name: str) -> str:
    return re.sub(r"[^0-9a-z+]", "", str(name).lower())


def _mappingRetired(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE mappings SET retired_rev = ? WHERE id = ?", (tx.number, payload["id"]))


def _cohortRegistered(tx: Transaction, payload: dict) -> None:
    c = payload
    # A registration logged before schema 6 has no profile: its row gets the empty one.
    tx.x("INSERT INTO cohorts (dataset, identity_fp, label, source, sample_column, sample_ids_fp, sample_ids_json, "
         "n_samples, modality, measurement, measured_json, created_rev, updated_rev, profile_json) VALUES (?, ?, ?, ?, "
         "?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(dataset) DO UPDATE SET identity_fp = excluded.identity_fp, "
         "label = excluded.label, source = excluded.source, sample_column = excluded.sample_column, "
         "sample_ids_fp = excluded.sample_ids_fp, sample_ids_json = excluded.sample_ids_json, n_samples = "
         "excluded.n_samples, modality = excluded.modality, measurement = excluded.measurement, measured_json = "
         "excluded.measured_json, updated_rev = excluded.updated_rev, profile_json = excluded.profile_json",
         (c["dataset"], c["identity_fp"], c.get("label") or c["dataset"], c.get("source"), c.get("sample_column"),
          c.get("sample_ids_fp") or "", _dump(c.get("sample_ids") or []), int(c.get("n_samples") or 0),
          c.get("modality") or "unknown", c.get("measurement") or "unknown", _dump(c.get("measured") or []),
          tx.number, tx.number, _dump(c.get("profile") or {})))


def _cohortRelated(tx: Transaction, payload: dict) -> None:
    a, b = sorted((payload["a"], payload["b"]))
    existing = tx._one("SELECT * FROM cohort_relationships WHERE a = ? AND b = ?", (a, b))
    if existing is not None:
        tx.x("UPDATE cohort_relationships SET matchedness = ?, basis = ?, confidence = ?, evidence_json = ?, "
             "decided_by_json = ?, retired_rev = NULL WHERE id = ?",
             (payload["matchedness"], payload["basis"], float(payload.get("confidence") or 0),
              _dump(payload.get("evidence") or {}), _dump(payload.get("by") or {}), existing["id"]))
        return
    tx.x("INSERT INTO cohort_relationships (id, a, b, matchedness, basis, confidence, evidence_json, decided_by_json, "
         "created_rev, retired_rev) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
         (payload["id"], a, b, payload["matchedness"], payload["basis"], float(payload.get("confidence") or 0),
          _dump(payload.get("evidence") or {}), _dump(payload.get("by") or {}), tx.number))


def _cohortProposed(tx: Transaction, payload: dict) -> None:
    """A relation proposed from two cohorts' profiles; one superseded before is open again."""
    a, b = sorted((payload["a"], payload["b"]))
    detail = {k: payload.get(k) for k in ("rule", "coverage", "caveats", "basis")}
    tx.x("INSERT INTO cohort_proposals (id, a, b, proposed, score, features_json, detail_json, state, consult_id, "
         "decided_by_json, created_rev, decided_rev) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, '{}', ?, NULL) "
         "ON CONFLICT(id) DO UPDATE SET state = 'open', score = excluded.score, "
         "features_json = excluded.features_json, detail_json = excluded.detail_json, "
         "consult_id = excluded.consult_id, decided_by_json = '{}', created_rev = excluded.created_rev, "
         "decided_rev = NULL",
         (payload["id"], a, b, payload["proposed"], float(payload.get("score") or 0),
          _dump(payload.get("features") or {}), _dump(detail), payload.get("consult_id"), tx.number))


def _cohortProposalDecided(tx: Transaction, payload: dict) -> None:
    held = tx._one("SELECT detail_json FROM cohort_proposals WHERE id = ?", (payload["id"],))
    detail = {**((held or {}).get("detail") or {}), "decided": payload.get("matchedness"), "why": payload.get("why")}
    tx.x("UPDATE cohort_proposals SET state = ?, decided_by_json = ?, detail_json = ?, decided_rev = ? WHERE id = ?",
         (payload["state"], _dump(payload.get("by") or {}), _dump(detail), tx.number, payload["id"]))


def _consultRaised(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO consults (id, question_id, trigger, subject_id, fingerprint, state, payload_json, created_rev, "
         "answered_rev, feedback_id, cooldown_until) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
         (payload["id"], payload.get("question_id"), payload["trigger"], payload.get("subject_id"),
          payload["fingerprint"], payload.get("state") or "open", _dump(payload.get("card") or {}), tx.number,
          int(payload.get("cooldown_until") or 0)))


def _consultState(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE consults SET state = ?, answered_rev = COALESCE(?, answered_rev), feedback_id = COALESCE(?, "
         "feedback_id) WHERE id = ?",
         (payload["state"], tx.number if payload["state"] in ("answered", "dismissed") else None,
          payload.get("feedback_id"), payload["id"]))


def _exclusionRecorded(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO exclusions (id, dataset, target_kind, target_json, reason, criterion_json, evidence_ref, "
         "approved, by_json, note, created_rev, lifted_rev, lift_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, "
         "NULL) ON CONFLICT(id) DO NOTHING",
         (payload["id"], payload.get("dataset"), payload["target_kind"], _dump(payload.get("target") or {}),
          payload["reason"], _dump(payload.get("criterion") or {}), payload.get("evidence_ref"),
          1 if payload.get("approved") else 0, _dump(payload.get("by") or {}), payload.get("note"), tx.number))


def _exclusionLifted(tx: Transaction, payload: dict) -> None:
    tx.x("UPDATE exclusions SET lifted_rev = ?, lift_json = ? WHERE id = ?",
         (tx.number, _dump({"why": payload.get("why"), "by": payload.get("by")}), payload["id"]))


def _preference(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO preferences (key, value_json, by_json, revision) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE "
         "SET value_json = excluded.value_json, by_json = excluded.by_json, revision = excluded.revision",
         (payload["key"], _dump(payload.get("value")), _dump(payload.get("by") or {}), tx.number))


def _identifiability(tx: Transaction, payload: dict) -> None:
    tx.x("INSERT INTO identifiability (question_id, dataset, verdict, detail_json, source_hash, revision) VALUES "
         "(?, ?, ?, ?, ?, ?) ON CONFLICT(question_id) DO UPDATE SET dataset = excluded.dataset, verdict = "
         "excluded.verdict, detail_json = excluded.detail_json, source_hash = excluded.source_hash, revision = "
         "excluded.revision",
         (payload["question_id"], payload.get("dataset"), payload["verdict"], _dump(payload.get("detail") or {}),
          payload["source_hash"], tx.number))


_APPLY = {
    "question.created": _node, "claim.created": _node, "prediction.created": _node, "unknown.created": _node,
    "assumption.created": _node, "decision.created": _node, "contribution.created": _node,
    "node.updated": _nodeUpdated, "claim.updated": _nodeUpdated, "claim.aliased": _aliased,
    "edge.added": _edgeAdded, "edge.retired": _edgeRetired, "rule.added": _ruleAdded, "rule.retired": _ruleRetired,
    "evidence.registered": _evidenceRegistered, "evidence.invalidated": _evidenceValidity,
    "evidence.revalidated": _evidenceValidity, "evidence.superseded": _evidenceValidity,
    "evidence.quarantined": _evidenceValidity, "evidence.linked": _linked, "evidence.unlinked": _unlinked,
    "assessment.computed": _assessed, "question.summarised": _summarised,
    "proposals.computed": _proposalsComputed, "proposal.state": _proposalState, "proposals.stale": _proposalsStale,
    "finding.linked": _findingLinked, "rules.reassessed": _marker, "question.stopped": _marker,
    "question.reopened": _marker, "question.review_required": _marker, "question.reviewed": _marker,
    "dossier.exported": _marker, "feedback.recorded": _marker, "claim.bounded": _marker,
    "mapping.added": _mappingAdded, "mapping.retired": _mappingRetired, "cohort.registered": _cohortRegistered,
    "cohort.related": _cohortRelated, "cohort.proposed": _cohortProposed,
    "cohort.proposal_decided": _cohortProposalDecided, "consult.raised": _consultRaised,
    "consult.answered": _consultState,
    "consult.dismissed": _consultState, "consult.expired": _consultState, "consult.pending": _consultState,
    "preference.set": _preference, "identifiability.computed": _identifiability,
    "node.rehomed": _rehomed, "lens.retired": _marker,
    # The run ledger (`loop.ledger`): what each move cost and what came of it; history only.
    "move.recorded": _marker, "move.discarded": _marker,
    "investigation.created": _node, "objective.created": _node, "opportunity.created": _node, "task.created": _node,
    "lesson.created": _node, "resource.created": _node, "profile.created": _node, "exclusion.recorded": _exclusionRecorded, "exclusion.lifted": _exclusionLifted,
}
EVENT_TYPES = tuple(sorted(_APPLY))


def fingerprintOf(value) -> str:
    return digest(value)


def actorOf(by) -> dict:
    """`{kind: person|model|agent|system, name}` from what a caller passes,
    and the chat and conversation it acted in when it says."""
    if isinstance(by, dict):
        kind = str(by.get("kind") or "person")
        out = {"kind": kind if kind in ("person", "model", "agent", "system") else "person",
               "name": str(by.get("name") or kind)[:80]}
        for key in ("chat", "conversation"):
            if by.get(key):
                out[key] = str(by[key])[:80]
        return out
    text = str(by or "user")
    if text in ("user", "person"):
        return {"kind": "person", "name": "user"}
    if text in ("model", "assistant"):
        return {"kind": "model", "name": "assistant"}
    if text in ("system", "rules", "scimappro"):
        return {"kind": "system", "name": "scimappro"}
    return {"kind": "agent", "name": text[:80]}


def stamp() -> float:
    return time.time()


__all__ = ["ALL", "Dialect", "EVENT_TYPES", "InquiryStore", "LensView", "MIGRATIONS", "PROJECTIONS", "Reader",
           "StoreError", "Transaction", "actorOf", "canonical", "named", "newId", "now"]
