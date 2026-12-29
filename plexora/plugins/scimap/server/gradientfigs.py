"""Distance gradients: what the step stored, and the plots the page draws of it (no `pl` function draws any).

SCIMAP Pro (`sp.spatialGradients`) keeps each image's trend of each marker with distance from the structure, over all
cells (`marker::all`) and inside each cell type (`marker::type`), the profile behind it, and the structure's own mean
of each marker. `tl.summarizeSamples` tests the trends across the patients. Nothing here is computed from the cells:
every number is one of those tables, a patient's being the mean of their images.

Red is higher near the structure, blue higher far from it, as every distance on the page.
"""
from __future__ import annotations

import os
import threading

from plexora.plugins.scimap.server import resultpairs

SEPARATOR, EVERY, EVERY_SAID = resultpairs.SEPARATOR, resultpairs.EVERY, resultpairs.EVERY_SAID
NEAR, FAR, PLAIN = "#b2182b", "#2166ac", "#f7f7f7"
SCALE = [[0.0, NEAR], [0.25, "#ef8a62"], [0.5, PLAIN], [0.75, "#67a9cf"], [1.0, FAR]]
GRAY, LINE, INK, MUTED = "#d3d8e0", "rgba(120,132,150,0.30)", "#344054", "#6b7689"
#: Groups of patients with no color of their own on the notebook's map.
COLORS = ("#d1495b", "#2e6f9e", "#e09f3e", "#4c956c", "#7b5ea7", "#8d6a4f", "#5c677d", "#c4577f")
#: A square read in fewer than this share of the patients rests on little: said on its hover, and never the headline.
FEW = 0.5
#: A marker counts as the structure's own light where the structure is brighter in it than the nearest cells in this
#: share of the images.
LIGHT = 0.8
#: The most single patients drawn as lines behind the median, and the most rows of the heatmap.
MAX_LINES, MAX_ROWS = 200, 80
#: A point of a median line needs this many patients, and half of the most any point has.
MIN_UNITS = 3

_CACHE, _LOCK = {}, threading.Lock()


def _held(path, label, name, make):
    """`make()`, kept while the file is the same: a view asks for the same tables many times."""
    try:
        stamp = (str(path), os.stat(path).st_mtime_ns, str(label), name)
    except OSError:
        return make()
    with _LOCK:
        if stamp in _CACHE:
            return _CACHE[stamp]
    made = make()
    with _LOCK:
        if len(_CACHE) > 48:
            _CACHE.clear()
        _CACHE[stamp] = made
    return made


def split(name) -> tuple:
    """`PD-L1::Macrophage` as (marker, cells); a run without cell types reads all cells."""
    marker, _, cells = str(name).partition(SEPARATOR)
    return marker, cells or EVERY


def said_cells(cells) -> str:
    return EVERY_SAID if cells == EVERY else str(cells)


def across(path, label) -> dict | None:
    """The step's test across patients: `{unit, n, min_p, can_reach, rows: {(marker, cells): {n, median, p, low, high,
    near, far}}, values}`. `near`: the patients whose trend falls (higher near the structure). `values`: each
    patient's trend, one row a patient. None without one."""
    from plexora.plugins.scimap.server import results

    def make():
        try:
            table = results._uns_frame(path, f"{label}_across")  # noqa: SLF001
            values = results._samples_frame(path, f"{label}_across")  # noqa: SLF001
            params = results._uns_dict(path, f"{label}_across_params")  # noqa: SLF001
        except KeyError:
            return None
        if "pval_adj" not in getattr(table, "columns", ()):
            return None
        values = values.copy()
        values.index, values.columns = values.index.astype(str), values.columns.astype(str)
        near, far = (values < 0).sum(), (values > 0).sum()
        rows = {}
        for name, row in table.iterrows():
            p = results._finite_num(row.get("pval_adj"))  # noqa: SLF001
            if p is None or str(row.get("test", "")) == "insufficient" or str(name) not in values:
                continue
            rows[split(name)] = {"key": str(name), "n": int(row.get("n") or 0), "p": p,
                                 "median": results._finite_num(row.get("median")),  # noqa: SLF001
                                 "low": results._finite_num(row.get("ci_low")),  # noqa: SLF001
                                 "high": results._finite_num(row.get("ci_high")),  # noqa: SLF001
                                 "near": int(near[str(name)]), "far": int(far[str(name)])}
        return {"unit": str(params.get("unitOfReplication") or params.get("sampleBy") or ""),
                "n": int(params.get("nReplicates") or len(values)), "min_p": results._num(params.get("minP"), 4),  # noqa: SLF001
                "can_reach": bool(params.get("canReachAlpha")), "rows": rows, "values": values}

    return _held(path, label, "across", make)


def samples(path, label):
    """Each image's trend of each marker in each kind of cell, one row an image."""
    from plexora.plugins.scimap.server import results

    def make():
        frame = results._samples_frame(path, label).copy()  # noqa: SLF001
        frame.index, frame.columns = frame.index.astype(str), frame.columns.astype(str)
        return frame

    return _held(path, label, "samples", make)


def profile(path, label):
    """The binned profile: one row per image, kind of cell and distance bin; `group` is `all` in a run without
    cell types."""
    from plexora.plugins.scimap.server import results

    def make():
        frame = results._uns_frame(path, f"{label}_profile").copy()  # noqa: SLF001
        frame["image"] = frame["image"].astype(str)
        frame["group"] = frame["group"].astype(str) if "group" in frame.columns else EVERY
        return frame

    return _held(path, label, "profile", make)


