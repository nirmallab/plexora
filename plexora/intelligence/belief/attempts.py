"""Every test that ran on a claim, and the count behind a result.

A result that passed means less when forty others were tried. An attempt is one
evidence record once linked to a claim: the links since removed and the results
since replaced count too, so a rerun with other settings does not start the
count again.

    of(reader, claims)   the attempts, oldest first
    tally(attempts)      {tried, passed, against, null, declared, found, comparisons, comparisons_passed}
    adjust(attempts)     {execution ref: p adjusted across every attempt}
"""

from __future__ import annotations

from .. import _scimappro
from ..record import hypotheses

OUTCOMES = {"supports": "passed", "challenges": "against", "tests": "null"}


def _declaredBefore(reader, claim_id: str, record: dict) -> bool:
    """Whether the claim's test was written down before this result, and the result is not what suggested it.

    Two clocks say so: the record's own contracts (written at a revision before the result's), and a host's time
    (`props.declared_at` on the claim, the run's `record.started_at`). A host that writes the test and its result in
    one sync puts both in the same revision, so only the times can tell which came first."""
    if record.get("execution_ref") in hypotheses.generatedFrom(reader, claim_id):
        return False
    declared_at = ((reader.claim(claim_id) or {}).get("props") or {}).get("declared_at")
    started = (record.get("record") or {}).get("started_at")
    if isinstance(declared_at, (int, float)) and isinstance(started, (int, float)) and started >= declared_at:
        return True
    made = record.get("created_rev")
    for contract in hypotheses.history(reader, claim_id):
        written = contract.get("written_rev")
        if written is not None and made is not None and int(written) < int(made):
            return True
    return False


def _vouched(vouched, claim_id: str, ref) -> bool:
    """Whether the host says this run was this claim's own test, written down before it ran."""
    ref = str(ref or "")
    return any(c == claim_id and (ref == r or ref.startswith(f"{r}.")) for c, r in vouched or ())


def of(reader, claims=None, *, vouched=()) -> list:
    """The attempts on `claims` (ids; every claim when None), oldest first. `vouched`: `(claim, execution ref)`
    pairs a host that keeps its own tests knows were declared before they ran (a later call of that run counts
    too); the record's own contracts are read as well."""
    # What a run says about itself (a description, written by code) is no comparison anyone tried.
    ids = list(claims) if claims is not None else [
        c["id"] for c in reader.claims(retired=True)
        if not (c.get("props") or {}).get("descriptive") and c.get("relation") != "descriptive"]
    out, seen = [], set()
    for claim_id in sorted(ids, key=lambda i: reader.aliasOf(i) is not None):    # the claim that stands first

        for link in reader.links(claim=claim_id, retired=True):
            # Two claims found to be one are one claim: a result linked to both was tried once.
            key = (reader.aliasOf(claim_id) or claim_id, link["evidence_id"])
            if key in seen or link["role"] not in OUTCOMES:
                continue
            seen.add(key)
            record = reader.evidence(link["evidence_id"])
            if record is None or record.get("validity") == "duplicate":
                continue  # the same analysis on the same inputs is one attempt
            readout = link.get("readout") or {}
            declared = _vouched(vouched, claim_id, record.get("execution_ref")) or _declaredBefore(reader, claim_id, record)
            out.append({"claim": claim_id, "ref": record["execution_ref"], "function": record.get("function"),
                        "outcome": _outcome(reader, claim_id, link, readout, declared), "p": readout.get("p"),
                        "q": readout.get("q"), "effect": readout.get("effect"), "live": record.get("validity") == "valid"
                        and link.get("retired_rev") is None, "declared": declared,
                        "revision": record.get("created_rev") or 0})
    _asShown(reader, out)
    return sorted(out, key=lambda a: (a["revision"], a["ref"], a["claim"]))


#: The words that say a test held.
HELD = ("supported", "one_cohort")


def _asShown(reader, found) -> None:
    """A live test of a claim whose declared test a host judged (`props.verdict`) counts as its word says, so the
    count never sits beside a word that says otherwise: passed only where it held (not "Too little", not held down
    by its batches or an open objection), against where it says Against, else neither."""
    from . import shown

    words = {}
    for a in found:
        if not a["live"] or ((reader.claim(a["claim"]) or {}).get("props") or {}).get("verdict") is None:
            continue
        word = words.setdefault(a["claim"], shown.word(reader, a["claim"]))
        if word not in ("untested", "rejected"):
            a["outcome"] = "passed" if word in HELD else "against" if word == "against" else "null"


def _outcome(reader, claim_id: str, link: dict, readout: dict, declared: bool) -> str:
    """What the attempt came to. A test written down first stands on its own p, as the word beside it does: the
    link's role, judged on the row's adjusted p over a screen, is read again on the p alone. Any other attempt keeps
    its link's role."""
    if not declared or readout.get("p") is None or readout.get("q") is None:
        return OUTCOMES[link["role"]]
    from ..record import evidence

    claim = reader.claim(claim_id) or {}
    found, _reasons = evidence.role({**readout, "q": None}, claim)
    return OUTCOMES.get(found, OUTCOMES[link["role"]])


def tally(attempts) -> dict:
    """The count a result is read against. `found`: passed with no test declared first, so a trend until a
    declared test confirms it in patients that did not suggest it."""
    attempts = list(attempts)
    count = lambda outcome: sum(1 for a in attempts if a["outcome"] == outcome)  # noqa: E731
    # A hypothesis and its rival read off one row of one result are two hypotheses on one comparison: the comparison is
    # counted once, and passed where it held for one of them.
    row = lambda a: (a["ref"], a.get("p"), a.get("effect")) if a.get("p") is not None else (a["ref"], a["claim"])  # noqa: E731
    return {"tried": len(attempts), "passed": count("passed"), "against": count("against"), "null": count("null"),
            "declared": sum(1 for a in attempts if a["declared"]),
            "found": sum(1 for a in attempts if a["outcome"] == "passed" and not a["declared"]),
            "comparisons": len({row(a) for a in attempts}),
            "comparisons_passed": len({row(a) for a in attempts if a["outcome"] == "passed"})}


def adjust(attempts) -> dict:
    """`{ref|claim: adjusted p}` across every attempt that has a p, the replaced ones included."""
    pvalues = {f"{a['ref']}|{a['claim']}": a["p"] for a in attempts if a.get("p") is not None}
    if not pvalues:
        return {}
    return _scimappro.verdict.familyAdjust(pvalues)


def sentence(counts: dict) -> str:
    """`3 of 41 comparisons passed.` Comparisons are counted, not the hypotheses read off them (`tally`)."""
    tried = int(counts.get("comparisons", counts.get("tried")) or 0)
    if not tried:
        return ""
    passed = int(counts.get("comparisons_passed", counts.get("passed")) or 0)
    return f"{passed} of {tried} comparison{'' if tried == 1 else 's'} passed."
