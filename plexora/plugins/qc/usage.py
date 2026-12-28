"""Which of QC's capabilities count as which feature (telemetry/counted.py).
Every QC route of the page goes through a capability, so this is all of them.
"""

from plexora.telemetry.counted import Steps, driver_of, ran, session_notes, used
from plexora.telemetry.client import telemetry

SESSIONS = Steps("qc_session")
_session = session_notes(SESSIONS, "qc.session.run", lambda kind: "packets")

#: What a check found is reviewed a region at a time; a delete, a reshape and
#: a relabel reach QC as `refresh`, which says what changed.
_SYNCED = {"edited": "refine", "deleted": "dismiss", "removed": "dismiss", "relabelled": "relabel",
           "renamed": "relabel", "locked": "lock"}


def _refreshed(call, inp, result, exc, _seconds):
    if exc is not None or driver_of(call) != "ui":
        return
    for what, how in _SYNCED.items():
        n = len(((result or {}).get("sync") or {}).get(what) or ())
        if n:
            telemetry.use("qc.finding.review", how, n, driver="ui")


def _changed(inp, result):
    """Nothing is counted for a call that left things as they were."""
    return None if ((result or {}).get("receipt") or {}).get("changed", True) else False


TABLE = {
    "qc.blur_run": ran("qc.focus.run"),
    "qc.registration_compute": ran("qc.registration.run"),
    "qc.segmentation_run": ran("qc.segmentation.run"),
    "qc.artifacts_run": ran("qc.artifact.run"),
    "qc.dna_retention_run": ran("qc.retention.run"),
    "qc.stain_packet": ran("qc.stain.run"),
    "qc.run_qc_3d": ran("qc.volume.run"),
    "qc.basic_run": ran("qc.basic.run"),
    "qc.approve_roi": used("qc.finding.review", "approve"),
    "qc.dismiss_finding": used("qc.finding.review", lambda inp, result: "dismiss" if not inp.restore
                               and _changed(inp, result) is None else False),
    "qc.refresh": _refreshed,
    "qc.refine_roi": used("qc.finding.review", "refine"),
    "qc.set_strictness": used("qc.strictness.set", _changed),
    "qc.export": ran("qc.result.export"),
    "qc.write_source": ran("qc.result.export", lambda *_: {"format": "h5ad"}),
    "qc.session_start": _session["start"],
    "qc.session_bulk": _session["bulk"],
    "qc.next": _session["next"],
    "qc.answer": _session["next"],
    "qc.session_finish": _session["finish"],
}