def kinds(path, label) -> list:
    """The kinds of cell the trends were read in: `all` first, then the types."""
    from plexora.plugins.scimap.server.results import natural

    held = {split(c)[1] for c in samples(path, label).columns}
    return ([EVERY] if EVERY in held else []) + natural(held - {EVERY})


def light(path, label) -> dict:
    """`{(marker, cells): share of images}` in which the structure itself is brighter in the marker than the nearest
    of these cells. Where it is, light from the structure reaching the cells beside it looks like a fall with
    distance. Empty in a run that did not keep the structure's own means."""
    from plexora.plugins.scimap.server import results

    def make():
        try:
            own = results._uns_frame(path, f"{label}_reference")  # noqa: SLF001
        except KeyError:
            return {}
        own = own.assign(image=own["image"].astype(str)).set_index("image")
        frame = profile(path, label)
        markers = [m for m in own.columns if m in frame.columns and m not in ("nCells", "distance", "bin")]
        nearest = frame.sort_values("bin", kind="stable").groupby(["group", "image"], sort=False)[markers].first()
        out = {}
        for cells, part in nearest.groupby(level="group", sort=False):
            part = part.droplevel("group")
            brighter = own[markers].reindex(part.index).to_numpy(float) > part.to_numpy(float)
            for j, marker in enumerate(markers):
                out[(marker, str(cells))] = float(brighter[:, j].mean())
        return out

    return _held(path, label, "light", make)


def carriers(path, label) -> dict:
    """`{marker: kind of cell}`: the cell type with the highest mean of each marker, over the images. A change inside
    the cells that carry a marker says most; inside cells that do not, a neighbor's light can make one. A marker the
    structure itself carries most of has none. Empty in a run without cell types."""
    from plexora.plugins.scimap.server import results

    def make():
        frame = profile(path, label)
        typed = frame[frame["group"] != EVERY]
        markers = [m for m in dict.fromkeys(split(c)[0] for c in samples(path, label).columns) if m in frame.columns]
        if typed["group"].nunique() < 2 or not markers:
            return {}
        weight = typed["nCells"].astype(float)
        held = typed[markers].astype(float)
        by = [typed["group"], typed["image"]]
        mean = held.mul(weight, axis=0).groupby(by).sum(min_count=1) / held.notna().mul(weight, axis=0).groupby(by).sum()
        mean = mean.groupby(level="group").mean().dropna(axis=1, how="all")
        try:
            own = results._uns_frame(path, f"{label}_reference")  # noqa: SLF001
        except KeyError:
            own = {}
        return {str(m): str(g) for m, g in mean.idxmax().items()
                if m not in own or not float(own[m].astype(float).mean()) > float(mean.loc[g, m])}

    return _held(path, label, "carriers", make)


def own_light(path, label, marker, cells, median) -> bool:
    """Whether a fall of this marker in these cells could be the structure's own light."""
    return median is not None and median < 0 and light(path, label).get((marker, cells), 0.0) >= LIGHT


# -- the figures -----------------------------------------------------------------


def _finish(raw, spec) -> dict:
    from plexora.plugins.scimap.server import figures

    fig, _ = figures.restyle(raw, {**spec, "own": True})
    return fig


def _of_images(path, c, column) -> dict:
    """`{image: value}` of a sample column, read off the cells once."""
    from plexora.plugins.scimap.server import results

    return _held(path, f"{c.image}\0{column}", "values",
                 lambda: results.image_values(path, {"image_column": c.image}, column))


def _units(path, c, column):
    """`{image: patient}` (itself without a patient column)."""
    images = [str(i) for i in samples(path, c.label).index]
    held = _of_images(path, c, column) if column and column != c.image else {}
    return {i: held.get(i, i) for i in images}


def _groups(path, c, by, units) -> tuple:
    """`({patient: group}, groups)` of a sample column; a patient whose images sit in two groups is left out."""
    from plexora.plugins.scimap.server.results import natural

    if not by:
        return {}, []
    held, seen = _of_images(path, c, by), {}
    for image, unit in units.items():
        if image in held:
            seen.setdefault(unit, set()).add(held[image])
    of = {u: next(iter(v)) for u, v in seen.items() if len(v) == 1}
    return of, natural(set(of.values()))


def _color(c, by, group, i) -> str:
    return (c.colors.get(by) or {}).get(group) or COLORS[i % len(COLORS)]


def _rgba(color, alpha) -> str:
    if not (isinstance(color, str) and color.startswith("#") and len(color) >= 7):
        return f"rgba(91,100,112,{alpha})"
    return f"rgba({int(color[1:3], 16)},{int(color[3:5], 16)},{int(color[5:7], 16)},{alpha})"


def _number(v, unit="") -> str:
    return f"{v:,.0f}{unit}"


def _p(p) -> str:
    from plexora.plugins.scimap.server.headlines import p_text

    return p_text(p)


def _count(n, unit) -> str:
    from plexora.plugins.scimap.server.headlines import plural

    return f"{n} {plural(n, unit)}"


def _way(median) -> str:
    return "higher near" if median < 0 else "higher far"


