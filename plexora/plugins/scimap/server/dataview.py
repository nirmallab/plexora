"""View data: the AnnData of a notebook's data object, as a structure to browse.

Read-only, through SCIMAP Pro (`io.describeData` for the structure, which
reads no data arrays; `io.readWindow` for a bounded window of one block),
with a handle per request. While a step writes the file the answer is
"busy", never a half-written read.

Plexora adds what only it knows: which step made each column, layer or
embedding, and which columns play a role (the image, the positions, the
cell id).
"""

from __future__ import annotations

from plexora.plugins.scimap.server.adapter import RunError, stream_mode

#: The most rows or columns one window returns.
MAX_ROWS = 500
MAX_COLS = 200


def _work(document, data_id):
    from plexora.plugins.scimap.server import notebooks

    work = notebooks.work_of(document, data_id)
    if not work.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first." if not data_id or data_id == "main"
                       else "This data's file is missing.")
    return work


def _sm():
    from plexora.plugins.scimap.server import install
    from plexora.plugins.scimap.server.adapter import scimappro

    if not (install.has_function("io.describeData") and install.has_function("io.readWindow")):
        raise RunError("not_available", "View data needs SCIMAP Pro 0.1.31 or newer (io.describeData).")
    return scimappro()


class _read:
    """A short wait for a run's write, then "busy"."""

    def __init__(self, path):
        from plexora.plugins.scimap.server import working

        self._inner = working.reading(path, timeout=2.0)

    def __enter__(self):
        try:
            self._inner.__enter__()
        except TimeoutError as exc:
            raise RunError("busy", "A step is writing this data; it opens again when the step finishes.") from exc
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)


def _made_by(document) -> dict:
    """`{"obs:col" | "layers:x" | "obsm:x" | ...: step name}` from the steps' runs."""
    from plexora.plugins.scimap.server import tools

    out = {}
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if run.get("status") != "done":
            continue
        name = tools.TOOLS.get(cell.get("tool"), {}).get("name", cell.get("tool"))
        eff = run.get("effective") or {}
        for spec in list(run.get("outputs") or []) + list(eff.get("writes_columns") or []):
            out.setdefault(str(spec), name)
        slot = "obs"
        if eff.get("label"):
            # The slot the result name lives in (an obs column, or an obsm key for Batch correction).
            slot = next((str(s).partition(":")[0] for s in run.get("outputs") or []
                         if str(s).partition(":")[2] == eff["label"]), "obs")
            out.setdefault(f"{slot}:{eff['label']}", name)
        for step in (eff.get("before") or []) + (eff.get("after") or []):
            for spec in step.get("writes") or []:
                out.setdefault(str(spec), name)
        # A rerun with other settings writes a new column and leaves the earlier one in the data
        # (`cell["names"]`): that one is still this step's, not something that came with the data.
        # A table result (`uns`, Hotspots) writes its per-cell columns as `<name>_<x>` in obs.
        for column in (cell.get("names") or {}).values():
            for where in ({slot, "obs"} if slot == "uns" else {slot}):
                out.setdefault(f"{where}:{column}", name)
    return out


def _made_by_prefix(made, block, name):
    """The step behind an obs column a step wrote beside its result (`<label>_<name>`: Hotspots' call per
    type, Check quality's per-check flags), by the longest result name it starts with; else None."""
    best = None
    for key, step in made.items():
        slot, _, label = key.partition(":")
        if slot == block and label and str(name).startswith(label + "_") and (best is None or len(label) > best[0]):
            best = (len(label), step)
    return best[1] if best else None


#: The most groups of a label column whose names the Overview draws in its strip.
STRIP = 24


def _roles(document, work) -> dict:
    """`{column: role}` on this data (`tools.column_roles`), `{}` when it cannot be told."""
    from plexora.plugins.scimap.server import tools

    try:
        # Under the file's lock: finding regions already in the file may open it.
        with _read(work["path"]):
            return dict(tools.column_roles(document, work))
    except Exception:  # noqa: BLE001 -- a role is a hint for the page, never a reason to refuse
        return {}


