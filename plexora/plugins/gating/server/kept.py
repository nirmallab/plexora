"""Gating's side of the decision ledger (`plexora.decisions`): what a gate was
suggested at, and what the person left it at.

One slot, `gate`, for the four algorithms that suggest one: the sidebar's Auto
(`gating.gmm`), a gating session (`gating.session`), its deterministic start
(`gating.auto`, a T1 gate no packet was read for) and, in a slot of its own,
the Single Cell Classifier (`gating.classifier`). Every function here is
called after the gate is stored and never raises: `decisions` swallows its own
failures, and what is worked out before it is wrapped the same way.
"""

from __future__ import annotations

import functools
import logging

from plexora import decisions

SLOT = "gate"
CLASSIFIER = "classifier"

_log = logging.getLogger(__name__)


def _never_fails(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 -- the gate stands
            _log.debug("gating ledger: %s failed", fn.__name__, exc_info=True)
            return None
    return run


def _half_step(ds, marker) -> float:
    """Half a step of the sidebar's slider: closer than that is the same gate."""
    from plexora.plugins.gating.server import model

    bounds = model._description(ds).get(marker) or {}
    return 0.5 / 10 ** model.gate_decimals(bounds.get("min"), bounds.get("max"))


#: What Auto last answered per (project, marker), until a save shows the gate
#: was put on the slider: a fit that came back after the marker changed is
#: never applied, and was then nothing to accept.
_answered: dict = {}


@_never_fails
def auto_suggested(ds, marker, packet):
    """Auto was pressed in the sidebar and this fit is what it puts on the
    slider. The person asked for it and is looking at the marker, so leaving
    it there is accepting it."""
    from plexora.plugins.gating.server import model

    if not isinstance(packet, dict) or packet.get("gate") is None or marker not in ds.table.markers:
        return
    held = model.get_gate(ds, marker)
    low, high = model.snap_to_grid(float(packet["gate"]), float(held["high"]),
                                   model._description(ds).get(marker) or {})
    while len(_answered) > 500:
        _answered.pop(next(iter(_answered)))
    _answered[(ds.name, marker)] = {
        "value": [low, high], "before": [held["low"], held["high"]], "seen": True, "fraction": True,
        # A step of the slider: the page and this server may floor the fit
        # on either side of a rounding error.
        "tolerance": 2 * _half_step(ds, marker) * 1.01,
        "dist": ds.cached(("gmm_sketch", marker), lambda: None)}


@_never_fails
def session_wrote(ds, unit, *, before, after, session, tier, confidence):
    """A gating session stored a gate. Nobody has looked at it yet."""
    marker, asked = unit["marker"], bool(unit.get("packets"))
    dist = None
    grid = (unit.get("profile") or {}).get("quantiles") if isinstance(unit.get("profile"), dict) else None
    if isinstance(grid, dict) and grid.get("p") and grid.get("raw") and len(grid["p"]) == len(grid["raw"]):
        dist = decisions.sketch_of_quantiles(grid["p"], grid["raw"])
    decisions.suggest(
        ds.name, "gating.session" if asked else "gating.auto", marker, list(after), slot=SLOT, marker=marker,
        before=list(before), session=session, fraction=True, dist=dist,
        tolerance=_half_step(ds, marker),
        facts={"confidence": confidence, "tier": "none" if asked else "deterministic"})


@_never_fails
def saved(project, before, after, *, uploaded=()):
    """The sidebar saved its gates: each marker whose range changed."""
    was = {r.get("channel"): (r.get("gate_start"), r.get("gate_end")) for r in before or []}
    for row in after or []:
        marker, now = row.get("channel"), (row.get("gate_start"), row.get("gate_end"))
        if None in now or was.get(marker) == now:
            continue
        auto = _answered.pop((project, marker), None)
        if auto is not None and marker not in uploaded:
            decisions.suggest(project, "gating.gmm", marker, auto.pop("value"), slot=SLOT, marker=marker, **auto)
        decisions.keep(project, SLOT, marker, list(now), imported=marker in uploaded)


@_never_fails
def status_set(project, marker, status, current):
    """Approved or locked: the gate on screen is the person's answer.
    Excluded: the marker, and its gate, are refused."""
    if status in ("approved", "locked") and current is not None:
        decisions.keep(project, SLOT, marker, list(current), acted=True, reason="approved")
        decisions.settle(project, SLOT, [marker])
    elif status == "excluded":
        decisions.drop(project, SLOT, marker, reason="dismissed", settle=True)


@_never_fails
def failed(project, marker):
    """The person called the stain failed."""
    decisions.drop(project, SLOT, marker, reason="dismissed", settle=True)


@_never_fails
def cleared(project, markers, *, by="user"):
    for marker in markers or ():
        decisions.drop(project, SLOT, marker, reason="dismissed", by=by)


@_never_fails
def agent_wrote(project, marker, after, *, undo=False):
    """An agent's own write took the suggestion's place, or an undo put back
    what was there before it."""
    if undo:
        decisions.drop(project, SLOT, marker, decisions.REVERTED, by="agent")
    else:
        decisions.keep(project, SLOT, marker, [after["low"], after["high"]], by="agent")


@_never_fails
def used(project, markers=None):
    """The gates were exported, written to the file or applied to the dataset:
    the ones a person has looked at are settled as they are."""
    decisions.settle(project, SLOT, markers)


# -- the Single Cell Classifier ----------------------------------------------------


@_never_fails
def classified(project, marker, run_id, *, seen=True):
    """A classifier run is kept. `seen`: a person pressed for it in the panel,
    which draws its calls when it ends; a session's layer waits to be looked at."""
    decisions.suggest(project, "gating.classifier", marker, str(run_id), slot=CLASSIFIER, marker=marker,
                      seen=seen)


@_never_fails
def classifier_adopted(project, marker, run_id):
    decisions.keep(project, CLASSIFIER, marker, str(run_id), acted=True, reason="approved")
    decisions.settle(project, CLASSIFIER, [marker])


@_never_fails
def classifier_dropped(project, marker, *, undone=False, by="user"):
    decisions.drop(project, CLASSIFIER, marker,
                   decisions.REVERTED if undone else decisions.REJECTED,
                   reason=None if undone else "dismissed", by=by, settle=True)
