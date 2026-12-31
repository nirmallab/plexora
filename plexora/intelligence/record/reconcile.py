"""Where a new question or hypothesis belongs among the claims already there.

Deterministic first: a claim with the same identity fingerprint is the same
claim (`reuse`); the same proposition in a narrower or wider scope is a
`branch` joined by `specializes`; a different scope of the same proposition
is a `branch` of its own, related but never merged; nothing related is a new
claim (`create`). Only what is left -- several plausible matches that the
words alone cannot separate -- goes to the intake packet, which may choose
among those candidates' ids and nothing else. Similar wording never merges
two claims; a person merges, on the page.
"""

from __future__ import annotations

from . import identity
from ._text import overlap

#: Token overlap at which a candidate is the same claim to reuse, one to
#: attach to, or merely related.
THRESHOLDS = {"reuse": 0.80, "attach": 0.60, "related": 0.35}
BONUS_SAME_TERMS = 0.15
MAX_CANDIDATES = 6


def candidates(reader, claim: dict, *, limit: int = MAX_CANDIDATES) -> list:
    """`[{id, title, status, score, kind, scope_short, relation}]`, best first:
    `kind` is `identical`, `narrower`, `broader`, `scope_variant` or `related`."""
    out = []
    for other in reader.claims():
        if other["identity_fp"] == claim["identity_fp"]:
            kind, score = "identical", 1.0
        else:
            score = overlap(claim["tokens"], (other.get("tokens") or "").split())
            same = identity.sameProposition(claim, other)
            if same:
                score = min(1.0, score + BONUS_SAME_TERMS)
                relation = identity.scopeRelation(claim["scope"], other.get("scope"))
                kind = {"narrower": "narrower", "broader": "broader", "equal": "related"}.get(relation,
                                                                                            "scope_variant")
            else:
                kind = "related"
            if score < THRESHOLDS["related"] and not same:
                continue
        out.append({"id": other["id"], "title": other["title"], "status": reader.status(other["id"]),
                    "score": round(score, 3), "kind": kind, "scope_short": identity.short(other.get("scope")),
                    "relation": other.get("relation"), "claim_kind": other.get("kind") or "claim"})
    out.sort(key=lambda c: (-c["score"], c["id"]))
    return out[:limit]


def decide(claim: dict, found: list) -> dict:
    """`{decision, target, relation?}`: what the deterministic path does with
    a new claim given its candidates, or `needs_packet` when a choice among
    them takes judgement."""
    if not found:
        return {"decision": "create", "target": None}
    identical = [c for c in found if c["kind"] == "identical"]
    if identical:
        return {"decision": "reuse", "target": identical[0]["id"]}
    scoped = [c for c in found if c["kind"] in ("narrower", "broader", "scope_variant")]
    if len(scoped) == 1 and scoped[0]["score"] >= THRESHOLDS["attach"]:
        kind = scoped[0]["kind"]
        return {"decision": "branch", "target": scoped[0]["id"],
                "relation": {"narrower": "specializes", "broader": "generalizes"}.get(kind, "relevant_to")}
    strong = [c for c in found if c["score"] >= THRESHOLDS["attach"]]
    if not strong and not scoped:
        return {"decision": "create", "target": None, "related": [c["id"] for c in found]}
    return {"decision": "needs_packet", "target": None}
