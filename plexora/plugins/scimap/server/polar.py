"""Cell polarization on the tissue, as the step measured and tested it.

The Cell polarization step measures, for each cell and marker, which way the marker's signal is gathered inside
the cell (`sm.im.polarization`, from the image and the cell mask), then tests whether one cell type's markers
point toward another (`sm.sp.spatialPolarization`). This module serves both ends of that:

* **Before the run**: which images can be measured (`masked_images`): each image value of the working file needs
  its project's image file and the cell mask whose labels are the table's `CellID`, aligned pixel for pixel.
* **After the run**: one marker pair on one image, for the map (`polar`), in SCIMAP Pro's own terms, so the map
  cannot contradict the downloaded figure or the statistic. SCIMAP Pro's `sp.spatialPolarization.pairCells`
  recomputes, for every cell, exactly what the test scored: an arrow is the cell's cleaned vector (its block's
  mean and the fitted lean removed), its colour the cosine to its neighbors that carry the pair's second
  feature. A run that only measured (an older notebook) draws each vector with the image's median removed.

What travels to the page is compact: only the cells that carry a vector (often 5-40% of an image), one uint32 row
each and four bytes of polarization (angle, length, strength, toward), about 3 MB per million cells.
"""

from __future__ import annotations

import math
import threading
from pathlib import Path

import numpy as np

#: The bytes of one cell's polarization in `polar.bin`: angle, length, strength, toward.
ANGLE, LENGTH, STRENGTH, TOWARD = range(4)
#: `toward` byte for a cell with no target cell within reach (or no pair chosen).
NO_TARGET = 255
#: The image of a stored vector length or strength at full scale: this many times the typical cell's.
LENGTH_SPAN = 2.0

_lock = threading.Lock()
_frames: dict = {}
_computed: dict = {}


class PolarError(ValueError):
    """The map cannot be drawn from this step (said to the person as it is)."""


# -- before the run: which images can be measured ------------------------------------------------------------


def _mask_file(record):
    """The project's cell mask as a file SCIMAP Pro can read: the person's original when it is still there,
    else Plexora's pyramid of it (whose full-resolution level holds the same labels)."""
    seg = record.segmentation
    for candidate in (seg.source, seg.derived):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def masked_images(document, work) -> tuple[dict, dict]:
    """`({image value: (image path, mask path, channel names)}, {image value: why it cannot be measured})` for every image of
    the working file. A piece of an image (pieces.py) reads its image's files: its cells keep their labels."""
    from plexora.plugins.scimap.server import images
    from plexora.server.models.project import IMAGE_KIND_BLANK, Project

    found, missing = {}, {}
    records = {}
    # One reading of the registry for every image: a cohort has hundreds.
    entries = images.build(document or {}, work or {})["entries"]
    ours = set(images._projects(document or {}))  # noqa: SLF001
    where = {e["value"]: e["project"] for e in reversed(entries)}
    stands = {}
    for e in entries:
        if e["project"] and e.get("source"):
            stands.setdefault(e["project"], e["source"])
    for value in [str(v) for v in (work or {}).get("images") or []]:
        project = where.get(value)
        if project is not None and project not in ours:
            project = stands.get(project) or project
        if project is None:
            missing[value] = f"{value} is not tied to a project with an image"
            continue
        if project not in records:
            try:
                records[project] = Project.load(project)
            except KeyError:
                records[project] = None
        record = records[project]
        if record is None:
            missing[value] = f"{project} is not a project of this Plexora"
            continue
        if record.resources.get("image") is not None or record.resources.get("segmentation") is not None:
            missing[value] = f"{project}'s image is on a data node; polarization reads the pixels on this machine"
            continue
        src = record.image.src
        if record.image.kind == IMAGE_KIND_BLANK or not src or not Path(src).exists():
            missing[value] = f"{project} has no image to read"
            continue
        mask = _mask_file(record)
        if not mask or not record.segmentation.available:
            missing[value] = f"{project} has no cell mask"
            continue
        if record.segmentation.transform is not None or int(record.segmentation.scale or 1) != 1:
            missing[value] = f"{project}'s mask is not drawn pixel for pixel on its image"
            continue
        names = list(record.image.channel_names)
        # The names the viewer shows, in the file's channel order; None lets SCIMAP Pro read the file's own.
        found[value] = (str(src), mask, names if names and len(names) == int(record.image.num_channels or 0) else None)
    return found, missing


