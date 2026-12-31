"""An investigation: the scientific question above one or more datasets.

Workspace -> investigation -> datasets -> analysis runs -> evidence -> claims.
An investigation is a node (`investigation.created`) that `frames` its
question; its members are datasets, each with its own baseline run and its
own question (`decomposes_into` from the investigation's). One dataset opened
alone gets an implicit investigation of its own (`ensure`), so nothing about a
single-dataset workspace changes but one node and one edge.

Across members, `pairs` finds the claims two datasets make about the same
populations (by their canonical lineage) and says how they relate
(`transfer.classify`: native, cross-modal, cross-cohort); `generalise` keeps
one general claim scoped to the investigation that each dataset's claim
`specializes`, with a cross-modal pair also joined by `corresponds_to`.
Another dataset's result is context for a claim, never its evidence -- a
matched modality, an independent cohort: the assessment caps it (R8/R11), and
the report says so in a fixed sentence (`CONTEXT_SENTENCE`).

Pairs are found by each claim's native kind (`observe.nativeKind`: how two
populations sit is one kind, a share that differs between groups another), so
a colocalisation in one dataset never meets a group difference in another.
Replication words are for one case only (`independentSupport`): the same
native kind, measured in the same modality family, pointing the same way, each
claim borne out by its own dataset's results, in cohorts a person has said are
different patients. Agreement anywhere else is context, two hypotheses that
merely point the same way replicate nothing, and a re-analysis of the same
patients is never a replication.

A model may read the members together (`synthesise_across`); what it said is
kept by `keepReading`: its paragraphs as one contribution about the
investigation, the relations it (or code) stated between a pair's claims as
edges, and its proposals as hypotheses no evidence can attach to.
"""

from __future__ import annotations

import re

from ._text import digest
from .actions import _edge
from .observe import nativeKind
from .store import actorOf, newId

CONTEXT_SENTENCE = ("Contextual consistency is not independent confirmation: a matched modality or an independent "
                    "cohort that agrees is context, and the assessment caps it (R8/R11). A claim is replicated only "
                    "when each of two cohorts known to be different patients bears out the same claim on its own "
                    "results, measured the same way.")
#: How each relation between two datasets' claims is worded in the combined report.
ROLE_WORDS = {"native": "supported by", "cross_modal": "consistent with (cross-modal proxy)",
              "cross_cohort": "consistent with (independent cohort, context only)",
              "cross_modal_cross_cohort": "consistent with (other modality, independent cohort, context only)"}
#: A pair whose agreement is independent validation (`independentSupport`).
REPLICATED_WORDS = "replicated by (a cohort of other patients, the same measure, each borne out by its own results)"
#: What says a claim's own dataset bears it out: its declared test's verdict (code's, at its unit) when it has
#: one, else its assessment. An exploratory verdict, a cohort test too small to reach its threshold, a single
#: group of results (`weak`): nothing to replicate.
BORNE_OUT = ("supported",)
#: Words that say a finding was reproduced: allowed only of a pair whose agreement is independent validation
#: (`independentSupport`). A test's own `confirmatory` design is not one of them.
REPLICATION = re.compile(r"\b(replicat\w*|reproduc\w*|confirm(?!atory)\w*|validat\w*|corroborat\w*|independently|"
                         r"independent\s+(?:support|evidence|validation|confirmation|replication))\b", re.IGNORECASE)
#: How two cohorts must be known to relate for their agreement to be independent validation: different patients,
#: as a person declared them (an inferred `unknown` is not knowing they differ).
DIFFERENT_PATIENTS = ("similar_cohort", "independent_cohort")


def _ident(datasets) -> str:
    return f"inv_{digest(sorted(str(d) for d in datasets), 8)}"


