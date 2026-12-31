"""When a claim is worth a critic.

A critic is a paid call, so it runs only where a wrong claim would be believed: when a claim would become supported in
one cohort or better, or would enter a summary. It is skipped when code already holds the claim down, since the reader
is told that anyway, and when these patients' results were already argued against.
"""

from __future__ import annotations

#: Reasons of an assessment (`record.assess`) by which code already holds a claim down.
HELD = frozenset({"no_evidence", "all_evidence_stale", "premise_undermined", "premise_untested",
                  "comparison_without_cohort_evidence", "underpowered", "nonsignificant_only", "sign_disagreement",
                  "not_repeated", "q_crossing", "contextual_only", "unit_mismatch", "assumption_open",
                  "rival_standing"})
#: The statuses a summary may state as a finding.
STATED = ("weak", "supported", "contradicted")


def heard(claim: dict, assessment: dict) -> bool:
    """Whether a critic already argued against this claim on these patients (`rivals.record` keeps which)."""
    before = (claim.get("props") or {}).get("critic")
    if not isinstance(before, dict):
        return False
    return set((assessment.get("detail") or {}).get("groups") or ()) <= set(before.get("groups") or ())


def due(claim: dict | None, assessment: dict | None, *, entering_summary: bool = False,
        capped_by_code: bool = False, word: str | None = None) -> bool:
    """Whether the critic should run on `claim` as `assessment` now has it.

    `capped_by_code`: the host's own checks already hold it down (a serious design warning, an open doubt about the
    gates or labels, too few patients). `entering_summary`: a summary is about to state it. `word`: the claim's one
    shown word (`belief.shown.word`); a claim with a verdict is judged by it, as the page shows it, and not by the
    table-wide assessment, which for a declared test reads the adjusted q."""
    if capped_by_code or not claim or not assessment:
        return False
    if claim.get("retired_rev") or claim.get("state") == "rejected":
        return False
    if (claim.get("props") or {}).get("descriptive"):
        return False        # a number a run computed, said by code: there is no conclusion to argue with
    if word is not None and (claim.get("props") or {}).get("verdict"):
        if heard(claim, assessment):
            return False
        return word in ("supported", "one_cohort") or (entering_summary and word == "weak")
    reasons = {str(r).partition(":")[0] for r in assessment.get("reasons") or ()}
    if reasons & HELD or heard(claim, assessment):
        return False
    status = assessment.get("status")
    if entering_summary and status in STATED:
        return True
    if status == "supported":
        return "descriptive_only" not in reasons
    return status == "weak" and "single_group" in reasons and assessment.get("ceiling") == "cohort"
