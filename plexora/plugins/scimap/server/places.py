"""The places in one image where two cell types meet, or one gathers along an edge, for the page's tissue map.

SCIMAP Pro laid the squares out, tested them and stored them (`sp.spatialCooccurrence(areaSize=)`,
`sp.boundaryAnalysis(stretch=)`); nothing is tested again here. The page gets the squares of the image on screen, a flag
per cell, and the shares in percent: this image's, and every image's for the list beside the map.
"""
from __future__ import annotations

import json

import numpy as np

from plexora.plugins.scimap.server import resultpairs, tissueshare

#: Flags, one byte per cell: of the first type, of the second, in the region the edge is of, inside a square found,
#: next to a cell of the other type (the step's own neighbor graph).
FROM, TO, REGION, FOUND, NEXT = 1, 2, 4, 8, 16
#: A square's state, as SCIMAP Pro numbers them: too few cells, as expected, found, found at 5% FDR.
READ, HERE = 1, 2
#: SCIMAP Pro's diverging colors (RdBu, reversed), 0.25 times expected to 4 times.
STOPS = ("#053061", "#2065ab", "#4393c3", "#90c4dd", "#d1e5f0", "#f7f6f6", "#fddbc7", "#f3a481", "#d6604d", "#b1182b",
         "#67001f")
SHARES = ("share", "expected", "beyond", "certain", "tested")


class PlacesError(ValueError):
    """The map cannot be drawn from this step (said to the person as it is)."""


def _column_of(path, key, rows, column):
    """`uns[key][rows, column]`, that column alone read from the file; None where the run stored no such table."""
    from plexora.plugins.scimap.server import results

    with results._open(path) as f:  # noqa: SLF001
        if key not in f["uns"]:
            return None
        held = f["uns"][key]
        return np.asarray(held[:, column], dtype=np.float32)[rows] if hasattr(held, "shape") else \
            np.asarray(results._read(f["uns"], key))[rows, column].astype(np.float32)  # noqa: SLF001


def _codes(path, column):
    from plexora.plugins.scimap.server import embedding

    names, codes = embedding.categorical_codes(path, column)
    return [str(n) for n in names], np.asarray(codes)


def held_in(work, step_image, image) -> list:
    """The step's own images that lie in `image`: the image itself, or its tissue pieces when the step ran by piece."""
    column = work.get("image_column") or "imageid"
    if step_image == column:
        return [str(image)]
    names, codes = _codes(work["path"], column)
    if str(image) not in names:
        return []
    pieces, of = _codes(work["path"], step_image)
    inside = of[codes == names.index(str(image))]
    return [pieces[k] for k in np.unique(inside) if k < len(pieces)]


def shares(work, eff, tool, key) -> dict:
    """`{image: {share, expected, beyond, certain, tested}}` in percent, None where too few cells could be read. An
    image in several tissue pieces is their mean, each weighing as much as its tissue."""
    import pandas as pd
    from plexora.plugins.scimap.server import results

    step, label = tissueshare.STEPS[tool], eff.get("label")
    frame = results._uns_frame(work["path"], f"{label}{step['part']}")  # noqa: SLF001
    a, _, b = str(key).partition(resultpairs.SEPARATOR)
    mine = frame[(frame["phenotype"].astype(str) == a) & (frame[step["second"]].astype(str) == b)]
    if not len(mine):
        raise PlacesError("This step did not look for that.")
    table = pd.DataFrame({name: mine[column].astype(float).to_numpy() for name, column in
                          zip(SHARES, (step["share"], "expected", "beyond", "significant", "tested"))},
                         index=mine["image"].astype(str).to_numpy())
    table.loc[table["beyond"].isna(), list(SHARES[:4])] = np.nan
    column = work.get("image_column") or "imageid"
    params = results._uns_dict(work["path"], f"{label}{step['part']}_params")  # noqa: SLF001
    if str(params.get("imageId") or column) != column:
        squares = results._uns_frame(work["path"], f"{label}{step['part']}_squares")  # noqa: SLF001
        weight = squares[step["of"]].astype(float).groupby(squares["image"].astype(str).to_numpy()).sum()
        names, codes = _codes(work["path"], column)
        pieces, of = _codes(work["path"], str(params["imageId"]))
        home = {}
        for k, name in enumerate(pieces):
            at = np.flatnonzero(of == k)
            if len(at) and codes[at[0]] < len(names):
                home[name] = names[codes[at[0]]]
        table = table[[name in home for name in table.index]]
        heavy = table.mul(weight.reindex(table.index), axis=0)
        by = [home[name] for name in table.index]
        total = table.notna().mul(weight.reindex(table.index), axis=0).groupby(by).sum()
        table = heavy.groupby(by).sum() / total.where(total > 0)
    return {str(image): {name: None if not np.isfinite(row[name]) else round(100 * float(row[name]), 3)
                         for name in SHARES} for image, row in table.iterrows()}