def any_masked(document, work) -> bool:
    """Whether some image of the data has an image and a cell mask (graph.yaml's `masks` condition)."""
    try:
        return bool(masked_images(document, work)[0])
    except Exception:  # noqa: BLE001 -- an unreadable record offers nothing
        return False


def none_reason(missing) -> str:
    """Why no image can be measured, in a sentence."""
    if not missing:
        return "Cell polarization needs an image and its cell mask, and this data has no image."
    said = list(missing.values())
    more = f" (and {len(said) - 2} more)" if len(said) > 2 else ""
    return ("Cell polarization reads each cell's pixels from the image and its cell mask: "
            + "; ".join(said[:2]) + more + ".")


def cell_ids(work) -> None:
    """Refuses a working file without the `CellID` column: SCIMAP Pro finds each cell in the mask by it."""
    from plexora.plugins.scimap.server import results

    try:
        results.obs_column(work["path"], "CellID")
    except KeyError:
        column = work.get("cell_column")
        raise ValueError(
            "Cell polarization finds each cell in the mask by its CellID column, which this data does not have"
            + (f" (its cells are named by {column})" if column and column != "CellID" else "")
            + ". Prepare the data from a cell table whose cell ids are the mask's labels.") from None


def stored_layers(work, markers) -> bool:
    """Whether the cell table already holds polarization measured with it (Segment & Quantify's
    `polarizationX`/`polarizationY` layers) for every one of `markers`."""
    layers = set((work or {}).get("layers") or [])
    have = {str(m) for m in (work or {}).get("markers") or []}
    return {"polarizationX", "polarizationY"} <= layers and all(str(m) in have for m in markers)


# -- after the run: what the step ran with -------------------------------------------------------------------