def _agree(median, near, far, n, word) -> str:
    from plexora.plugins.scimap.server.headlines import plural

    return f"{'Falls' if median < 0 else 'Rises'} with distance in {near if median < 0 else far} of {n} {plural(n, word)}"


def _heat(rows, cols, z, gray, text, hover, limit, ends, columns=None) -> dict:
    """A heatmap of trends: the color, and over it the gray of the squares that did not pass."""
    import numpy as np

    data = [{"type": "heatmap", "x": cols, "y": rows, "z": z, "zmin": -limit, "zmax": limit, "colorscale": SCALE,
             "text": text, "texttemplate": "%{text}", "textfont": {"size": 15}, "customdata": hover,   # the star takes a color that reads on its square
             "hovertemplate": "%{customdata}<extra></extra>", "hoverongaps": False,
             "colorbar": {"title": {"text": "Trend with distance", "side": "right"}, "x": 1.01,
                          "tickvals": [-limit, 0, limit],
                          "ticktext": [f"-{limit:g}<br>{ends[0]}", "0", f"+{limit:g}<br>{ends[1]}"]}}]
    if gray is not None and np.any(np.asarray(gray, dtype=float) == 1):
        data.append({"type": "heatmap", "x": cols, "y": rows, "z": gray, "zmin": 0, "zmax": 1, "showscale": False,
                     "colorscale": [[0, GRAY], [1, GRAY]], "customdata": hover, "legendgroup": "greyed",
                     "hovertemplate": "%{customdata}<extra></extra>", "hoverongaps": False})
    return {"data": data, "layout": {
        "xaxis": {"type": "category", "categoryorder": "array", "categoryarray": cols, "side": "bottom",
                  **({"showticklabels": False} if columns == "hidden" else {"tickangle": -40})},
        "yaxis": {"type": "category", "categoryorder": "array", "categoryarray": rows, "autorange": "reversed"}}}


def _limit(values) -> float:
    """The color's end: the 90th percentile of the sizes, in a round step, so one huge trend does not pale the rest."""
    import numpy as np

    sizes = np.abs(np.asarray([v for v in values if v is not None and v == v], dtype=float))
    top = float(np.quantile(sizes, 0.9)) if sizes.size else 0.3
    return next((s for s in (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75) if s >= top), 1.0)


def _trends(spec, path, c, unit) -> dict:
    """Every marker (rows) in every kind of cell (columns): the median trend over the patients."""
    import numpy as np

    from plexora.plugins.scimap.server.headlines import plural

    kw = spec["kwargs"]
    test = across(path, c.label)
    held = samples(path, c.label)
    cells = kinds(path, c.label)
    markers = list(dict.fromkeys(split(n)[0] for n in held.columns))
    wanted = set(kw.get("markers") or ())
    markers = [m for m in markers if m in wanted] or markers
    values = test["values"] if test else held
    most = max((int(values[n].notna().sum()) for n in values.columns), default=0)
    word = unit if test else "image"
    cut = kw.get("cut") if test else None
    found, passing = {}, set()
    for m in markers:
        for g in cells:
            row = (test or {"rows": {}})["rows"].get((m, g))
            name = f"{m}{SEPARATOR}{g}" if f"{m}{SEPARATOR}{g}" in values else m
            if row is None and test is None and name in values and values[name].notna().any():
                col = values[name].dropna()
                row = {"n": len(col), "median": float(col.median()), "p": None, "near": int((col < 0).sum()),
                       "far": int((col > 0).sum())}
            if row is None or row["median"] is None:
                continue
            row = {**row, "light": own_light(path, c.label, m, g, row["median"]), "few": row["n"] < FEW * most}
            found[(m, g)] = row
            if cut is None or (row["p"] is not None and row["p"] < cut):
                passing.add((m, g))

    def strength(m):
        # The markers that change most first; those that only fall as the structure's own light do, last.
        rows = [found[k] for k in ((m, g) for g in cells) if k in found and k in passing]
        clean = [abs(r["median"]) for r in rows if not r["light"]]
        return (0 if clean else 1, -float(np.mean(sorted(clean, reverse=True)[:3])) if clean else
                -max((abs(r["median"]) for r in rows), default=0.0))

    markers = sorted(markers, key=strength)
    cut_off, markers = len(markers) - MAX_ROWS, markers[:MAX_ROWS]
    carry = carriers(path, c.label)
    limit = _limit([r["median"] for r in found.values() if not r["light"]] or [r["median"] for r in found.values()])
    z, gray, text, hover = [], [], [], []
    for m in markers:
        z.append([]), gray.append([]), text.append([]), hover.append([])
        for g in cells:
            row = found.get((m, g))
            z[-1].append(row["median"] if row else None)
            off = bool(row) and (m, g) not in passing
            gray[-1].append(1 if off else None)
            text[-1].append("*" if row and row["light"] and not off else "")
            if not row:
                hover[-1].append("")
                continue
            lines = [f"<b>{m}</b> in {said_cells(g)}", f"Median trend {row['median']:+.2f}: {_way(row['median'])}",
                     _agree(row["median"], row["near"], row["far"], row["n"], word)]
            if row["p"] is not None:
                lines.append(f"Adjusted p {_p(row['p'])}")
            if row["few"]:
                lines.append(f"Read in few {plural(2, word)}")
            if row["light"]:
                lines.append(f"* {_short(c)} is brighter in it: could be its light")
            if carry.get(m) == g:
                lines.append("The cells that carry most of it")
            hover[-1].append("<br>".join(lines))
    raw = _heat(markers, [said_cells(g) for g in cells], z, gray, text, hover, limit, ("higher near", "higher far"))
    # The cells that carry each marker, outlined: read those squares first.
    raw["layout"]["shapes"] = [
        {"type": "rect", "x0": j - 0.46, "x1": j + 0.46, "y0": i - 0.44, "y1": i + 0.44,
         "line": {"color": INK, "width": 1.6}, "fillcolor": "rgba(0,0,0,0)"}
        for i, m in enumerate(markers) for j, g in enumerate(cells) if carry.get(m) == g and (m, g) in found]
    fig = _finish(raw, spec)
    parts = [f"Median over {_count((test or {}).get('n') or len(held), word)}"]
    if cut is not None and passing:
        parts.append(f"Gray: adjusted p ≥ {cut:g} across {plural(2, word)}")
    if raw["layout"]["shapes"]:
        parts.append("Outlined: the cells that carry most of it")
    if any("*" in line for line in text):
        parts.append(f"* could be light from {_short(c)}")
    if any(v is None for line in z for v in line):
        parts.append("Blank: too few cells")
    if cut_off > 0:
        parts.append(f"The {MAX_ROWS} markers that change most, of {MAX_ROWS + cut_off}")
    out = {"figure": fig, "note": " · ".join(parts), "shows": {"markers": markers}}
    if cut is not None and found and not passing:
        out["notice"] = f"Nothing reaches p < {cut:g} across {_count(test['n'], word)}."
    return out


