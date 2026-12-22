"""Mask correction and Revert for a finished run.

Correction (owner, 2026-12-13: "start the correction tools"): the person
draws on the main viewer -- add an outline, split one object with seed
points, delete one, merge touching ones -- and Apply sends the batch to the
segmentation worker (`worker.py`, `op_edit`), which runs SCIMAP Pro's
`sm.im.editMask` on the run's mask store, measures again only what changed
(`sm.im.quantify(update=)`, the whole table when the earlier one cannot be
traced), rewrites the run's table file in its own format and, for a run whose
masks are TIFFs, the TIFFs too. The project is then pointed at the same files
again (`attach.reattach`) so the viewer shows the corrected mask.

A TIFF run keeps no mask store (owner, 2026-12-12: the working store is
deleted after the run), so its first correction imports the TIFFs into a
store of its own in the job folder (`<job>/edit/`), kept for later
corrections and deleted by Revert.

Revert (owner, 2026-12-13): deletes the files this run wrote -- the paths in
its own record, never the page's -- after the person confirmed the list,
takes the run's pair off the project (`attach.undo`) and marks the job
reverted (`reverted.json`, and `attached.json` says "reverted").

`<job>/edit/state.json` is this module's record: the store it edits, every
Apply (what was sent, what SCIMAP Pro did, the counts) and the cell count now.

Review (owner, 2026-12-13): edits show on the image at once and are saved
together at Done (`apply`), without a page reload: the files keep their paths,
so the page re-reads the record in place and reloads only the mask's tiles.
Before the first save the run's files as they are are copied to
`<job>/original/` (`kept.json` says from where and when), so "Undo all
corrections" (`restore_original`) can put them back; a sweep deletes kept
files older than a week (`KEEP_ORIGINAL_SECONDS`, owner) and leaves
`original.gone.json`. `cell_at` answers a hover: the object under the pointer
and its row of the run's table.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from plexora.plugins.segquant.server import attach, jobs

_log = logging.getLogger(__name__)

#: How far round a click the object under it is looked for (pixels), and how
#: much of it is sent back to draw it (a window this many pixels each side).
PICK_RADIUS = 4
SHAPE_REACH = 160
#: Kept uncorrected files are deleted after this long (owner, 2026-12-13: a
#: week), by a sweep this often.
KEEP_ORIGINAL_SECONDS = 7 * 24 * 3600
SWEEP_EVERY_SECONDS = 6 * 3600

_saving: set[str] = set()
_saving_lock = threading.Lock()


class EditRefused(ValueError):
    """An edit Plexora or SCIMAP Pro refused; the text is the reason, as it is shown."""


# -- the record -----------------------------------------------------------------


def folder(job_id: str) -> Path:
    return jobs._folder(job_id) / "edit"  # noqa: SLF001 - same plugin


def spec(job_id: str) -> dict:
    try:
        return json.loads((jobs._folder(job_id) / "job.json").read_text(encoding="utf-8"))  # noqa: SLF001
    except (OSError, ValueError):
        raise KeyError(job_id) from None


def state(job_id: str) -> dict:
    try:
        return json.loads((folder(job_id) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"applied": []}


def _write_state(job_id: str, value: dict):
    target = folder(job_id)
    target.mkdir(parents=True, exist_ok=True)
    part = target / "state.json.part"
    part.write_text(json.dumps(value), encoding="utf-8")
    os.replace(part, target / "state.json")


def reverted(job_id: str) -> dict | None:
    try:
        return json.loads((jobs._folder(job_id) / "reverted.json").read_text(encoding="utf-8"))  # noqa: SLF001
    except (OSError, ValueError):
        return None


def draw_targets(run: dict) -> tuple[list[str], bool]:
    """What an outline may draw on this run, and whether its cells are grown.

    Cells grown from nuclei (cellExpansion) are never drawn: a drawn nucleus
    regrows its cell (SCIMAP Pro's rule). A run of one target draws that one.
    """
    target = run.get("target") or "auto"
    grown = run.get("cellExpansion") not in (None, "", 0) and target in ("nuclei", "auto")
    if grown or target == "nuclei":
        return ["nuclei"], grown
    if target == "cells":
        return ["cells"], False
    return ["cells", "nuclei"], False


def describe(job_id: str) -> dict:
    """What the page needs before it offers correction for this run."""
    job = jobs.get(job_id)
    run = spec(job_id)
    targets, grown = draw_targets(run)
    out = {"jobId": job_id, "targets": targets, "grown": grown, "maskFormat": run.get("maskFormat"),
           "tableFormat": run.get("tableFormat"), "editable": False, "reason": None,
           "reverted": reverted(job_id)}
    record = state(job_id)
    out["applied"] = record.get("applied") or []
    out["cells"] = record.get("cells")
    out["original"] = original(job_id)
    out["saving"] = saving(job_id)
    files = job.get("files") or {}
    out["units"] = "px" if (files.get("pixel") or {}).get("units") == "px" else "um"
    try:
        out["maxId"] = _table(files.get("table"))["maxId"] if files.get("table") else None
    except Exception:  # noqa: BLE001 - the page then colours ids as they come
        out["maxId"] = None
    reason = _not_editable(job)
    out["editable"] = reason is None
    out["reason"] = reason
    return out


def _not_editable(job: dict) -> str | None:
    if reverted(job["id"]):
        return "This run was reverted."
    if job.get("kind") == "measure":
        # Corrections rewrite the mask in place: Plexora corrects only masks it made.
        return "This mask is your own file; corrections are for masks Segment & Quantify made."
    if job.get("state") != "done":
        return "The run has not finished."
    attached = job.get("attached") or {}
    if attached.get("state") != "attached":
        return "This run is not in the project."
    try:
        attach.current(job["project"])
    except KeyError:
        return "The project is gone."
    if not attach.holds(job, jobs._folder(job["id"]))["mask"]:  # noqa: SLF001
        return "The project shows another mask now; correct the run it comes from."
    return None


# -- the object under a click -------------------------------------------------------


def object_at(project_name: str, x: float, y: float, reach: int = SHAPE_REACH) -> dict:
    """{id, runs, box, partial} of the object of the project's mask at (x, y).

    `runs` are its pixels as [y, x0, x1) row runs, within SHAPE_REACH of the
    click: enough to draw it over the image while an edit waits. Read from the
    mask the viewer shows (the same reader as a click on a cell elsewhere).
    """
    import numpy as np

    from plexora.agent import render
    from plexora.server.models.project import Project

    record = Project.find(project_name)
    if record is None:
        raise KeyError(project_name)
    if not record.segmentation.available:
        raise EditRefused("The mask is still being prepared; try again in a moment.")
    provider, _status, reason, _locator = render._mask_for(record)  # noqa: SLF001
    if provider is None:
        raise EditRefused(reason or "The mask cannot be read.")
    level = int(record.segmentation.extra_levels or 0) if hasattr(record.segmentation, "extra_levels") else 0
    cx, cy = int(np.floor(x)), int(np.floor(y))
    r = max(int(reach), PICK_RADIUS + 1)
    labels = np.asarray(provider.read_region(level, (cx - r, cy - r, cx + r + 1, cy + r + 1)))
    if labels.ndim != 2 or labels.shape != (2 * r + 1, 2 * r + 1):
        return {"id": None}
    hit = int(labels[r, r])
    if not hit:
        near = labels[r - PICK_RADIUS:r + PICK_RADIUS + 1, r - PICK_RADIUS:r + PICK_RADIUS + 1]
        ys, xs = np.nonzero(near)
        if ys.size:
            d2 = (ys - PICK_RADIUS) ** 2 + (xs - PICK_RADIUS) ** 2
            best = int(np.argmin(d2))
            if d2[best] <= PICK_RADIUS * PICK_RADIUS:
                hit = int(near[ys[best], xs[best]])
    if not hit:
        return {"id": None}
    mine = labels == hit
    oy, ox = cy - r, cx - r
    runs = _runs(mine, ox, oy)
    ys, xs = np.nonzero(mine)
    partial = bool(ys.min() == 0 or xs.min() == 0 or ys.max() == 2 * r or xs.max() == 2 * r)
    return {"id": hit, "runs": runs, "area": int(mine.sum()), "partial": partial,
            "box": [int(ox + xs.min()), int(oy + ys.min()), int(ox + xs.max() + 1), int(oy + ys.max() + 1)]}


#: An area up to this many pixels on a side is read at full resolution; a larger
#: one at the coarser level that brings it down to this.
WITHIN_SIDE = 8192
#: Mask pixels read at once while an area is counted.
WITHIN_TILE = 2048


def objects_within(project_name: str, points) -> dict:
    """{ids, coarse} of the objects of the project's mask that lie mostly inside
    the drawn area: at least half of each one's pixels have their centre inside
    it. Objects within SHAPE_REACH of the area are read whole; an area wider
    than WITHIN_SIDE is counted at a coarser level (`coarse`), where an object
    smaller than that level's pixel may be missed."""
    import math

    import numpy as np

    from plexora.agent import render
    from plexora.server.models.project import Project

    pts = np.asarray(_points(points, "The area", 3), dtype=float)
    record = Project.find(project_name)
    if record is None:
        raise KeyError(project_name)
    if not record.segmentation.available:
        raise EditRefused("The mask is still being prepared; try again in a moment.")
    provider, _status, reason, _locator = render._mask_for(record)  # noqa: SLF001
    if provider is None:
        raise EditRefused(reason or "The mask cannot be read.")
    level = int(record.segmentation.extra_levels or 0) if hasattr(record.segmentation, "extra_levels") else 0
    xs, ys = pts[:, 0], pts[:, 1]
    x0, y0 = max(0, int(np.floor(xs.min()))), max(0, int(np.floor(ys.min())))
    x1, y1 = int(np.ceil(xs.max())) + 1, int(np.ceil(ys.max())) + 1
    if x1 <= x0 or y1 <= y0:
        return {"ids": [], "coarse": False}
    k = 0
    while max(x1 - x0, y1 - y0) > WITHIN_SIDE * 2 ** k:
        k += 1
    f = 2 ** k
    pad = int(math.ceil(SHAPE_REACH / f))
    lx0, ly0 = max(0, x0 // f - pad), max(0, y0 // f - pad)
    lx1, ly1 = -(-x1 // f) + pad, -(-y1 // f) + pad
    sx, sy = xs / f, ys / f
    totals, insides = [], []
    for ty in range(ly0, ly1, WITHIN_TILE):
        for tx in range(lx0, lx1, WITHIN_TILE):
            box = (tx, ty, min(tx + WITHIN_TILE, lx1), min(ty + WITHIN_TILE, ly1))
            labels = np.asarray(provider.read_region(level + k, box))
            if labels.ndim != 2 or not labels.any():
                continue
            totals.append(np.unique(labels, return_counts=True))
            inside = fill_polygon(sx, sy, ty, tx, labels.shape) & (labels != 0)
            if inside.any():
                insides.append(np.unique(labels[inside], return_counts=True))
    if not insides:
        return {"ids": [], "coarse": k > 0}

    def summed(parts):
        ids = np.concatenate([p[0] for p in parts])
        counts = np.concatenate([p[1] for p in parts])
        keys, where = np.unique(ids, return_inverse=True)
        return keys, np.bincount(where, weights=counts)

    in_ids, in_n = summed(insides)
    all_ids, all_n = summed(totals)
    total = all_n[np.searchsorted(all_ids, in_ids)]
    chosen = in_ids[(2 * in_n >= total) & (in_ids != 0)]
    return {"ids": [int(i) for i in chosen], "coarse": k > 0}


def _runs(mask, ox: int, oy: int) -> list[list[int]]:
    """A bool window's pixels as [y, x0, x1) row runs in image pixels."""
    import numpy as np

    runs = []
    for row in np.flatnonzero(mask.any(axis=1)):
        line = np.concatenate(([False], mask[row], [False]))
        edges = np.flatnonzero(line[1:] != line[:-1])
        for start, stop in zip(edges[0::2], edges[1::2]):
            runs.append([int(oy + row), int(ox + start), int(ox + stop)])
    return runs


def fill_polygon(xs, ys, oy: int, ox: int, shape):
    """Bool window of `shape` at (oy, ox): the pixels whose centre lies inside the
    polygon (even-odd). The rule SCIMAP Pro's editMask paints an added outline
    with (scimappro._kernels.maskEdits.fillPolygon), so the page draws what Save makes."""
    import numpy as np

    out = np.zeros(shape, dtype=bool)
    xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    if xs.size < 3 or not out.size:
        return out
    xb, yb = np.roll(xs, -1), np.roll(ys, -1)
    for r in range(shape[0]):
        yc = oy + r + 0.5
        hit = ((ys <= yc) & (yc < yb)) | ((yb <= yc) & (yc < ys))
        if hit.sum() < 2:
            continue
        cross = np.sort(xs[hit] + (yc - ys[hit]) * (xb[hit] - xs[hit]) / (yb[hit] - ys[hit]))
        for a, b in zip(cross[0::2], cross[1::2]):
            c0 = max(int(np.ceil(a - 0.5)) - ox, 0)
            c1 = min(int(np.ceil(b - 0.5)) - ox, shape[1])
            if c1 > c0:
                out[r, c0:c1] = True
    return out


#: The largest stretch of image the waiting outlines may span for the page to
#: draw their result (image px a side); past it the outlines are drawn as drawn.
PREVIEW_LIMIT = 4096


def ring_offsets(radius):
    """Offsets within `radius` px, grouped by squared distance: (dy, dx, start),
    the offsets at squared distance s being dy[start[s]:start[s + 1]]. SCIMAP
    Pro's scimappro._kernels.masks.ringOffsets, so a regrown cell here is the
    cell Save grows."""
    import numpy as np

    limit = int(np.floor(float(radius) ** 2 + 1e-9))
    reach = int(np.floor(np.sqrt(limit)))
    span = np.arange(-reach, reach + 1, dtype=np.int64)
    dy, dx = np.meshgrid(span, span, indexing="ij")
    dy, dx = dy.ravel(), dx.ravel()
    sq = dy * dy + dx * dx
    keep = sq <= limit
    dy, dx, sq = dy[keep], dx[keep], sq[keep]
    order = np.argsort(sq, kind="stable")
    dy, dx, sq = dy[order], dx[order], sq[order]
    return dy, dx, np.searchsorted(sq, np.arange(limit + 2)).astype(np.int64)


def grow_window(window, radius, core=None):
    """Cells grown from the nuclei of `window` by `radius` px, for the `core`
    (y0, y1, x0, x1) of it: each background pixel within `radius` of a nucleus
    takes the smallest id among the nearest nuclei. SCIMAP Pro's
    scimappro._segment.expand.growWindow (with nearestLabels), in numpy."""
    import math

    import numpy as np
    from scipy.ndimage import distance_transform_edt

    window = np.ascontiguousarray(window, dtype=np.uint32)
    y0, y1, x0, x1 = core or (0, window.shape[0], 0, window.shape[1])
    out = window[y0:y1, x0:x1].copy()
    background = window == 0
    if radius < 1 or not out.size or background.all() or not background[y0:y1, x0:x1].any():
        return out
    dist = distance_transform_edt(background)[y0:y1, x0:x1]
    limit = math.floor(float(radius) ** 2 + 1e-9)
    sq = np.rint(dist * dist).astype(np.int64)
    ys, xs = np.nonzero((out == 0) & (sq <= limit))
    if not ys.size:
        return out
    dy, dx, start = ring_offsets(radius)
    h, w = window.shape
    gy, gx = ys + y0, xs + x0
    first = np.maximum(sq[ys, xs] - 1, 0)
    best = np.zeros(ys.size, dtype=np.uint32)
    waiting = np.arange(ys.size)
    for ring in range(start.size - 1):
        act = waiting[first[waiting] <= ring]
        if act.size:
            for j in range(start[ring], start[ring + 1]):
                yy, xx = gy[act] + dy[j], gx[act] + dx[j]
                inside = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
                v = np.zeros(act.size, dtype=np.uint32)
                v[inside] = window[yy[inside], xx[inside]]
                cur = best[act]
                better = (v != 0) & ((cur == 0) | (v < cur))
                best[act[better]] = v[better]
            waiting = waiting[best[waiting] == 0]
        if not waiting.size:
            break
    out[ys, xs] = best
    return out


def _nuclei_window(job: dict, run: dict, box):
    """The run's nuclei mask over box (x0, y0, x1, y1): its TIFF, else its store."""
    import numpy as np

    files = job.get("files") or {}
    x0, y0, x1, y1 = box
    path = files.get("nuclei")
    if path and os.path.exists(path):
        import tifffile

        from plexora.server.utils.tiff_region import read_region

        with tifffile.TiffFile(path) as tif:
            return np.asarray(read_region(tif.pages[0], y0, y1, x0, x1))
    record = state(job["id"])
    store = record.get("store") or files.get("masks") or files.get("store")
    if store and os.path.exists(store):
        import zarr

        level = zarr.open_group(store, mode="r")["labels"][f"{job['label']}_nuclei"]["0"]
        return np.asarray(level[y0:y1, x0:x1])
    raise EditRefused("This run's nuclei mask is not on disk, so a drawn nucleus cannot be shown.")


def preview(job_id: str, adds) -> dict:
    """What the waiting outlines do to the mask the page shows, for it to draw
    before Save, applied in order as Save applies them:

    - a drawn cell takes the pixels inside it; the cells it covers keep the
      rest, and one it covers whole goes;
    - a drawn nucleus, where cells grow from the nuclei, replaces the nucleus
      of the cell it is drawn in (the cell holding at least half of it; Save
      deletes that nucleus first), and every cell within reach is grown again
      from the edited nuclei: the cell it was drawn in is reassigned to it.

    {hide: ids the page stops drawing, draw: [{id, runs}] the cells as they
    will be, nuclei: [runs] each drawn nucleus, replaces: [id or None] for each
    outline}. Objects that reach past what was read are left as they are.
    """
    import math

    import numpy as np

    from plexora.agent import render
    from plexora.server.models.project import Project

    job = jobs.get(job_id)
    run = spec(job_id)
    targets, grown = draw_targets(run)
    shapes = []
    for n, add in enumerate(adds or [], start=1):
        target = (add or {}).get("target") or targets[0]
        if target not in targets:
            raise EditRefused(f"Outline {n}: this run's {target} cannot be drawn.")
        pts = np.asarray(_points(add.get("points"), f"Outline {n}", 3), dtype=float)
        shapes.append((target, pts[:, 0], pts[:, 1]))
    if not shapes:
        return {"hide": [], "draw": [], "nuclei": [], "replaces": []}
    xs_all = np.concatenate([xs for _, xs, _ in shapes])
    ys_all = np.concatenate([ys for _, _, ys in shapes])
    bx0, by0 = max(0, int(np.floor(xs_all.min()))), max(0, int(np.floor(ys_all.min())))
    bx1, by1 = int(np.ceil(xs_all.max())) + 1, int(np.ceil(ys_all.max())) + 1
    if bx1 - bx0 > PREVIEW_LIMIT or by1 - by0 > PREVIEW_LIMIT:
        return {"hide": [], "draw": [], "nuclei": [], "replaces": [None] * len(shapes), "tooLarge": True}
    radius = (_grown_px(run) or 0.0) if grown else 0.0
    grow = int(math.ceil(radius))
    # The cells that can change lie within `grow` of a nucleus drawn; growing
    # them needs the nuclei `grow` further; whole objects need SHAPE_REACH more.
    pad = 2 * grow + SHAPE_REACH
    record = Project.find(job["project"])
    if record is None:
        raise KeyError(job["project"])
    if not record.segmentation.available:
        raise EditRefused("The mask is still being prepared; try again in a moment.")
    provider, _status, reason, _locator = render._mask_for(record)  # noqa: SLF001
    if provider is None:
        raise EditRefused(reason or "The mask cannot be read.")
    level = int(record.segmentation.extra_levels or 0) if hasattr(record.segmentation, "extra_levels") else 0
    wx, wy = max(0, bx0 - pad), max(0, by0 - pad)
    asked = (bx1 + pad - wx, by1 + pad - wy)
    cells = np.asarray(provider.read_region(level, (wx, wy, bx1 + pad, by1 + pad))).astype(np.uint32)
    if cells.ndim != 2 or not cells.size:
        return {"hide": [], "draw": [], "nuclei": [], "replaces": [None] * len(shapes)}
    after = cells.copy()
    next_id = np.uint32(int(cells.max()) + 1_000_000)     # page-only ids, never written
    nuclei_runs = []
    nuclei = None
    if any(t == "nuclei" for t, _, _ in shapes) and grown:
        nuclei = _nuclei_window(job, run, (wx, wy, wx + cells.shape[1], wy + cells.shape[0])).astype(np.uint32)
        h, w = min(nuclei.shape[0], cells.shape[0]), min(nuclei.shape[1], cells.shape[1])
        cells, after, nuclei = cells[:h, :w], after[:h, :w], nuclei[:h, :w]
    replaces = []
    regrow = [(by0 - wy, by1 - wy, bx0 - wx, bx1 - wx)]     # (y0, y1, x0, x1) in the window
    for target, xs, ys in shapes:
        inside = fill_polygon(xs, ys, wy, wx, after.shape)
        replaced = None
        if target == "cells":
            after[inside] = next_id
        else:
            nuclei_runs.append(_runs(inside, wx, wy))
            if nuclei is not None:
                replaced = replaced_object(cells, inside)
                if replaced is not None:
                    old = nuclei == replaced
                    if old.any():
                        # Save regrows round the nucleus it deletes as well.
                        oy, ox = np.nonzero(old)
                        regrow.append((int(oy.min()), int(oy.max()) + 1, int(ox.min()), int(ox.max()) + 1))
                    nuclei[old] = 0
                nuclei[inside] = next_id
        replaces.append(replaced)
        next_id += 1
    if nuclei is not None:
        c0 = max(0, min(b[0] for b in regrow) - grow)
        c1 = min(after.shape[0], max(b[1] for b in regrow) + grow)
        r0 = max(0, min(b[2] for b in regrow) - grow)
        r1 = min(after.shape[1], max(b[3] for b in regrow) + grow)
        after[c0:c1, r0:r1] = grow_window(nuclei, radius, (c0, c1, r0, r1))
    changed = after != cells
    if not changed.any():
        return {"hide": [], "draw": [], "nuclei": nuclei_runs, "replaces": replaces}
    # Objects at the edge of what was read may go on past it; the image's own
    # edges are not such an edge.
    rim = np.zeros_like(changed)
    if wy > 0:
        rim[0, :] = True
    if wx > 0:
        rim[:, 0] = True
    if after.shape[0] >= asked[1]:
        rim[-1, :] = True
    if after.shape[1] >= asked[0]:
        rim[:, -1] = True
    partial = set(np.unique(cells[rim]).tolist()) | set(np.unique(after[rim]).tolist())
    before_ids = set(np.unique(cells[changed]).tolist()) - {0} - partial
    after_ids = set(np.unique(after[changed]).tolist()) - {0} - partial
    draw = []
    for k in sorted(before_ids | after_ids):
        runs = _runs(after == k, wx, wy)
        if runs:
            draw.append({"id": int(k), "runs": runs})
    # Every object of the mask whose pixels change, the ones that grow included.
    shown = (before_ids | after_ids) & set(np.unique(cells).tolist())
    return {"hide": sorted(int(k) for k in shown), "draw": draw, "nuclei": nuclei_runs, "replaces": replaces}


def replaced_object(labels, inside) -> int | None:
    """The object holding at least half of a drawn outline's pixels, else None:
    the one a nucleus drawn in it replaces."""
    import numpy as np

    total = int(inside.sum())
    if not total:
        return None
    values, counts = np.unique(labels[inside], return_counts=True)
    counts[values == 0] = 0
    if not counts.size or 2 * int(counts.max()) < total:
        return None
    return int(values[counts.argmax()])


# -- Apply ----------------------------------------------------------------------------


def _points(value, what, minimum):
    try:
        points = [[float(p[0]), float(p[1])] for p in value]
    except (TypeError, ValueError, IndexError):
        raise EditRefused(f"{what}: the points could not be read.") from None
    if len(points) < minimum:
        raise EditRefused(f"{what} needs {minimum} or more points.")
    return points


def calls(edits: list[dict], targets: list[str], replaces=None) -> list[dict]:
    """The page's edits as sm.im.editMask calls.

    One call holds the deletions, merges, splits and the outlines of one
    target; outlines of the other target (cells and nuclei both drawn) go in
    a second call, as editMask draws one target per call. `replaces`, one id or
    None per outline: the nucleus that outline replaces, deleted in the same
    call (editMask deletes before it draws), unless a merge or split holds it.
    """
    if not isinstance(edits, list) or not edits:
        raise EditRefused("There is nothing to apply.")
    delete, merge, split, adds = [], [], [], {}
    for n, edit in enumerate(edits, start=1):
        kind = (edit or {}).get("kind")
        if kind == "delete":
            delete += [int(i) for i in edit.get("ids") or []]
        elif kind == "merge":
            group = sorted({int(i) for i in edit.get("ids") or []})
            if len(group) < 2:
                raise EditRefused(f"Edit {n}: a merge needs two or more objects.")
            merge.append(group)
        elif kind == "split":
            split.append({"id": int(edit["id"]), "seeds": _points(edit.get("seeds"), f"Edit {n} (split)", 2)})
        elif kind == "add":
            target = edit.get("target") or targets[0]
            if target not in targets:
                raise EditRefused(f"Edit {n}: this run's {target} cannot be drawn"
                                  + (" (its cells are grown from the nuclei: draw the nucleus)." if target == "cells" else "."))
            adds.setdefault(target, []).append(_points(edit.get("points"), f"Edit {n} (outline)", 3))
        else:
            raise EditRefused(f"Edit {n}: unknown kind {kind!r}.")
    held = {i for group in merge for i in group} | {item["id"] for item in split}
    delete += [int(i) for i in (replaces or []) if i is not None and int(i) not in held]
    out = []
    first = {}
    if delete:
        first["delete"] = sorted(set(delete))
    if merge:
        first["merge"] = merge
    if split:
        first["split"] = split
    order = [t for t in ("cells", "nuclei") if t in adds]
    if order:
        first["add"], first["addTarget"] = adds[order[0]], order[0]
    if first:
        out.append(first)
    for target in order[1:]:
        out.append({"add": adds[target], "addTarget": target})
    return out


def counts(results: list[dict], call_list: list[dict]) -> dict:
    """What the Apply did, in the page's words: drawn, split, deleted, merged."""
    out = {"cells": 0, "nuclei": 0, "split": 0, "deleted": 0, "merged": 0, "reshaped": 0}
    for result, call in zip(results, call_list):
        parts = {int(p) for _, made in result.get("split") or [] for p in made}
        olds = {int(old) for old, _ in result.get("split") or []}
        drawn = [i for i in result.get("added") or [] if int(i) not in parts]
        out[call.get("addTarget") or "cells"] += len(drawn)
        out["split"] += len(result.get("split") or [])
        out["merged"] += len(result.get("merged") or [])
        asked = set(call.get("delete") or [])
        out["deleted"] += len([i for i in result.get("removed") or [] if int(i) in asked])
        out["reshaped"] += len(result.get("changed") or [])
    return out


def apply(job_id: str, edits: list[dict]) -> dict:
    """Run the edits; re-measure; rewrite the files; show them. Raises EditRefused."""
    job = jobs.get(job_id)
    reason = _not_editable(job)
    if reason:
        raise EditRefused(reason)
    run = spec(job_id)
    targets, grown = draw_targets(run)
    replaces = None
    adds = [e for e in edits if (e or {}).get("kind") == "add"]
    if grown and adds:
        # The nucleus each outline replaces, read from the mask as the page's preview reads it.
        replaces = preview(job_id, [{"target": e.get("target"), "points": e.get("points")} for e in adds])["replaces"]
    call_list = calls(edits, targets, replaces)
    with _saving_lock:
        if job_id in _saving:
            raise EditRefused("These corrections are being saved already.")
        _saving.add(job_id)
    try:
        return _apply(job_id, job, run, targets, grown, call_list, edits)
    finally:
        with _saving_lock:
            _saving.discard(job_id)
        (folder(job_id) / "saving.json").unlink(missing_ok=True)


def saving(job_id: str) -> dict | None:
    """{startedAt, edits} while a save runs in this server; None otherwise."""
    with _saving_lock:
        running = job_id in _saving
    marker = folder(job_id) / "saving.json"
    if not running:
        return None
    try:
        return json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"startedAt": None}


def _apply(job_id, job, run, targets, grown, call_list, edits):
    from plexora.plugins.segquant.server import runtime

    record = state(job_id)
    files = job.get("files") or {}
    work = folder(job_id)
    work.mkdir(parents=True, exist_ok=True)
    (work / "saving.json").write_text(json.dumps({"startedAt": time.time(), "edits": len(edits)}), encoding="utf-8")
    _keep_original(job_id, files, len(record.get("applied") or []))
    args = {
        "image": run["image"], "label": job["label"], "work": str(work),
        "store": record.get("store") or files.get("masks") or files.get("store"),
        "cells": files.get("cells"), "nuclei": files.get("nuclei"), "table": files.get("table"),
        "maskFormat": run.get("maskFormat", "ome-tiff"), "tableFormat": run.get("tableFormat", "h5ad"),
        "grownPx": _grown_px(run) if grown else None,
        "calls": call_list, "quantify": quantify_args(run, files),
    }
    started = time.monotonic()
    try:
        result = runtime.worker().call("edit", args, timeout=3600)
    except runtime.WorkerError as error:
        if error.kind in ("ValueError", "EditRefused"):
            raise EditRefused(str(error)) from None
        raise
    done = result.get("results") or []
    entry = {"at": time.time(), "edits": edits[: len(edits)], "calls": call_list[: len(done)],
             "results": done, "counts": counts(done, call_list), "quantified": result.get("quantified"),
             "quantifyNote": result.get("quantifyNote"), "cells": result.get("cells"),
             "seconds": round(time.monotonic() - started, 1), "error": result.get("error"),
             "measureError": result.get("measureError"), "exported": result.get("exported") or []}
    record.update(store=result.get("store") or record.get("store"),
                  cells=result.get("cells") if result.get("cells") is not None else record.get("cells"),
                  imported=bool(record.get("imported") or result.get("imported")))
    record.setdefault("applied", []).append(entry)
    _write_state(job_id, record)
    if done:
        try:
            attach.reattach(job, jobs._folder(job_id), hard=False)  # noqa: SLF001
        except (KeyError, ValueError) as error:
            entry["attachError"] = str(error)
            _write_state(job_id, record)
    return {**entry, "applied": len(done), "of": len(call_list)}


def _grown_px(run: dict) -> float | None:
    """The run's cellExpansion in pixels, for a store imported from its TIFFs."""
    value = run.get("cellExpansion")
    if value in (None, "", 0):
        return None
    text = str(value).strip().lower()
    if text.endswith("px"):
        return float(text[:-2])
    size = run.get("pixelSize")
    if text.endswith("um"):
        text = text[:-2]
    return float(text) / float(size) if size else None


def quantify_args(run: dict, files: dict) -> dict:
    """sm.im.quantify's arguments as the run measured (worker.run's rules)."""
    q = {
        "features": list(run.get("features") or ["morphology"]),
        "statistics": list(run.get("statistics") or ["mean", "sum"]),
        "markers": run.get("markers"),
        "imageId": run.get("imageId"),
    }
    if run.get("percentiles"):
        q["percentiles"] = list(run["percentiles"])
    pixel = files.get("pixel") or {}
    if run.get("quantPixelSize"):
        q["pixelSize"] = run["quantPixelSize"]
    elif pixel.get("source") == "estimated" and pixel.get("value"):
        q["pixelSize"] = pixel["value"]
    return q


# -- the hover --------------------------------------------------------------------------

_tables: dict[str, dict] = {}
_tables_lock = threading.Lock()


def _table(path: str) -> dict:
    """The run's table, read once per file version: {ids (sorted), rows (index
    into the file), columns, markers (every marker), read(i) -> that row's
    marker values, grid (markers x RANK_GRID quantiles over the image's
    cells, to rank one cell's markers), maxId}."""
    import numpy as np

    stamp = os.stat(path).st_mtime_ns
    with _tables_lock:
        cached = _tables.get(path)
        if cached and cached["stamp"] == stamp:
            return cached
    wanted = ("X_centroid", "Y_centroid", "Area", "NucleusArea", "NucleusCount")
    grid = None
    if path.endswith(".csv"):
        import pandas as pd

        frame = pd.read_csv(path)
        ids = frame["CellID"].to_numpy()
        columns = {k: frame[k].to_numpy() for k in wanted if k in frame}
        markers = _csv_markers(frame, wanted)
        values = frame[markers].to_numpy(dtype=float) if markers else None
        if values is not None and len(values):
            grid = _quantile_grid(values[:: max(1, len(values) // RANK_SAMPLE)])

        def read(i):
            return [float(v) for v in values[i]] if values is not None else []
    else:
        import h5py

        with h5py.File(path, "r") as handle:
            obs = handle["obs"]
            ids = np.asarray(obs["CellID"][()])
            columns = {k: np.asarray(obs[k][()]) for k in wanted if k in obs and isinstance(obs[k], h5py.Dataset)}
            markers = _var_names(handle)
            x = handle.get("X")
            dense = isinstance(x, h5py.Dataset) and x.ndim == 2 and x.shape[1] == len(markers)
            if dense and markers and x.shape[0]:
                step = max(1, x.shape[0] // RANK_SAMPLE)
                grid = np.concatenate([_quantile_grid(np.asarray(x[::step, j:j + 64], dtype=float))
                                       for j in range(0, len(markers), 64)])

        def read(i):
            if not markers or not dense:
                return []
            with h5py.File(path, "r") as h:
                return [float(v) for v in h["X"][int(i), :]]
    ids = np.asarray(ids).astype(np.int64)
    order = np.argsort(ids, kind="stable")
    out = {"stamp": stamp, "ids": ids[order], "rows": order, "columns": columns, "markers": markers,
           "read": read, "grid": grid, "maxId": int(ids.max()) if ids.size else 0}
    with _tables_lock:
        _tables[path] = out
    return out


RANK_GRID = 1001        # quantiles kept per marker: ranks to a tenth of a percent
RANK_SAMPLE = 200_000   # cells read to place them; a larger table is read at a stride


def _quantile_grid(sample):
    """markers x RANK_GRID: each marker's quantiles over the sampled cells."""
    import warnings

    import numpy as np

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # an all-NaN marker
        return np.nanquantile(sample, np.linspace(0, 1, RANK_GRID), axis=0).T


def _csv_markers(frame, wanted) -> list[str]:
    """A flat table's markers: MCQuant's layout is CellID, the markers, then each
    other layer as <marker>_<layer>, then centroids and shape. The markers are
    the numeric columns before the first of those."""
    import pandas as pd

    names = [c for c in frame.columns if c not in ("CellID", "imageid")]
    stop = next((i for i, c in enumerate(names) if c in wanted), len(names))
    out = []
    for i, c in enumerate(names[:stop]):
        if out and c.startswith(out[0] + "_"):
            suffix = c[len(out[0]) + 1:]
            if names[i:i + len(out)] == [f"{m}_{suffix}" for m in out]:
                break       # the next layer repeats the markers
        if pd.api.types.is_numeric_dtype(frame[c]):
            out.append(c)
    return out


def rank_markers(names, row, grid) -> list[list]:
    """[[name, value, place]] brightest-for-this-cell first. place is where the
    cell sits among the image's cells for that marker, 0 (dimmest) to 1
    (brightest), ties at their middle; None without a grid. Ties in place keep
    the table's column order."""
    import numpy as np

    if grid is None or len(grid) != len(names):
        return [[n, v, None] for n, v in zip(names, row)]
    out = []
    for j, (name, value) in enumerate(zip(names, row)):
        g = grid[j]
        if not np.isfinite(value) or not np.isfinite(g).all():
            out.append((1, 0.0, j, [name, value, None]))
            continue
        lo = int(np.searchsorted(g, value, side="left"))
        hi = int(np.searchsorted(g, value, side="right"))
        place = (lo + hi) / 2 / len(g)
        out.append((0, -place, j, [name, value, round(place, 4)]))
    out.sort(key=lambda t: t[:3])
    return [t[3] for t in out]


def _var_names(handle) -> list[str]:
    """An h5ad's marker names, however this anndata wrote its index."""
    var = handle["var"]
    key = var.attrs.get("_index", "_index")
    key = key.decode() if isinstance(key, bytes) else str(key)
    try:
        try:
            from anndata.io import read_elem
        except ImportError:  # anndata < 0.11
            from anndata.experimental import read_elem
        values = read_elem(var[key])
    except Exception:  # noqa: BLE001 - a plain array, as h5py reads it
        values = var[key][()]
    return [v.decode() if isinstance(v, bytes) else str(v) for v in list(values)]


def cell_at(job_id: str, x: float, y: float) -> dict:
    """The object under the pointer and its row of the run's table: {id, x, y,
    area, nucleusArea, nucleusCount, markers: [[name, value, place]] ranked, units}."""
    import numpy as np

    job = jobs.get(job_id)
    found = object_at(job["project"], x, y, reach=PICK_RADIUS + 2)
    if not found.get("id"):
        return {"id": None}
    out = {"id": int(found["id"]), "box": found.get("box")}
    files = job.get("files") or {}
    # The table's areas are in pixels (the preview's median is converted the same
    # way, outlines.stats): in µm² only through the run's own micrometre size.
    # Labelled µm² as they were, a 433 px² cell read as 433 µm² (filmed 2026-12-21).
    pixel = files.get("pixel") or {}
    try:
        size = float(pixel.get("value")) if pixel.get("units") != "px" and pixel.get("value") else None
    except (TypeError, ValueError):
        size = None
    out["units"] = "um" if size else "px"
    path = files.get("table")
    if not path or not os.path.exists(path):
        return out
    table = _table(path)
    at = int(np.searchsorted(table["ids"], out["id"]))
    if at >= table["ids"].size or table["ids"][at] != out["id"]:
        out["inTable"] = False      # drawn since the table was measured
        return out
    row = int(table["rows"][at])
    names = {"X_centroid": "x", "Y_centroid": "y", "Area": "area", "NucleusArea": "nucleusArea",
             "NucleusCount": "nucleusCount"}
    for column, key in names.items():
        if column in table["columns"]:
            value = table["columns"][column][row]
            out[key] = float(value) if np.isfinite(value) else None
            if size and key in ("area", "nucleusArea") and out[key] is not None:
                out[key] = round(out[key] * size * size, 2)
    # Every marker, ranked by where this cell sits among the image's cells: with
    # 50 channels the card's first lines are what sets this cell apart, not the
    # table's first columns. The page shows the first few.
    out["markers"] = rank_markers(table["markers"], table["read"](row), table["grid"])
    out["inTable"] = True
    return out


# -- the uncorrected files ----------------------------------------------------------------


def _original_folder(job_id: str) -> Path:
    return jobs._folder(job_id) / "original"  # noqa: SLF001


def original(job_id: str) -> dict | None:
    """{at, until, files, appliedBefore} of the files kept before the first
    save, {gone: True, deletedAt} once the sweep took them, or None."""
    run = jobs._folder(job_id)  # noqa: SLF001
    try:
        kept = json.loads((_original_folder(job_id) / "kept.json").read_text(encoding="utf-8"))
        return {**kept, "until": kept["at"] + KEEP_ORIGINAL_SECONDS}
    except (OSError, ValueError, KeyError):
        pass
    try:
        return {"gone": True, **json.loads((run / "original.gone.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return None


def _keep_original(job_id: str, files: dict, applied_before: int):
    """Copy the run's files as they are, once, before the first save."""
    target = _original_folder(job_id)
    run = jobs._folder(job_id)  # noqa: SLF001
    if (target / "kept.json").exists() or (run / "original.gone.json").exists():
        return
    part = run / "original.part"
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    kept = {}
    for kind in ("cells", "nuclei", "masks", "table"):
        path = files.get(kind)
        if not isinstance(path, str) or not path or not os.path.exists(path) or path in {k["from"] for k in kept.values()}:
            continue
        copy = part / kind / Path(path).name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if os.path.isdir(path):
            shutil.copytree(path, copy)
        else:
            shutil.copy2(path, copy)
        kept[kind] = {"from": path, "copy": str(target / kind / Path(path).name)}
    (part / "kept.json").write_text(json.dumps({"at": time.time(), "files": kept,
                                                "appliedBefore": applied_before}), encoding="utf-8")
    shutil.rmtree(target, ignore_errors=True)
    os.replace(part, target)


def restore_original(job_id: str) -> dict:
    """Put the kept files back over the corrected ones; the corrections go."""
    job = jobs.get(job_id)
    reason = _not_editable(job)
    if reason:
        raise EditRefused(reason)
    kept = original(job_id)
    if not kept:
        raise EditRefused("There is nothing to go back to: no correction was saved.")
    if kept.get("gone"):
        raise EditRefused("The mask from before the corrections was kept for a week and has been deleted.")
    if saving(job_id):
        raise EditRefused("These corrections are being saved; wait for that first.")
    for kind, item in kept["files"].items():
        source, dest = Path(item["copy"]), Path(item["from"])
        if not source.exists():
            raise EditRefused(f"The kept copy of the {kind} is missing: {source}")
        if source.is_dir():
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(source, dest)
        else:
            part = dest.with_name(dest.name + ".part")
            shutil.copy2(source, part)
            os.replace(part, dest)
    undone = len(state(job_id).get("applied") or [])
    # The corrections' store and record: the next correction starts from the files again.
    shutil.rmtree(folder(job_id), ignore_errors=True)
    entry = {"restoredAt": time.time(), "undone": undone}
    marker = _original_folder(job_id) / "kept.json"
    record = json.loads(marker.read_text(encoding="utf-8"))
    record.setdefault("restored", []).append(entry)
    marker.write_text(json.dumps(record), encoding="utf-8")
    with _tables_lock:
        for item in kept["files"].values():
            _tables.pop(item["from"], None)
    attach.reattach(job, jobs._folder(job_id), hard=False)  # noqa: SLF001
    return {**entry, "files": [item["from"] for item in kept["files"].values()]}


def sweep(now: float | None = None) -> list[str]:
    """Delete kept uncorrected files older than KEEP_ORIGINAL_SECONDS; returns the runs swept."""
    now = time.time() if now is None else now
    swept = []
    base = jobs.root()
    if not base.is_dir():
        return swept
    for run in base.iterdir():
        marker = run / "original" / "kept.json"
        try:
            kept = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if now - float(kept.get("at") or now) < KEEP_ORIGINAL_SECONDS:
            continue
        with _saving_lock:
            if run.name in _saving:
                continue
        shutil.rmtree(run / "original", ignore_errors=True)
        (run / "original.gone.json").write_text(json.dumps({"keptAt": kept.get("at"), "deletedAt": now}),
                                                 encoding="utf-8")
        swept.append(run.name)
    return swept


_sweeper: threading.Thread | None = None


def start_sweeping():
    """The sweep now and every SWEEP_EVERY_SECONDS, in one daemon thread per process."""
    global _sweeper
    if _sweeper is not None:
        return
    if sys.platform == "emscripten":
        # The browser build has no threads: sweep once, at load.
        try:
            sweep()
        except Exception:  # noqa: BLE001 - tried again at the next load
            _log.exception("segquant: sweeping kept masks failed")
        return

    def loop():
        while True:
            try:
                sweep()
            except Exception:  # noqa: BLE001 - tried again at the next round
                _log.exception("segquant: sweeping kept masks failed")
            time.sleep(SWEEP_EVERY_SECONDS)

    _sweeper = threading.Thread(target=loop, name="segquant-sweep", daemon=True)
    _sweeper.start()


# -- Revert -----------------------------------------------------------------------------

_SUFFIXES = {"cells": (".ome.tif",), "nuclei": (".ome.tif",), "masks": (".masks.zarr",),
             "store": (".masks.zarr",), "table": (".h5ad", ".csv")}


def _claimed_elsewhere(job_id: str, path: str, since: float) -> str | None:
    """A later run (not reverted) whose record names the same file: a run with
    Replace wrote over it, so it is that run's now."""
    for other in jobs.listing(limit=10_000):
        if other["id"] == job_id or reverted(other["id"]):
            continue
        if (other.get("createdAt") or 0) < since:
            continue
        for value in (other.get("files") or {}).values():
            if isinstance(value, str) and attach._same(value, path):  # noqa: SLF001
                return other["id"]
    return None


def revert_plan(job_id: str) -> dict:
    """Every file Revert deletes (full paths, from the job's own record), what it keeps and why,
    and the project it changes."""
    job = jobs.get(job_id)
    if reverted(job_id):
        raise EditRefused("This run was already reverted.")
    if job.get("state") not in jobs.FINISHED:
        raise EditRefused("The run is still going; cancel it first.")
    files = job.get("files") or {}
    delete, keep = [], []
    seen = set()
    for kind, suffixes in _SUFFIXES.items():
        path = files.get(kind)
        if not isinstance(path, str) or not path or path in seen:
            continue
        seen.add(path)
        if not path.endswith(suffixes):
            keep.append({"path": path, "kind": kind, "why": "Not a file this run names as its output."})
            continue
        if not Path(path).exists():
            continue
        other = _claimed_elsewhere(job_id, path, job.get("createdAt") or 0)
        if other:
            keep.append({"path": path, "kind": kind, "why": f"A later run ({other}) wrote over it."})
            continue
        delete.append({"path": path, "kind": kind, "folder": Path(path).is_dir()})
    kept = _original_folder(job_id)
    if kept.exists():
        delete.append({"path": str(kept), "kind": "original", "folder": True})
    edit = folder(job_id)
    if edit.exists():
        store = state(job_id).get("store")
        delete.append({"path": str(edit), "kind": "corrections", "folder": True,
                       "store": store if store and str(store).startswith(str(edit)) else None})
    attached = job.get("attached") or {}
    mask, table = attach.mask_and_table(job)
    try:
        now = attach.current(job["project"])
    except KeyError:
        now = {"mask": None, "table": None}
    previous = attached.get("previous") or {}
    since = job.get("createdAt") or 0
    # The project shows this run's file -- unless a later run wrote the same path (Replace): then it is that run's.
    shows = attach.holds(job, jobs._folder(job_id), now)  # noqa: SLF001
    ours = {kind: bool(path) and shows[kind] and not _claimed_elsewhere(job_id, path, since)
            for kind, path in (("mask", mask), ("table", table))}
    project_change = {
        "project": job.get("project"), "mask": ours["mask"], "table": ours["table"],
        "restore": {k: v for k, v in previous.items() if v and Path(v).exists() and ours.get(k)},
    }
    return {"jobId": job_id, "project": job.get("project"), "delete": delete, "keep": keep,
            "projectChange": project_change, "corrections": len(state(job_id).get("applied") or [])}


def revert(job_id: str) -> dict:
    """Delete the run's files, take them off the project, mark the job reverted."""
    plan = revert_plan(job_id)
    job = jobs.get(job_id)
    run_folder = jobs._folder(job_id)  # noqa: SLF001
    # The project first: it must not point at files that are about to go.
    change = plan["projectChange"]
    project_done = (attach.undo(job, run_folder, take_mask=change["mask"], take_table=change["table"])
                    if job.get("project") else {})
    deleted, failed = [], []
    for item in plan["delete"]:
        path = Path(item["path"])
        try:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
            deleted.append(str(path))
        except OSError as error:
            failed.append({"path": str(path), "error": str(error)})
    record = {"at": time.time(), "deleted": deleted, "failed": failed, "kept": plan["keep"],
              "project": project_done}
    (run_folder / "reverted.json").write_text(json.dumps(record), encoding="utf-8")
    earlier = attach.read(run_folder) or {}
    attach._record(run_folder, **{**{k: v for k, v in earlier.items() if k != "at"},  # noqa: SLF001
                                  "state": "reverted", "attachedState": earlier.get("state")})
    return record
