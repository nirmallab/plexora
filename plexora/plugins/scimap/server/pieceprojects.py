"""A viewer project for each piece of an image split into separate samples.

Separate samples (pieces.py) gives each piece of an image its own image value
(`<image>_s1`, `<image>_s2`). The viewer keeps one gate per marker for a
project, so a piece needs a project of its own to be gated on its own (owner,
2026-12-11: "we should be able to propagate this separation to the viewer").

Each piece project is a copy of its image's project (the same image, mask and
gates to start from) whose cell table holds only that piece's cells, written
from the working file: its cell ids, positions and raw intensities, the values
the viewer showed for them. The viewer draws only the cells in a project's
table (Settings > General), so the other pieces' cells are not on it.

They are filed in a dataset of their own, `<notebook's dataset> · separate
samples`, never in the notebook's: a change to that dataset's members asks for
Prepare again, which would read the pieces as tables of their own. A copy lands
in its original's dataset first and is moved after, so while `make` runs the
notebook does not re-read its dataset (`making`, read by data.sync): seen in that
window, the copies marked Prepare out of date (owner, 2026-12-11). The notebook
keeps `{piece: project}` as `piece_projects` in its working record, and
images.build maps a piece to its project from there.

Undoing the split (pieces of one sample again) deletes the projects made here,
and only those.

The gates set on a piece outlive its project (owner, 2026-12-16): deleting a notebook deleted its pieces'
projects and every gate set on them, and a new notebook on the same data made the pieces again with none.
Before a piece project is deleted its gates are kept (`keep_gates`, `<data root>/.gating/pieces/`), with the
scale they were set on and the piece's footprint; a piece made again under that name takes them back
(`restore_gates`) when it is the same piece: the same scale, nearly the same cells and the same footprint
(a new split can number its pieces differently).
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
from pathlib import Path

log = logging.getLogger(__name__)

#: The notebooks whose piece projects are being made now: `{notebook id: count}`.
_MAKING: dict = {}
_MAKING_LOCK = threading.Lock()


def making(notebook_id) -> bool:
    """Whether piece projects are being made for this notebook now (its dataset's members are passing)."""
    with _MAKING_LOCK:
        return bool(_MAKING.get(notebook_id))

#: The dataset the piece projects are filed in: `<the notebook's dataset><DATASET_SUFFIX>`.
DATASET_SUFFIX = " · separate samples"


def parents_of(document, work, parents) -> dict:
    """`{parent image value: its project}`, as images.build maps the image before it was split."""
    from plexora.plugins.scimap.server import images

    plain = {**(work or {}), "images": sorted(set(parents)), "image_pieces": {}, "piece_projects": {}}
    return {e["value"]: e["project"] for e in images.build(document, plain)["entries"] if e["project"]}


#: Names of a cell id column, lower case (as the import's own detection reads them).
_CELL_ID_NAMES = frozenset({"cellid", "cell_id", "cell id"})


def write_table(path, piece, image_column, cell_column, x_column, y_column, markers, out, parent=None) -> tuple:
    """The piece's cells as a CSV at `out`: cell id, X, Y, the image value and each marker's raw intensity,
    the values its image's project holds: Prepare keeps them as the `raw` layer (`adata.raw` in an older
    file; X only where the file has neither). `(cells, markers written)`: the markers are those of `markers`
    the file has, so the project declares no marker its table lacks (Prepare leaves DNA and AF out).
    `parent`: the image value the piece was cut from, to read a cell's mask label from its name when the file
    has no cell id column (the table then carries it as `CellID`, or as `cell_column` when one is named)."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    adata = ad.read_h5ad(path)
    rows = np.flatnonzero(adata.obs[image_column].astype(str).to_numpy() == str(piece))
    if not rows.size:
        return 0, []
    names = [str(n) for n in adata.var_names]
    if "raw" in adata.layers:
        values = adata.layers["raw"]
    elif adata.raw is not None:
        names = [str(n) for n in adata.raw.var_names]
        values = adata.raw.X
    else:
        values = adata.X
    keep = [m for m in markers if m in names] or names
    cols = [names.index(m) for m in keep]
    matrix = values[rows][:, cols]
    matrix = matrix.toarray() if hasattr(matrix, "toarray") else np.asarray(matrix)
    obs = adata.obs.iloc[rows]
    lead = {}
    for column in (cell_column, x_column, y_column):
        if column and column in obs.columns:
            lead[column] = obs[column].to_numpy()
    if not cell_column:
        # No cell column named, but the file has its own (a table joined in Prepare keeps `CellID` in obs while
        # its index is `<image>_<label>-<project>`): the piece's table carries it under its own name.
        own = next((c for c in obs.columns if str(c).lower() in _CELL_ID_NAMES), None)
        if own is not None and obs[own].notna().all() and obs[own].is_unique:
            cell_column = str(own)
            lead = {cell_column: obs[own].to_numpy(), **lead}
    if cell_column not in lead:
        # No cell id column (an .h5ad keyed by its index, as Segment & Quantify writes it): the mask label is in
        # each cell's name, `<image>_<label>` (with `-<image>` after it once Prepare joined the images). Without
        # it the piece's table had no cell id and gating asked for one (2026-12-22).
        labels = labels_from_names(obs.index, parent)
        if labels is not None:
            cell_column = cell_column or "CellID"
            lead = {cell_column: labels, **lead}
    ids = lead.get(cell_column)
    if ids is not None and ids.dtype.kind == "f" and np.isfinite(ids).all() and np.all(ids == np.round(ids)):
        # Cell ids as the image's table writes them (55948, never 55948.0): the viewer matches them as text.
        lead[cell_column] = ids.astype(np.int64)
    lead[image_column] = [str(piece)] * rows.size
    frame = pd.concat([pd.DataFrame(lead), pd.DataFrame(matrix, columns=keep)], axis=1)
    frame.to_csv(out, index=False)
    return int(rows.size), keep


def labels_from_names(names, parent=None):
    """The mask label of each cell name, as int64, or None when any name does not carry one. A name is
    `<image>_<label>`, with `-<key>` after it when the file was joined from several (anndata's concat); with
    `parent`, the image the cells came from, its own `_` and `-` are not mistaken for the label's."""
    import re

    import numpy as np

    out = np.empty(len(names), dtype=np.int64)
    tail = re.compile(r"_(\d+)$")
    for i, raw in enumerate(names):
        name = str(raw)
        if parent:
            if name.endswith("-" + str(parent)):
                name = name[: -len(str(parent)) - 1]
            if name.startswith(str(parent) + "_"):
                # `<image>_<label>`, or `<image>_<label>-<key>` with a key other than the image's own name (the
                # project's, `<image>_2`, when the images were joined under their projects' names).
                own = re.match(r"(\d+)(?:-|$)", name[len(str(parent)) + 1:])
                if own:
                    out[i] = int(own.group(1))
                    continue
        found = tail.search(name)
        if found is None and "-" in name:
            found = tail.search(name.rsplit("-", 1)[0])
        if found is None:
            return None
        out[i] = int(found.group(1))
    if len(out) and len(np.unique(out)) != len(out):
        return None
    return out


def _dataset_for(document, projects) -> None:
    """File `projects` in the notebook's pieces dataset (made when there is none)."""
    from plexora import api

    base = (document.get("context") or {}).get("name") or (document.get("title") or "Notebook")
    name = f"{base}{DATASET_SUFFIX}"
    held = next((d for d in api.list_datasets() if d.get("name") == name), None)
    if held is None:
        api.create_dataset(name, projects=list(projects))
    else:
        members = list(dict.fromkeys(list(held.get("projects") or []) + list(projects)))
        api.update_dataset(held["id"], projects=members)


# -- the gates a piece's project held --------------------------------------------------------------------


def _kept_path(name):
    from plexora import paths

    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in str(name))
    return paths.data_root() / ".gating" / "pieces" / f"{safe}.json"


def piece_csv(name, info=None):
    """`(path, x column, y column)` of piece project `name`'s CSV, or `(None, None, None)`: its cell table when
    that is the CSV, else the CSV `_make` wrote beside it (`as_subset`), which the outline,
    the tissue box and the shared regions read."""
    from plexora import api, paths

    try:
        info = info or api.project_info(name)
    except Exception:  # noqa: BLE001 -- a project deleted
        return None, None, None
    src = info.get("table") or info.get("src")
    roles = info.get("roles") or {}
    if src and str(src).lower().endswith(".csv"):
        return str(src), roles.get("x"), roles.get("y")
    # `_make` writes `<piece>.csv`, and the project is named after the piece (`<piece>` or `<piece>_2`); the
    # folder can also hold the copied image's own table, which is the whole image.
    found = sorted(paths.project_dir(name).glob("*.csv"), key=lambda p: (not name.startswith(p.stem), -len(p.stem)))
    if not found:
        return None, None, None
    coords = info.get("coordinates") or {}
    return str(found[0]), coords.get("x_column") or "X_centroid", coords.get("y_column") or "Y_centroid"


def _footprint(table, x, y) -> dict | None:
    """`{cells, box: [x0, x1, y0, y1]}` of a piece's table, or None when it cannot be read."""
    import polars as pl

    try:
        frame = pl.read_csv(str(table), columns=[x, y])
        return {"cells": int(frame.height), "box": [float(frame[x].min()), float(frame[x].max()),
                                                    float(frame[y].min()), float(frame[y].max())]}
    except Exception:  # noqa: BLE001 -- no footprint: nothing is restored on it
        return None


def _same_piece(a, b) -> bool:
    """Two footprints of one piece: cells within 2% and boxes overlapping by 90% of their union."""
    if not a or not b or not a.get("cells") or not b.get("cells"):
        return False
    if abs(a["cells"] - b["cells"]) > 0.02 * max(a["cells"], b["cells"]):
        return False
    (ax0, ax1, ay0, ay1), (bx0, bx1, by0, by1) = a["box"], b["box"]
    w, h = min(ax1, bx1) - max(ax0, bx0), min(ay1, by1) - max(ay0, by0)
    inter = max(w, 0.0) * max(h, 0.0)
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return union > 0 and inter / union >= 0.9


def keep_gates(name) -> dict:
    """Keep piece project `name`'s gates before it is deleted. Returns `{marker: [low, high]}` kept, `{}` when
    it has none. Never raises."""
    import json
    import time

    from plexora import api
    from plexora.plugins.gating.server import model, propagate

    try:
        ds = api.project_data(name)
        gates = {str(m): [float(lo), float(hi)] for m, (lo, hi) in model.active_gates(ds).items()} \
            if model.gate_rows(ds) else {}
        if not gates:
            return {}
        table, x, y = piece_csv(name)
        footprint = _footprint(table, x, y) if table and x and y else None
        path = _kept_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"project": name, "gates": gates, "scale": propagate._scale(name),
                                    "footprint": footprint, "at": time.time()}, indent=1), encoding="utf-8")
        return gates
    except Exception:  # noqa: BLE001 -- the delete goes on; said in the log
        log.warning("the gates of %s were not kept", name, exc_info=True)
        return {}


