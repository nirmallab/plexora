"""The QC review's "Look at the cells": crops of a finding's cells from the image itself.

A flagged cell is shown as the viewer draws it: the nuclear stain and up to two chosen channels, the cell outlined
and its neighbors outlined faintly. Which cells: the most extreme (furthest past the cut-off), those nearest the
cut-off (where the call is least sure), or a random few; beside them a few cells of the same image that passed,
so the eye has something to compare with. Each row of the working file is found in its image through the
viewer's own rule (`embedding.identity`). An image the notebook has no viewer project for says so.
"""

from __future__ import annotations

import base64
import threading

import zlib

import numpy as np

from plexora.plugins.scimap.server import qcreview, store
from plexora.plugins.scimap.server.adapter import RunError

#: Flagged cells shown, and cells that passed shown beside them.
FLAGGED, PASSED = 8, 4
#: Each crop's side on the page.
TILE_PX = 148
#: The ways to choose the flagged cells.
HOW = ("extreme", "near", "random")
NUCLEAR_COLOR, FIRST, SECOND = "#3d7bff", "#ffd23f", "#39e07a"

_SESSION = {}


def _session():
    """One data session for the crops, made on first use and kept (as the gating routes keep theirs)."""
    from plexora.agent import AgentSession

    lock = _SESSION.setdefault("lock", threading.Lock())
    with lock:
        if "session" not in _SESSION:
            _SESSION["session"] = AgentSession(table_limit=2)
        return _SESSION["session"]


def _order(values, flagged_rows, measure, how, rng):
    """`flagged_rows` (indices into `values`) in the order the gallery shows them."""
    if how == "random" or values is None or measure is None:
        return rng.permutation(flagged_rows)
    v = values[flagged_rows]
    finite = np.isfinite(v)
    rows, v = flagged_rows[finite], v[finite]
    if not len(rows):
        return rng.permutation(flagged_rows)
    median = float(np.median(values[np.isfinite(values)])) if np.isfinite(values).any() else 0.0
    side = measure.get("side")
    distance = (median - v) if side == "low" else (v - median) if side == "high" else np.abs(v - median)
    order = np.argsort(-distance if how == "extreme" else distance, kind="stable")
    return rows[order]


def examples(notebook_id, cell_id, finding_id, *, image=None, how="extreme", channels=None) -> dict:
    """`{image, project, how, tiles: [{src, flagged, value, project, cell}], channels, available, none}`."""
    how = how if how in HOW else "extreme"
    document, cell, run, work = qcreview._context(notebook_id, cell_id)  # noqa: SLF001
    ledger, arrays = qcreview.ledger_for(notebook_id, document, cell, run, work, arrays=True)
    finding = qcreview._finding(ledger, finding_id)  # noqa: SLF001
    decisions = qcreview.clean_decisions(ledger, (cell.get("review") or {}).get("decisions") or {})
    flagged = qcreview._flagged(ledger, arrays, finding, decisions)  # noqa: SLF001
    names = ledger["images"]
    if image is None or str(image) not in names:
        counts = np.bincount(arrays["codes"][flagged], minlength=len(names)) if flagged.any() else None
        image = names[int(np.argmax(counts))] if counts is not None else names[0]
    code = names.index(str(image))
    here = arrays["codes"] == code
    out = {"image": str(image), "how": how, "finding": finding_id, "tiles": []}
    projects = list((document.get("context") or {}).get("projects") or [])
    from plexora.plugins.scimap.server import tissue

    # Whether this image has a picture to crop (tissue.pictures, the one answer every map reads), said before
    # anything is read.
    picture = tissue.pictures(document, work).get(str(image)) or {}
    if not projects or not picture.get("picture", True):
        out["none"] = picture.get("none") or tissue.NO_PROJECT
        if picture.get("link"):
            out["link"] = True
            out["project"] = picture.get("project")
        return out
    # The same cells for the same question, across restarts (hash() of a string is salted per process).
    rng = np.random.default_rng(zlib.crc32(f"{finding_id}|{image}|{how}".encode()))
    measure = finding.get("measure") if (finding.get("measure") or {}).get("column") else None
    values = None
    from plexora.plugins.scimap.server import notebooks

    if measure is not None:
        try:
            with notebooks._reading(work["path"]):  # noqa: SLF001
                values = qcreview._values(work["path"], measure, arrays["rows"])  # noqa: SLF001
        except RunError:
            values = None
    bad = np.flatnonzero(here & flagged)
    good = np.flatnonzero(here & ~flagged)
    if not len(bad):
        out["none"] = "No cell of this finding in this image."
        return out
    pick_bad = _order(values, bad, measure, how, rng)[:FLAGGED]
    pick_good = rng.choice(good, size=min(PASSED, len(good)), replace=False) if len(good) else np.zeros(0, int)
    cache = store.notebook_dir(notebook_id) / "cache"
    from plexora.plugins.scimap.server import embedding

    with notebooks._reading(work["path"]):  # noqa: SLF001
        known, codes, labels = embedding.identity(work, projects, cache)
    chosen = [(i, True) for i in pick_bad] + [(i, False) for i in pick_good]
    found = [(i, f, int(codes[arrays["rows"][i]]), int(labels[arrays["rows"][i]])) for i, f in chosen]
    found = [(i, f, p, label) for i, f, p, label in found if label > 0 and p < len(known)]
    if not found:
        out["none"] = ("These cells are not found in the linked image's cells: the image's cell ids do not match "
                       "this table's.")
        return out
    project = known[found[0][2]]
    out["project"] = project
    try:
        tiles, drawn, available = _render(project, [(f, label) for _i, f, p, label in found if known[p] == project],
                                          channels, measure)
    except FileNotFoundError as exc:
        # The project names an image that is not on this computer (moved, or on a drive not mounted).
        out["none"] = (f"The image of {project} is not where the project says ({exc.filename or 'its file'}). "
                       "Link it again to look at the cells.")
        out["link"] = True
        return out
    except Exception as exc:  # noqa: BLE001 -- the review stands without the crops; why is said
        out["none"] = f"The crops could not be drawn: {getattr(exc, 'message', None) or exc}"
        return out
    for (i, f, _p, label), src in zip([x for x in found if known[x[2]] == project], tiles):
        if src is None:
            continue
        value = float(values[i]) if values is not None and np.isfinite(values[i]) else None
        out["tiles"].append({"src": src, "flagged": bool(f), "value": value, "project": project, "cell": label})
    out["channels"], out["available"] = drawn, available
    return out


