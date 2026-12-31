"""The kind of a statement, by what it rests on. Code decides it; a model never does.

    known      a quoted source or the marker graph
    observed   a descriptive result
    tested     a test across patients
    repeated   tested in patients that do not overlap
    reading    an interpretation of results
    assumed    an assumption, or an idea nothing has tested
"""

from __future__ import annotations

KINDS = ("known", "observed", "tested", "repeated", "reading", "assumed")
WORDS = {"known": "Known", "observed": "Observed", "tested": "Tested", "repeated": "Repeated",
         "reading": "Reading", "assumed": "Assumed"}


def of(node: dict, assessment: dict | None = None) -> str:
    """The kind of one statement: `node` a record node (a claim carries its
    fields), `assessment` its current assessment (`{status, reasons, ceiling}`)."""
    props = node.get("props") or {}
    if node.get("node_type") == "assumption":
        return "assumed"
    if props.get("interpretation") or node.get("relation") in ("mechanism", "causal"):
        # What an association is taken to mean rests on the association, never on a test of its own.
        return "reading"
    if props.get("source") or props.get("quote"):
        return "known"
    status = (assessment or {}).get("status")
    reasons = {str(r).partition(":")[0] for r in (assessment or {}).get("reasons") or ()}
    if status in (None, "untested", "insufficient"):
        return "assumed"
    if (assessment or {}).get("ceiling") != "cohort":
        return "observed"
    if status == "supported" and "independent_replication" in reasons:
        return "repeated"
    return "tested"


def forClaim(reader, claim_id: str) -> str:
    claim = reader.claim(claim_id)
    if claim is None:
        node = reader.node(claim_id)
        return of(node) if node else "assumed"
    return of(claim, reader.assessment(claim_id))
