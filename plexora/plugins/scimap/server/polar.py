"""Cell polarization on the tissue, as the step measured and tested it.

The Cell polarization step measures, for each cell and marker, which way the marker's signal is gathered inside
the cell (`sm.im.polarization`, from the image and the cell mask), then tests whether one cell type's markers
point toward another (`sm.sp.spatialPolarization`). This module serves both ends of that:

* **Before the run**: which images can be measured (`masked_images`): each image value of the working file needs
  its project's image file and the cell mask whose labels are the table's `CellID`, aligned pixel for pixel.
* **After the run**: one marker's vectors on one image, for the map (`polar`), in SCIMAP Pro's own terms, so the
  map cannot contradict the downloaded figure or the statistic. An arrow is the cell's vector with the image's
  median direction removed (`pl.spatialPolarization`'s `_imageCells`, the test's first step); its colour is the
  cosine to the nearest target cell within reach (`_nearest`, SCIMAP Pro's nearest-target rule). That cosine is
  not the tested effect, which also removes what the neighborhood's geometry explains; the page says so.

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
    for value in [str(v) for v in (work or {}).get("images") or []]:
        project = images.project_of(document or {}, work or {}, value)
        if project is not None:
            project = images.source_of(document or {}, work or {}, project) or project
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
    """What the step measured and tested with: the vectors' label, the markers, and (when it tested) the cell
    type column, the tested sources and targets, the reach, the coordinates and the image grouping."""
    from plexora.plugins.scimap.server import results

    shown = eff.get("display") or {}
    kwargs = dict(eff.get("kwargs") or {})
    tested = eff.get("key") == "sp.spatialPolarization"
    label = eff.get("label") or kwargs.get("label")
    out = {"tested": tested, "label": str(label or ""), "values": str(shown.get("vectors") or kwargs.get("values")
                                                                        or label or "polarization"),
           "markers": [str(m) for m in shown.get("markers") or kwargs.get("markers") or []],
           "group": str(work.get("image_column") or "imageid"), "column": None, "sources": [], "targets": [],
           "reach": math.inf, "negative": True,
           "coords": [work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"]}
    if not tested:
        return out
    params = results._uns_dict(work["path"], f"{label}_params")  # noqa: SLF001
    out["column"] = str(params.get("phenotype") or kwargs.get("phenotype") or (eff.get("inputs") or {}).get("source")
                        or "")
    out["values"] = str(params.get("values") or kwargs.get("values") or out["values"])
    out["group"] = str(params.get("imageId") or kwargs.get("imageId") or out["group"])
    out["coords"] = [str(params.get("xCoordinate") or kwargs.get("xCoordinate") or out["coords"][0]),
                     str(params.get("yCoordinate") or kwargs.get("yCoordinate") or out["coords"][1])]
    reach = params.get("maxDistance", kwargs.get("maxDistance"))
    out["reach"] = float(reach) if reach not in (None, "") else math.inf
    out["negative"] = bool(params.get("targetNegative", kwargs.get("targetNegative", True)))
    try:
        frame = results._uns_frame(work["path"], label)  # noqa: SLF001
        out["sources"] = [str(s) for s in dict.fromkeys(frame["source"].astype(str))]
        out["targets"] = [str(t) for t in dict.fromkeys(frame["target"].astype(str))]
        out["markers"] = [str(m) for m in dict.fromkeys(frame["marker"].astype(str))] or out["markers"]
    except (KeyError, AttributeError, TypeError):
        pass
    if not out["column"]:
        raise PolarError("This step does not say which column of cell types it tested.")
    return out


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


# -- one marker on one image, as SCIMAP Pro draws it -----------------------------------------------------------


def _nearest(coords, is_target, src, vx, vy, reach):
    """SCIMAP Pro's rule: distance to the nearest target other than the cell itself, and the cosine of the
    angle between the cell's vector and the direction to it; NaN out of reach (pl.spatialPolarization)."""
    from plexora.plugins.scimap.server.adapter import scimappro

    scimappro()
    from scimappro.pl.spatialPolarization import _nearest as nearest

    dist, _angle, cos, _in_reach = nearest(coords, is_target, src, vx, vy, reach)
    return dist, cos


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