def _render(project, cells, channels, measure):
    """Each cell's crop as a PNG data URL, the channels drawn and the image's channels."""
    from plexora.agent import render
    from plexora.agent.cell_gallery import NEIGHBOUR_OUTLINE, TARGET_OUTLINE, crop_for, table_cells
    from plexora.agent.presets import nuclear_channel
    from plexora.agent.render_spec import CellsSpec, CenterBounds, ChannelSpec, IdHighlight, OutputSpec, RenderInput

    session = _session()
    data = session.data(project)
    record = data.project
    available = [c.get("fullname") or c.get("name") for c in record.image.real_channels]
    nuclear = nuclear_channel(available)
    wanted = []
    if nuclear:
        wanted.append((nuclear, NUCLEAR_COLOR))
    extra = [c for c in channels or [] if c in available and c != nuclear][:2]
    if not extra and measure and measure.get("source") == "marker":
        from plexora.ai import vocabulary

        match = vocabulary.match_name(measure["column"], available)
        if match and match != nuclear:
            extra = [match]
    for name, color in zip(extra, (FIRST, SECOND)):
        wanted.append((name, color))
    if not wanted:
        wanted.append((available[0], "#ffffff"))
    crop, _how = crop_for(record)
    ids, xs, ys, _keep = table_cells(data)
    position = {int(c): k for k, c in enumerate(ids.tolist())}
    tiles = []
    for _flagged, label in cells:
        k = position.get(int(label))
        if k is None:
            tiles.append(None)
            continue
        spec = RenderInput(project=record.name,
                           center=CenterBounds(center_x=float(xs[k]), center_y=float(ys[k]), **crop),
                           channels=[ChannelSpec(name=n, color=c) for n, c in wanted],
                           segmentation="outlines",
                           cells=CellsSpec(highlight=IdHighlight(cell_ids=[int(label)]), show_negative=True,
                                           positive_color=TARGET_OUTLINE, negative_color=NEIGHBOUR_OUTLINE),
                           output=OutputSpec(width=TILE_PX, height=TILE_PX), scale_bar=False)
        rendered = render.render_region(session, spec, store=False)
        tiles.append("data:image/png;base64," + base64.b64encode(rendered["png"]).decode("ascii"))
    return tiles, [n for n, _c in wanted], available