def structure(document, data_id=None) -> dict:
    work = _work(document, data_id)
    sm = _sm()
    with _read(work["path"]):
        found = sm.io.describeData(str(work["path"]), verbose=False, streamData=stream_mode())
    from plexora.plugins.scimap.server import regionstep

    hidden = regionstep.id_columns(document)
    if hidden and (found.get("obs") or {}).get("columns"):
        found["obs"]["columns"] = [c for c in found["obs"]["columns"] if c.get("name") not in hidden]
    made = _made_by(document)
    roles = {work.get("image_column"): "image", work.get("x_column"): "x", work.get("y_column"): "y",
             work.get("cell_column"): "cell id"}
    for block in ("obs", "var"):
        for column in (found.get(block) or {}).get("columns") or []:
            name = column.get("name")
            if block == "obs" and name in roles:
                column["role"] = roles[name]
            by = made.get(f"{block}:{name}") or (_made_by_prefix(made, block, name) if block == "obs" else None)
            if by:
                column["made_by"] = by
    for block in ("layers", "obsm", "obsp", "varm"):
        entries = found.get(block)
        items = entries.items() if isinstance(entries, dict) else ((e.get("name"), e) for e in entries or [])
        for name, entry in items:
            if isinstance(entry, dict) and f"{block}:{name}" in made:
                entry["made_by"] = made[f"{block}:{name}"]
    for entry in found.get("uns") or []:
        if isinstance(entry, dict) and f"uns:{entry.get('key')}" in made:
            entry["made_by"] = made[f"uns:{entry.get('key')}"]
    # uns as a tree keyed by name, the way the sheet walks it.
    if isinstance(found.get("uns"), list):
        found["uns"] = {"children": {str(e.get("key")): e for e in found["uns"] if isinstance(e, dict)}}
    return {"data_id": data_id or "main", "name": work.get("data_name") or "All cells", "structure": found,
            "roles": _roles(document, work), "image_counts": work.get("image_counts") or None,
            # This data's own label columns: a subset has columns All cells does not (its cell types).
            "labels": {c["name"]: {"kind": "category", "n": int(c.get("n") or len(c.get("categories") or [])),
                                   "categories": [str(v) for v in (c.get("categories") or [])[:STRIP]],
                                   "colors": {str(v): (c.get("colors") or {}).get(v) for v in (c.get("categories") or [])
                                              if (c.get("colors") or {}).get(v)}}
                       for c in work.get("columns") or [] if c.get("kind") == "category"}}


def window(document, data_id, block, *, start=0, stop=100, columns=None, search=None, sort=None,
           descending=False, path=None) -> dict:
    work = _work(document, data_id)
    sm = _sm()
    start = max(0, int(start or 0))
    stop = max(start, min(int(stop or start + 100), start + MAX_ROWS))
    if isinstance(columns, list):
        columns = [str(c) for c in columns][:MAX_COLS]
    elif isinstance(columns, dict):
        lo = max(0, int(columns.get("start") or 0))
        columns = (lo, min(int(columns.get("stop") or lo + 50), lo + MAX_COLS))
    with _read(work["path"]):
        out = sm.io.readWindow(str(work["path"]), str(block), rows=(start, stop), columns=columns,
                               search=(str(search) if search else None), sort=(str(sort) if sort else None),
                               descending=bool(descending), path=path, verbose=False,
                               streamData=stream_mode())
    if isinstance(out, dict) and "values" in out and "rows" not in out and block != "uns":
        out["rows"] = out["values"]  # rows x columns, as the table reads it
    return {"data_id": data_id or "main", "block": block, "window": out}


def column(document, data_id, name) -> dict:
    """Exact statistics of one obs column, on demand."""
    import numpy as np
    from scimappro._store import openTable

    work = _work(document, data_id)
    with _read(work["path"]):
        # Read only: opened to write, a look at a column moved the file's time on, and everything read since
        # (Abundance's counts, the maps) was read again.
        table = openTable(str(work["path"]), path="", writable=False)
        try:
            if not table.hasObs(name):
                raise RunError("invalid_input", f"The data has no column {name}.")
            values = np.asarray(table.obsValues(name))
        finally:
            table.close()
    if values.dtype.kind in "fiu":
        finite = values[np.isfinite(values)] if values.dtype.kind == "f" else values
        if not finite.size:
            return {"name": name, "kind": "number", "n": int(values.size), "missing": int(values.size)}
        counts, edges = np.histogram(finite, bins=30)
        return {"name": name, "kind": "number", "n": int(values.size), "missing": int(values.size - finite.size),
                "min": float(finite.min()), "max": float(finite.max()), "mean": float(finite.mean()),
                "median": float(np.median(finite)), "histogram": {"counts": counts.tolist(), "edges": edges.tolist()}}
    labels, counts = np.unique(values.astype(str), return_counts=True)
    order = np.argsort(-counts)[:50]
    return {"name": name, "kind": "category", "n": int(values.size), "groups": int(labels.size),
            "top": [{"value": str(labels[i]), "count": int(counts[i])} for i in order]}