def _compute(work, eff, image, marker, source=None, target=None) -> tuple[dict, dict]:
    """`(meta, arrays)` of one marker on one image: the rows that carry a vector (`rows`), each one's vector with
    its image's median removed (`u`, `v`), its strength, its cosine to the nearest target within reach (`cos`,
    NaN without one) and the distance to it, and the target rows. `source` / `target` None: every type the step
    tested (or, before cell types, every measured cell and no target)."""
    from plexora.plugins.scimap.server import embedding, pairs

    params = step_params(work, eff)
    if params["markers"] and str(marker) not in params["markers"]:
        raise PolarError(f"{marker} is not one of the markers this step measured.")
    x_all, y_all, s_all = vectors(work, params["values"], marker)
    n = int(x_all.size)
    image_rows = pairs._image_rows(work, image)  # noqa: SLF001
    measured_all = np.isfinite(x_all) & np.isfinite(y_all)
    u = np.full(n, np.nan)
    v = np.full(n, np.nan)
    medians = []
    groups = pairs._group_rows(work, params["group"], image_rows)  # noqa: SLF001
    # The image's median direction removed, each image (or tissue piece) on its own, as the test does first.
    for rows in groups:
        m = rows[measured_all[rows]]
        if not m.size:
            continue
        mx, my = float(np.median(x_all[m])), float(np.median(y_all[m]))
        u[m] = x_all[m] - mx
        v[m] = y_all[m] - my
        medians.append([mx, my, int(m.size)])
    cats, codes = ([], None)
    cos_all = np.full(n, np.nan)
    dist_all = np.full(n, np.nan)
    is_source = np.zeros(n, dtype=bool)
    is_target = np.zeros(n, dtype=bool)
    if params["tested"]:
        try:
            cats, codes = embedding.categorical_codes(work["path"], params["column"])
        except KeyError as exc:
            raise PolarError(f"The working file has no column {params['column']}.") from exc
        for side, name in (("From", source), ("To", target)):
            if name not in (None, "") and str(name) not in cats:
                raise PolarError(f"{name} is not one of the cell types this step tested ({side}).")
        sources = [str(source)] if source else params["sources"]
        targets = [str(target)] if target else params["targets"]
        src_codes = [cats.index(s) for s in sources if s in cats]
        tgt_codes = [cats.index(t) for t in targets if t in cats]
        rows_mask = np.zeros(n, dtype=bool)
        rows_mask[image_rows] = True
        is_source = rows_mask & np.isin(codes, src_codes) & measured_all
        is_target = rows_mask & np.isin(codes, tgt_codes) & ~is_source
        if params["negative"]:
            is_target &= ~measured_all
        xy = pairs._coords(work, params["coords"], np.arange(n))  # noqa: SLF001
        for rows in groups:
            src = rows[is_source[rows]]
            if not src.size:
                continue
            local = np.full(n, -1, dtype=np.int64)
            local[rows] = np.arange(rows.size)
            dist, cos = _nearest(xy[rows], is_target[rows], local[src], u[rows], v[rows], params["reach"])
            cos_all[src] = cos
            dist_all[src] = dist
    else:
        is_source = np.zeros(n, dtype=bool)
        is_source[image_rows] = measured_all[image_rows]
    rows = np.flatnonzero(is_source)
    lengths = np.hypot(u[rows], v[rows])
    typical = float(np.nanpercentile(lengths, 90)) if rows.size else 1.0
    typical = typical if typical > 0 else 1.0
    strength = s_all[rows]
    finite = strength[np.isfinite(strength)]
    strong = float(np.percentile(finite, 99)) if finite.size else 1.0
    strong = strong if strong > 0 else 1.0
    cos = cos_all[rows]
    meta = {"tool": "polarization", "marker": str(marker), "image": str(image), "from": source or None,
            "to": target or None, "tested": params["tested"], "column": params["column"], "categories": cats,
            "markers": params["markers"], "typical": typical, "length_max": LENGTH_SPAN * typical,
            "strength_max": strong, "reach": None if math.isinf(params["reach"]) else params["reach"],
            "negative": params["negative"], "coords": params["coords"],
            **pairs.unit_words(work, {"coords": params["coords"]}),
            "n_sources": int(rows.size), "n_targets": int(is_target.sum()),
            "n_in_reach": int(np.isfinite(cos).sum()),
            "n_toward": int((cos > 0).sum()), "mean_cos": float(np.nanmean(cos)) if np.isfinite(cos).any() else None,
            "medians": medians, "n_measured": int(measured_all[image_rows].sum()), "n_cells": int(image_rows.size)}
    return meta, {"rows": rows, "u": u[rows], "v": v[rows], "strength": strength, "cos": cos,
                  "dist": dist_all[rows], "targets": np.flatnonzero(is_target)}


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


def polar(work, eff, image, marker, source=None, target=None) -> tuple[dict, list]:
    """`(meta, named arrays)` for `polar.bin`."""
    meta, arrays = compute(work, eff, image, marker, source, target)
    arrays["xy"] = pairs_drawn(work, arrays["rows"])
    meta = {**meta, "spacing": spacing(arrays["xy"])}
    return pack(meta, arrays)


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
    """One cell's exact numbers, for the hover card: its vector (median removed), strength, and the cosine
    and distance to its nearest target (None when out of reach or no pair)."""
    meta, arrays = compute(work, eff, image, marker, source, target)
    where = np.flatnonzero(arrays["rows"] == int(row))
    if not where.size:
        return {"row": int(row), "measured": False, "marker": meta["marker"]}
    k = int(where[0])
    num = lambda a: (float(a[k]) if np.isfinite(a[k]) else None)  # noqa: E731
    u, v = float(arrays["u"][k]), float(arrays["v"][k])
    return {"row": int(row), "measured": True, "marker": meta["marker"], "u": u, "v": v,
            "length": math.hypot(u, v), "angle": math.degrees(math.atan2(v, u)),
            "strength": num(arrays["strength"]), "cos": num(arrays["cos"]), "distance": num(arrays["dist"]),
            "unit": meta.get("unit")}