def restore_gates(name, table, x, y) -> dict:
    """Put back the gates kept for piece project `name` (`keep_gates`) when it is the same piece on the same
    scale. Returns `{marker: [low, high]}` restored; the kept record goes once used. Never raises."""
    import json

    from plexora import api
    from plexora.plugins.gating.server import model, propagate

    path = _kept_path(name)
    if not path.is_file():
        return {}
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        if kept.get("scale") != propagate._scale(name):
            log.info("gates kept for %s were set on another scale; not restored", name)
            return {}
        if not _same_piece(kept.get("footprint"), _footprint(table, x, y)):
            log.info("gates kept for %s belong to another piece of that name; not restored", name)
            return {}
        ds = api.project_data(name)
        have = set(propagate._edges(ds))
        done = {}
        for marker, (low, high) in (kept.get("gates") or {}).items():
            if marker in have:
                model.set_gate(ds, marker, low, high)
                done[marker] = [low, high]
        path.unlink(missing_ok=True)
        return done
    except Exception:  # noqa: BLE001 -- the piece stands with its copied gates
        log.warning("the gates kept for %s were not restored", name, exc_info=True)
        return {}


def make(document, work, renamed, *, say=None) -> dict:
    """`{piece: project}` for every piece in `renamed` (`{piece: parent value}`): its project, made now when it
    has none yet. A piece whose image has no project, or whose project cannot be copied, is left out (said in
    the log): its cells then sit on its image's project, as before."""
    from plexora import api

    say = say or (lambda *_a, **_k: None)
    known = dict((work or {}).get("piece_projects") or {})
    have = set(api.list_projects())
    out = {p: known[p] for p in renamed if known.get(p) in have}
    todo = [p for p in renamed if p not in out]
    if out:
        _tidy(document, work, renamed, out)
    if not todo:
        return out
    parents = parents_of(document, work, {renamed[p] for p in todo})
    key = (document or {}).get("id")
    with _MAKING_LOCK:
        _MAKING[key] = _MAKING.get(key, 0) + 1
    try:
        return _make(document, work, renamed, todo, out, have, parents, say)
    finally:
        with _MAKING_LOCK:
            _MAKING[key] -= 1
            if not _MAKING[key]:
                del _MAKING[key]