# -- distributions ----------------------------------------------------------
#
# The Distributions tab: histograms, density, violin and box plots of a few
# markers or numeric columns, split by a label column. View only: values are
# read through the same cached readers the UMAP's colour-by and the Gate step
# use (embedding._numbers, embedding.categorical_codes), never written back,
# and no SCIMAP Pro function runs.

#: The most features and groups one request draws: more is unreadable on a page.
MAX_FEATURES = 8
#: Curves over each other: past this many none can be told apart.
MAX_GROUPS = 24
#: Boxes and violins stand side by side: every image of a large cohort, so the odd one is never the one left out.
MAX_SIDE = 400
#: The group-by value that splits the cells into the temporary selection and the rest.
SELECTION = "__selection__"
#: The histogram range: the middle 99% of values, so one bright cell does not
#: squeeze every other cell into the first bin.
CLIP = (0.5, 99.5)
#: The most values one density curve is computed from, and the sample budget
#: shared by all groups of one feature (many groups each take fewer, so 24
#: groups of a million cells still answer in about a second).
KDE_MAX = 50_000
KDE_BUDGET = 400_000
KDE_MIN = 10_000
#: ... and with more groups than curves are drawn for (one violin an image).
KDE_MIN_SIDE = 1_000


def _round(x):
    """Six significant digits: enough for any axis, a third of the JSON."""
    import math

    if x is None:
        return None
    x = float(x)
    return float(f"{x:.6g}") if math.isfinite(x) else None


def _rounds(values):
    return [_round(v) for v in values]


def _layers(work) -> list:
    layers = [str(v) for v in (work.get("layers") or ["X"]) if v not in (None, "", "None")]
    return layers if "X" in layers else layers + ["X"]


def _feature_kinds(work) -> tuple[list, list]:
    markers = [str(m) for m in work.get("markers") or []]
    numbers = [c["name"] for c in work.get("columns") or [] if c.get("kind") == "number"]
    return markers, numbers


def features(document, data_id=None) -> dict:
    """What the Distributions tab can draw for one data object, from the work
    record alone (no array is read)."""
    work = _work(document, data_id)
    markers, numbers = _feature_kinds(work)
    roles = _roles(document, work)
    image_column = work.get("image_column") or "imageid"
    roles[image_column] = "image"
    categories = [{"name": c["name"], "n": int(c.get("n") or len(c.get("categories") or [])),
                   "role": roles.get(c["name"])}
                  for c in work.get("columns") or [] if c.get("kind") == "category"]
    return {"data_id": data_id or "main", "markers": markers, "numbers": numbers, "categories": categories,
            "layers": _layers(work), "default_layer": "X", "x_logged": bool(work.get("x_logged")), "n_cells": int(work.get("n_cells") or 0)}


def _values(work, name, kind, layer):
    from plexora.plugins.scimap.server import embedding

    try:
        if kind == "marker":
            return embedding.marker_values(work, name, layer)
        return embedding._numbers(work, name, None)
    except (KeyError, ValueError) as exc:
        where = f" in {layer}" if kind == "marker" and layer not in (None, "X") else ""
        raise RunError("invalid_input", f"{name} has no values{where}.") from exc


def _density(x, centres, width, cap, rng):
    """A gaussian kernel density on the bin centres, integrating to 1 over the
    drawn range. Scott's rule on a robust spread (the smaller of the standard
    deviation and IQR/1.349): marker values have long tails, and the plain
    standard deviation of a tail smooths the peak away."""
    import numpy as np

    if x.size < 2:
        return None
    sample = rng.choice(x, size=cap, replace=False) if x.size > cap else x
    sample = sample.astype(np.float64)
    sd = float(sample.std())
    q1, q3 = np.percentile(sample, [25, 75])
    spread = min(sd, float(q3 - q1) / 1.349) if q3 > q1 else sd
    if not spread > 0:
        return None
    h = spread * sample.size ** (-0.2)
    c = np.asarray(centres, dtype=np.float64)
    total = np.zeros(c.size)
    # In chunks: a full centres x sample matrix of 200 x 50,000 is 80 MB.
    for start in range(0, sample.size, 10_000):
        z = (c[:, None] - sample[None, start:start + 10_000]) / h
        total += np.exp(-0.5 * z * z).sum(axis=1)
    area = float(total.sum()) * width
    return (total / area).tolist() if area > 0 else None