def _short(c) -> str:
    from plexora.plugins.scimap.server import headlines

    return headlines.feature_name(c.reference, c.source) if c.reference else "The structure"


def _curves(path, c, marker, cells, column) -> tuple:
    """`(x, {patient: {x: value}}, stepped)`: each patient's profile, the mean of their images at each step. The
    steps are the same distances in every image; an older run cut each image at its own, so those are read off
    each image's line at common distances."""
    import numpy as np

    frame = profile(path, c.label)
    if marker not in frame.columns:
        raise ValueError(f"{marker} is not in this run's profile.")
    frame = frame[frame["group"] == cells]
    units = _units(path, c, column)
    per = {}
    if "start" in frame.columns:
        x = (frame["start"].astype(float) + frame["stop"].astype(float)) / 2
        for image, at, value in zip(frame["image"], x, frame[marker].astype(float)):
            if value == value:
                per.setdefault(units.get(image, image), {}).setdefault(float(at), []).append(float(value))
        stepped = True
    else:
        far = float(frame.groupby("image")["distance"].max().median()) if len(frame) else 1.0
        grid = np.linspace(0, far, 21)[1:]
        for image, part in frame.sort_values("distance").groupby("image", sort=False):
            xs, ys = part["distance"].to_numpy(float), part[marker].to_numpy(float)
            inside = grid[(grid >= xs.min()) & (grid <= xs.max())] if len(xs) else []
            for at, value in zip(inside, np.interp(inside, xs, ys) if len(xs) else ()):
                per.setdefault(units.get(image, image), {}).setdefault(float(at), []).append(float(value))
        stepped = False
    lines = {u: {at: float(np.mean(v)) for at, v in points.items()} for u, points in per.items()}
    return sorted({at for points in lines.values() for at in points}), lines, stepped


def _middle(xs, lines) -> list:
    """`[(x, median, lower quartile, upper quartile, patients)]` where enough patients have a value."""
    import numpy as np

    held = {x: [points[x] for points in lines.values() if x in points] for x in xs}
    most = max((len(v) for v in held.values()), default=0)
    out = []
    for x in xs:
        v = held[x]
        if len(v) >= min(MIN_UNITS, most) and len(v) * 2 >= most and v:
            out.append((x, float(np.median(v)), *(float(q) for q in np.quantile(v, [0.25, 0.75])), len(v)))
    return out


def _structure_mean(path, c, marker, column):
    """The structure's own mean of a marker, the median over the patients."""
    import numpy as np

    from plexora.plugins.scimap.server import results

    try:
        own = results._uns_frame(path, f"{c.label}_reference")  # noqa: SLF001
    except KeyError:
        return None
    if marker not in own.columns:
        return None
    units, per = _units(path, c, column), {}
    for image, value in zip(own["image"].astype(str), own[marker].astype(float)):
        per.setdefault(units.get(image, image), []).append(value)
    return float(np.median([np.mean(v) for v in per.values()])) if per else None