def settle_copied_gates(name, project) -> list:
    """Clear on piece project `name` the gate rows copied from its image's project `project` that were no gate
    there: a marker never gated on the image keeps a row at the image's own min and max, which sits inside
    the piece's narrower range and so read as a gate on the piece (owner, 2026-12-17: gating done in the
    viewer before the pieces were found must reach them as it was). Gates set on the image stay. Returns the
    markers cleared. Never raises."""
    from plexora import api
    from plexora.plugins.gating.server import model

    try:
        image = api.project_data(project)
        gated = set(model.active_gates(image))
        rows = {r.get("channel"): (r.get("gate_start"), r.get("gate_end")) for r in model.gate_rows(image)}
        piece = api.project_data(name)
        markers = set(piece.table.markers)
        active = set(model.active_gates(piece))
        stale = [r["channel"] for r in model.gate_rows(piece)
                 if r.get("channel") in markers and r["channel"] in active and r["channel"] not in gated
                 and rows.get(r["channel"]) == (r.get("gate_start"), r.get("gate_end"))]
        if stale:
            model.clear_gates(piece, stale)
        return stale
    except Exception:  # noqa: BLE001 -- the piece keeps its copied rows; said in the log
        log.warning("the gates copied to %s were not settled", name, exc_info=True)
        return []


def _pixel_scale(work, project):
    """`(sx, sy)` from the working file's coordinates to `project`'s image pixels, or None when unknown."""
    from plexora.plugins.scimap.server import regions

    if (work or {}).get("coordinates") == "um":
        pixel = (work or {}).get("pixel_size") or {}
        try:
            size = float(pixel.get(project)) if isinstance(pixel, dict) else 0.0
        except (TypeError, ValueError):
            size = 0.0
        return (1.0 / size, 1.0 / size) if size > 0 else None
    scales = regions._correction_scales(project)
    return float(scales.get("x", 1.0)), float(scales.get("y", 1.0))


def _hull(table, x, y, scale):
    """The convex hull of a piece's cells in its image's pixels, or None."""
    import polars as pl
    import shapely

    try:
        frame = pl.read_csv(str(table), columns=[x, y])
        if not frame.height:
            return None
        xs = frame[x].to_numpy().astype("float64") * scale[0]
        ys = frame[y].to_numpy().astype("float64") * scale[1]
        return shapely.convex_hull(shapely.multipoints(list(zip(xs, ys))))
    except Exception:  # noqa: BLE001 -- no hull: the piece keeps every region
        return None