def _describe(x, n, edges, centres, width, cap, rng) -> dict:
    """One group's numbers on the feature's shared bins; `x` its finite values."""
    import numpy as np

    out = {"n": int(n), "missing": int(n - x.size)}
    if not x.size:
        return {**out, **{k: None for k in ("mean", "sd", "min", "q1", "median", "q3", "max", "p1", "p99")},
                "whiskers": [None, None], "hist": [0] * (len(edges) - 1), "density": None}
    lo, p1, q1, med, q3, p99, hi = np.percentile(x, [0, 1, 25, 50, 75, 99, 100])
    iqr = q3 - q1
    inside_lo = x[x >= q1 - 1.5 * iqr]
    inside_hi = x[x <= q3 + 1.5 * iqr]
    hist, _ = np.histogram(x, bins=edges)
    return {**out, "mean": _round(x.mean(dtype=np.float64)), "sd": _round(x.std(dtype=np.float64)),
            "min": _round(lo), "q1": _round(q1), "median": _round(med), "q3": _round(q3), "max": _round(hi),
            "p1": _round(p1), "p99": _round(p99),
            "whiskers": [_round(inside_lo.min() if inside_lo.size else lo),
                         _round(inside_hi.max() if inside_hi.size else hi)],
            "hist": hist.astype(int).tolist(),
            "density": _rounds(d) if (d := _density(x, centres, width, cap, rng)) is not None else None}


def _rows(rows, n):
    import numpy as np

    if rows is None or (isinstance(rows, (list, tuple)) and not rows):
        return None
    try:
        picked = np.asarray(rows, dtype=np.int64).reshape(-1)
    except (TypeError, ValueError) as exc:
        raise RunError("invalid_input", "The selection is not a list of cells.") from exc
    if picked.size and (picked.min() < 0 or picked.max() >= n):
        raise RunError("invalid_input", "The selection does not match this data's cells; select again.")
    return np.unique(picked)


def _same_images(work, rows, n):
    """`(kept rows, image names)`: every cell of the images the selected `rows` are in. The rest of the tissue a
    selection was drawn on, not the other images: those differ in staining before they differ in biology."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding

    if not rows.size or not any(c.get("name") == (work.get("image_column") or "imageid") for c in work.get("columns") or []):
        return np.arange(n), []
    try:
        names, codes = embedding.image_codes(work)
    except (KeyError, OSError, ValueError):
        return np.arange(n), []
    if codes.size != n:
        return np.arange(n), []
    held = np.unique(codes[rows])
    held = held[held != embedding.MISSING]
    if not held.size:
        return np.arange(n), []
    kept = np.union1d(np.flatnonzero(np.isin(codes, held)), rows)
    return kept, ([str(names[int(k)]) for k in held] if len(names) > 1 else [])


def _groups(work, group_by, groups, rows, n, most=MAX_GROUPS):
    """`(names, colors, code per kept cell, kept rows, left_out, unassigned)`.
    Codes index `names`; kept rows are those in a shown group."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding

    if group_by == SELECTION:
        if rows is None:
            raise RunError("invalid_input", "Select some cells on the Spatial tab first.")
        kept, _ = _same_images(work, rows, n)
        return ["Selected", "Other cells"], [None, None], (~np.isin(kept, rows)).astype(np.int64), kept, [], 0
    kept = rows if rows is not None else np.arange(n)
    if not group_by:
        return ["Selected" if rows is not None else "All cells"], [None], np.zeros(kept.size, np.int64), kept, [], 0
    kinds = {c["name"]: c.get("kind") for c in work.get("columns") or []}
    if kinds.get(group_by) != "category":
        raise RunError("invalid_input", f"{group_by} is not a column of groups.")
    try:
        cats, codes = embedding.categorical_codes(work["path"], group_by)
    except KeyError as exc:
        raise RunError("invalid_input", f"The data has no column {group_by}.") from exc
    colors = embedding._category_meta(work["path"], group_by, cats, codes, work)["colors"]
    codes = codes[kept].astype(np.int64)
    present = codes != embedding.MISSING
    counts = np.bincount(codes[present], minlength=len(cats))
    wanted = np.ones(len(cats), dtype=bool)
    if groups:
        chosen = {str(g) for g in groups}
        wanted = np.array([c in chosen for c in cats], dtype=bool)
        if not wanted.any():
            raise RunError("invalid_input", f"None of those groups are in {group_by}.")
    shown = np.flatnonzero(wanted & (counts > 0))
    left_out = []
    if shown.size > most:
        by_size = shown[np.argsort(-counts[shown], kind="stable")]
        left_out = [cats[i] for i in by_size[most:]]
        shown = np.sort(by_size[:most])
    # Old code -> place among the shown groups, -1 for every cell not drawn.
    remap = np.full(len(cats) + 1, -1, dtype=np.int64)
    remap[shown] = np.arange(shown.size)
    place = remap[np.where(present, codes, len(cats))]
    keep = place >= 0
    return ([cats[i] for i in shown], [colors[i] for i in shown], place[keep], kept[keep], left_out,
            int((~present).sum()))