def step_params(work, eff) -> dict:
    """What the step measured and tested with: the vectors' label, the markers, what they were tested toward
    (`features`: markers, or the cell types of `toward_column`), the cell-label column results were split by
    (`group_column`, its values in `groups`), the ROI column, the neighbors, the coordinates and the image
    column the run tested each image by (`group`)."""
    from plexora.plugins.scimap.server import results

    shown = eff.get("display") or {}
    kwargs = dict(eff.get("kwargs") or {})
    tested = eff.get("key") == "sp.spatialPolarization"
    label = eff.get("label") or kwargs.get("label")
    out = {"tested": tested, "label": str(label or ""), "values": str(shown.get("vectors") or kwargs.get("values")
                                                                        or label or "polarization"),
           "markers": [str(m) for m in shown.get("markers") or kwargs.get("markers") or []],
           "group": str(work.get("image_column") or "imageid"), "column": None, "features": [],
           "toward_column": None, "group_column": None, "groups": [], "roi": None, "direction": "nearest",
           "coords": [work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"]}
    if not tested:
        return out
    params = results._uns_dict(work["path"], f"{label}_params")  # noqa: SLF001
    if "toward" not in params and "phenotype" in params:
        raise PolarError("This step ran with the earlier Cell polarization: run it again to draw it.")
    out["values"] = str(params.get("values") or kwargs.get("values") or out["values"])
    out["group"] = str(params.get("imageId") or kwargs.get("imageId") or out["group"])
    out["coords"] = [str(params.get("xCoordinate") or kwargs.get("xCoordinate") or out["coords"][0]),
                     str(params.get("yCoordinate") or kwargs.get("yCoordinate") or out["coords"][1])]
    out["markers"] = [str(m) for m in np.atleast_1d(params.get("markers", out["markers"]))]
    out["features"] = [str(f) for f in np.atleast_1d(params.get("toward", []))]
    out["toward_column"] = str(params.get("towardColumn") or "") or None
    out["group_column"] = str(params.get("groupBy") or "") or None
    out["roi"] = str(params.get("roi") or "") or None
    out["column"] = out["toward_column"] or out["group_column"]
    out["direction"] = "contact" if str(params.get("graph") or "") == "contact" else "nearest"
    if out["group_column"]:
        # Every cell type of the labels, tested or not: the map recomputes any of them (pairCells).
        from plexora.plugins.scimap.server import embedding

        try:
            cats, _codes = embedding.categorical_codes(work["path"], out["group_column"])
            out["groups"] = [str(g) for g in cats]
        except KeyError:
            pass
    return out


def best_toward(work, eff, marker) -> str | None:
    """The feature `marker` was tested toward with the smallest adjusted p-value (over every image and group),
    else the first feature that is not the marker itself: what the map shows before a pair is chosen."""
    from plexora.plugins.scimap.server import results

    params = step_params(work, eff)
    try:
        frame = results._uns_frame(work["path"], params["label"])  # noqa: SLF001
        mine = frame[frame["marker"].astype(str) == str(marker)]
        if len(mine):
            return str(mine.sort_values(["pval_adj", "pval"]).iloc[0]["toward"])
    except (KeyError, AttributeError, TypeError):
        pass
    return next((f for f in params["features"] if f != str(marker)), None)


# -- one marker's vectors, read from the working file ----------------------------------------------------------


def _column(group, name):
    from anndata.io import read_elem

    return np.asarray(read_elem(group[name]), dtype=np.float64)


def vectors(work, values, marker) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`(x, y, strength)` of one marker for every cell, float64, NaN where it was not measured: from the result
    table `values` (`uns`, or `obsm` above a million cells) or, without one, Segment & Quantify's layers. Three
    columns are read, never the whole table."""
    import h5py

    key = (str(work["path"]), work.get("mtime"), str(values), str(marker))
    with _lock:
        hit = _frames.get(key)
    if hit is not None:
        return hit
    names = (f"{marker}::x", f"{marker}::y", f"{marker}::strength")
    with h5py.File(str(work["path"]), "r") as f:
        uns = f["uns"]
        if values in uns and values in f.get("obsm", {}) and "columns" in uns[values]:
            from anndata.io import read_elem

            columns = [str(c) for c in np.asarray(read_elem(uns[values]["columns"]))]
            missing = [n for n in names[:2] if n not in columns]
            if missing:
                raise PolarError(f"The step measured no polarization for {marker}.")
            block = f["obsm"][values]
            got = [np.asarray(block[:, columns.index(n)], dtype=np.float64) if n in columns else None
                   for n in names]
        elif values in uns and isinstance(uns[values], h5py.Group) and names[0] in uns[values]:
            got = [_column(uns[values], n) if n in uns[values] else None for n in names]
        elif "layers" in f and "polarizationX" in f["layers"] and "polarizationY" in f["layers"]:
            from plexora.plugins.scimap.server.results import _var_names

            var = _var_names(f)
            if str(marker) not in var:
                raise PolarError(f"{marker} is not a marker of this data.")
            k = var.index(str(marker))
            layer = f["layers"]
            got = [np.asarray(layer[n][:, k], dtype=np.float64) if n in layer else None
                   for n in ("polarizationX", "polarizationY", "polarization")]
        else:
            raise PolarError(f"The working file holds no polarization under {values}; run the step again.")
    x, y, strength = got
    if strength is None:
        strength = np.hypot(x, y)
    out = (x, y, strength)
    with _lock:
        if len(_frames) >= 4:
            _frames.pop(next(iter(_frames)))
        _frames[key] = out
    return out


#: The mask's contact graph `sm.im.polarization(contacts=True)` writes: border length, and the arc's centre from
#: the row cell's centroid (image pixels).
CONTACT_KEYS = ("spatial_contact", "spatial_contact_dx", "spatial_contact_dy")
_contact_cache: dict = {}


def contacts(work):
    """`(length, dx, dy)` csr matrices of the working file's contact graph, kept for the last file read; a
    `PolarError` when the step measured none (Neighbors Within radius)."""
    import h5py
    from anndata.io import read_elem

    key = (str(work["path"]), work.get("mtime"))
    with _lock:
        hit = _contact_cache.get(key)
    if hit is not None:
        return hit
    with h5py.File(str(work["path"]), "r") as f:
        obsp = f.get("obsp")
        if obsp is None or any(k not in obsp for k in CONTACT_KEYS):
            raise PolarError("The step measured no contacts: set Neighbors to Touching and run it again.")
        made = tuple(read_elem(obsp[k]).tocsr() for k in CONTACT_KEYS)
    with _lock:
        _contact_cache.clear()
        _contact_cache[key] = made
    return made


# -- one pair on one image, as SCIMAP Pro scored it ------------------------------------------------------------


def compute(work, eff, image, marker, source=None, target=None) -> tuple[dict, dict]:
    """`_compute`, kept for the last few marker, image and pair asked (a hover asks again for one cell)."""
    key = (str(work["path"]), work.get("mtime"), str(eff.get("label")), str(image), str(marker), source or None,
           target or None)
    with _lock:
        hit = _computed.get(key)
    if hit is not None:
        return hit
    made = _compute(work, eff, image, marker, source, target)
    with _lock:
        if len(_computed) >= 3:
            _computed.pop(next(iter(_computed)))
        _computed[key] = made
    return made


def _scored(work, params, image, marker, toward, group):
    """SCIMAP Pro's per-cell recomputation of one pair over the cells of the viewer's `image`: one
    `pairCells` call per value of the column the run tested images by (the image, or its tissue pieces)."""
    import pandas as pd

    from plexora.plugins.scimap.server import embedding, pairs
    from plexora.plugins.scimap.server.adapter import scimappro

    scimappro()
    from scimappro._store import openTable
    from scimappro.sp.spatialPolarization import pairCells

    image_rows = pairs._image_rows(work, image)  # noqa: SLF001
    if params["group"] == (work.get("image_column") or "imageid"):
        names = [str(image)]
    else:
        cats, codes = embedding.categorical_codes(work["path"], params["group"])
        names = [str(cats[k]) for k in np.unique(codes[image_rows]) if k >= 0]
    table = openTable(str(work["path"]), path="", writable=False)
    frames = []
    for name in names:
        try:
            frames.append(pairCells(table, params["label"], marker, toward, name, group=group))
        except ValueError as exc:
            raise PolarError(str(exc)) from exc
    if not frames:
        raise PolarError(f"No cells of {image} were tested.")
    return pd.concat(frames)


def _compute(work, eff, image, marker, source=None, target=None) -> tuple[dict, dict]:
    """`(meta, arrays)` of one pair on one image: the rows that carry a cleaned vector (`rows`; in `source`,
    a cell type of the run's cell labels, when given), each one's vector (`u`, `v`), its measured strength, its
    cosine to the neighbors that carry `target` (`cos`, NaN where the cell was not scored) and the distance to
    the nearest of them, and the rows that carry `target`. `target` None: the feature the marker was tested
    toward with the smallest p-value. Before the test (an older step that only measured): every measured cell,
    its vector with the image's median removed, and no target."""
    from plexora.plugins.scimap.server import embedding, pairs

    params = step_params(work, eff)
    if params["markers"] and str(marker) not in params["markers"]:
        raise PolarError(f"{marker} is not one of the markers this step measured.")
    x_all, y_all, s_all = vectors(work, params["values"], marker)
    n = int(x_all.size)
    image_rows = pairs._image_rows(work, image)  # noqa: SLF001
    measured_all = np.isfinite(x_all) & np.isfinite(y_all)
    cats = []
    if params["tested"]:
        if source not in (None, "") and str(source) not in params["groups"]:
            raise PolarError(f"{source} is not one of the cell types this step tested.")
        toward = str(target) if target else best_toward(work, eff, marker)
        if toward is None or toward not in params["features"]:
            raise PolarError(f"{target} is not something this step tested toward." if target else
                             "This step tested nothing toward which to draw this marker.")
        target = toward
        frame = _scored(work, params, image, marker, toward, source or None)
        frame_rows = frame["row"].to_numpy(np.int64)
        drawn = np.isfinite(frame["u"].to_numpy()) & np.isfinite(frame["v"].to_numpy())
        if source and "group" in frame.columns:
            drawn &= frame["group"].to_numpy(str) == str(source)
        rows = frame_rows[drawn]
        u = frame["u"].to_numpy(np.float64)[drawn]
        v = frame["v"].to_numpy(np.float64)[drawn]
        score = frame["score"].to_numpy(np.float64)[drawn]
        cos = np.where(np.isfinite(score), frame["cos"].to_numpy(np.float64)[drawn], np.nan)
        dist = frame["distance"].to_numpy(np.float64)[drawn]
        carries = frame["carriesY"].to_numpy(bool) & ~frame["carriesX"].to_numpy(bool)
        targets = frame_rows[carries]
        if params["column"]:
            try:
                cats, _codes = embedding.categorical_codes(work["path"], params["column"])
            except KeyError:
                cats = []
        medians = []
    else:
        u_all = np.full(n, np.nan)
        v_all = np.full(n, np.nan)
        medians = []
        # The image's median direction removed, each image (or tissue piece) on its own.
        for group_rows in pairs._group_rows(work, params["group"], image_rows):  # noqa: SLF001
            m = group_rows[measured_all[group_rows]]
            if not m.size:
                continue
            mx, my = float(np.median(x_all[m])), float(np.median(y_all[m]))
            u_all[m] = x_all[m] - mx
            v_all[m] = y_all[m] - my
            medians.append([mx, my, int(m.size)])
        rows = image_rows[measured_all[image_rows]]
        u, v = u_all[rows], v_all[rows]
        score = cos = dist = np.full(rows.size, np.nan)
        targets = np.zeros(0, dtype=np.int64)
    lengths = np.hypot(u, v)
    typical = float(np.nanpercentile(lengths, 90)) if rows.size and np.isfinite(lengths).any() else 1.0
    typical = typical if typical > 0 else 1.0
    strength = s_all[rows]
    finite = strength[np.isfinite(strength)]
    strong = float(np.percentile(finite, 99)) if finite.size else 1.0
    strong = strong if strong > 0 else 1.0
    scored = np.isfinite(score)
    meta = {"tool": "polarization", "marker": str(marker), "image": str(image), "from": source or None,
            "to": target or None, "tested": params["tested"], "column": params["column"], "categories": cats,
            "markers": params["markers"], "features": params["features"], "groups": params["groups"],
            "toward_column": params["toward_column"], "group_column": params["group_column"],
            "typical": typical, "length_max": LENGTH_SPAN * typical, "strength_max": strong, "reach": None,
            "coords": params["coords"], "direction": params["direction"],
            **pairs.unit_words(work, {"coords": params["coords"]}),
            "n_sources": int(rows.size), "n_targets": int(targets.size), "n_in_reach": int(scored.sum()),
            "n_toward": int((score[scored] > 0).sum()),
            "mean_cos": float(np.nanmean(cos)) if np.isfinite(cos).any() else None,
            "mean_score": float(score[scored].mean()) if scored.any() else None,
            "medians": medians, "n_measured": int(measured_all[image_rows].sum()), "n_cells": int(image_rows.size)}
    return meta, {"rows": rows, "u": u, "v": v, "strength": strength, "cos": cos, "score": score,
                  "dist": dist, "targets": targets}


def pack(meta, arrays) -> tuple[dict, list]:
    """The compact form the page reads: rows as uint32, four bytes per cell (angle over the full turn in the
    image frame, y down; length and strength over `length_max` and `strength_max`; the cosine toward the
    nearest target over -1..1, NO_TARGET without one), and the target rows. Rows go in Morton order, so the
    cells of one part of the tissue sit together for the page's binning and hover index."""
    rows = arrays["rows"]
    m = int(rows.size)
    pol = np.zeros((m, 4), dtype=np.uint8)
    if m:
        u, v = arrays["u"], arrays["v"]
        angle = np.mod(np.arctan2(v, u), 2 * np.pi)
        pol[:, ANGLE] = np.round(angle / (2 * np.pi) * 256).astype(np.int64) & 255
        pol[:, LENGTH] = np.clip(np.round(np.hypot(u, v) / meta["length_max"] * 255), 0, 255)
        s = np.nan_to_num(arrays["strength"], nan=0.0)
        pol[:, STRENGTH] = np.clip(np.round(s / meta["strength_max"] * 255), 0, 255)
        cos = arrays["cos"]
        toward = np.full(m, NO_TARGET, dtype=np.uint8)
        ok = np.isfinite(cos)
        toward[ok] = np.clip(np.round((cos[ok] + 1) / 2 * 254), 0, 254).astype(np.uint8)
        pol[:, TOWARD] = toward
    order = _morton(arrays.get("xy")) if arrays.get("xy") is not None else np.arange(m)
    return meta, [("rows", rows[order].astype(np.uint32)), ("pol", pol[order].reshape(-1)),
                  ("targets", arrays["targets"].astype(np.uint32))]


def _morton(xy) -> np.ndarray:
    """The order of points along a Z curve over their bounding box (16 bits a side)."""
    if xy is None or not len(xy):
        return np.zeros(0, dtype=np.int64)
    lo = np.nanmin(xy, axis=0)
    span = np.maximum(np.nanmax(xy, axis=0) - lo, 1e-9)
    q = np.clip(np.nan_to_num((xy - lo) / span) * 65535, 0, 65535).astype(np.uint64)

    def spread(a):
        a = (a | (a << np.uint64(8))) & np.uint64(0x00FF00FF)
        a = (a | (a << np.uint64(4))) & np.uint64(0x0F0F0F0F)
        a = (a | (a << np.uint64(2))) & np.uint64(0x33333333)
        return (a | (a << np.uint64(1))) & np.uint64(0x55555555)

    return np.argsort(spread(q[:, 0]) | (spread(q[:, 1]) << np.uint64(1)), kind="stable")


def polar(work, eff, image, marker, source=None, target=None, px=1.0) -> tuple[dict, list]:  # noqa: PLR0913
    """`(meta, named arrays)` for `polar.bin`; with Point toward Where they touch, also the contact arcs
    (`arcs`). `px`: drawn units per image pixel (the pixel size when the page draws in µm)."""
    meta, arrays = compute(work, eff, image, marker, source, target)
    arrays["xy"] = pairs_drawn(work, arrays["rows"])
    meta = {**meta, "spacing": spacing(arrays["xy"])}
    meta, packed = pack(meta, arrays)
    if meta.get("tested") and meta.get("direction") == "contact":
        arc_meta, arc_arrays = arcs(work, eff, image, marker, source, target, px)
        meta = {**meta, **arc_meta}
        packed += arc_arrays
    return meta, packed


def arc_chord(length, dx, dy):
    """A stretch of outline as an arc of a circle about the cell's centroid: from its length `length` and the mean
    of its pixels `(dx, dy)` (from the centroid), the arc's middle on the outline `(mx, my)` and its chord. For an
    arc of radius R and half-angle t, the mean of its points lies at R sin(t) / t and its length is 2 R t, so the
    ratio of the two, sin(t) / (2 t^2), gives t (it falls from infinity to 0 over 0 < t <= pi)."""
    length = np.asarray(length, dtype=np.float64)
    d = np.hypot(dx, dy)
    ratio = np.divide(d, length, out=np.zeros_like(d), where=length > 0)
    lo, hi = np.full(d.shape, 1e-6), np.full(d.shape, np.pi)
    for _ in range(48):  # bisection, to well under a thousandth of a radian
        t = (lo + hi) / 2
        above = np.sin(t) / (2 * t * t) > ratio
        lo, hi = np.where(above, t, lo), np.where(above, hi, t)
    t = (lo + hi) / 2
    radius = length / (2 * t)
    unit_x = np.divide(dx, d, out=np.zeros_like(d), where=d > 0)
    unit_y = np.divide(dy, d, out=np.zeros_like(d), where=d > 0)
    return unit_x * radius, unit_y * radius, 2 * radius * np.sin(t)


#: The border value at either end of the Contacts layer's colour scale (log2: brighter or dimmer on that side).
ARC_SPAN = 1.0


def arcs(work, eff, image, marker, source=None, target=None, px=1.0) -> tuple[dict, list]:
    """The Contacts layer: for each source cell with a vector, each stretch of its outline that touches a target
    cell, as SCIMAP Pro stored it (`obsp[values + "_interface::" + marker]`: log2 of the marker on that stretch
    against the rest of the cell's outline band, spill removed). One bar per stretch: its centre (the arc's, from
    the cell's centroid), its angle along the border, its length, and the value over -ARC_SPAN..ARC_SPAN (255:
    not measured on that side). Positions in drawn units.

    SCIMAP Pro keeps a stretch's length and the mean of its pixels, which lies inside the cell when the border
    curves around it (`arc_chord`): the bar is the chord of that arc, at the arc's middle on the outline."""
    import h5py
    from anndata.io import read_elem

    from plexora.plugins.scimap.server import pairs

    meta, arrays = compute(work, eff, image, marker, source, target)
    params = step_params(work, eff)
    length, dx, dy = contacts(work)
    key = f"{params['values']}_interface::{marker}"
    with h5py.File(str(work["path"]), "r") as f:
        if key not in f.get("obsp", {}):
            raise PolarError(f"The step stored no contact values for {marker}; run it again.")
        value = read_elem(f["obsp"][key]).tocsr()
    rows = arrays["rows"]
    n = int(length.shape[0])
    is_target = np.zeros(n, dtype=bool)
    is_target[arrays["targets"]] = True
    is_source = np.zeros(n, dtype=bool)
    is_source[rows] = True
    # Read from the stored pattern, which the four matrices share (SCIMAP Pro writes them together): scipy's
    # slicing may drop a stored 0, and a 0 here is a measured value (sp._polarization.localPairs).
    for m in (dx, dy, value):
        if m.nnz != length.nnz or not np.array_equal(m.indptr, length.indptr):
            raise PolarError("The contact values do not line up with the contact graph; run the step again.")
    r_all = np.repeat(np.arange(n), np.diff(length.indptr))
    c_all = np.asarray(length.indices, dtype=np.int64)
    keep = is_source[r_all] & is_target[c_all] & (np.asarray(length.data) > 0)
    r, c = r_all[keep], c_all[keep]
    w = np.asarray(length.data, dtype=np.float64)[keep]
    ox = np.asarray(dx.data, dtype=np.float64)[keep]
    oy = np.asarray(dy.data, dtype=np.float64)[keep]
    v = np.asarray(value.data, dtype=np.float64)[keep]
    drawn = pairs._drawn(work)[r]  # noqa: SLF001
    mx, my, bar = arc_chord(w, ox, oy)
    at = np.stack([drawn[:, 0] + mx * px, drawn[:, 1] + my * px], axis=1).astype(np.float32)
    longest = float(bar.max()) if bar.size and bar.max() > 0 else 1.0
    pol = np.zeros((r.size, 4), dtype=np.uint8)
    if r.size:
        along = np.mod(np.arctan2(oy, ox) + np.pi / 2, 2 * np.pi)
        pol[:, ANGLE] = np.round(along / (2 * np.pi) * 256).astype(np.int64) & 255
        pol[:, LENGTH] = np.clip(np.round(bar / longest * 255), 1, 255)
        pol[:, STRENGTH] = 255
        ok = np.isfinite(v)
        val = np.full(r.size, NO_TARGET, dtype=np.uint8)
        val[ok] = np.clip(np.round((np.clip(v[ok], -ARC_SPAN, ARC_SPAN) / ARC_SPAN + 1) / 2 * 254), 0, 254)
        pol[:, TOWARD] = val
    out = {"arc_max": longest * px, "arc_span": ARC_SPAN, "n_arcs": int(r.size),
           "n_arcs_measured": int(np.isfinite(v).sum())}
    return out, [("arc_at", at.reshape(-1)), ("arc_pol", pol.reshape(-1)), ("arc_rows", r.astype(np.uint32)),
                 ("arc_to", c.astype(np.uint32))]


#: At most this many cells ask for their nearest neighbor when the spacing is measured: the median settles long
#: before, and a tree over millions is the cost.
SPACING_SAMPLE = 100_000


def spacing(xy) -> float:
    """The median distance from a source cell to its nearest other source cell, in the drawn units: what one
    arrow per cell is spaced by, as SCIMAP Pro's `pl._vectors.spacing` measures it."""
    from scipy.spatial import cKDTree

    ok = np.isfinite(xy).all(axis=1)
    points = xy[ok]
    if len(points) < 2:
        return 1.0
    tree = cKDTree(points)
    ask = points
    if len(points) > SPACING_SAMPLE:
        ask = points[np.random.default_rng(0).choice(len(points), SPACING_SAMPLE, replace=False)]
    dist, _ = tree.query(ask, k=2, workers=-1)
    step = float(np.median(dist[:, 1]))
    return step if step > 0 else 1.0


def pairs_drawn(work, rows) -> np.ndarray:
    from plexora.plugins.scimap.server import pairs

    return pairs._drawn(work)[rows]  # noqa: SLF001


def cell(work, eff, image, marker, row, source=None, target=None) -> dict:
    """One cell's exact numbers, for the hover card: its cleaned vector, strength, its score and cosine toward
    the pair's carriers, and the distance to the nearest of them (None where the cell was not scored)."""
    meta, arrays = compute(work, eff, image, marker, source, target)
    where = np.flatnonzero(arrays["rows"] == int(row))
    if not where.size:
        return {"row": int(row), "measured": False, "marker": meta["marker"]}
    k = int(where[0])
    num = lambda a: (float(a[k]) if np.isfinite(a[k]) else None)  # noqa: E731
    u, v = float(arrays["u"][k]), float(arrays["v"][k])
    return {"row": int(row), "measured": True, "marker": meta["marker"], "u": u, "v": v,
            "length": math.hypot(u, v), "angle": math.degrees(math.atan2(v, u)),
            "strength": num(arrays["strength"]), "cos": num(arrays["cos"]), "score": num(arrays["score"]),
            "distance": num(arrays["dist"]), "direction": meta.get("direction"),
            "unit": meta.get("unit")}