#: A piece project's tissue: the box of its cells in its image's pixels, `[x0, y0, x1, y1]`, in the project's
#: record. Every piece project shows its whole image (it is a copy of the image's project), so without it
#: the viewer opens on every piece of the slide; with it, on this one (client services/tissueFrame.js
#: `knownBox`, scimapTissue.js). Four numbers in config.json: /config carries it to the viewer with no
#: request of its own, and nothing is read when a viewer opens.
BOX = "tissueBox"

#: The share of cells at each edge the box leaves out: a stray detection far off the piece would otherwise
#: frame the glass between it and the tissue. The viewer adds a margin round the box.
_BOX_TRIM = 0.001


def _box(table, x, y, scale):
    """`[x0, y0, x1, y1]` of a piece's cells in its image's pixels, or None. Two columns, scanned."""
    import polars as pl

    try:
        lazy = pl.scan_csv(str(table)).select(pl.col(x).cast(pl.Float64), pl.col(y).cast(pl.Float64)).drop_nulls()
        row = lazy.select(
            pl.col(x).quantile(_BOX_TRIM).alias("x0"), pl.col(x).quantile(1 - _BOX_TRIM).alias("x1"),
            pl.col(y).quantile(_BOX_TRIM).alias("y0"), pl.col(y).quantile(1 - _BOX_TRIM).alias("y1"),
        ).collect().row(0, named=True)
        x0, x1, y0, y1 = (float(row[k]) for k in ("x0", "x1", "y0", "y1"))
    except Exception:  # noqa: BLE001 -- no box: the viewer frames the whole image, as before
        return None
    box = [x0 * scale[0], y0 * scale[1], x1 * scale[0], y1 * scale[1]]
    if not all(v == v and abs(v) != float("inf") for v in box) or box[2] <= box[0] or box[3] <= box[1]:
        return None
    return [round(v, 1) for v in box]


def _set_box(project, box) -> None:
    """Put `box` on `project`'s record (None takes it off). Never raises."""
    from dataclasses import replace

    from plexora.server.models.project import Project

    def change(record):
        if record.extra.get(BOX) == box:
            return record
        extra = {k: v for k, v in record.extra.items() if k != BOX}
        return replace(record, extra={**extra, BOX: box} if box else extra)

    try:
        Project.mutate(project, change)
    except Exception:  # noqa: BLE001 -- the piece opens on its whole image; said in the log
        log.warning("the tissue box of %s was not recorded", project, exc_info=True)


def recorded_box(project):
    """The tissue box on `project`'s record, or None (no box, or no such project)."""
    from plexora.server.models.project import Project

    try:
        found = Project.find(project)
    except Exception:  # noqa: BLE001
        return None
    return (found.extra or {}).get(BOX) if found is not None else None


def frame_pieces(made, work, x, y, *, only_missing=False) -> dict:
    """Record each piece project's tissue box (`BOX`). `made`: `{image project: [(piece project, its
    table)]}`. Returns `{piece project: box}`. Never raises."""
    out = {}
    for parent, pieces in (made or {}).items():
        try:
            scale = _pixel_scale(work, parent)
        except Exception:  # noqa: BLE001
            scale = None
        if not scale:
            continue
        for name, table in pieces:
            if only_missing and recorded_box(name):
                continue
            box = _box(table, x, y, scale)
            if box:
                _set_box(name, box)
                out[name] = box
    return out


def _frame_missing(document, work) -> dict:
    """`frame_pieces` for those of a notebook's piece projects with no box yet: two columns of each piece's
    table. Returns `{piece project: box}`. Never raises."""
    try:
        from plexora import api

        renamed = {str(k): str(v) for k, v in ((work or {}).get("image_pieces") or {}).items()}
        projects = {str(k): str(v) for k, v in ((work or {}).get("piece_projects") or {}).items()
                    if str(k) in renamed}
        if not projects:
            return {}
        parents = parents_of(document, work, {renamed[p] for p in projects})
        made = {}
        for piece, name in projects.items():
            parent = parents.get(renamed[piece])
            if not parent or parent == name or recorded_box(name):
                continue
            try:
                info = api.project_info(name)
            except Exception:  # noqa: BLE001 -- a piece project deleted
                continue
            table, _x, _y = piece_csv(name, info)
            if table:
                made.setdefault(parent, []).append((name, table))
        if not made:
            return {}
        x, y = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
        return frame_pieces(made, work, x, y, only_missing=True)
    except Exception:  # noqa: BLE001 -- the pieces open on their whole image; said in the log
        log.warning("the piece projects' tissue boxes were not recorded", exc_info=True)
        return {}


def _frame_later(document, work) -> None:
    """`_frame_missing` off the request (opening a notebook)."""
    threading.Thread(target=_frame_missing, args=(document, work), name="plexora-piece-boxes",
                     daemon=True).start()