def _against(spec, path, c, unit, column) -> dict:
    """One marker against distance: every patient's line, the median and the middle half; or one line per group of
    patients. The structure's own level stands at distance 0."""
    from plexora.plugins.scimap.server.headlines import plural

    kw = spec["kwargs"]
    marker, cells, by = kw["feature"], kw.get("within") or EVERY, kw.get("by")
    xs, lines, stepped = _curves(path, c, marker, cells, column)
    if not lines:
        raise ValueError(f"No image has enough {said_cells(cells)} cells to read.")
    if c.length_scale != 1.0:
        xs, lines = [x * c.length_scale for x in xs], {who: {x * c.length_scale: v for x, v in points.items()}
                                                       for who, points in lines.items()}
    of, groups = _groups(path, c, by, _units(path, c, column))
    word = unit
    many = plural(2, word)
    data, few = [], []
    if not groups:
        if len(lines) <= MAX_LINES:
            for i, (who, points) in enumerate(sorted(lines.items())):
                at = [x for x in xs if x in points]
                data.append({"type": "scatter", "mode": "lines", "x": at, "y": [points[x] for x in at],
                             "line": {"color": LINE, "width": 1}, "name": f"Each {word}", "legendgroup": "each",
                             "showlegend": i == 0, "text": [who] * len(at),
                             "hovertemplate": "%{text}<br>%{x:.0f} " + c.length_unit + ": %{y:.3g}<extra></extra>"})
        sets = [(f"Median {word}", lines, INK)] if len(lines) > 1 else []
    else:
        sets = []
        for i, g in enumerate(groups):
            mine = {u: v for u, v in lines.items() if of.get(u) == g}
            if len(mine) < MIN_UNITS:
                few.append(f"{g} ({len(mine)})")
                if not mine:
                    continue
            sets.append((f"{g} (n = {len(mine)})", mine, _color(c, by, g, i)))
    for name, mine, color in sets:
        mid = _middle(xs, mine)
        at = [m[0] for m in mid]
        if len(mine) >= MIN_UNITS:
            data.append({"type": "scatter", "mode": "lines", "x": at + at[::-1],
                         "y": [m[3] for m in mid] + [m[2] for m in mid][::-1], "fill": "toself",
                         "fillcolor": _rgba(color, 0.16), "line": {"width": 0}, "hoverinfo": "skip",
                         "name": "Middle half", "showlegend": not groups, "legendgroup": name})
        data.append({"type": "scatter", "mode": "lines+markers", "x": at, "y": [m[1] for m in mid], "name": name,
                     "legendgroup": name, "line": {"color": color, "width": 2.6}, "marker": {"size": 7, "color": color},
                     "customdata": [[m[4]] for m in mid],
                     "hovertemplate": f"{name}<br>%{{x:.0f}} {c.length_unit}: %{{y:.3g}}<br>%{{customdata[0]}} {many}"
                                      "<extra></extra>"})
    own = _structure_mean(path, c, marker, column)
    log = bool(kw.get("log"))
    if own is not None and not log:
        data.append({"type": "scatter", "mode": "markers", "x": [0], "y": [own], "name": f"{_short(c)} itself",
                     "cliponaxis": False,
                     "marker": {"size": 12, "symbol": "diamond", "color": "#ffffff", "line": {"color": NEAR, "width": 2}},
                     "hovertemplate": f"{_short(c)} itself: %{{y:.3g}}<extra></extra>"})
    raw = {"data": data, "layout": {"xaxis": {"title": {"text": _distance_title(c)}, "rangemode": "tozero"},
                                    "yaxis": {"title": {"text": f"Mean {marker} in {said_cells(cells)}"}},
                                    "height": 380, "showlegend": True}}
    fig = _finish(raw, spec)
    for trace in fig["data"]:
        if trace.get("name") == f"{_short(c)} itself":
            trace["marker"]["size"] = 12
            fig["layout"]["xaxis"]["range"] = [-0.04 * max(xs), 1.06 * max(xs)]     # clear of the axis's numbers
    if log and xs:
        _log_x(fig, [x for x in xs if x > 0])
    parts = [("Each step is the same distance in every image" if stepped else
              "Each image was cut at its own distances, read here at common ones"),
             f"line: the median {word}; band: the middle half"]
    if few:
        parts.append(f"No band for {', '.join(few)}: too few {many}")
    return {"figure": fig, "note": " · ".join(parts), "shows": {"markers": [marker], "within": cells}}


def _log_x(fig, xs) -> None:
    from plexora.plugins.scimap.server import figures

    ticks = figures.log_ticks(min(xs), max(xs))
    fig["layout"]["xaxis"] = {**fig["layout"].get("xaxis", {}), "type": "log", "tickmode": "array", "tickvals": ticks,
                              "ticktext": [figures.tick_text(t) for t in ticks]}
    fig["layout"]["xaxis"].pop("rangemode", None)


def _distance_title(c) -> str:
    return f"Distance to the nearest {c.reference} ({c.length_unit})" if c.reference else f"Distance ({c.length_unit})"


def shares(path, c, column) -> tuple:
    """`([(start, stop)], [kind], {kind: [share]}, [cells])`: who is there at each step of distance, the mean of the
    patients' shares. Cells of a type too rare to read in an image are "Other"."""
    import numpy as np
    import pandas as pd

    frame = profile(path, c.label)
    if "start" not in frame.columns:
        return [], [], {}, []
    units = _units(path, c, column)
    table = frame.assign(unit=frame["image"].map(lambda i: units.get(i, i)))
    counts = table.pivot_table(index=["unit", "bin"], columns="group", values="nCells", aggfunc="sum", fill_value=0,
                               observed=True)
    total = counts.pop(EVERY).astype(float) if EVERY in counts else counts.sum(axis=1).astype(float)
    counts["Other"] = (total - counts.sum(axis=1)).clip(lower=0)
    counts, total = counts[total > 0], total[total > 0]
    share = counts.div(total, axis=0).groupby(level="bin").mean()
    edges = frame.drop_duplicates("bin").set_index("bin").sort_index()[["start", "stop"]]
    order = [g for g in kinds(path, c.label) if g != EVERY and g in share.columns]
    if float(np.nanmax(share["Other"].to_numpy(float)) if len(share) else 0) > 0.001:
        order.append("Other")
    cells = total.groupby(level="bin").sum()
    bins = [b for b in share.index if b in edges.index]
    return ([(float(edges.loc[b, "start"]), float(edges.loc[b, "stop"])) for b in bins], order,
            {g: [float(v) for v in share.loc[bins, g]] for g in order}, [int(cells[b]) for b in pd.Index(bins)])


