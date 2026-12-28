"""The threshold suggested for a surface and the one it was made at, in the
decision ledger (`plexora.decisions`).

The studio opens with the suggested threshold on its slider, over the
histogram, and previews it; making the surface is the person's answer, so the
row is written and settled then. A threshold suggested and never used leaves
nothing. Only the page's routes come here, not an agent's capability.
"""

from __future__ import annotations

import logging

from plexora import decisions

ALGORITHM = "surface.threshold"

_log = logging.getLogger(__name__)
#: (project, channel, t) -> the last suggestion the page was given.
_given: dict = {}


def suggested(project, channel, t, answer):
    while len(_given) > 100:
        _given.pop(next(iter(_given)))
    _given[(project, channel, t)] = {"default": answer.get("default"),
                                     "histogram": answer.get("histogram")}


def made(project, spec, layer_id):
    """A surface was made at `spec["iso"]`."""
    try:
        given = _given.pop((project, spec.get("channel"), int(spec.get("t") or 0)), None)
        if given is None or given["default"] is None or spec.get("iso") is None \
                or spec.get("type", "isosurface") != "isosurface":
            return
        held = given["histogram"] or {}
        counts, dist = held.get("counts"), None
        if counts:
            low, step = float(held["lo"]), (float(held["hi"]) - float(held["lo"])) / len(counts)
            dist = decisions.sketch_of_histogram(counts, [low + i * step for i in range(len(counts) + 1)])
        span = float(held["hi"]) - float(held["lo"]) if held else 0.0
        decisions.suggest(project, ALGORITHM, layer_id, float(given["default"]), marker=spec.get("channel"),
                          seen=True, dist=dist, fraction=True, tolerance=0.001 * span)
        decisions.keep(project, ALGORITHM, layer_id, float(spec["iso"]))
        decisions.settle(project, ALGORITHM, [layer_id])
    except Exception:  # noqa: BLE001 -- the surface stands
        _log.debug("surface ledger failed", exc_info=True)
