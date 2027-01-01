"""The word a hypothesis carries, decided once, from what the record holds about it.

    of(verdict, assessment, held=..., trend=...)   the word's id from its parts (pure)
    held(reader, claim_id)                         whether an objection to it is open and holds the result down
    word(reader, claim_id)                         the word, read from the record: the one every reader shows

A claim's `props.verdict` is what its declared test earned (`record.verdicts`), kept on the claim by the host when
its steps are read; its assessment is what the record makes of all the evidence (`record.assess`), other notebooks'
and cohorts' included. The careful one wins: only the record can say "Supported" (held in more than one cohort),
and it can take a test that held down to weak or mixed; it never raises a test that did not hold.

The ids, and what each means (the host words them):

    supported    holds in patients from more than one cohort
    one_cohort   tested across patients, not yet repeated in others
    weak         points that way, but not enough
    mixed        results disagree
    against      a test that could have shown it did not
    not_shown    a test ran on enough samples and did not show it; it is not ruled out
    too_little   the data cannot say: fewer than 3 patients in an arm, or groups that are each their own batch
    untested     no step has looked at it
    running, outdated, failed, gone   what a step is doing: states of the work, not findings
    rejected     set aside by a person

A frozen claim keeps the word it had when a person froze it.
"""

from __future__ import annotations

#: What the data says, as opposed to what a step is doing.
FINDINGS = ("supported", "one_cohort", "weak", "mixed", "against", "not_shown", "too_little", "untested")
#: Reasons of the record that keep a claim at weak.
CAPS = ("assumption_open", "premise_untested", "premise_undermined", "unit_mismatch")
#: A result this close to the line, going the way it was said to go, points that way.
NEAR_Q, NEAR_P = .1, .05


def _names(reasons) -> set:
    return {str(r).partition(":")[0] for r in reasons or ()}


def near(verdict) -> bool:
    """Whether a test that did not settle a hypothesis still points its way."""
    row = verdict.get("row") or {}
    if (row.get("effect") or 0) * (verdict.get("sign") or 0) <= 0:
        return False
    q, p = verdict.get("q"), row.get("p")
    return (q is not None and q <= NEAR_Q) or (p is not None and p <= NEAR_P)


def of(verdict, assessment=None, *, held=False, trend=0) -> str:
    """The word's id from a verdict (`record.verdicts`), the record's assessment of the claim (`{status, reasons}`)
    or None, whether an objection to it is open, and `verdicts.leans`."""
    verdict = verdict or {"status": "untested"}
    status = verdict["status"]
    if status in ("running", "outdated", "failed", "gone"):
        return status
    if status in ("untested", "seen_first"):
        return "untested"
    said, reasons = (assessment or {}).get("status"), _names((assessment or {}).get("reasons"))
    if status == "too_few":
        return "too_little"
    if verdict.get("turns"):
        return "mixed"  # one way in one cohort and the other way in another: no one answer is right for both
    if status == "against":
        return "mixed" if said in ("mixed", "supported") else "against"
    if status == "unsettled":
        hold = (verdict.get("short") or [None])[0]
        if hold == "design":
            return "too_little"  # however large: the groups cannot be told from their batches
        if verdict.get("same"):
            return "not_shown"  # no difference was supposed: a test that finds none shows nothing, and nothing leans to it
        if hold == "chance_alone":
            return "not_shown"  # apart against shuffled labels: cell types in clumps are that by themselves
        if hold == "same_split":
            return "weak"  # another column splits the samples the same way, and nobody said it is a batch
        return "weak" if trend > 0 or near(verdict) else "not_shown"
    if said in ("mixed", "contradicted"):
        return "mixed"
    if held or reasons & set(CAPS):
        return "weak"
    return "supported" if said == "supported" and "independent_replication" in reasons else "one_cohort"


def _alone(assessment) -> str:
    """The word of a claim no declared test of a notebook reads (another notebook's statement, or one known only
    from evidence): the record's assessment alone."""
    status, reasons = (assessment or {}).get("status"), _names((assessment or {}).get("reasons"))
    return {"supported": "supported" if "independent_replication" in reasons else "one_cohort",
            "contradicted": "against", "mixed": "mixed",
            "insufficient": "not_shown" if "nonsignificant_only" in reasons else "too_little",
            "weak": "one_cohort" if "single_group" in reasons and not reasons & set(CAPS) else "weak",
            }.get(status, "untested")


def held(reader, claim_id) -> bool:
    """Whether an objection to the claim is open and holds its result down: an open assumption it is
    `confounded_by`, raised by a person or by the assistant. One that only limits what the result may be
    taken to mean does not."""
    for edge in reader.edgesFrom(claim_id, "confounded_by"):
        node = reader.node(edge["dst"])
        if node is not None and not node.get("retired_rev") and node.get("state") == "open" \
                and (node.get("props") or {}).get("limits") != "interpretation":
            return True
    return False


def word(reader, claim_id) -> str:
    """The word of one claim, from the record: its verdict, its assessment, its open objections, and what a person
    decided (rejected; frozen at the word it had)."""
    node = reader.node(claim_id)
    if node is None:
        return "untested"
    if node.get("state") == "rejected":
        return "rejected"
    props = node.get("props") or {}
    kept_words = props.get("words") or []
    if node.get("frozen") and kept_words:
        return kept_words[-1]["shown"]
    assessment = reader.assessment(claim_id)
    verdict = props.get("verdict")
    if verdict is None:
        return _alone(assessment)
    return of(verdict, assessment, held=held(reader, claim_id), trend=verdict.get("trend") or 0)


__all__ = ["CAPS", "FINDINGS", "NEAR_P", "NEAR_Q", "held", "near", "of", "word"]
