"""One pair of cell types on the tissue, as the step that scored it saw them.

Cell-cell interaction (`sp.spatialCooccurrence`) counts the edges of a neighbor graph; Spatial distance
(`sp.spatialDistance`) stores each cell's distance to the nearest cell of every type. A map of one pair has to
show exactly those numbers, so nothing here is a second calculation with its own rules:

* **Edges** are rebuilt with SCIMAP Pro's own graph builder (`neighbourGraph`) from what the step recorded
  (`uns[<label>_params]`, else the call's kwargs): the method, the radius or k (k counts the cell itself, as
  scored), the longest edge, the coordinate columns the step ran on (µm columns too) and the column it grouped
  images by (a tissue piece's `section`, never a line across two pieces). A kNN graph is directed: A -> B is
  each A cell's neighbors that are B, not the reverse. The count of edges is the `observed` the step stored.
* **Distances** are read from what the step stored (`uns[<label>]`, one row per cell). Only the line from a cell
  to its nearest cell of a type is found again, with the step's rule: the nearest hit, or the next one when the
  nearest is the cell itself (at distance 0).

What travels to the page is one small number per cell (a flag, a partner count, a distance), so a map of a
million cells is coloured from a few megabytes; lines are sent capped, and for the box on screen when there are
more (`box`).
"""

from __future__ import annotations

import threading

import numpy as np

#: Most lines one answer carries (the page never draws more than this on one screen).
MAX_LINES = 400_000

#: Flags, one byte per cell.
FROM, TO, FROM_WITH, TO_WITH = 1, 2, 4, 8

MISSING = 0xFFFF

_lock = threading.Lock()
_graphs: dict = {}
_frames: dict = {}


class PairError(ValueError):
    """The pair cannot be drawn from this step (said to the person as it is)."""


# -- what the step ran with ------------------------------------------------------------------------------------


def step_params(work, eff, tool) -> dict:
    """What the step scored with: its column, coordinates, image grouping and graph (interaction)."""
    from plexora.plugins.scimap.server import results

    kwargs = dict(eff.get("kwargs") or {})
    label = eff.get("label") or kwargs.get("label")
    if not label:
        raise PairError("This step has no stored result to draw.")
    path = work["path"]
    params = results._uns_dict(path, f"{label}_params")  # noqa: SLF001
    column = params.get("phenotype") or (eff.get("inputs") or {}).get("source") or kwargs.get("phenotype")
    coords = [kwargs.get("xCoordinate") or "X_centroid", kwargs.get("yCoordinate") or "Y_centroid"]
    if kwargs.get("zCoordinate"):
        coords.append(kwargs["zCoordinate"])
    out = {"tool": tool, "label": str(label), "column": str(column or ""),
           "group": str(params.get("imageId") or kwargs.get("imageId") or work.get("image_column") or "imageid"),
           "coords": coords}
    if tool == "interaction":
        method = str(params.get("graphMethod") or kwargs.get("graphMethod") or kwargs.get("method") or "radius")
        radius = params.get("radius", kwargs.get("radius", 30))
        knn = params.get("knn", kwargs.get("knn", 10))
        longest = params.get("maxDistance", kwargs.get("maxDistance"))
        longest = None if longest in (None, "") or float(longest) < 0 else float(longest)
        out.update(method=method, radius=float(radius) if radius is not None else None,
                   knn=int(knn) if knn is not None else None, max_distance=longest)
    if not out["column"]:
        raise PairError("This step does not say which column of cell types it scored.")
    return out


def unit_words(work, params) -> dict:
    """The coordinates' unit and, for pixels of one known size, micrometres per unit."""
    from plexora.plugins.scimap.server import embedding, units

    on_um = params["coords"][0] == units.X_UM or work.get("coordinate_unit") == "um"
    scale = 1.0 if on_um else _positive(embedding.scale_of(work)["microns_per_unit"])
    return {"unit": "µm" if on_um else "px", "um_per_unit": scale}


