"""The magic-select outlines a person kept, in the decision ledger
(`plexora.decisions`): the outline the model drew, and the one that stands.

The region itself has only its present shape (`flags.method` stays `sam`
through a hand edit), so the first outline is kept here. The person clicked for
it and it was drawn before them, so leaving it is accepting it.
"""

from __future__ import annotations

import functools
import logging

from plexora import decisions

ALGORITHM = "roi.magic"

_log = logging.getLogger(__name__)


def _never_fails(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 -- the region stands
            _log.debug("ROI ledger: %s failed", fn.__name__, exc_info=True)
            return None
    return run


@_never_fails
def drawn(project, roi_id, geometry, *, before=None):
    """Magic select drew this region, or drew it anew from `before`."""
    from plexora.vision import sam_weights

    shape = decisions.outline(geometry)
    if shape:
        decisions.suggest(project, ALGORITHM, roi_id, shape, seen=True, tolerance=1.0,
                          before=decisions.outline(before),
                          facts={"model_version": str(sam_weights.MODEL_VERSION)})


@_never_fails
def reshaped(project, roi_id, geometry):
    decisions.keep(project, ALGORITHM, roi_id, decisions.outline(geometry), reason="redrawn")


@_never_fails
def exported(project):
    """The regions went to a file: the ones on screen are the person's answer."""
    decisions.settle(project, ALGORITHM)


@_never_fails
def shapes_before(repository, operations) -> dict:
    """The outlines magic select is about to draw over, read before the batch
    is applied: a region drawn by hand has no other record of its own."""
    ids = {op.get("id") for op in operations or () if isinstance(op, dict)
           and op.get("op") == "roi.update_geometry" and op.get("by") == "magic"}
    if not ids:
        return {}
    return {feature["id"]: feature.get("geometry")
            for entry in repository.load()["images"].values()
            for feature in entry.get("features") or () if feature["id"] in ids}


@_never_fails
def applied(project, operations, before=None):
    """A batch of the panel's own edits went through."""
    held = {r["subject"] for r in decisions.rows(project) if r["algorithm"] == ALGORITHM}
    for op in operations or ():
        name, roi_id = op.get("op"), op.get("id")
        if name == "roi.create":
            feature = op.get("feature") or {}
            if (feature.get("flags") or {}).get("method") == "sam" and feature.get("id"):
                drawn(project, feature["id"], feature.get("geometry"))
                held.add(feature["id"])
        elif name == "roi.update_geometry" and op.get("by") == "magic":
            drawn(project, roi_id, op.get("geometry"), before=(before or {}).get(roi_id))
            held.add(roi_id)
        elif name == "roi.update_geometry" and roi_id in held:
            reshaped(project, roi_id, op.get("geometry"))
        elif name in ("roi.delete", "roi.bulk_delete"):
            for gone in held.intersection(op.get("ids") or [roi_id]):
                decisions.drop(project, ALGORITHM, gone, reason="dismissed")
        elif name == "roi.update_properties" and roi_id in held and (op.get("changes") or {}).get("locked"):
            decisions.settle(project, ALGORITHM, [roi_id])
