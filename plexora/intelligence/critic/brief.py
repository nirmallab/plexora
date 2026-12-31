"""What the critic sees of a claim: what was measured and how, never how the conclusion was reached.

    brief(reader, claim_id, profile=, design=, limits=, budget=)

It is built from the record alone, and only from claims, evidence, predictions, assumptions and decisions (`READS`): a
contribution, an intake or a conversation cannot be reached from here, and an assumption or a decision is quoted only
when a person or code wrote it. The claim's own words are the one thing a model may have written; they are what is on
trial. A critic that reads the reasoning agrees with it.

The host adds plain facts, each read by name so nothing else comes along: `profile` (what the study is), `design` (its
groups, batches and patients) and `limits` (what this kind of data cannot show, one sentence each).

The same record gives the same brief, at most `budget` characters of JSON. What was left out is counted in `more`.
"""

from __future__ import annotations

import re

from ..belief import attempts
from ..record import assess, hypotheses, propagate
from ..record._text import canonical

#: The node types a brief may read.
READS = ("claim", "evidence", "prediction", "decision", "assumption")
#: The smallest budget: below it the claim and one result do not fit.
MIN_BUDGET = 1500
MAX_EVIDENCE, MAX_SETTINGS, MAX_LISTED, MAX_LIMITS = 8, 8, 6, 6
#: A setting longer than this is text or code, not a setting.
MAX_VALUE = 80
#: Settings that list whose data was used: told as a count, since a name says nothing a critic needs.
_WHOSE = re.compile(r"sample|patient|donor|image|roi|individual", re.I)
PROFILE_LINES = (("Data", ("modality", "species")), ("Tissue", ("tissue", "disease")), ("Panel", ("panel",)))
DESIGN = ("unit", "groups", "batches", "patients_per_group", "samples", "warnings")
READOUT = ("feature", "group", "effect", "effect_metric", "p", "q", "ci_low", "ci_high", "means")
#: Which results lead: what speaks against the claim, then what did not show it, then what supports it.
ORDER = {"challenges": 0, "contextual_challenge": 1, "tests": 2, "supports": 3, "contextual_support": 4}
WORDS = {"challenges": "against", "contextual_challenge": "against, from other data", "tests": "did not show it",
         "supports": "for", "contextual_support": "for, from other data"}


def _cut(value, most: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def _plain(value, depth: int = 0):
    """A setting or a fact as the critic reads it: short values as they are, a long list as its length."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, dict):
        if depth > 1:
            return f"{len(value)} values"
        return {_cut(k, 40): _plain(v, depth + 1) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))[:8]}
    if isinstance(value, (list, tuple, set, frozenset)):
        held = sorted(value, key=str) if isinstance(value, (set, frozenset)) else list(value)
        return [_plain(v, depth + 1) for v in held] if len(held) <= 6 else f"{len(held)} values"
    return _cut(value, MAX_VALUE)


def _settings(arguments: dict) -> dict:
    out = {}
    for name, value in sorted((arguments or {}).items()):
        if value is None or (isinstance(value, str) and len(value) > MAX_VALUE):
            continue
        listed = isinstance(value, (list, tuple, set, frozenset)) and _WHOSE.search(str(name))
        out[str(name)] = f"{len(value)} values" if listed else _plain(value)
        if len(out) >= MAX_SETTINGS:
            break
    return out


def _node(reader, node_id: str) -> dict | None:
    """A node the critic may see, or None."""
    node = reader.node(node_id)
    return node if node and node["node_type"] in READS and not node.get("retired_rev") else None


def _ours(node: dict) -> bool:
    """Whether its words are a person's or code's, not a model's."""
    return (node.get("by") or {}).get("kind") in ("person", "system")


def _claim(claim: dict, found: dict | None, word: str | None = None) -> dict:
    """`word`: the claim's shown word, when it has a verdict; then the brief says what the page says, and the
    table-wide assessment's reasons (which read the adjusted q of a declared test) are left out."""
    out = {"id": claim["id"], "text": _cut(claim["text"], 500), "relation": claim.get("relation"),
           "subject": claim.get("subject"), "object": claim.get("object"), "direction": claim.get("direction"),
           "scope": _plain({k: v for k, v in (claim.get("scope") or {}).items() if v}),
           "status": word or (found or {}).get("status") or "untested",
           "why": [] if word else [w["text"] for w in assess.words(((found or {}).get("reasons") or [])[:5])]}
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


def _declared(reader, claim_id: str) -> dict | None:
    """The test written down before it ran."""
    contract = hypotheses.current(reader, claim_id)
    if contract is None:
        return None
    test = contract.get("test") or {}
    out = {"kind": contract.get("kind"), "tool": test.get("function"),
           "settings": _settings(test.get("arguments") or {}), "expects": contract.get("direction"),
           "unit": contract.get("unit"), "at": _plain({k: v for k, v in (contract.get("scale") or {}).items()
                                                       if k in ("kind", "value", "unit")}),
           "version": contract.get("version")}
    return {k: v for k, v in out.items() if v not in (None, "", {})}


def _results(reader, claim_id: str) -> tuple[list, dict]:
    """The results on the claim, most telling first, and the design the widest of them records."""
    rows, sets, widest, design = [], {}, -1, {}
    links = [l for l in propagate.linksFor(reader, claim_id) if l["evidence"].get("validity") == "valid"]
    links.sort(key=lambda l: (int(l["evidence"].get("created_rev") or 0), str(l["evidence"]["execution_ref"])))
    for link in links:
        evidence, readout = link["evidence"], link.get("readout") or {}
        record = evidence.get("record") or {}
        # Results on the same patients share a number: two of one set are one group of evidence.
        same = sets.setdefault(evidence["independence_group"], len(sets) + 1)
        patients = len(record.get("individuals") or ()) or None
        row = {"run": evidence["execution_ref"], "tool": evidence["function"],
               "settings": _settings(record.get("arguments") or {}), "says": WORDS.get(link["role"], link["role"]),
               **{k: _plain(readout[k]) for k in READOUT if readout.get(k) is not None},
               "unit": evidence.get("unit"), "n": evidence.get("n_replicates"),
               "per_group": _plain(record.get("per_arm")), "patients": patients, "patient_set": same,
               "tier": evidence.get("tier"),
               "warnings": [_cut(w.get("message") or w.get("text") if isinstance(w, dict) else w, 160)
                            for w in (record.get("warnings") or ())[:2]]}
        rows.append((ORDER.get(link["role"], 5), {k: v for k, v in row.items() if v not in (None, "", [], {})}))
        if evidence.get("tier") == "cohort" and (patients or 0) > widest:
            widest = patients or 0
            design = {"unit": evidence.get("unit"), "groups": _plain(record.get("groups")),
                      "patients_per_group": _plain(record.get("per_arm"))}
    rows.sort(key=lambda r: r[0])
    return [r for _order, r in rows], {k: v for k, v in design.items() if v not in (None, "", [], {})}


def _listed(reader, claim_id: str) -> list:
    """The doubts already on the claim, so none is raised twice."""
    out = []
    for edge in reader.edgesFrom(claim_id, "confounded_by"):
        node = _node(reader, edge["dst"])
        if node is None or node["node_type"] != "assumption":
            continue
        if _ours(node) or node.get("kind") == "objection":
            out.append({"says": _cut(node["text"], 240), "state": node.get("state") or "open"})
    return out


def _decided(reader, claim_id: str) -> list:
    out = []
    for edge in reader.edgesTo(claim_id, "about"):
        node = _node(reader, edge["src"])
        if node is not None and node["node_type"] == "decision" and _ours(node):
            out.append(_cut(node["text"] or node["title"], 200))
    return out


def _profile(given: dict | None) -> list:
    lines = []
    for name, fields in PROFILE_LINES:
        said = []
        for field in fields:
            value = (given or {}).get(field)
            value = value.get("value") if isinstance(value, dict) else value
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(v) for v in value)
            if value not in (None, ""):
                said.append(_cut(value, 160))
        if said:
            lines.append(f"{name}: {'; '.join(said)}")
    return lines