def frame_every_notebook() -> dict:
    """`_frame_missing` for every notebook's pieces: the pieces split before boxes were recorded
    (2026-12-20), which the viewer would otherwise open on their whole slide until their notebook was
    opened. Each notebook's record is read, never its data; a piece with a box is skipped. Never raises."""
    from plexora.plugins.scimap.server import store

    out = {}
    try:
        for row in store.list_all():
            try:
                document = store.load(row["id"])
            except Exception:  # noqa: BLE001 -- a damaged notebook
                continue
            work = document.get("working") or {}
            if work.get("piece_projects"):
                out.update(_frame_missing(document, work))
    except Exception:  # noqa: BLE001
        log.warning("the piece projects' tissue boxes were not recorded", exc_info=True)
    return out


_FRAMED_ONCE = threading.Lock()
_framed = False


def frame_once() -> None:
    """`frame_every_notebook`, once a process, on a thread of its own: called on the server's first request
    (routes.py), so the sweep is done before a viewer asks for /config. Not under pytest, whose tests point
    the data root at a folder of their own after the app has started."""
    global _framed
    if _framed:
        return
    with _FRAMED_ONCE:
        if _framed:
            return
        _framed = True
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    threading.Thread(target=frame_every_notebook, name="plexora-piece-boxes", daemon=True).start()


def share_regions(made, work, x, y) -> dict:
    """Leave each region copied from an image on the pieces it lies on (owner, 2026-12-17: regions drawn in
    the viewer before the pieces were found must reach them, once each). Every piece project is a copy of its
    image's, so each held every region of the image and the Regions sheet listed each one once per piece.
    `made`: `{image project: [(piece project, its table)]}`. A region over several pieces stays on each; one
    over none (a background region off the tissue) stays on the nearest. Pieces whose cells cannot be placed
    on the image keep everything. Returns `{piece project: [region ids taken off]}`. Never raises."""
    from plexora import api
    from plexora.plugins.roi.server import mapping, schema, service
    from plexora.plugins.roi.server.repository import ROIRepository
    from shapely import geometry as sgeom

    out = {}
    for parent, pieces in (made or {}).items():
        if len(pieces) < 2:
            continue
        try:
            scale = _pixel_scale(work, parent)
            hulls = {name: _hull(table, x, y, scale) for name, table in pieces} if scale else {}
            if not hulls or any(h is None for h in hulls.values()):
                continue
            keep = {name: set() for name in hulls}
            states = {name: ROIRepository(name).load() for name in hulls}
            # Only the copies: a region every piece holds under one id. One drawn on a piece is its own.
            held = [{f["id"]: f["geometry"] for f in schema.image_entry(state, schema.DEFAULT_IMAGE)["features"]}
                    for state in states.values()]
            shapes = {i: g for i, g in held[0].items() if all(h.get(i) == g for h in held[1:])}
            for roi_id, geometry in shapes.items():
                try:
                    shape = mapping._shapely(geometry, sgeom)
                except Exception:  # noqa: BLE001 -- a shape that cannot be read stays everywhere
                    for name in keep:
                        keep[name].add(roi_id)
                    continue
                on = [name for name, hull in hulls.items() if hull.intersects(shape)]
                if not on:
                    on = [min(hulls, key=lambda name: hulls[name].distance(shape))]
                for name in on:
                    keep[name].add(roi_id)
            for name, state in states.items():
                away = [f["id"] for f in schema.image_entry(state, schema.DEFAULT_IMAGE)["features"]
                        if f["id"] in shapes and f["id"] not in keep[name]]
                if away:
                    _b, _a, gone = service.delete_rois(api.project_data(name), away)
                    out[name] = list(gone)
        except Exception:  # noqa: BLE001 -- the pieces keep every region; said in the log
            log.warning("the regions of %s were not shared between its pieces", parent, exc_info=True)
    return out


def carry_regions(name, parent) -> list:
    """Put the regions drawn or reshaped on piece project `name` on its image's project `parent` before the
    piece goes (its image is one sample again, or split another way): they would go with it. A region the
    image has under the same id takes the piece's shape. Returns the ids written. Never raises."""
    from plexora.plugins.roi.server import schema, service
    from plexora.plugins.roi.server.repository import ROIRepository

    try:
        piece = ROIRepository(name).load()
        image = ROIRepository(parent).load()
        theirs = {f["id"]: f for f in schema.image_entry(image, schema.DEFAULT_IMAGE)["features"]}
        shapes = [f["geometry"] for f in theirs.values()]   # one carried before comes back under a new id
        labels = {c["id"]: c for c in piece["categories"]}
        create, change, done = [], [], []
        for feature in schema.image_entry(piece, schema.DEFAULT_IMAGE)["features"]:
            if feature.get("solid"):
                continue  # a shape through the planes is the piece's mask's: not carried
            category = labels.get(feature["category_id"]) or {}
            there = theirs.get(feature["id"])
            if there is None:
                if feature["geometry"] in shapes:
                    continue
                create.append({"category": category.get("label") or "Region", "color": category.get("color"),
                               "name": feature.get("name") or "", "geometry": feature["geometry"],
                               "method": (feature.get("flags") or {}).get("method"),
                               "origin": feature.get("origin")})
                done.append(feature["id"])
            elif there["geometry"] != feature["geometry"] and not there.get("locked"):
                change.append({"id": feature["id"], "geometry": feature["geometry"]})
                done.append(feature["id"])
        if create or change:
            service.save_regions(parent, create=create, change=change)
        return done
    except Exception:  # noqa: BLE001 -- the piece's regions go with it; said in the log
        log.warning("the regions of %s were not carried to %s", name, parent, exc_info=True)
        return []


