"""When a null result is evidence against a claim: only against a bound set before it.

A non-significant result is not evidence of no effect. It counts against a
claim only when a person said, before the result existed, how large an
effect would matter (`claim.props.meaningful_effect = {metric, bound,
set_by, revision}`), and the result's interval lies inside that bound, from a
cohort test with enough replicates. Anything less stays `tests`.
"""

from __future__ import annotations

from .assess import MINIMUM_REPLICATES

CI_COLUMNS = (("ci_low", "ci_high"),)


def boundedNull(claim: dict, readout: dict, record: dict, createdRevision: int) -> tuple[str, list]:
    """`(role, reasons)` for a non-significant readout."""
    bound = ((claim.get("props") or {}).get("meaningful_effect") or {})
    if not bound or bound.get("bound") in (None, ""):
        return "tests", []
    if (bound.get("set_by") or {}).get("kind") != "person":
        return "tests", ["bound_not_set_by_person"]
    if int(bound.get("revision") or 0) > int(createdRevision or 0):
        return "tests", ["bound_set_after_result"]
    if record.get("tier") != "cohort" or not record.get("cohort_ready"):
        return "tests", ["bound_needs_cohort_test"]
    arms = (record.get("record") or {}).get("per_arm") or []
    smallest = min((int(a) for a in arms), default=record.get("n_replicates") or 0)
    if smallest < MINIMUM_REPLICATES:
        return "tests", ["underpowered"]
    metric = str(bound.get("metric") or "")
    if metric and readout.get("effect_metric") and metric != readout.get("effect_metric"):
        return "tests", ["bound_metric_differs"]
    low, high = readout.get("ci_low"), readout.get("ci_high")
    if low is None or high is None:
        return "tests", ["no_interval"]
    try:
        limit = abs(float(bound["bound"]))
    except (TypeError, ValueError):
        return "tests", []
    if max(abs(low), abs(high)) < limit:
        return "challenges", ["bounded_null"]
    return "tests", ["interval_wider_than_bound"]