def _positive(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 and v == v else None


# -- rows, groups, coordinates --------------------------------------------------------------------------------


def _image_rows(work, image) -> np.ndarray:
    from plexora.plugins.scimap.server import embedding

    column = work.get("image_column") or "imageid"
    names, codes = embedding.categorical_codes(work["path"], column)
    if str(image) not in names:
        raise KeyError(image)
    return np.flatnonzero(codes == names.index(str(image)))


def _group_rows(work, group, rows) -> list[np.ndarray]:
    """`rows` split by the column the step grouped images by (the image itself, or a tissue piece)."""
    from plexora.plugins.scimap.server import embedding

    if group == (work.get("image_column") or "imageid"):
        return [rows]
    try:
        _names, codes = embedding.categorical_codes(work["path"], group)
    except KeyError:
        return [rows]
    sub = codes[rows]
    return [rows[sub == k] for k in np.unique(sub) if k != MISSING]


def _coords(work, columns, rows) -> np.ndarray:
    from plexora.plugins.scimap.server import results

    return np.stack([np.asarray(results.obs_column(work["path"], c), dtype=np.float64)[rows] for c in columns],
                    axis=1)


def _drawn(work) -> np.ndarray:
    """Every cell's position as the page draws it (the working file's x and y), `(n, 2)`."""
    from plexora.plugins.scimap.server import results

    path = work["path"]
    return np.stack([np.asarray(results.obs_column(path, work.get("x_column") or "X_centroid"), dtype=np.float64),
                     np.asarray(results.obs_column(path, work.get("y_column") or "Y_centroid"), dtype=np.float64)],
                    axis=1)


def _remember(cache, key, make, most=4):
    with _lock:
        hit = cache.get(key)
    if hit is not None:
        return hit
    made = make()
    with _lock:
        if len(cache) >= most:
            cache.pop(next(iter(cache)))
        cache[key] = made
    return made


# -- the scored graph --------------------------------------------------------------------------------------


def graph_edges(work, params, image) -> tuple[np.ndarray, np.ndarray]:
    """The step's directed edges among one image's cells, `(source rows, neighbor rows)` in working-file rows."""
    key = (str(work["path"]), work.get("mtime"), str(image), params["method"], params["radius"], params["knn"],
           params["max_distance"], tuple(params["coords"]), params["group"])
    return _remember(_graphs, key, lambda: _build_edges(work, params, image))


def _build_edges(work, params, image):
    from plexora.plugins.scimap.server.adapter import scimappro

    scimappro()
    try:
        from scimappro._spatial import neighbourGraph
    except ImportError as exc:  # pragma: no cover - an old SCIMAP Pro
        raise PairError("This SCIMAP Pro cannot rebuild the neighbor graph; update it.") from exc
    src, dst = [], []
    for rows in _group_rows(work, params["group"], _image_rows(work, image)):
        xyz = _coords(work, params["coords"], rows)
        placed = np.isfinite(xyz).all(axis=1)
        rows, xyz = rows[placed], xyz[placed]
        if len(rows) < 2:
            continue
        kw = {"method": params["method"]}
        if params["method"] == "radius":
            kw["radius"] = params["radius"]
        elif params["method"] == "knn":
            kw["knn"] = params["knn"]
        if params["max_distance"] is not None and params["method"] != "radius":
            kw["maxDistance"] = params["max_distance"]
        graph = neighbourGraph(xyz, **kw).tocoo()
        keep = graph.row != graph.col
        src.append(rows[graph.row[keep]])
        dst.append(rows[graph.col[keep]])
    if not src:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    return np.concatenate(src).astype(np.int64), np.concatenate(dst).astype(np.int64)


# -- one pair ---------------------------------------------------------------------------------------------


def _codes(work, column):
    from plexora.plugins.scimap.server import embedding

    try:
        return embedding.categorical_codes(work["path"], column)
    except KeyError as exc:
        raise PairError(f"The working file has no column {column}.") from exc


def _code_of(cats, name, side):
    if name in (None, ""):
        return None
    if str(name) not in cats:
        raise PairError(f"{name} is not one of the cell types this step scored ({side}).")
    return cats.index(str(name))


def interaction(work, eff, image, source=None, target=None, *, box=None, lines=True):
    """`(meta, arrays)` for one pair of an interaction step on one image. `source` / `target` None: every type."""
    params = step_params(work, eff, "interaction")
    cats, codes = _codes(work, params["column"])
    a, b = _code_of(cats, source, "From"), _code_of(cats, target, "To")
    n = int(codes.size)
    rows = _image_rows(work, image)
    labelled = np.zeros(n, dtype=bool)
    labelled[rows] = codes[rows] != MISSING
    flag = np.zeros(n, dtype=np.uint8)
    flag[labelled & ((codes == a) if a is not None else True)] |= FROM
    flag[labelled & ((codes == b) if b is not None else True)] |= TO
    count = np.zeros(n, dtype=np.uint16)
    meta = {"tool": "interaction", "image": str(image), "from": source or None, "to": target or None,
            "method": params["method"], "radius": params["radius"],
            "knn": params["knn"] if params["method"] == "knn" else None,
            "directed": params["method"] == "knn", "coords": params["coords"], "group": params["group"],
            **unit_words(work, params), "column": params["column"], "categories": cats}
    pairs = np.zeros(0, dtype=np.int32)
    if a is None and b is None:
        # Every type on both sides: the cell types themselves; nothing to join.
        meta.update(observed=None, lines=0, cut=False)
        return meta, {"flag": flag, "count": count, "pairs": pairs}
    src, dst = graph_edges(work, params, image)
    keep = labelled[src] & labelled[dst]
    if a is not None:
        keep &= codes[src] == a
    if b is not None:
        keep &= codes[dst] == b
    s, d = src[keep], dst[keep]
    np.minimum(np.bincount(s, minlength=n), 65535, out=count, casting="unsafe")
    flag[(count > 0)] |= FROM_WITH
    hit = np.zeros(n, dtype=bool)
    hit[d] = True
    flag[hit] |= TO_WITH
    one_side = a if b is None else b if a is None else None
    partners = None
    if (a is None) != (b is None):
        # One type against every type: how many cells of each type are its partners.
        ends = np.unique(d if a is not None else s)
        partners = np.bincount(codes[ends][codes[ends] != MISSING], minlength=len(cats)).tolist()
    meta.update(observed=int(len(s)),
                n_from=int(((flag & FROM) > 0).sum()), n_from_with=int(((flag & FROM_WITH) > 0).sum()),
                n_to=int(((flag & TO) > 0).sum()), n_to_with=int(((flag & TO_WITH) > 0).sum()),
                partners=partners, one=cats[one_side] if one_side is not None else None)
    if lines:
        lo, hi = np.minimum(s, d), np.maximum(s, d)
        uniq = np.unique(lo * np.int64(n) + hi)
        lo, hi = (uniq // n).astype(np.int64), (uniq % n).astype(np.int64)
        meta["lines"] = int(len(lo))
        pairs, meta["cut"], meta["in_box"] = _capped(work, lo, hi, box)
    return meta, {"flag": flag, "count": count, "pairs": pairs}


def _capped(work, i, j, box):
    """Row pairs as int32 [2n], the ones touching `box` (x0, y0, x1, y1 in drawn coordinates) when given, at most
    MAX_LINES (the shortest first) and whether some were left out."""
    if not len(i):
        return np.zeros(0, dtype=np.int32), False, 0
    xy = _drawn(work)
    if box is not None:
        x0, y0, x1, y1 = box
        inside = lambda r: (xy[r, 0] >= x0) & (xy[r, 0] <= x1) & (xy[r, 1] >= y0) & (xy[r, 1] <= y1)  # noqa: E731
        keep = inside(i) | inside(j)
        i, j = i[keep], j[keep]
    cut = len(i) > MAX_LINES
    if cut:
        length = np.hypot(*(xy[i] - xy[j]).T)
        order = np.argsort(length, kind="stable")[:MAX_LINES]
        i, j = i[order], j[order]
    out = np.empty(2 * len(i), dtype=np.int32)
    out[0::2], out[1::2] = i, j
    return out, bool(cut), int(len(i))


def stored_distances(work, label) -> tuple[list, np.ndarray]:
    """The step's stored table, `(type names, float32 [n cells, n types])`."""
    from plexora.plugins.scimap.server import results

    def read():
        frame = results._uns_frame(work["path"], label)  # noqa: SLF001
        return [str(c) for c in frame.columns], np.asarray(frame.to_numpy(dtype=np.float64), dtype=np.float32)

    try:
        return _remember(_frames, (str(work["path"]), work.get("mtime"), label), read, most=2)
    except KeyError as exc:
        raise PairError("This step's distances are not stored in the working file.") from exc


def distance(work, eff, image, source=None, target=None, *, box=None, lines=False):
    """`(meta, arrays)` for one pair of a distance step on one image: each From cell's stored distance to the
    nearest To cell (`value`), or with no To, the type nearest to it (`near`) and that distance."""
    params = step_params(work, eff, "distance")
    cats, codes = _codes(work, params["column"])
    a, b = _code_of(cats, source, "From"), _code_of(cats, target, "To")
    names, table = stored_distances(work, params["label"])
    n = int(codes.size)
    if table.shape[0] != n:
        raise PairError("The stored distances do not have one row per cell; run the step again.")
    rows = _image_rows(work, image)
    labelled = np.zeros(n, dtype=bool)
    labelled[rows] = codes[rows] != MISSING
    flag = np.zeros(n, dtype=np.uint8)
    flag[labelled & ((codes == a) if a is not None else True)] |= FROM
    if b is not None:
        flag[labelled & (codes == b)] |= TO
    value = np.full(n, np.nan, dtype=np.float32)
    near = np.full(n, MISSING, dtype=np.uint16)
    measured = (flag & FROM) > 0
    meta = {"tool": "distance", "image": str(image), "from": source or None, "to": target or None,
            "coords": params["coords"], "group": params["group"], **unit_words(work, params), "column": params["column"], "categories": cats,
            "lines": 0, "cut": False}
    column_of = {name: k for k, name in enumerate(names)}
    if b is not None:
        if cats[b] not in column_of:
            raise PairError(f"The step measured no distance to {cats[b]}.")
        value[measured] = table[measured, column_of[cats[b]]]
    elif a is not None:
        # From one type to every other: the nearest other type, and how far it is. Its own type is left out: a
        # cell's nearest cell is almost always one of its own kind.
        others = [k for k, name in enumerate(cats) if k != a and name in column_of]
        if others:
            sub = table[np.ix_(np.flatnonzero(measured), [column_of[cats[k]] for k in others])]
            filled = np.where(np.isfinite(sub), sub, np.inf)
            pick = np.argmin(filled, axis=1)
            best = filled[np.arange(len(pick)), pick]
            ok = np.isfinite(best)
            idx = np.flatnonzero(measured)
            near[idx[ok]] = np.asarray(others, dtype=np.uint16)[pick[ok]]
            value[idx[ok]] = best[ok]
            meta["shares"] = np.bincount(near[idx[ok]], minlength=len(cats)).tolist()
    finite = value[np.isfinite(value)]
    meta.update(n=int(measured.sum()), measured=int(finite.size),
                median=float(np.median(finite)) if finite.size else None,
                range=[float(np.percentile(finite, 1)), float(np.percentile(finite, 99))] if finite.size else None)
    pairs = np.zeros(0, dtype=np.int32)
    if lines and (b is not None or a is not None):
        i, j = nearest_rows(work, params, image, codes, measured, b, near)
        meta["lines"] = int(len(i))
        pairs, meta["cut"], meta["in_box"] = _capped(work, i, j, box)
    return meta, {"flag": flag, "value": value, "near": near, "pairs": pairs}


def near_count(meta, arrays, near) -> np.ndarray:
    """A distance pair's density counts (owner, 2026-12-22): 1 for each From cell whose nearest To is at most
    `near` away, else 0. `near` is in µm when the distances can be read in µm (`um_per_unit`), else in their own
    unit (pixels of unknown size). scimapEmbed.js `nearCounts` is the same rule."""
    per = _positive(meta.get("um_per_unit"))
    cut = float(near) / per if per else float(near)
    value = arrays["value"]
    with np.errstate(invalid="ignore"):
        hit = ((arrays["flag"] & FROM) > 0) & np.isfinite(value) & (value <= cut)
    return hit.astype(np.uint16)


def nearest_rows(work, params, image, codes, measured, target, near):
    """Each measured cell's nearest target cell, by SCIMAP Pro's rule (`sp.spatialDistance`), per image group:
    `(cell rows, target rows)`. `target` None: each cell's own nearest type (`near`)."""
    from scipy.spatial import cKDTree

    src_out, dst_out = [], []
    for rows in _group_rows(work, params["group"], _image_rows(work, image)):
        xyz = _coords(work, params["coords"], rows)
        placed = np.isfinite(xyz).all(axis=1)
        kinds = [target] if target is not None else [int(k) for k in np.unique(near[rows[measured[rows]]])
                                                       if k != MISSING]
        for kind in kinds:
            pool = placed & (codes[rows] == kind)
            want = placed & measured[rows] & (True if target is not None else near[rows] == kind)
            if not pool.any() or not want.any():
                continue
            tree = cKDTree(xyz[pool])
            pool_rows = rows[pool]
            if pool.sum() == 1:
                hit = np.zeros(int(want.sum()), dtype=np.int64)
            else:
                dist, idx = tree.query(xyz[want], k=2)
                hit = np.where(dist[:, 0] == 0, idx[:, 1], idx[:, 0])
            src_out.append(rows[want])
            dst_out.append(pool_rows[hit])
    if not src_out:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    return np.concatenate(src_out).astype(np.int64), np.concatenate(dst_out).astype(np.int64)


def pair(work, eff, tool, image, source=None, target=None, *, box=None, lines=True):
    if tool == "interaction":
        return interaction(work, eff, image, source, target, box=box, lines=lines)
    if tool == "distance":
        return distance(work, eff, image, source, target, box=box, lines=lines)
    raise PairError("Only Cell-cell interaction and Spatial distance draw a pair.")


# -- the same pair for the image viewer (Cell Explorer's annotation) ---------------------------------------------


#: A pale tint, the cells of a pair's type without a partner: the type's colour this far toward white.
PALE = 0.62
#: Distance colour bins in the image viewer (a label column there, never a scale: the To cells keep their colour).
BINS = 8


def mix(hex_color, toward="#ffffff", t=PALE) -> str:
    a = [int(hex_color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    b = [int(toward.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


#: A distance colour over the image starts at the first stop at least this light (relative luminance), as the
#: notebook's map does (scimapEmbed.js LIFT_LUMINANCE): viridis's or magma's darkest stops are black on a dimmed
#: fluorescence image.
LIFT_LUMINANCE = 0.11


def _luminance(hex_color) -> float:
    n = int(str(hex_color).lstrip("#")[:6], 16)
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * lin(((n >> 16) & 255) / 255) + 0.7152 * lin(((n >> 8) & 255) / 255) + 0.0722 * lin((n & 255) / 255)


def evenly_lit(stops) -> bool:
    """A map at one lightness throughout (`nearness`: red near, blue far) has no dark start to cut: cutting it
    at LIFT_LUMINANCE dropped its red and purple and left only the far blue. scimapEmbed.js `evenlyLit`."""
    lum = [_luminance(s) for s in stops]
    return bool(lum) and min(lum) >= LIFT_LUMINANCE / 2 and max(lum) < 2 * min(lum)


def lighter_stops(stops) -> list:
    """A colour map's stops from the first one light enough to read over the image (at least three kept): the
    viewer always draws over it, so a record whose stops were sent dark (an older page) is lifted here too."""
    good = [s for s in stops or [] if isinstance(s, str) and len(s.lstrip("#")) == 6]
    if evenly_lit(good):
        from plexora.plugins.scimap.server.views import NEARNESS_LIT, NEARNESS_STOPS

        return list(NEARNESS_LIT) if [s.lower() for s in good] == list(NEARNESS_STOPS) else good
    k = 0
    while k < len(good) - 3 and _luminance(good[k]) < LIFT_LUMINANCE:
        k += 1
    return good[k:]


def _ramp(stops, t) -> str:
    """The colour at `t` (0..1) along a colour map's stops (hex)."""
    stops = [s for s in stops or [] if isinstance(s, str) and len(s.lstrip("#")) == 6] or ["#440154", "#21918c",
                                                                                          "#fde725"]
    if len(stops) == 1:
        return stops[0]
    at = min(max(float(t), 0.0), 1.0) * (len(stops) - 1)
    i = min(int(at), len(stops) - 2)
    return mix(stops[i], stops[i + 1], at - i)


def _number(v) -> str:
    a = abs(v)
    return f"{v:,.0f}" if a >= 100 else f"{v:.1f}".rstrip("0").rstrip(".") if a >= 1 else f"{v:.2g}"


def viewer_labels(meta, arrays, cats, codes, shown, colors, *, scale="linear", stops=None):
    """One pair as a label per cell, for the image viewer (Cell Explorer colours by labels), drawn as the
    notebook's map draws it (scimapEmbed.js `pairColors`).

    Interaction: a cell with a partner of the other side in its type's colour ("CD8 T cell, next to B cell"),
    one of a chosen type without one in a pale tint ("..., no B cell near"), every other cell Other. Distance to
    a type: each From cell by its stored distance, in `BINS` steps of the colour map along `scale`, the To cells
    in their colour. Distance to every type: each From cell by the type nearest to it.

    `codes`: each row's type (an index into `cats`); `shown`: the rows of the image(s) drawn. Returns `(labels,
    categories in order, {category: colour})`; a label is None for a cell not shown.
    """
    flag = arrays["flag"]
    n = flag.size
    a, b = meta.get("from"), meta.get("to")
    color_of = {c: colors[i] if i < len(colors) else "#8b93a6" for i, c in enumerate(cats)}
    out = np.full(n, None, dtype=object)
    order, palette = [], {}

    def put(mask, name, color):
        mask = mask & (out == None)  # noqa: E711
        if mask.any():
            out[mask] = name
            if name not in palette:
                order.append(name)
                palette[name] = color

    if meta.get("tool") == "interaction":
        full = (flag & (FROM_WITH | TO_WITH)) > 0
        for k, t in enumerate(cats):
            own = codes == k
            if not own.any():
                continue
            with_from = own & ((flag & FROM_WITH) > 0)
            with_to = own & ((flag & TO_WITH) > 0) & ~with_from
            put(with_from, f"{t}, next to {b if b != t else 'another ' + t}" if b else f"{t}, with neighbors",
                color_of[t])
            put(with_to, f"{t}, next to {a if a != t else 'another ' + t}" if a else f"{t}, with neighbors",
                color_of[t])
            pale_from = own & ~full & ((flag & FROM) > 0) & bool(a)
            pale_to = own & ~full & ((flag & TO) > 0) & bool(b)
            put(pale_from, f"{t}, no {b} near" if b else f"{t}, no neighbors", mix(color_of[t]))
            put(pale_to, f"{t}, no {a} near" if a else f"{t}, no neighbors", mix(color_of[t]))
    elif b:
        values = arrays["value"]
        lo, hi = (meta.get("range") or [0.0, 1.0])[:2]
        log = scale == "log"
        at = (lambda v: np.log1p(np.maximum(v, 0))) if log else (lambda v: v)
        a0, a1 = float(at(np.float64(lo))), float(at(np.float64(hi)))
        edges_t = np.linspace(a0, a1 if a1 > a0 else a0 + 1, BINS + 1)
        edges = np.expm1(edges_t) if log else edges_t
        unit = meta.get("unit") or ""
        measured = ((flag & FROM) > 0) & np.isfinite(values)
        where = np.clip(np.searchsorted(edges_t[1:-1], at(np.where(measured, values, lo)), side="right"), 0, BINS - 1)
        put(((flag & TO) > 0), f"{b}", color_of.get(b, "#2b324b"))
        lifted = lighter_stops(stops) or stops
        for k in range(BINS):
            if k == 0:
                words = f"under {_number(edges[1])} {unit}"
            elif k == BINS - 1:
                words = f"{_number(edges[k])} {unit} or more"
            else:
                words = f"{_number(edges[k])}–{_number(edges[k + 1])} {unit}"
            put(measured & (where == k), f"{a or 'Cells'} {words} from {b}", _ramp(lifted, (k + 0.5) / BINS))
    else:
        near = arrays.get("near")
        if near is not None:
            for k, t in enumerate(cats):
                put(((flag & FROM) > 0) & (near == k), f"{a}, nearest: {t}", color_of[t])
    from plexora.plugins.scimap.server.overlay import OTHER, OTHER_COLOR

    put(np.asarray(shown, dtype=bool), OTHER, OTHER_COLOR)
    return out, order, palette
