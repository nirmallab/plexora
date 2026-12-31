"""When a result from another modality or another cohort may bear on a claim, and how.

A claim is about the cells of its own dataset (`scope.dataset`), measured
the way that dataset measures them (`scope.modality`). A result from
another modality (RNA for a protein claim, say) or from a cohort that is not
the same patients (`cohorts.relationship` similar, independent or unknown)
is context, not proof:

    native                     same modality, same cohort family: the link's
                               role is the readout's own
    cross_modal                another modality, matched patients
    cross_cohort               same modality, another cohort
    cross_modal_cross_cohort   both

A non-native result that agrees is `contextual_support`, one that disagrees
`contextual_challenge`; a non-native null links nothing. The rule table
lets contextual links lift an untested claim to `weak` and no further
(`assess` R11), so an independent single-cell cohort can never be shown as
proof about the cells that were imaged. A claim about an RNA-defined state,
made of imaged cells, says so (`rna_state_not_assigned`).
"""

from __future__ import annotations

UNMATCHED = ("similar_cohort", "independent_cohort", "unknown")
KINDS = ("native", "cross_modal", "cross_cohort", "cross_modal_cross_cohort")
STATE_SENTENCE = "contextual: RNA-defined state in an independent cohort; not shown in these imaged cells"


def _modalityOf(reader, claim: dict) -> str:
    scope = claim.get("scope") or {}
    if scope.get("modality"):
        return str(scope["modality"])
    dataset = scope.get("dataset")
    cohort = reader.cohort(dataset) if dataset else None
    return (cohort or {}).get("modality") or ""


def classify(reader, claim: dict, record: dict, role: str) -> tuple:
    """`(kind, role, reasons)`; `kind` None when the result should not link."""
    from . import cohorts, mapping

    detail = record.get("record") or {}
    theirs = detail.get("modality") or "unknown"
    mine = _modalityOf(reader, claim)
    crossModal = bool(mine) and theirs not in ("", "unknown") and mapping.family(mine) != mapping.family(theirs)
    home = (claim.get("scope") or {}).get("dataset")
    crossCohort = False
    reasons: list = []
    if home and record.get("dataset") and home != record["dataset"]:
        matched = cohorts.matchedness(reader, home, record["dataset"])
        crossCohort = matched in UNMATCHED
        if crossCohort:
            reasons.append("independent_cohort_context")
        elif matched == "partially_matched":
            reasons.append("shared_subjects")
    if crossModal:
        reasons.append("cross_modal_proxy")
        if mapping.isState(reader, claim) and mapping.family(mine) == "imaging":
            reasons.append("rna_state_not_assigned")
    kind = ("cross_modal_cross_cohort" if crossModal and crossCohort else "cross_modal" if crossModal
            else "cross_cohort" if crossCohort else "native")
    if kind == "native":
        return kind, role, reasons
    if role == "tests":
        return None, role, reasons
    return kind, ("contextual_support" if role == "supports" else "contextual_challenge"), reasons