def _size(made: dict) -> int:
    return len(canonical(made))


def _fit(made: dict, budget: int) -> dict:
    """`made` within `budget` characters: the least telling part goes first, the claim and one result stay."""
    rows, more = made["evidence"], made.pop("more", 0)

    def fits() -> bool:
        if more:
            made["more"] = more
        return _size(made) <= budget

    while not fits() and len(rows) > 2:
        rows.pop()
        more += 1
    for name in ("warnings", "settings", "means"):
        if not fits():
            for row in rows:
                row.pop(name, None)
    for name in ("decisions", "limits", "design", "objections", "profile"):
        while not fits() and made.get(name):
            if isinstance(made[name], list):
                made[name].pop()
            else:
                made[name] = {}
    if not fits() and len(rows) > 1:
        rows.pop()
        more += 1
    if not fits() and made.get("declared"):
        made["declared"].pop("settings", None)
    for name in ("why", "scope"):
        if not fits():
            made["claim"].pop(name, None)
    for most in (200, 80):
        if not fits():
            for held in (made["claim"], *rows):
                for name, value in held.items():
                    if isinstance(value, str):
                        held[name] = _cut(value, most)
    fits()
    return made


def brief(reader, claim_id: str, *, profile: dict | None = None, design: dict | None = None, limits=(),
          budget: int = 5000) -> dict:
    """The critic's view of one claim (KeyError when there is none). See the module for what is never in it."""
    claim = reader.claim(claim_id)
    if claim is None:
        raise KeyError(claim_id)
    claim_id = claim["id"]
    rows, recorded = _results(reader, claim_id)
    counts = attempts.tally(attempts.of(reader, [claim_id]))
    from ..belief import shown
    word = shown.word(reader, claim_id) if (claim.get("props") or {}).get("verdict") else None
    made = {"claim": _claim(claim, reader.assessment(claim_id, claim["scope_fp"]), word),
            "declared": _declared(reader, claim_id), "evidence": rows[:MAX_EVIDENCE],
            "design": {**recorded, **{k: _plain((design or {})[k]) for k in DESIGN if (design or {}).get(k)}},
            "tried": {**counts, "says": attempts.sentence(counts)} if counts["tried"] else {"tried": 0},
            "profile": _profile(profile), "limits": [_cut(l, 200) for l in list(limits or ())[:MAX_LIMITS]],
            "objections": _listed(reader, claim_id)[:MAX_LISTED], "decisions": _decided(reader, claim_id)[:MAX_LISTED],
            "more": max(0, len(rows) - MAX_EVIDENCE)}
    return _fit(made, max(MIN_BUDGET, int(budget)))
