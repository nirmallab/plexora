"""Auto-contrast in the decision ledger (`plexora.decisions`): the window it
put on a channel, and the one the person left.

Called with each save of the channel list. A window levelled as the channel
was switched on is a suggestion nobody asked for: it becomes a decision when
the person moves it. One they pressed Auto for is accepted by leaving it.
"""

from __future__ import annotations

import logging

from plexora import decisions, telemetry

SLOT = "contrast"
ALGORITHM = "contrast.auto"

_log = logging.getLogger(__name__)


def saved(project, windows, meta):
    """`windows` {channel: [low, high]} in raw units; `meta` the rows' own
    fields, where `auto` is the page's word on a press of Auto since the last
    save: `{ms, before, ok}`, `running` or `undone`."""
    if not isinstance(meta, dict):
        return
    try:
        _saved(project, windows, meta)
    except Exception:  # noqa: BLE001 -- the list is saved
        _log.debug("contrast ledger failed", exc_info=True)


def _saved(project, windows, meta):
    held = None
    for name, said in meta.items():
        if not isinstance(said, dict):
            continue
        auto, source, window = said.get("auto"), said.get("source"), windows.get(name)
        pressed = auto if isinstance(auto, dict) else None
        if pressed is not None:
            telemetry.run("view.contrast.auto", "ok" if pressed.get("ok") else "failed",
                          float(pressed.get("ms") or 0) / 1000.0, driver="ui", same=name)
        if auto == "undone":
            decisions.drop(project, SLOT, name, decisions.REVERTED)
            continue
        if auto == "running" or not window or source not in ("auto", "user"):
            # Mid-way, off, or the gating calibration's window.
            continue
        window = [float(window[0]), float(window[1])]
        near = 0.01 * abs(window[1] - window[0])
        if held is None:
            held = {r["subject"]: r for r in decisions.rows(project) if r["slot"] == SLOT}
        row = held.get(name)
        if pressed is not None:
            if pressed.get("ok"):
                decisions.suggest(project, ALGORITHM, name, window, slot=SLOT, marker=name, seen=True,
                                  before=pressed.get("before"), tolerance=near)
        elif source == "user":
            if row is not None:
                decisions.keep(project, SLOT, name, window)
        elif row is None or not decisions.same(row.get("suggested"), window, near):
            decisions.suggest(project, ALGORITHM, name, window, slot=SLOT, marker=name, tolerance=near)