def ensure(store, dataset, facts, *, question=None, by=None) -> dict:
    """The implicit investigation of a dataset opened alone (idempotent); `{investigation_id, created}`."""
    actor = actorOf(by or {"kind": "scimappro", "name": "investigation"})
    identity = (facts or {}).get("identity_fp") or dataset
    iid = f"inv_{digest(['implicit', identity], 8)}"

    def work(tx):
        if tx.node(iid) is not None:
            return {"investigation_id": iid, "created": False}
        tx.emit("investigation.created", {"id": iid, "type": "investigation", "kind": "implicit",
                                          "title": f"Investigation of {(facts or {}).get('label') or dataset}",
                                          "text": "", "props": {"members": [dataset], "implicit": True,
                                                                "identities": {dataset: identity}},
                                          "by": actor})
        if question and tx.node(question) is not None:
            _edge(tx, iid, question, "frames")
        return {"investigation_id": iid, "created": True}

    result, revision = store.transact(f"investigation:implicit:{identity}", work, actor=actor)
    return {**(result or {"investigation_id": iid, "created": False}), "revision": revision}


def start(store, datasets, text, *, questions=None, by=None, key=None) -> dict:
    """An explicit investigation over `datasets` with its own question; each
    member's question decomposes from it. `{investigation_id, question_id}`."""
    from .actions import addQuestion

    actor = actorOf(by or "user")
    members = [str(d) for d in dict.fromkeys(datasets)]
    if not members:
        raise ValueError("an investigation needs at least one dataset")
    iid = _ident(members) if key is None else f"inv_{digest(key, 8)}"

    def work(tx):
        if tx.node(iid) is not None:
            node = tx.node(iid)
            framed = [e["dst"] for e in tx.edgesFrom(iid, "frames")]
            return {"investigation_id": iid, "question_id": framed[0] if framed else None,
                    "members": (node.get("props") or {}).get("members") or members}
        q = addQuestion(tx, str(text), by=actor, props={"from": "investigation", "investigation": iid})
        tx.emit("investigation.created", {"id": iid, "type": "investigation", "kind": "explicit",
                                          "title": str(text)[:200], "text": str(text),
                                          "props": {"members": members, "implicit": False}, "by": actor})
        _edge(tx, iid, q, "frames")
        for member in (questions or {}).values():
            if member and tx.node(member) is not None and tx.edge(q, member, "decomposes_into") is None:
                _edge(tx, q, member, "decomposes_into")
        return {"investigation_id": iid, "question_id": q, "members": members}

    result, revision = store.transact(f"investigation:start:{iid}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def join(store, investigation_id, dataset, *, question=None, by=None) -> dict:
    """Add `dataset` to an investigation (its question decomposes from the investigation's)."""
    actor = actorOf(by or "user")

    def work(tx):
        node = tx.node(investigation_id)
        if node is None:
            raise ValueError(f"no investigation {investigation_id!r}")
        members = list((node.get("props") or {}).get("members") or ())
        if dataset in members:
            return {"investigation_id": investigation_id, "members": members, "joined": False}
        members.append(dataset)
        tx.emit("node.updated", {"id": investigation_id, "fields": {"props": {"members": members}}})
        framed = [e["dst"] for e in tx.edgesFrom(investigation_id, "frames")]
        if framed and question and tx.node(question) is not None and tx.edge(framed[0], question,
                                                                              "decomposes_into") is None:
            _edge(tx, framed[0], question, "decomposes_into")
        return {"investigation_id": investigation_id, "members": members, "joined": True}

    result, revision = store.transact(f"investigation:join:{investigation_id}:{dataset}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def members(reader, investigation_id) -> list:
    node = reader.node(investigation_id) or {}
    return list((node.get("props") or {}).get("members") or ())


def all(reader) -> list:  # noqa: A001 -- the investigations, as the store names its kinds
    return [n for n in reader.nodes("investigation")]


def of(reader, dataset) -> list:
    """The investigations `dataset` is a member of, explicit ones first."""
    found = [n for n in all(reader) if dataset in ((n.get("props") or {}).get("members") or ())]
    return sorted(found, key=lambda n: bool((n.get("props") or {}).get("implicit")))


def canonical(claim, side) -> str | None:
    props = claim.get("props") or {}
    value = props.get(f"{side}_canonical") or claim.get(side)
    return str(value).lower() if value else None


def _named(value) -> str:
    """A population's own name, folded: case, punctuation and a cluster's `(3)` set aside."""
    text = re.sub(r"\s*\(\d+\)$", "", str(value or "").strip())
    return re.sub(r"[^0-9a-z+]+", " ", text.lower()).strip()


def pairId(a, b) -> str:
    """A pair of two datasets' claims, either way round: `pr_<digest>`."""
    return f"pr_{digest(sorted([str(a), str(b)]), 5)}"


def _apart(a, b, vocabulary) -> str | None:
    """Why two claims about the same lineages are not about the same populations, or None when they are:
    each lineage's population in a and in b must say the same states (`mapping.stateOf`: the same, or none in
    either), and two populations of one lineage must be the same two by name."""
    from . import mapping

    ends = {canonical(a, "subject"), canonical(a, "object")}
    if len(ends) == 1:
        if {_named(a.get("subject")), _named(a.get("object"))} != {_named(b.get("subject")), _named(b.get("object"))}:
            return "two populations of one lineage, named differently"
        return None
    ofA = {canonical(a, side): a.get(side) for side in ("subject", "object")}
    ofB = {canonical(b, side): b.get(side) for side in ("subject", "object")}
    for lineage in sorted(ends):
        first, second = mapping.stateOf(ofA[lineage], vocabulary), mapping.stateOf(ofB[lineage], vocabulary)
        if first != second:
            return (f"different states of {lineage}: {ofA[lineage]} ({', '.join(first) or 'no state'}) and "
                    f"{ofB[lineage]} ({', '.join(second) or 'no state'})")
    return None


def _candidates(reader, investigation_id):
    """`(a, b, why_apart)` for every two member datasets' claims about the same lineages, of one native kind."""
    from . import mapping

    datasets = members(reader, investigation_id)
    if len(datasets) < 2:
        return
    vocabulary = mapping.states()
    claims = [c for c in reader.claims() if (c.get("scope") or {}).get("dataset") in datasets
              and c.get("relation") not in (None, "descriptive") and c.get("subject") and c.get("object")]
    for i, a in enumerate(claims):
        for b in claims[i + 1:]:
            if (a.get("scope") or {}).get("dataset") == (b.get("scope") or {}).get("dataset"):
                continue
            if nativeKind(a) != nativeKind(b):
                continue
            ends = {canonical(a, "subject"), canonical(a, "object")}
            if None in ends or ends != {canonical(b, "subject"), canonical(b, "object")}:
                continue
            yield a, b, _apart(a, b, vocabulary)


def contextPairs(reader, investigation_id) -> list:
    """Claims two datasets make about the same lineages but different states of them (hypoxic epithelium in
    one, Slug+ tumour cells in the other): context only, never consistent or at odds, never a pair a reading
    relates. `[{a, b, a_dataset, b_dataset, relation, why}]`."""
    return [{"a": a["id"], "b": b["id"], "a_dataset": (a.get("scope") or {}).get("dataset"),
             "b_dataset": (b.get("scope") or {}).get("dataset"), "relation": nativeKind(a), "why": why}
            for a, b, why in _candidates(reader, investigation_id) if why]


def pairs(reader, investigation_id, *, verdicts=None) -> list:
    """Claims two member datasets make about the same populations (by their
    canonical lineage and compatible states, `_apart`), of the same native
    kind, related -- those at odds
    first: `[{id, a, b, a_dataset, b_dataset, relation, subject, object,
    kind, reasons, same_direction, independent, words}]`. `verdicts`
    (`{claim id: status}`, the runner's) decide whether a claim's own data
    bears it out. Claims about different states of a lineage are
    `contextPairs`."""
    from . import transfer

    out = []
    for a, b, why in _candidates(reader, investigation_id):
        if why:
            continue
        record = {"dataset": (b.get("scope") or {}).get("dataset"), "record": {
            "modality": ((reader.cohort((b.get("scope") or {}).get("dataset")) or {}).get("modality"))}}
        kind, _, reasons = transfer.classify(reader, a, record, "supports")
        same = a.get("direction") == b.get("direction")
        pair = {"id": pairId(a["id"], b["id"]), "a": a["id"], "b": b["id"],
                "a_dataset": (a.get("scope") or {}).get("dataset"),
                "b_dataset": (b.get("scope") or {}).get("dataset"), "relation": nativeKind(a),
                "subject": a.get("subject"), "object": a.get("object"), "kind": kind or "native",
                "reasons": reasons, "same_direction": same,
                "words": ROLE_WORDS.get(kind or "native") if same else "at odds with"}
        pair["independent"] = independentSupport(reader, pair, verdicts=verdicts)
        if pair["independent"]:
            pair["words"] = REPLICATED_WORDS
        out.append(pair)
    # A contradiction is read first, and is the last thing a bounded packet drops.
    out.sort(key=lambda p: p["same_direction"])
    return out


def _modality(reader, claim) -> str:
    scope = claim.get("scope") or {}
    return str(scope.get("modality") or (reader.cohort(scope.get("dataset")) or {}).get("modality") or "")


def _borneOut(reader, claim, verdicts=None) -> bool:
    """Whether a claim's own dataset bears it out: its declared test's verdict, else its assessment."""
    if verdicts and claim["id"] in verdicts:
        return verdicts[claim["id"]] in BORNE_OUT
    found = reader.assessment(claim["id"], claim.get("scope_fp")) or {}
    return found.get("status") in BORNE_OUT and bool((found.get("detail") or {}).get("admissible"))


def independentSupport(reader, pair, *, verdicts=None) -> bool:
    """Whether two datasets' agreement is independent validation, the only
    case replication words are allowed: the same native kind of claim,
    measured in the same modality family, pointing the same way (up or
    down), each borne out by its own dataset's results, from cohorts known
    to be different patients -- a person declared them similar or
    independent, and no same-patient relation joins their families. A
    re-analysis of the same patients, another modality's proxy, a cohort
    nobody has said is different patients, or two hypotheses that only
    point the same way is context."""
    from . import cohorts, mapping

    a, b = reader.claim(pair["a"]), reader.claim(pair["b"])
    if a is None or b is None or a.get("direction") not in ("up", "down") or a.get("direction") != b.get("direction"):
        return False
    if nativeKind(a) != nativeKind(b):
        return False
    da, db = (a.get("scope") or {}).get("dataset"), (b.get("scope") or {}).get("dataset")
    if not da or not db or da == db:
        return False
    if cohorts.matchedness(reader, da, db) not in DIFFERENT_PATIENTS \
            or cohorts.family(reader, da) == cohorts.family(reader, db):
        return False
    ma, mb = _modality(reader, a), _modality(reader, b)
    if not (ma and mb) or mapping.family(ma) != mapping.family(mb) or mapping.family(ma) == "unknown":
        return False
    return _borneOut(reader, a, verdicts) and _borneOut(reader, b, verdicts)


def generalise(store, investigation_id, pair, text, *, by=None) -> dict:
    """One general claim scoped to the investigation that each member claim specializes."""
    from .actions import addClaim

    actor = actorOf(by or {"kind": "scimappro", "name": "investigation"})

    def work(tx):
        a, b = tx.claim(pair["a"]), tx.claim(pair["b"])
        if a is None or b is None:
            return None
        general = addClaim(tx, str(text), by=actor, kind="hypothesis", fields={
            "relation": a.get("relation"), "subject": a.get("subject"), "object": a.get("object"),
            "direction": a.get("direction") if pair.get("same_direction") else "unknown",
            "scope": {"investigation": investigation_id}}, props={"role": "general", "investigation": investigation_id,
                                                                  "members": [pair["a"], pair["b"]]})
        for member in (a, b):
            if tx.edge(member["id"], general["id"], "specializes") is None:
                _edge(tx, member["id"], general["id"], "specializes")
        if pair.get("kind") in ("cross_modal", "cross_modal_cross_cohort") \
                and tx.edge(a["id"], b["id"], "corresponds_to") is None:
            _edge(tx, a["id"], b["id"], "corresponds_to")
        return {"claim_id": general["id"]}

    result, revision = store.transact(f"generalise:{investigation_id}:{pair['a']}:{pair['b']}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def stateContradictions(store, investigation_id) -> dict:
    """Every pair of the investigation whose claims point opposite ways,
    stated by code as a `contradicts` edge between them (it moves no status;
    scope `{investigation, by: code, pair}`), whether or not a model ever
    reads the datasets together; an edge code stated for a pair no longer at
    odds is retired. Idempotent: nothing changed, nothing is written.
    `{edges, retired, revision}`."""
    from . import propagate

    iid = investigation_id

    def work(tx):
        current = {(p["a"], p["b"]): p for p in pairs(tx, iid) if not p["same_direction"]}
        made, retired = [], []
        for (a, b), pair in current.items():
            held = tx.edge(a, b, "contradicts") or tx.edge(b, a, "contradicts")
            if held is not None and held.get("retired_rev") is None:
                continue
            made.append(_edge(tx, a, b, "contradicts", scope={"investigation": iid, "by": "code",
                                                              "pair": pair["id"]})["id"])
        for edge in tx.edges(relation="contradicts"):
            scope = edge.get("scope") or {}
            if scope.get("investigation") == iid and scope.get("by") == "code" \
                    and (edge["src"], edge["dst"]) not in current:
                tx.emit("edge.retired", {"id": edge["id"]})
                retired.append(edge["id"])
        if made or retired:
            propagate.finish(tx, {"claims": [], "questions": [], "nodes": []},
                             {"kind": "contradictions", "investigation": iid}, raiseConsults=False)
        return {"edges": made, "retired": retired}

    result, revision = store.transact(f"contradictions:{iid}:{store.revision()}", work,
                                      actor={"kind": "system", "name": "scimappro"})
    return {**(result or {"edges": [], "retired": []}), "revision": revision}


def keepReading(store, investigation_id, said, stamp, *, by=None) -> dict:
    """A model's reading of the members together, kept in one transaction
    (`synthesis:inv:<id>:<stamp>`): its paragraphs as one `synthesis`
    contribution about the investigation whose `cites` carry each id's
    dataset(s), superseding the reading before it; each relation stated
    as an edge between the pair's claims -- `consistent` a `relevant_to`
    scoped to the investigation (and a `corresponds_to` across modalities);
    `at_odds` a `contradicts` only where code has not stated it already
    (`stateContradictions`); each proposal as a hypothesis
    scoped to the investigation, `state: proposed`, with no relation,
    subject or object, so nothing predicts from it and no evidence can
    attach. `{contribution_id, supersedes, edges, proposals}`."""
    from . import identity, propagate

    actor = actorOf(by or {"kind": "model", "name": "synthesise_across"})
    iid = investigation_id

    def work(tx):
        found = {p["id"]: p for p in pairs(tx, iid)}

        def datasetsOf(ref):
            if ref in found:
                return [found[ref]["a_dataset"], found[ref]["b_dataset"]]
            node = tx.claim(ref) or tx.node(ref) or {}
            held = (node.get("scope") or {}).get("dataset") or (node.get("props") or {}).get("dataset")
            return [held] if held else []

        paragraphs = list(said.get("paragraphs") or ())
        refs = list(dict.fromkeys(c for p in paragraphs for c in p.get("cites") or ()))
        cites = [{"id": ref, "datasets": datasetsOf(ref),
                  **({"pair": [found[ref]["a"], found[ref]["b"]]} if ref in found else {})} for ref in refs]
        earlier = [n for n in tx.nodes("contribution") if (n.get("props") or {}).get("investigation") == iid
                   and (n.get("props") or {}).get("reading") and not tx.edgesTo(n["id"], "supersedes")]
        cid = newId("fb")
        text = "\n\n".join(p["text"] for p in paragraphs)
        tx.emit("contribution.created", {
            "id": cid, "type": "contribution", "title": (text or "A reading of the datasets together")[:200],
            "text": text, "kind": "synthesis", "by": actor,
            "props": {"investigation": iid, "reading": stamp, "cites": cites, "members": members(tx, iid),
                      "paragraphs": paragraphs, "relations": list(said.get("relations") or ()),
                      "proposals": list(said.get("proposals") or ())}})
        targets = [iid] + [c for ref in refs for c in ((found[ref]["a"], found[ref]["b"]) if ref in found else (ref,))
                           if tx.node(c) is not None]
        for target in list(dict.fromkeys(targets))[:16]:
            _edge(tx, cid, target, "about")
        supersedes = None
        for previous in earlier:
            _edge(tx, cid, previous["id"], "supersedes")
            supersedes = previous["id"]
        edges = []
        for relation in said.get("relations") or ():
            pair = found.get(relation.get("pair"))
            if pair is None or relation.get("kind") not in ("at_odds", "consistent"):
                continue
            scope = {"investigation": iid, "reading": stamp, "by": relation.get("by") or "model"}
            # A pair at odds is code's own fact (`stateContradictions`): its edge stands already, never twice.
            wanted = [("contradicts", pair["a"], pair["b"])] if relation["kind"] == "at_odds" else \
                [("relevant_to", pair["a"], pair["b"])] + ([("corresponds_to", pair["a"], pair["b"])]
                                                          if pair["kind"].startswith("cross_modal") else [])
            for name, src, dst in wanted:
                held = tx.edge(src, dst, name) or (tx.edge(dst, src, name) if name == "contradicts" else None)
                if held is None or held.get("retired_rev") is not None:
                    edges.append(_edge(tx, src, dst, name, scope=scope)["id"])
        proposals = []
        for item in said.get("proposals") or ():
            # No relation, subject or object: a proposal is untested, and nothing links to what it names.
            record = identity.normalise(item["text"], {"relation": "mechanism", "direction": "unknown"})
            record.update(subject="", object="", normalized="mechanism", scope={"investigation": iid},
                          scope_fp=identity.scopeFingerprint({"investigation": iid}))
            record["identity_fp"] = identity.identityFingerprint(record)
            held = next(iter(tx.claimsByIdentity(record["identity_fp"])), None)
            pid = held["id"] if held else newId("h")
            if held is None:
                tx.emit("claim.created", {
                    "id": pid, "type": "claim", "title": item["text"][:200], "text": item["text"],
                    "kind": "hypothesis", "state": None, "by": actor, "claim": record,
                    "props": {"role": "proposal", "state": "proposed", "investigation": iid, "reading": stamp,
                              "populations": list(item.get("populations") or ()),
                              "datasets": list(item.get("datasets") or ()), "basis": item.get("basis") or ""}})
            if tx.edge(cid, pid, "about") is None:
                _edge(tx, cid, pid, "about")
            proposals.append(pid)
        propagate.finish(tx, {"claims": [], "questions": [], "nodes": [cid, *proposals]},
                         {"kind": "investigation_reading", "investigation": iid}, raiseConsults=False)
        return {"contribution_id": cid, "supersedes": supersedes, "edges": edges, "proposals": proposals}

    result, revision = store.transact(f"synthesis:inv:{iid}:{stamp}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def status(reader) -> list:
    """Every investigation: its members, kind and question."""
    out = []
    for node in all(reader):
        framed = [e["dst"] for e in reader.edgesFrom(node["id"], "frames")]
        out.append({"id": node["id"], "kind": node.get("kind"), "title": node.get("title"),
                    "members": (node.get("props") or {}).get("members") or [],
                    "question_id": framed[0] if framed else None})
    return out


def newInvestigationId() -> str:
    return newId("inv")
