"""The colours a figure panel's cells were drawn in, rebuilt for an export.

`Plugin.cell_colours_factory`: Figure Builder records this plugin's state into
every panel it captures (cellExplorerFigureBridge.js) and, at export, asks for
a colour per cell id from that state, then draws the cells itself with core's
geometry at print resolution. Nothing here draws, and nothing reads the live
panel settings: the state recorded with the panel is the whole of what is
coloured, so a figure exported tomorrow shows the colours it was captured
with, whatever the project's settings have become since.

The colours are the ones `CellExplorerColors.buildLUT` gave the viewer:

* categorical -- the per-label map the bridge resolved at capture
  (`categorical.resolved`: every visible category, palette colours included,
  and `Unassigned` for cells with no value when that row was drawn), so the
  palette's position-based assignment is never re-derived here. A scene
  captured before `resolved` existed has only the colours the user chose
  (`categorical.colors`); a category with neither is left undrawn and named
  in `notes`.
* continuous -- core's ramps (`server/utils/colormaps.py`, the client's
  anchors to the digit) over the domain recorded at capture, or, for an older
  scene, the manual range or the robust p01/p99 the panel defaults to.

Alpha 0 is "not drawn": a hidden category, a value that is not a number, a
hidden continuous overlay.
"""

from __future__ import annotations

import numpy as np

from plexora.plugins.cell_explorer.server import values as value_encoder
from plexora.plugins.cell_explorer.server import variables

#: cellExplorerColors.js's UNASSIGNED_LABEL / UNASSIGNED.
UNASSIGNED_LABEL = "Unassigned"

#: gradientRange.js's CUSTOM_LOW / CUSTOM_HIGH.
CUSTOM_LOW = "#1b2a4a"
CUSTOM_HIGH = "#f7c948"


def colours(ds, state):
    """`{ids, rgba, notes}` for the recorded `state`, or None when it shows
    no column. Raises when the table cannot give the column's values."""
    state = state if isinstance(state, dict) else {}
    column = state.get("column")
    if not column:
        return None
    if not ds.table.available:
        raise LookupError("this project has no cell table")
    ids, keep = value_encoder.cell_ids(ds)
    raw = _column(ds, column)
    if raw.size == keep.size:
        raw = raw[keep]
    elif raw.size != ids.size:
        raise ValueError(f"column {column!r} has {raw.size} values but the table has "
                         f"{keep.size} rows")
    if state.get("kind") == "continuous":
        rgba, notes = _continuous(raw, state.get("continuous") or {})
    else:
        rgba, notes = _categorical(raw, state.get("categorical") or {})
    return {"ids": ids, "rgba": rgba, "notes": notes}


def _column(ds, column):
    """The column's values, one per loaded row: the table's, else a derived
    annotation's (QC's status, say), as the panel itself reads them."""
    try:
        return np.asarray(ds.table.metadata_values(column).values)
    except KeyError:
        body = variables.annotations(ds).get(column)
        if body is None:
            raise
        return np.asarray(body.get("values") or [], dtype=object)


def _rgb(hexed):
    text = str(hexed or "").strip()
    if len(text) != 7 or not text.startswith("#"):
        return None
    try:
        return [int(text[i:i + 2], 16) for i in (1, 3, 5)]
    except ValueError:
        return None