#: Piece projects tidied in this process (`_tidy`).
_TIDIED: set = set()


def _tidy(document, work, renamed, out) -> None:
    """Settle the copied gates and share the copied regions of piece projects made before either was done
    (2026-12-17), once a process: both are no-ops on a project already tidy."""
    fresh = {p: n for p, n in out.items() if n not in _TIDIED}
    if not fresh:
        return
    _TIDIED.update(fresh.values())
    try:
        from plexora import api

        parents = parents_of(document, work, {renamed[p] for p in fresh})
        x, y = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
        by_parent = {}
        for piece, name in fresh.items():
            project = parents.get(renamed[piece])
            if not project:
                continue
            settle_copied_gates(name, project)
            table, _x, _y = piece_csv(name)
            if table:
                by_parent.setdefault(project, []).append((name, table))
        share_regions(by_parent, work, x, y)
    except Exception:  # noqa: BLE001 -- left as they were; said in the log
        log.warning("the piece projects were not tidied", exc_info=True)


def _make(document, work, renamed, todo, out, have, parents, say) -> dict:
    from plexora import api, paths
    from plexora.server.models import bundles

    image_column = work.get("image_column") or "imageid"
    cell_column = work.get("cell_column")
    x_column, y_column = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
    made = []
    by_parent = {}
    for piece in todo:
        project = parents.get(renamed[piece])
        if not project or project not in have:
            continue
        say(f"Making a viewer project for {piece}")
        try:
            info = api.project_info(project)
            copied = bundles.copy_project(project, as_name=piece)
            # `target`: the copy's name (`name` is the project it was copied from).
            name = next((p.get("target") for p in copied.get("projects") or [] if p.get("target")), None)
            if not name or name == project or name in have:
                # Never the image's own project, or another one already there: its table is not rewritten.
                log.warning("the copy of %s for %s came back as %r; not used", project, piece, name)
                continue
            target = paths.project_dir(name)
            target.mkdir(parents=True, exist_ok=True)
            table = target / f"{piece}.csv"
            with tempfile.TemporaryDirectory(prefix="plexora-piece-") as tmp:
                part = Path(tmp) / table.name
                _n, written = write_table(work["path"], piece, image_column, cell_column, x_column, y_column,
                                          list(info.get("markers") or []), part, parent=renamed[piece])
                with open(part, encoding="utf-8") as fh:
                    header = fh.readline().strip().split(",")
                part.replace(table)
            # The piece's own columns: an .h5ad image's roles name its internal table ('id', 'X', 'Y').
            roles = {k: v for k, v in (info.get("roles") or {}).items()
                     if k in ("cell_id", "x", "y") and v and v in header}
            lead = header[0] if header else None
            if "cell_id" not in roles and lead and lead in (cell_column, "CellID"):
                roles["cell_id"] = lead
            for role, column in (("x", x_column), ("y", y_column)):
                if role not in roles and column in header:
                    roles[role] = column
            # The piece is the working file's rows of its image value (owner, 2026-12-22): one .h5ad, every
            # matrix Prepare keeps. A CSV of its own held one matrix, so a piece offered no layer to threshold on
            # and lost its image's. The CSV stays for the outline and regions read below.
            if not as_subset(name, work, piece, project, written):
                api.update_project(name, table_src=str(table), roles=roles or None,
                                   markers=written, metadata=[image_column], single_image=True)
            try:
                match_scale(name, project)
            except Exception:  # noqa: BLE001 -- the piece stands; the viewer asks how to read its values
                log.warning("the scale of %s was not matched to %s", name, project, exc_info=True)
            # On the image's scale now, so a row copied from it reads as it did there.
            settle_copied_gates(name, project)
            by_parent.setdefault(project, []).append((name, table))
            _TIDIED.add(name)
            # The gates set on this piece before its project was deleted (a notebook deleted and made again).
            back = restore_gates(name, table, x_column, y_column)
            if back:
                say(f"Restored {len(back)} gate{'s' if len(back) != 1 else ''} set on {piece} before")
            out[piece] = name
            made.append(name)
        except Exception:  # noqa: BLE001 -- the split stands; the piece stays on its image's project
            log.warning("no viewer project made for %s", piece, exc_info=True)
    share_regions(by_parent, work, x_column, y_column)
    frame_pieces(by_parent, work, x_column, y_column)
    if made:
        try:
            _dataset_for(document, made)
        except Exception:  # noqa: BLE001 -- the projects stand outside a dataset
            log.warning("the piece projects were not filed in a dataset", exc_info=True)
    return out