def near_other(work, eff, image, a, b, side, params, xy) -> dict:
    """The cells of two types with one of the other among their neighbors, by the graph the step counted in, and how
    many of each a shuffle gives (`a`, `b`: SCIMAP Pro's `sharesNear`, labels shuffled nearby as for the squares; None
    from one without it, or for two types held in place)."""
    from scipy import sparse
    from plexora.plugins.scimap.server import pairs
    from plexora.plugins.scimap.server.adapter import scimappro

    how = pairs.step_params(work, eff, "interaction")
    names, codes = _codes(work["path"], how["column"])
    codes = codes.astype(np.int64)
    codes[codes >= len(names)] = -1
    if a not in names or b not in names:
        raise pairs.PairError("The cell types have changed since this step ran.")
    one, two = names.index(a), names.index(b)
    src, dst = pairs.graph_edges(work, how, image)
    beside = ((codes[src] == one) & (codes[dst] == two)) | ((codes[src] == two) & (codes[dst] == one))
    out = {"rows": np.unique(src[beside]), "a": None, "b": None,
           "radius": how["radius"] if how["method"] == "radius" else None}
    scimappro()
    try:
        from scimappro.sp._interactionAreas import sharesNear
    except ImportError:  # a SCIMAP Pro before 2026-12-28
        return out
    fixed = str(params.get("fixed") or "").split(", ")
    held = np.array([name in fixed for name in names])
    total = np.zeros(2)
    place = np.full(len(codes), -1, dtype=np.int64)
    for rows in pairs._group_rows(work, how["group"], pairs._image_rows(work, image)):  # noqa: SLF001
        place[:] = -1
        place[rows] = np.arange(len(rows))
        mine = (place[src] >= 0) & (place[dst] >= 0)
        graph = sparse.csr_matrix((np.ones(int(mine.sum()), np.int8), (place[src[mine]], place[dst[mine]])),
                                  shape=(len(rows), len(rows)))
        _, by_a, _, by_b = sharesNear(graph, codes[rows], xy[rows], held, one, two, side)
        total += (by_a, by_b)
    out["a"], out["b"] = (round(float(v), 2) if np.isfinite(v) else None for v in total)
    return out


def _median(rows) -> dict:
    out = {}
    for name in SHARES:
        values = [r[name] for r in rows.values() if r[name] is not None]
        out[name] = round(float(np.median(values)), 3) if values else None
    return out