def _mix(spec, path, c, unit, column) -> dict:
    """Which cells are there at each distance: the mix a trend over all cells also carries."""
    steps, order, held, cells = shares(path, c, column)
    if not steps:
        raise ValueError("This run kept no steps of distance. Run it again.")
    names = [f"{_number(a * c.length_scale)}–{_number(b * c.length_scale)}" for a, b in steps]
    colors = c.colors.get(c.group) or {}
    from plexora.plugins.scimap.server import overlay

    fallback = overlay.colors_for([g for g in order if g != "Other"])
    data = [{"type": "bar", "name": g, "x": names, "y": [100 * v for v in held[g]],
             "marker": {"color": "#d3d8e0" if g == "Other" else colors.get(g) or fallback.get(g), "line": {"width": 0}},
             "customdata": cells, "hovertemplate": f"{g}: %{{y:.1f}}%<br>%{{x}} {c.length_unit}, %{{customdata:,}} cells"
                                                   "<extra></extra>"} for g in order]
    raw = {"data": data, "layout": {"barmode": "stack", "bargap": 0.06, "height": 380, "showlegend": True,
                                    "legend": {"traceorder": "reversed"},
                                    "xaxis": {"type": "category", "title": {"text": _distance_title(c)}},
                                    "yaxis": {"title": {"text": "Share of cells (%)"}, "range": [0, 100]}}}
    fig = _finish(raw, spec)
    return {"figure": fig, "note": f"The mean over the {_plural(unit)}, each counted once"
            + (" · Other: types with too few cells to read in an image" if "Other" in order else ""),
            "shows": {}}


def _plural(unit) -> str:
    from plexora.plugins.scimap.server.headlines import plural

    return plural(2, unit)


def _patients(spec, path, c, unit, column) -> dict:
    """One marker in one kind of cell: each patient's trend, sorted, group by group."""
    import numpy as np

    kw = spec["kwargs"]
    marker, cells, by = kw["feature"], kw.get("within") or EVERY, kw.get("by")
    test, held = across(path, c.label), samples(path, c.label)
    values = test["values"] if test else held
    name = f"{marker}{SEPARATOR}{cells}" if f"{marker}{SEPARATOR}{cells}" in values else marker
    if name not in values or not values[name].notna().any():
        raise ValueError(f"Can't be tested: too few images have enough {said_cells(cells)} cells.")
    col = values[name].dropna().sort_values()
    of, groups = _groups(path, c, by, _units(path, c, column))
    sets = [(g, col[[of.get(u) == g for u in col.index]]) for g in groups] or [("", col)]
    data, shapes, notes, at, ticks = [], [], [], 0, []
    for i, (g, mine) in enumerate(sets):
        if not len(mine):
            continue
        xs = list(range(at, at + len(mine)))
        color = _color(c, by, g, i) if g else None
        data.append({"type": "bar", "x": xs, "y": [float(v) for v in mine], "text": [str(u) for u in mine.index],
                     "textposition": "none", "name": f"{g} (n = {len(mine)})" if g else f"Each {unit}",
                     "marker": {"color": color or [NEAR if v < 0 else FAR for v in mine], "line": {"width": 0}},
                     "showlegend": bool(g), "hovertemplate": "%{text}<br>Trend %{y:+.2f}<extra></extra>"})
        mid = float(np.median(mine))
        shapes.append({"type": "line", "x0": at - 0.5, "x1": at + len(mine) - 0.5, "y0": mid, "y1": mid,
                       "line": {"color": INK, "width": 2, "dash": "dot"}})
        notes.append({"x": at + len(mine) - 0.5, "y": mid, "text": f"median {mid:+.2f}", "showarrow": False,
                      "xanchor": "right", "yanchor": "bottom", "bgcolor": "rgba(255,255,255,0.85)",
                      "font": {"size": 11, "color": INK}})
        ticks += [(x, str(u)) for x, u in zip(xs, mine.index)]
        at += len(mine) + (1 if groups else 0)
    named = len(ticks) <= 45
    raw = {"data": data, "layout": {
        "height": 360, "bargap": 0.15, "showlegend": bool(groups), "shapes": shapes, "annotations": notes,
        "xaxis": {"title": {"text": _plural(unit).capitalize()}, "showticklabels": named, "tickangle": -50,
                  "tickvals": [t[0] for t in ticks] if named else [], "ticktext": [t[1] for t in ticks] if named else []},
        "yaxis": {"title": {"text": "← higher near    Trend with distance    higher far →"}, "zeroline": True}}}
    fig = _finish(raw, spec)
    fig["layout"]["yaxis"].update(zeroline=True, zerolinecolor=MUTED, zerolinewidth=1)
    row = (test or {"rows": {}})["rows"].get((marker, cells))
    parts = [_agree(float(col.median()), int((col < 0).sum()), int((col > 0).sum()), len(col), unit)]
    if row:
        parts.append(f"adjusted p {_p(row['p'])} over everything the step tested")
    if groups:
        parts.append("Use Compare groups to test the groups")
    return {"figure": fig, "note": " · ".join(parts), "shows": {"markers": [marker], "within": cells}}