def distribution(document, data_id=None, features=(), layer=None, group_by=None, groups=None, rows=None,
                 bins=60, side=False) -> dict:
    """Histograms, density and box-plot numbers of up to 8 markers or numeric
    columns, over the same bins for every group so groups compare by eye.
    `side`: for boxes or violins, which stand side by side (`MAX_SIDE` groups, not `MAX_GROUPS`)."""
    import numpy as np

    work = _work(document, data_id)
    n = int(work.get("n_cells") or 0)
    names = list(dict.fromkeys(str(f) for f in (features or []) if str(f or "").strip()))
    if not names:
        raise RunError("invalid_input", "Choose a marker or a column to plot.")
    if len(names) > MAX_FEATURES:
        raise RunError("invalid_input", f"Choose at most {MAX_FEATURES} at a time.")
    markers, numbers = _feature_kinds(work)
    markers, numbers = set(markers), set(numbers)
    unknown = [f for f in names if f not in markers and f not in numbers]
    if unknown:
        raise RunError("invalid_input", f"The data has no marker or number column {unknown[0]}.")
    layer = None if layer in (None, "", "X") else str(layer)
    if layer is not None and layer not in _layers(work):
        raise RunError("invalid_input", f"The data has no layer {layer}.")
    bins = max(5, min(200, int(bins or 60)))

    with _read(work["path"]):
        picked = _rows(rows, n)
        labels, colors, codes, kept, left_out, unassigned = _groups(work, group_by, groups, picked, n,
                                                                  MAX_SIDE if side else MAX_GROUPS)
        same = _same_images(work, picked, n)[1] if group_by == SELECTION else []
        columns = [(f, "marker" if f in markers else "obs") for f in names]
        values = {f: _values(work, f, kind, layer) for f, kind in columns}

    # Sort the kept cells by group once; each group is then one slice.
    order = np.argsort(codes, kind="stable")
    rows_sorted = kept[order]
    sizes = np.bincount(codes, minlength=len(labels))
    bounds = np.concatenate([[0], np.cumsum(sizes)])
    least = KDE_MIN if len(labels) <= MAX_GROUPS else KDE_MIN_SIDE
    cap = max(least, min(KDE_MAX, KDE_BUDGET // max(1, len(labels))))

    out = []
    for name, kind in columns:
        v = np.asarray(values[name])
        if v.size != n:
            raise RunError("invalid_input", f"{name} has no value per cell.")
        v = v[rows_sorted]
        ok = np.isfinite(v)
        finite = v[ok]
        if finite.size:
            lo, hi = (float(q) for q in np.percentile(finite, CLIP))
            if not hi > lo:
                lo, hi = float(finite.min()), float(finite.max())
            if not hi > lo:
                lo, hi = lo - 0.5, hi + 0.5
        else:
            lo, hi = 0.0, 1.0
        edges = np.linspace(lo, hi, bins + 1)
        centres = (edges[:-1] + edges[1:]) / 2
        width = float(edges[1] - edges[0])
        rng = np.random.default_rng(0)  # the same curve every time the same cells are drawn
        described = []
        for k, label in enumerate(labels):
            part, good = v[bounds[k]:bounds[k + 1]], ok[bounds[k]:bounds[k + 1]]
            described.append({"name": label, "color": colors[k],
                              **_describe(part[good], part.size, edges, centres, width, cap, rng)})
        out.append({"name": name, "kind": kind, "layer": (layer or "X") if kind == "marker" else None,
                    "edges": _rounds(edges), "clip": [_round(lo), _round(hi)],
                    "clip_percentiles": list(CLIP), "groups": described})
    note = None
    if left_out:
        note = f"Showing the {len(labels)} largest groups; {len(left_out)} left out."
    if same:
        note = "Other cells are the rest of " + (same[0] if len(same) == 1 else f"the same {len(same)} images") + "."
    return {"data_id": data_id or "main", "features": out,
            "group_by": group_by or None, "left_out": left_out, "note": note, "unassigned": unassigned,
            "n_cells": n, "n_shown": int(kept.size)}
