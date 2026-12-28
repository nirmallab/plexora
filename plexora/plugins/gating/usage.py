"""Which of gating's capabilities count as which feature (telemetry/counted.py).

The panel's own routes count themselves (`server/routes.py`); this is every
other way in: an agent, the AI harness, and the jobs both start.
"""

from plexora.telemetry.counted import Steps, ran, session_notes, used

SESSIONS = Steps("gating_session")

#: The packets that set a session up, before the first gate is looked at.
_NAMING = {"expression_setup", "pixel_setup", "marker_naming", "panel_context"}


def _step(kind):
    return "naming" if kind in _NAMING else "packets"


#: What a status is called in `feature.use`.
STATUS_HOW = {"approved": "approve", "locked": "lock", "excluded": "exclude"}

_session = session_notes(SESSIONS, "gating.session.run", _step)

TABLE = {
    "gating.set": used("gating.gate.commit"),
    "gating.adjust": used("gating.gate.adjust"),
    "gating.auto": ran("gating.auto.run"),
    "gating.set_status": used("gating.gate.status",
                              lambda inp, result: STATUS_HOW.get(inp.status, "other")
                              if result.get("previous") != result.get("status") else False),
    "gating.apply_to_dataset": ran("gating.dataset.apply",
                                   lambda call, inp, result: {"samples": result.get("n_images")}),
    "gating.write_source": ran("gating.gates.export", lambda *_: {"format": "h5ad"}),
    "gating.export": ran("gating.gates.export", lambda *_: {"format": "csv"}),
    "gating.classifier_annotate": used("gating.classifier.annotate"),
    "gating.classifier_run": ran("gating.classifier.train"),
    "gating.classifier_revert": used("gating.classifier.revert"),
    "gating.classifier_adopt": used("gating.classifier.adopt"),
    "gating.classifier_review": used("gating.classifier.review"),
    "gating.classifier_export": used("gating.classifier.export"),
    "gating.session_start": _session["start"],
    "gating.next": _session["next"],
    "gating.answer": _session["next"],
    "gating.session_finish": _session["finish"],
}