def _images(spec, path, c, unit, column) -> dict:
    """One marker: every kind of cell (rows) in every image (columns), the images group by group."""
    from plexora.plugins.scimap.server.results import natural

    kw = spec["kwargs"]
    marker, by = kw["feature"], kw.get("by")
    held = samples(path, c.label)
    cells = [g for g in kinds(path, c.label)]
    groups = _of_images(path, c, by) if by else {}
    names = natural(held.index)
    order = natural(set(groups.values()))
    names = sorted(names, key=lambda i: order.index(groups[i]) if i in groups else len(order))
    z, hover = [], []
    for g in cells:
        key = f"{marker}{SEPARATOR}{g}" if f"{marker}{SEPARATOR}{g}" in held else marker
        col = held[key] if key in held else None
        row = [None if col is None or col[i] != col[i] else float(col[i]) for i in names]
        z.append(row)
        hover.append(["" if v is None else f"{i}" + (f" · {groups[i]}" if i in groups else "")
                      + f"<br><b>{marker}</b> in {said_cells(g)}<br>Trend {v:+.2f}: {_way(v)}" for i, v in zip(names, row)])
    limit = _limit([v for row in z for v in row])
    raw = _heat([said_cells(g) for g in cells], names, z, None, [["" for _ in names] for _ in cells], hover, limit,
                ("higher near", "higher far"), columns="hidden" if len(names) > 60 else None)
    marks, at = [], 0
    for g in order if by else ():
        n = sum(1 for i in names if groups.get(i) == g)
        marks.append({"name": "column group", "text": f"{g} ({n})", "x": at + (n - 1) / 2, "xref": "x", "y": 1.0,
                      "yref": "paper", "yanchor": "bottom", "showarrow": False, "font": {"size": 11, "color": INK}})
        at += n
        raw["layout"].setdefault("shapes", []).append(
            {"type": "line", "xref": "x", "yref": "paper", "x0": at - 0.5, "x1": at - 0.5, "y0": 0, "y1": 1,
             "line": {"color": "#ffffff", "width": 4}})
    raw["layout"]["annotations"] = marks
    fig = _finish(raw, spec)
    return {"figure": fig, "note": "Each image on its own · Blank: too few cells", "shows": {"markers": [marker]}}


DRAWN = {"trends": _trends, "against": _against, "mix": _mix, "patients": _patients, "images": _images}


def entry(spec, path, c, eff) -> dict:
    """One plot of the step: `{figure, note, shows, call}`."""
    from plexora.plugins.scimap.server import lexicon

    column = ((eff or {}).get("inputs") or {}).get("replicate")
    word = lexicon.words(c.mode).get("sample") or "image"
    unit = column if column and column != c.image else word
    draw = spec["kwargs"]["draw"]
    made = DRAWN[draw](spec, path, c, unit) if draw == "trends" else DRAWN[draw](spec, path, c, unit, column)
    table = {"trends": "_across", "patients": "_across_samples", "images": "_samples"}.get(draw, "_profile")
    return {**made, "call": f"adata.uns[{c.label + table!r}]  # SCIMAP Pro's own table, drawn by the page"}


# -- the file --------------------------------------------------------------------