def _categorical(raw, entry):
    text, missing = variables.as_text(raw)
    resolved = entry.get("resolved") if isinstance(entry.get("resolved"), dict) else None
    chosen = entry.get("colors") if isinstance(entry.get("colors"), dict) else {}
    hidden = set(entry.get("hidden") or [])

    labels, inverse = np.unique(text, return_inverse=True)
    swatches = np.zeros((labels.size + 1, 4), dtype=np.uint8)
    uncoloured = []
    for index, label in enumerate(labels.tolist()):
        if label in hidden:
            continue
        colour = _rgb((resolved or {}).get(label)) or _rgb(chosen.get(label))
        if colour is None:
            # Seen in the data but with no colour recorded: an old scene's
            # palette colour, or a category the table gained since capture.
            # Left undrawn rather than given a guess at the palette.
            uncoloured.append(label)
            continue
        swatches[index] = (*colour, 255)

    # Cells with no value: the viewer draws them Unassigned unless that row is
    # hidden. `resolved` carries the row when it was drawn; an older scene
    # carries it only as a chosen colour.
    if UNASSIGNED_LABEL not in hidden:
        colour = _rgb((resolved or {}).get(UNASSIGNED_LABEL)) or _rgb(chosen.get(UNASSIGNED_LABEL))
        if colour is not None:
            swatches[-1] = (*colour, 255)
    code = np.where(missing, labels.size, inverse.reshape(-1))
    rgba = swatches[code]

    notes = []
    present = set(np.unique(text[~missing]).tolist()) if missing.any() else set(labels.tolist())
    uncoloured = [label for label in uncoloured if label in present]
    if uncoloured:
        shown = ", ".join(sorted(uncoloured)[:5]) + (" ..." if len(uncoloured) > 5 else "")
        notes.append(f"{len(uncoloured)} categor{'y' if len(uncoloured) == 1 else 'ies'} "
                     f"with no recorded colour left undrawn ({shown}); capture the panel "
                     "again to record them")
    return rgba, notes


def _continuous(raw, entry):
    numeric = value_encoder._as_float(np.asarray(raw))
    finite = np.isfinite(numeric)
    rgba = np.zeros((numeric.size, 4), dtype=np.uint8)
    if entry.get("hidden") is True or not finite.any():
        return rgba, []

    low, high = _domain(numeric[finite], entry)
    table = _ramp(entry.get("palette"), entry.get("custom") or {})
    stops = table.shape[0]
    if low is None or high is None or not high > low:
        # cellExplorerColors._fillContinuous: one stop for a constant column.
        index = np.full(numeric.size, int(stops * 0.75), dtype=np.int64)
    else:
        scaled = np.round((np.where(finite, numeric, low) - low) * ((stops - 1) / (high - low)))
        index = np.clip(scaled, 0, stops - 1).astype(np.int64)
    rgba[:, :3] = table[index]
    rgba[:, 3] = np.where(finite, 255, 0)
    return rgba, []


def _domain(finite, entry):
    """The low/high the panel drew between: recorded at capture, else what
    `CellExplorerState.domainFor` would have chosen."""
    domain = entry.get("domain")
    if isinstance(domain, (list, tuple)) and len(domain) == 2:
        try:
            low, high = float(domain[0]), float(domain[1])
            if np.isfinite(low) and np.isfinite(high):
                return low, high
        except (TypeError, ValueError):
            pass
    wanted = entry.get("range") if isinstance(entry.get("range"), dict) else {}
    if wanted.get("mode") == "manual":
        try:
            low, high = float(wanted.get("min")), float(wanted.get("max"))
            if np.isfinite(low) and np.isfinite(high) and low < high:
                return low, high
        except (TypeError, ValueError):
            pass
    stats = variables._continuous_stats(finite)
    return stats.get("p01", stats.get("min")), stats.get("p99", stats.get("max"))


def _ramp(palette, custom):
    """(256, 3) uint8: core's named ramp, or the custom two-colour one."""
    from plexora.server.utils import colormaps

    if palette != "custom":
        return colormaps.ramp(palette)
    ends = [_rgb(custom.get("low")) or _rgb(CUSTOM_LOW),
            _rgb(custom.get("high")) or _rgb(CUSTOM_HIGH)]
    points = np.asarray(ends, dtype=np.float32)
    want = np.linspace(0.0, 1.0, colormaps.STOPS, dtype=np.float32)
    out = np.empty((colormaps.STOPS, 3), dtype=np.uint8)
    for channel in range(3):
        out[:, channel] = np.interp(want, [0.0, 1.0], points[:, channel]).astype(np.uint8)
    return out