def as_subset(name, work, piece, project, markers) -> bool:
    """Point piece project `name` at the notebook's working file, its rows where the image column is `piece`:
    the one `.h5ad` Prepare writes, with every matrix it keeps (raw, X, its layers), read as the image's project
    reads its own file -- the same matrix when the working file has it, else the raw intensities, and the log
    switch `match_scale` sets. False when the working file has no cell id column to match the mask with (the
    piece keeps its CSV then)."""
    import h5py

    from plexora import datasets as scripting
    from plexora.api import features
    from plexora.server.models.project import Project

    path = work.get("path")
    image_column = work.get("image_column") or "imageid"
    if not path or not Path(str(path)).is_file():
        return False
    with h5py.File(str(path), "r") as fh:
        obs = fh.get("obs")
        columns = [str(k) for k in obs.keys()] if obs is not None else []
        layers = [str(k) for k in fh["layers"].keys()] if "layers" in fh else []
    cell = work.get("cell_column")
    if not cell or cell not in columns:
        cell = next((c for c in columns if c.lower() in _CELL_ID_NAMES), None)
    if not cell or image_column not in columns:
        return False
    image = Project.find(project)
    wanted = image.feature_source if image is not None else "X"
    if wanted.startswith("layer:") and wanted[len("layer:"):] in layers:
        matrix = wanted
    elif "raw" in layers:
        matrix = "layer:raw"
    else:
        matrix = "X"
    x, y = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
    answers = {"data": str(path), "subset": {"column": image_column, "value": str(piece)}, "cell_id": cell,
               "coordinates": {"source": "obs", "x_column": x, "y_column": y}, "single_image": True}
    if markers:
        answers["markers"] = list(markers)
    scripting.configure_project(name, **answers)
    features.apply(name, features_layer=matrix, confirm=bool(image and "features" in set(image.confirmed)))
    # On its image's scale, or put on it by the log switch (`match_scale`): logged values where the image
    # shows raw ones (raw intensities kept only in `adata.raw`, which a project cannot read) would carry the
    # image's raw gates on log1p values. The CSV of raw intensities then.
    mine = Project.find(name)
    shown = ("logged" if getattr(image, "log_transformed", False) else _kind(image)) if image is not None else None
    if mine is not None and shown == "raw" and _kind(mine) == "logged":
        log.info("%s: the working file has no raw matrix a project can read; the piece keeps its CSV", name)
        return False
    return True


def _kind(project) -> str:
    """`raw`, `logged`, `scaled` or `unclear`: what the matrix `project` reads holds as stored, from a sample."""
    from plexora.api import features
    from plexora.api.records import values_kind

    try:
        return values_kind(features.sample(project, project.feature_source, 2000))
    except Exception:  # noqa: BLE001 -- unreadable: nothing is assumed
        return "unclear"


def match_scale(name, parent, *, copied=True) -> bool | None:
    """Put piece project `name` on its image's scale: the numbers its image's project shows, so a gate or a
    threshold said on one means the same on the other. A piece's table holds the working file's raw
    intensities (`write_table`) while its image may show them logged (a `log` layer, or log1p on read): read
    as they stood, a piece showed 2441 where its image showed 7.8 (2026-12-15). The piece reads its values
    with log1p when its image shows logged values and its own are raw, and as they are otherwise; the choice
    is confirmed when the image's was (a person chose it), else the viewer asks it.

    `copied`: the piece's gates are its image's, copied with it and so already on the scale it is put on --
    the plugins are not told (gating would convert them a second time). False for a piece whose gates were
    set on it as it read before (`repair`): told, so they move with the change. Returns the piece's log1p
    switch, or None when either matrix cannot be told (nothing changed: the viewer asks)."""
    from plexora.api import features
    from plexora.server.models.project import Project

    mine, theirs = Project.find(name), Project.find(parent)
    if mine is None or theirs is None or not mine.has_table or not theirs.has_table:
        return None
    own = _kind(mine)
    if own not in ("raw", "logged"):
        return None
    shown = "logged" if theirs.log_transformed else _kind(theirs)
    if shown not in ("raw", "logged"):
        return None
    log = shown == "logged" and own == "raw"
    confirm = "features" in set(theirs.confirmed)
    if not copied:
        features.apply(name, features_log=log, confirm=confirm)
        return log

    def _set(record):
        record = record.with_log_transform(log)
        return record.with_confirmed(("features",)) if confirm else record

    Project.mutate(name, _set)
    features.reload_if_loaded(name)
    return log


def repair(pieces) -> dict:
    """`{piece project: log1p switch}` for piece projects made before `match_scale` (`{piece project: its
    image's project}`) whose matrix nobody confirmed: put on their image's scale, their gates moved with it."""
    from plexora.server.models.project import Project

    out = {}
    for name, parent in (pieces or {}).items():
        mine = Project.find(name)
        if mine is None or "features" in set(mine.confirmed):
            continue
        out[name] = match_scale(name, parent, copied=False)
    return out


def sizes(projects) -> dict:
    """`{project: µm per pixel}` as each piece project's record has it (a copy of its image's), for the working
    record: once split, a piece's pixel size is its own project's, read and set there."""
    from plexora import api

    out = {}
    for name in dict.fromkeys(projects or ()):
        try:
            out[name] = api.project_info(name).get("pixel_size_effective")
        except Exception:  # noqa: BLE001 -- unreadable: no size, asked for like any other
            out[name] = None
    return out


#: The original project's record of its split (`Project.extra`), read by the library's cards
#: (`project_routes.split_of`) and the viewer's notice (scimapSplitNotice.js): `{notebook id: {label, projects}}`.
MARK = "splitInto"