def export(spec, path, c, eff, fmt, hidden=()) -> bytes:
    """The plot as a file: the page's own figure, through matplotlib, less what a legend click hid."""
    import io

    from matplotlib.figure import Figure
    import numpy as np

    fig = entry(spec, path, c, eff)["figure"]
    gone = {str(v) for v in hidden or ()}
    data = [t for t in fig["data"] if str(t.get("name")) not in gone] or fig["data"]
    layout = fig["layout"]
    heat = [t for t in data if t.get("type") == "heatmap"]
    text = {"fontsize": 8}
    if heat:
        z = np.array([[np.nan if v is None else v for v in row] for row in heat[0]["z"]], dtype=float)
        rows, cols = heat[0]["y"], heat[0]["x"]
        plot = Figure(figsize=(max(4.0, min(16, 2.6 + 0.3 * len(cols))), max(2.4, min(20, 1.6 + 0.24 * len(rows)))))
        ax = plot.subplots()
        from matplotlib.colors import LinearSegmentedColormap, ListedColormap
        from matplotlib.patches import Rectangle

        cmap = LinearSegmentedColormap.from_list("near_far", [(a, b) for a, b in SCALE])
        drawn = ax.pcolormesh(np.arange(len(cols) + 1), np.arange(len(rows) + 1), np.ma.masked_invalid(z), cmap=cmap,
                              vmin=heat[0]["zmin"], vmax=heat[0]["zmax"], edgecolors="white", linewidth=0.4)
        if len(heat) > 1:
            over = np.array([[np.nan if v is None else v for v in row] for row in heat[1]["z"]], dtype=float)
            ax.pcolormesh(np.arange(len(cols) + 1), np.arange(len(rows) + 1), np.ma.masked_invalid(over),
                          cmap=ListedColormap([GRAY]), edgecolors="white", linewidth=0.4)
        for i, row in enumerate(heat[0].get("text") or ()):
            for j, mark in enumerate(row):
                if mark:
                    dark = abs(z[i, j]) > 0.6 * heat[0]["zmax"]
                    ax.text(j + 0.5, i + 0.62, mark, ha="center", va="center", fontsize=9, color="white" if dark else INK)
        ax.invert_yaxis()
        ax.set_yticks(np.arange(len(rows)) + 0.5, rows, **text)
        shown = (layout.get("xaxis") or {}).get("showticklabels") is not False
        ax.set_xticks(np.arange(len(cols)) + 0.5 if shown else [], cols if shown else [], rotation=45, ha="right", **text)
        for mark in layout.get("annotations") or ():
            ax.text(float(mark["x"]) + 0.5, -0.15, mark["text"], ha="center", va="bottom", fontsize=8)
        for shape in layout.get("shapes") or ():
            if shape.get("type") == "rect":
                ax.add_patch(Rectangle((shape["x0"] + 0.5, shape["y0"] + 0.5), shape["x1"] - shape["x0"],
                                       shape["y1"] - shape["y0"], fill=False, edgecolor=INK, linewidth=1.1))
            else:
                ax.axvline(float(shape["x0"]) + 0.5, color="white", linewidth=3)
        bar = plot.colorbar(drawn, ax=ax, fraction=0.04, pad=0.02)
        lim = heat[0]["zmax"]
        bar.set_ticks([-lim, 0, lim], labels=[f"-{lim:g}\nhigher near", "0", f"+{lim:g}\nhigher far"], fontsize=8)
        bar.set_label("Trend with distance", fontsize=8)
        ax.tick_params(length=0)
        bar.outline.set_visible(False)
        for side in ax.spines.values():
            side.set_visible(False)
    else:
        plot = Figure(figsize=(5.6, 3.6))
        ax = plot.subplots()
        base, labels, seen = {}, [], set()
        for t in data:
            name = str(t.get("name")) if t.get("showlegend", True) is not False and t.get("name") else None
            name = name if name not in seen else None
            seen.add(name)
            if t.get("type") == "bar":
                xs = [str(x) for x in t["x"]] if spec["kwargs"]["draw"] == "mix" else t["x"]
                ys = np.array(t["y"], dtype=float)
                below = np.array([base.get(x, 0.0) for x in xs]) if spec["kwargs"]["draw"] == "mix" else 0
                ax.bar(xs, ys, bottom=below, color=t["marker"]["color"], label=name, width=0.9)
                base.update({x: base.get(x, 0.0) + y for x, y in zip(xs, ys)})
            elif t.get("fill"):
                ax.fill(t["x"], t["y"], color=_hex(t["fillcolor"]), alpha=0.16, linewidth=0, label=name)
            elif "lines" in str(t.get("mode")):
                thin = "markers" not in t["mode"]
                ax.plot(t["x"], t["y"], color=_hex(t["line"]["color"]), alpha=0.35 if thin else 1, label=name,
                        linewidth=0.7 if thin else 1.8, marker=None if thin else "o", markersize=4)
            else:
                ax.plot(t["x"], t["y"], "D", markerfacecolor="white", markeredgecolor=NEAR, markersize=7, label=name)
        for shape in layout.get("shapes") or ():
            if shape.get("type") == "line" and shape.get("xref") != "paper":
                ax.plot([shape["x0"], shape["x1"]], [shape["y0"], shape["y1"]], ":", color=INK, linewidth=1.4)
        for mark in layout.get("annotations") or ():
            ax.annotate(mark["text"], (mark["x"], mark["y"]), ha="right", va="bottom", fontsize=8)
        xaxis = layout.get("xaxis") or {}
        if xaxis.get("type") == "log":
            ax.set_xscale("log")
        if spec["kwargs"]["draw"] == "patients":
            ax.set_xticks(xaxis.get("tickvals") or [], xaxis.get("ticktext") or [], rotation=60, ha="right", fontsize=6)
            ax.axhline(0, color=MUTED, linewidth=0.8)
        elif spec["kwargs"]["draw"] == "mix":
            ax.tick_params(axis="x", rotation=45)
        for axis, put in (("xaxis", ax.set_xlabel), ("yaxis", ax.set_ylabel)):
            title = (layout.get(axis) or {}).get("title")
            put((title.get("text") if isinstance(title, dict) else title) or "", fontsize=9)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=8 if spec["kwargs"]["draw"] != "patients" else 7)
        labels = ax.get_legend_handles_labels()[1]
        if labels and layout.get("showlegend") is not False:
            ax.legend(frameon=False, fontsize=8, loc="center left", bbox_to_anchor=(1.02, 0.5))
    if spec.get("title"):
        ax.set_title(str(spec["title"]), fontsize=9, loc="left", pad=16 if heat and layout.get("annotations") else 6)
    out = io.BytesIO()
    plot.savefig(out, format=fmt, dpi=300, bbox_inches="tight")
    return out.getvalue()


def _hex(color) -> str:
    """The opaque color of an `rgba(...)`: matplotlib takes the alpha apart."""
    if not str(color).startswith("rgba("):
        return color
    r, g, b = (int(float(v)) for v in str(color)[5:].split(",")[:3])
    return f"#{r:02x}{g:02x}{b:02x}"