def places(work, eff, tool, image, key) -> tuple:
    """`(meta, arrays)` of one image: its squares' corners (as the page draws the cells), state, times expected and FDR,
    how much of the tissue or edge each holds, and a flag per cell of the data."""
    from plexora.plugins.scimap.server import pairs, results

    if tool not in tissueshare.STEPS:
        raise PlacesError("This step does not look for places in the tissue.")
    step, path = tissueshare.STEPS[tool], work["path"]
    label = f"{eff.get('label')}{step['part']}"
    params = results._uns_dict(path, f"{label}_params")  # noqa: SLF001
    order = params.get("pairs" if tool == "interaction" else "places")
    if not params or not order:
        raise PlacesError("This step did not look for places in the tissue. Run it again to see them.")
    order = json.loads(order) if isinstance(order, (str, bytes)) else [str(v) for v in order]
    if key not in order:
        raise PlacesError("This step did not look for that.")
    side = float(params["areaSize" if tool == "interaction" else "stretch"])
    column = str(params.get("imageId") or work.get("image_column") or "imageid")
    images = held_in(work, column, image)
    squares = results._uns_frame(path, f"{label}_squares")  # noqa: SLF001
    whose = squares["image"].astype(str).to_numpy()
    here = np.flatnonzero(np.isin(whose, images))
    whose = whose[here]
    x, y = (squares[name].to_numpy(dtype=np.float64)[here] for name in ("x", "y"))
    at = order.index(key)
    state = _column_of(path, f"{label}_map", here, at)
    state = np.zeros(len(here), np.uint8) if state is None else np.nan_to_num(state).astype(np.uint8)
    times = _column_of(path, f"{label}_ratio", here, at)
    fdr = _column_of(path, f"{label}_fdr", here, at)
    blank = np.full(len(here), np.nan, np.float32)

    # The cells: which are of the types asked about, and which stand in a square found.
    kinds, codes = _codes(path, str(params["phenotype"]))
    a, _, b = key.partition(resultpairs.SEPARATOR)
    flag = np.zeros(len(codes), np.uint8)
    if a in kinds:
        flag[codes == kinds.index(a)] |= FROM
    if tool == "interaction" and b in kinds:
        flag[codes == kinds.index(b)] |= TO
    region, focus = params.get("region"), params.get("focus")
    if tool == "boundary" and region and focus:
        regions, inside = _codes(path, str(region))
        if str(focus) in regions:
            flag[inside == regions.index(str(focus))] |= REGION
    names, of = _codes(path, column)
    drawn = pairs._drawn(work)  # noqa: SLF001
    ran = [str(params.get("xCoordinate") or "X_centroid"), str(params.get("yCoordinate") or "Y_centroid")]
    ran = np.stack([np.asarray(results.obs_column(path, c), dtype=np.float64) for c in ran], axis=1)
    scale = 1.0
    shown = np.zeros(len(flag), bool)
    for name in images:
        rows, mine = np.flatnonzero(of == names.index(name)), np.flatnonzero(whose == name)
        rows = rows[np.isfinite(ran[rows]).all(axis=1) & np.isfinite(drawn[rows]).all(axis=1)]
        shown[rows] = True
        if not len(rows) or not len(mine):
            continue
        found = mine[state[mine] >= HERE]
        if len(found):
            origin = np.array([x[mine].min(), y[mine].min()])
            cell = np.floor((ran[rows] - origin) / side).astype(np.int64)
            held = np.rint((np.stack([x[found], y[found]], axis=1) - origin) / side).astype(np.int64)
            wide = int(max(cell[:, 0].max(), held[:, 0].max())) + 2
            inside = (cell >= 0).all(axis=1) & np.isin(cell[:, 0] + wide * cell[:, 1], held[:, 0] + wide * held[:, 1])
            flag[rows[inside]] |= FOUND
        # The step may have run on positions in µm, or lie at an offset: the squares follow the cells as drawn.
        low, high = ran[rows].min(axis=0), ran[rows].max(axis=0)
        span = np.where(high > low, high - low, 1.0)
        per = np.where(high > low, (drawn[rows].max(axis=0) - drawn[rows].min(axis=0)) / span, 1.0)
        scale = float(per.max())
        x[mine] = drawn[rows, 0].min() + (x[mine] - low[0]) * scale
        y[mine] = drawn[rows, 1].min() + (y[mine] - low[1]) * scale
    near = None
    if tool == "interaction":
        try:
            near = near_other(work, eff, image, a, b, side, params, ran)
            flag[near.pop("rows")] |= NEXT
        except pairs.PairError:
            near = None  # an older SCIMAP Pro cannot rebuild the graph: the squares alone
    flag[~shown] = 0

    by_image = shares(work, eff, tool, key)
    cells = {}
    for name, bit in (("a", FROM), ("b", TO)):
        of_type = (flag & bit) > 0
        cells[name] = {"n": int(of_type.sum()), "found": int((of_type & ((flag & FOUND) > 0)).sum()),
                       **({"next": int((of_type & ((flag & NEXT) > 0)).sum()), "chance": near[name]} if near else {})}
    meta = {"tool": tool, "key": key, "a": a, "b": b, "of": step["of"], "image": str(image), "side": side * scale,
            "column": str(params["phenotype"]), "focus": str(focus) if focus else None, "stops": list(STOPS),
            "has_fdr": fdr is not None, "radius": near["radius"] if near else None, "cells": cells, "by_image": by_image,
            "typical": _median(by_image) if len(by_image) > 1 else None,
            "n_images": sum(1 for r in by_image.values() if r["beyond"] is not None),
            **pairs.unit_words(work, {"coords": [work.get("x_column") or "X_centroid"]})}
    weight = squares[step["of"]].to_numpy(dtype=np.float32)[here]
    return meta, [("x", x.astype(np.float32)), ("y", y.astype(np.float32)), ("state", state),
                  ("times", blank if times is None else times), ("fdr", blank if fdr is None else fdr),
                  ("weight", weight), ("flag", flag)]