def _set_mark(project, key, mark) -> None:
    """Put `mark` under `key` in `project`'s split record (None takes it off). Never raises."""
    from dataclasses import replace

    from plexora.server.models.project import Project

    def change(record):
        held = dict(record.extra.get(MARK) or {}) if isinstance(record.extra.get(MARK), dict) else {}
        if mark is None:
            if key not in held:
                return record
            held.pop(key)
        elif held.get(key) == mark:
            return record
        else:
            held[key] = mark
        extra = {k: v for k, v in record.extra.items() if k != MARK}
        return replace(record, extra={**extra, MARK: held} if held else extra)

    try:
        Project.mutate(project, change)
    except Exception:  # noqa: BLE001 -- the original goes unmarked; said in the log
        log.warning("the split of %s was not recorded on it", project, exc_info=True)


def mark_split(document, work, renamed, projects) -> dict:
    """Record on each original project that this notebook split its cells into piece projects (owner,
    2026-12-17: the original should say it has been split), and take the record off the notebook's other
    projects. `renamed`: `{piece: parent value}`; `projects`: `{piece: piece project}`. Returns
    `{original project: [piece projects]}`."""
    key = str(document.get("id") or "")
    if not key:
        return {}
    label = str(document.get("title") or "a notebook")
    parents = parents_of(document, work, {renamed[p] for p in projects if p in renamed}) if projects else {}
    by_parent = {}
    for piece, project in sorted(projects.items()):
        parent = parents.get(renamed.get(piece))
        if parent and parent != project:
            by_parent.setdefault(parent, []).append(project)
    context = [str(p) for p in ((document.get("context") or {}).get("projects") or [])]
    for project in dict.fromkeys(context + list(by_parent)):
        _set_mark(project, key, {"label": label, "projects": by_parent[project]} if project in by_parent else None)
    return by_parent


#: Notebooks whose originals `mark_once` has marked in this process.
_MARKED: set = set()


def mark_once(document, work) -> None:
    """`mark_split` for a notebook split before the originals were marked, once a process. Never raises."""
    key = str(document.get("id") or "")
    if not key or key in _MARKED:
        return
    _MARKED.add(key)
    try:
        renamed = {str(k): str(v) for k, v in ((work or {}).get("image_pieces") or {}).items()}
        projects = {str(k): str(v) for k, v in ((work or {}).get("piece_projects") or {}).items() if str(k) in renamed}
        if projects:
            mark_split(document, work, renamed, projects)
            _frame_later(document, work)
    except Exception:  # noqa: BLE001 -- unmarked until the split is applied again; said in the log
        log.warning("the originals of notebook %s were not marked split", key, exc_info=True)


def unmark(document, *, keep_for=None) -> None:
    """Take a deleted notebook's split record off its projects, or, when another notebook on the same data
    keeps the pieces (`keep_for`, `{id, title}`), hand the record to it."""
    from plexora.server.models.project import Project

    key = str(document.get("id") or "")
    context = [str(p) for p in ((document.get("context") or {}).get("projects") or [])]
    for project in context:
        try:
            record = Project.find(project)
            held = record.extra.get(MARK) if record is not None else None
        except Exception:  # noqa: BLE001
            held = None
        mark = (held or {}).get(key) if isinstance(held, dict) else None
        if mark is None:
            continue
        _set_mark(project, key, None)
        if keep_for and keep_for.get("id"):
            _set_mark(project, str(keep_for["id"]), {**mark, "label": str(keep_for.get("title") or mark.get("label"))})


def split_of(project) -> dict | None:
    """`{pieces: [{project, title}], by: [labels]}` of an original project split into pieces, or None."""
    from plexora import get_config
    from plexora.server.routes.project_routes import split_of as card_split

    config = get_config()
    found = card_split(config.get(project) or {}, config.keys())
    if not found:
        return None
    titles = {}
    for name in found["pieces"]:
        entry = config.get(name) or {}
        titles[name] = entry.get("title") or name
    return {"pieces": [{"project": p, "title": titles[p]} for p in found["pieces"]], "by": found["by"]}


def forget(document, projects) -> list:
    """Delete a deleted notebook's piece projects (`remove`), and its pieces' dataset once it holds none
    (owner, 2026-12-11: deleting a notebook left `_s1`, `_s1_2`, ... behind). Returns those deleted."""
    from plexora import api

    gone = remove(projects)
    base = (document.get("context") or {}).get("name") or (document.get("title") or "Notebook")
    name = f"{base}{DATASET_SUFFIX}"
    try:
        held = next((d for d in api.list_datasets() if d.get("name") == name), None)
        if held is not None and not (held.get("projects") or []):
            api.delete_dataset(held["id"])
    except Exception:  # noqa: BLE001 -- an empty dataset left is said nowhere, harmless
        log.warning("the pieces' dataset %s was not deleted", name, exc_info=True)
    return gone


def remove(projects) -> list:
    """Delete the piece projects in `projects` (the ones this module made). Returns those deleted."""
    from plexora import api

    have = set(api.list_projects())
    gone = []
    for name in projects:
        if name not in have:
            continue
        keep_gates(name)  # a piece made again under this name takes them back (restore_gates)
        try:
            api.delete_project(name)
            gone.append(name)
        except Exception:  # noqa: BLE001 -- a project that cannot go is left, and said
            log.warning("the piece project %s was not deleted", name, exc_info=True)
    return gone
