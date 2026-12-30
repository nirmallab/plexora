"""What each sample holds, sample by sample: cells per mm² (Cell composition) and a marker's brightness inside one
kind of cell (Marker expression). No `pl` function draws either, so the page does.

Every number is SCIMAP Pro's: the counts and the tissue area of `tl.cellDensity`, the means of `pl.heatmap`. Nothing
here is a test; Compare groups is.
"""
from __future__ import annotations

import os
import threading

INK, MUTED, GRAY = "#344054", "#6b7689", "#d3d8e0"
#: Above this many bars or columns the names are on the hover, not under the axis.
NAMED = 80
#: An image with fewer cells of the chosen kind has no mean to read.
FEWEST = 10
#: The order by how many cells a sample has, rather than by one kind of them.
TOTAL = "__cells__"
#: The color's end, in standard deviations.
LIMIT = 2.5
SCALE = [[0.0, "#2166ac"], [0.25, "#67a9cf"], [0.5, "#f7f7f7"], [0.75, "#ef8a62"], [1.0, "#b2182b"]]

_CACHE, _LOCK = {}, threading.Lock()


def _held(path, name, make):
    """`make()`, kept while the file is the same: sorting and grouping ask for the same table many times."""
    try:
        stamp = (str(path), os.stat(path).st_mtime_ns, name)
    except (OSError, TypeError):
        return make()
    with _LOCK:
        if stamp in _CACHE:
            return _CACHE[stamp]
    made = make()
    with _LOCK:
        if len(_CACHE) > 24:
            _CACHE.clear()
        _CACHE[stamp] = made
    return made


def of_images(path, c, column) -> dict:
    from plexora.plugins.scimap.server import results

    return _held(path, f"{c.image}\0{column}", lambda: results.image_values(path, {"image_column": c.image}, column))


def counts(path, c):
    """Cells of each kind (columns) in each image (rows)."""
    from plexora.plugins.scimap.server import results

    return _held(path, f"counts\0{c.image}\0{c.source}",
                 lambda: results.counts_by_image(path, c.source, {"image_column": c.image}))


def placed(path, c):
    """`(cells of each kind per image, tissue area in mm² per image)`, both `tl.cellDensity`'s."""
    from plexora.plugins.scimap.server import results

    work = {"image_column": c.image, "x_column": c.x, "y_column": c.y}
    d = c.density
    return _held(path, f"density\0{c.image}\0{c.source}\0{c.x}\0{d['microns']}\0{d.get('bin')}\0{d.get('tissue')}",
                 lambda: results.density_counts(path, c.source, work, d))


def pooled(path, c, table, per):
    """`table` (a row per image) with the images of one patient added up, and `{row: its images}`."""
    of = of_images(path, c, per) if per and per != c.image else {}
    names = [of.get(str(i), str(i)) for i in table.index]
    held = {}
    for image, name in zip(table.index, names):
        held.setdefault(name, []).append(str(image))
    out = table.groupby(names, sort=False).sum()
    return out, held


def groups_of(path, c, by, held) -> dict:
    """`{row: group}` of a sample column. A patient whose images sit in two groups has none."""
    if not by:
        return {}
    of, out = of_images(path, c, by), {}
    for name, images in held.items():
        found = {of[i] for i in images if i in of}
        if len(found) == 1:
            out[name] = found.pop()
    return out


def ordered(names, groups, value=None) -> list:
    """The rows group by group, by name, or the highest `value` first inside each group; one with no value last."""
    from plexora.plugins.scimap.server.results import natural

    names, order = natural(names), natural(set(groups.values()))
    if value is not None:
        names = sorted(names, key=lambda n: (value.get(n) is None or value[n] != value[n], -(value.get(n) or 0.0)))
    return sorted(names, key=lambda n: order.index(groups[n]) if n in groups else len(order))


def bar_order(path, c, per, sort, kinds, method) -> list | None:
    """The bars of Stacked share or Counts, the highest first: by one kind (its share among the kinds shown, or its
    cells), or by how many cells a bar holds. None for no order of its own."""
    table = counts(path, c)
    table = table[[k for k in table.columns if not kinds or k in set(kinds)]]
    if sort != TOTAL and sort not in table.columns:
        return None
    table, held = pooled(path, c, table, per)
    total = table.sum(axis=1)
    value = total if sort == TOTAL else table[sort] / total.where(total > 0) if method == "percent" else table[sort]
    return ordered(table.index, {}, value.to_dict())


def _column_names(names, groups) -> dict:
    """The axis under a sample a column: every name, or none past `NAMED` (they are on the hover)."""
    many = len(names) > NAMED
    return {"type": "category", "categoryorder": "array", "categoryarray": list(names), "side": "bottom",
            **({"showticklabels": False} if many else {"tickangle": -45 if len(names) > 8 else 0, "ticklabeloverflow": "allow"})}


def _marks(names, groups) -> tuple:
    """Each group's name and its number of samples over its columns, and a gap after it."""
    from plexora.plugins.scimap.server.results import natural

    notes, lines, at = [], [], 0
    for g in natural(set(groups.values())):
        n = sum(1 for i in names if groups.get(i) == g)
        notes.append({"name": "column group", "text": f"{g} ({n})", "x": at + (n - 1) / 2, "xref": "x", "y": 1.0,
                      "yref": "paper", "yanchor": "bottom", "showarrow": False, "font": {"size": 11, "color": INK}})
        at += n
        if at < len(names):
            lines.append({"type": "line", "xref": "x", "yref": "paper", "x0": at - 0.5, "x1": at - 0.5, "y0": 0, "y1": 1,
                          "line": {"color": MUTED, "width": 1, "dash": "dot"}})
    return notes, lines


def _said(name, groups) -> str:
    return name + (f" · {groups[name]}" if name in groups else "")


def _finish(raw, spec) -> dict:
    from plexora.plugins.scimap.server import figures

    fig, _ = figures.restyle(raw, {**spec, "own": True})
    return fig


def _count(n, word) -> str:
    from plexora.plugins.scimap.server.headlines import plural

    return f"{n} {plural(n, word)}"


def _dense_facts(cells, per) -> dict:
    """What the plot's own numbers say: the most and least crowded sample, and the two samples where a kind's share
    and its cells per mm² point opposite ways the most: the most common kind first, none under a tenth of the cells."""
    out, total = {"n": len(per)}, per.sum(axis=1)
    if len(per) < 2 or per.shape[1] < 2:
        k = per.columns[0]
        return {**out, "one": k, "most": [str(per[k].idxmax()), float(per[k].max())],
                "least": [str(per[k].idxmin()), float(per[k].min())]} if len(per) > 1 else out
    out.update(most=[str(total.idxmax()), float(total.max())], least=[str(total.idxmin()), float(total.min())])
    held, whole = cells.sum(), cells.sum(axis=1)
    for kind in held[held >= 0.1 * held.sum()].sort_values(ascending=False).index:
        share, dense, best = (cells[kind] / whole.where(whole > 0)).to_dict(), per[kind].to_dict(), None
        names = [n for n in dense if share[n] and share[n] == share[n] and dense[n] > 0]
        for a in names:
            for b in names:
                # `a` holds the smaller share and the more cells per mm².
                gap = min(share[b] / share[a], dense[a] / dense[b])
                if gap >= 1.25 and (best is None or gap > best[0]):
                    best = (gap, a, b)
        if best:
            _gap, a, b = best
            return {**out, "against": {"kind": str(kind), "less": [str(a), 100 * share[a], dense[a]],
                                       "more": [str(b), 100 * share[b], dense[b]]}}
    return out


def dense_facts(path, c) -> dict:
    """The same for the table: every image, every kind."""
    cells, area = placed(path, c)
    cells, area = cells[area > 0], area[area > 0]
    return {**_dense_facts(cells, cells.div(area, axis=0)), "word": "image"}


def density(spec, path, c, word) -> dict:
    """Cells per mm² of tissue in each sample, the kinds stacked; one kind alone when one is chosen."""
    from plexora.plugins.scimap.server.results import natural

    kw = spec["kwargs"]
    cells, area = placed(path, c)
    wanted = [i for i in cells.index if not kw.get("images") or i in set(kw["images"])]
    cells, area = cells.loc[wanted], area.loc[wanted]
    kinds = [k for k in kw["order"] if k in cells.columns] or natural(list(cells.columns))
    joined = cells.assign(**{"\0area": area})
    joined, held = pooled(path, c, joined, kw.get("per"))
    area = joined.pop("\0area")
    joined, area = joined[area > 0], area[area > 0]
    per = joined.div(area, axis=0)
    groups = {n: g for n, g in groups_of(path, c, kw.get("by"), held).items() if n in per.index}
    sort = kw.get("sort")
    value = per[kinds].sum(axis=1) if sort == TOTAL else per[sort] if sort in per.columns else None
    names = ordered(per.index, groups, None if value is None else value.to_dict())
    kinds = [k for k in kinds if k == sort] + [k for k in kinds if k != sort]  # on the axis, where its order shows
    facts = _dense_facts(joined[kinds], per[kinds])
    data = []
    for k in kinds:
        hover = [f"{_said(n, groups)}<br><b>{k}</b><br>{per.at[n, k]:,.0f} per mm²<br>{int(joined.at[n, k]):,} cells in "
                 f"{area[n]:.2f} mm²" + (f" ({_count(len(held[n]), 'image')})" if len(held[n]) > 1 else "") for n in names]
        data.append({"type": "bar", "name": k, "x": names, "y": [round(float(per.at[n, k]), 1) for n in names],
                     "marker": {"color": (kw.get("colors") or {}).get(k) or GRAY}, "customdata": hover,
                     "hovertemplate": "%{customdata}<extra></extra>"})
    notes, lines = _marks(names, groups)
    raw = {"data": data, "layout": {
        "barmode": "stack", "bargap": 0.15, "hovermode": "closest", "showlegend": len(kinds) > 1,
        "legend": {"traceorder": "reversed"}, "annotations": notes, "shapes": lines,
        "xaxis": {**_column_names(names, groups), "title": {"text": word[:1].upper() + word[1:]}},
        "yaxis": {"title": {"text": "Cells per mm²"}, "tickformat": ",d"}}}
    side = float((c.density or {}).get("bin") or 50)
    return {"figure": _finish(raw, spec), "shows": {}, "sampled": {**facts, "word": word},
            "note": f"{_count(len(names), word)} · Area: the {side:g} µm squares that hold a cell"
                    " · Empty glass is not counted"}


def means(path, c, layer, log, within) -> tuple:
    """`(each marker's mean in each image, cells read per image)`, over every cell or one kind of them."""
    from plexora.plugins.scimap.server import figures

    def make():
        kw = {"groupBy": c.image, "layer": layer, "standardScale": None, "clusterRows": False, "clusterColumns": False,
              "_log": log or None, "_within": [c.group, within] if within else None}
        frame = figures._call({"fn": "heatmap", "kwargs": kw}, path, returnData=True)  # noqa: SLF001
        frame.index, frame.columns = [str(i) for i in frame.index], [str(m) for m in frame.columns]
        return frame

    table = counts(path, c)
    n = table[within] if within else table.sum(axis=1)
    return _held(path, f"means\0{c.image}\0{c.group}\0{layer}\0{log}\0{within}", make), n


def by_image(spec, path, c, word) -> dict:
    """Every marker (rows) in every image (columns), inside one kind of cell: its mean against the other images."""
    import numpy as np

    kw = spec["kwargs"]
    within = kw.get("within")
    frame, n = means(path, c, kw.get("layer"), kw.get("log"), within)
    markers = [m for m in kw["markers"] if m in frame.columns]
    frame = frame[markers]
    frame = frame[[int(n.get(i, 0)) >= FEWEST for i in frame.index]]
    few = [str(i) for i in n.index if int(n[i]) < FEWEST]
    if frame.empty:
        raise ValueError(f"No image holds {FEWEST} of these cells.")
    groups = groups_of(path, c, kw.get("by"), {i: [i] for i in frame.index})
    sort = kw.get("sort")
    whole = frame
    if kw.get("most") and len(markers) > int(kw["most"]) and len(frame) > 1:
        # Hundreds of genes and none chosen: those whose mean differs most between the images.
        markers = [str(m) for m in frame.std(axis=0).sort_values(ascending=False).index[:int(kw["most"])]]
        frame = frame[markers]
    names = ordered(frame.index, groups, whole[sort].to_dict() if sort in whole.columns else None)
    values = frame.loc[names].to_numpy(float)
    spread = np.nanstd(values, axis=0)
    z = (values - np.nanmean(values, axis=0)) / np.where(spread > 0, spread, np.nan)
    cells = within or "every cell"
    hover = [[f"{_said(i, groups)}<br><b>{m}</b> in {cells}<br>Mean {values[a, b]:.2f}"
              + (f", {z[a, b]:+.1f} SD from the average image" if z[a, b] == z[a, b] else "")
              + f"<br>{int(n[i]):,} cells" for a, i in enumerate(names)] for b, m in enumerate(markers)]
    data = [{"type": "heatmap", "x": names, "y": markers, "zmin": -LIMIT, "zmax": LIMIT, "colorscale": SCALE,
             "z": [[None if v != v else round(float(v), 3) for v in row] for row in z.T], "customdata": hover,
             "hovertemplate": "%{customdata}<extra></extra>", "hoverongaps": False, "xgap": 1 if len(names) <= NAMED else 0, "ygap": 1,
             "colorbar": {"title": {"text": "Against the other images (SD)", "side": "right"}, "x": 1.01,
                          "tickvals": [-2, 0, 2], "ticktext": ["-2<br>" + ("dimmer" if c.imaging else "lower"), "0", "+2<br>" + ("brighter" if c.imaging else "higher")]}}]
    notes, lines = _marks(names, groups)
    raw = {"data": data, "layout": {
        "annotations": notes, "shapes": [{**s, "line": {"color": "#ffffff", "width": 5}} for s in lines],
        "xaxis": {**_column_names(names, groups), "title": {"text": "Image"}},
        "yaxis": {"type": "category", "categoryorder": "array", "categoryarray": markers, "autorange": "reversed"}}}
    out = _finish(raw, spec)
    note = f"Reads {kw['reads']} · each {'marker' if c.imaging else 'gene'} against its own mean over {_count(len(names), 'image')}"
    if few:
        note += f" · {_count(len(few), 'image')} with fewer than {FEWEST} of these cells left out"
    facts = {"n": len(names), "within": within, "markers": len(markers)}
    lead = sort if sort in markers else None
    if lead and len(names) > 1:
        col = whole[lead]
        facts["lead"] = [lead, str(col.idxmax()), float(col.max()), str(col.idxmin()), float(col.min())]
    if len(markers) >= 6 and len(names) > 2:
        # An image bright in nearly every marker is a brighter stain before it is a biology.
        with np.errstate(invalid="ignore"):
            up = (z > 0.5).sum(axis=1)
        at = int(np.argmax(up))
        if up[at] >= 0.75 * len(markers):
            facts["bright"] = [names[at], int(up[at])]
    return {"figure": out, "shows": {"markers": markers}, "sampled": facts, "note": note}


#: The color of an average, from the lowest shown to the highest.
RISING = [[0.0, "#f7f7f7"], [0.5, "#ef8a62"], [1.0, "#b2182b"]]


def type_means(path, c, layer, log) -> tuple:
    """`(every marker's mean in each cell type of each image, the cells behind each)`: SCIMAP Pro's own table of the
    groups, in one pass over the cells. Raw intensities are averaged as they are, and the average is logged."""
    import numpy as np

    from plexora.plugins.scimap.server.adapter import scimappro

    def make():
        import pandas as pd

        sm = scimappro()
        made = sm.tl.pseudobulk(str(path), groupBy=[c.image, c.group], layer=None if layer in (None, "X") else layer,
                                aggregate="mean", minCells=FEWEST, verbose=False, progress=False)
        values = made.X.toarray() if hasattr(made.X, "toarray") else np.asarray(made.X)
        index = pd.MultiIndex.from_arrays([made.obs[c.group].astype(str), made.obs[c.image].astype(str)])
        frame = pd.DataFrame(np.log1p(np.clip(values, 0, None)) if log else values, index=index,
                             columns=[str(m) for m in made.var_names], dtype="float32")
        return frame, pd.Series(made.obs["n_cells"].to_numpy(), index=index)

    return _held(path, f"types\0{c.image}\0{c.group}\0{layer}\0{log}", make)


def by_type(spec, path, c, word) -> dict:
    """One marker in every cell type (rows) of every image (columns): whether the same cells carry it everywhere."""
    from plexora.plugins.scimap.server.results import natural

    kw = spec["kwargs"]
    marker = kw["markers"][0]
    frame, n = type_means(path, c, kw.get("layer"), kw.get("log"))
    if marker not in frame.columns or frame.empty:
        raise ValueError(f"No image holds {FEWEST} cells of a type.")
    held = frame[marker].unstack()
    kinds = [k for k in natural(c.groups) if k in held.index]
    groups = groups_of(path, c, kw.get("by"), {i: [i] for i in held.columns})
    names = ordered(held.columns, groups, None)
    held, cells = held.loc[kinds, names], n.unstack().reindex(index=kinds, columns=names)
    top = float(held.max().max())
    low = float(held.min().min())    # intensities never start at none: from 0, every type looked alike
    hover = [[f"{_said(i, groups)}<br><b>{marker}</b> in {k}<br>" + (
        f"Mean {held.at[k, i]:.2f}<br>{int(cells.at[k, i]):,} cells" if held.at[k, i] == held.at[k, i]
        else f"Fewer than {FEWEST} cells") for i in names] for k in kinds]
    data = [{"type": "heatmap", "x": names, "y": kinds, "zmin": low, "zmax": top if top > low else low + 1, "colorscale": RISING,
             "z": [[None if v != v else round(float(v), 3) for v in row] for row in held.to_numpy()], "customdata": hover,
             "hovertemplate": "%{customdata}<extra></extra>", "hoverongaps": False, "xgap": 1 if len(names) <= NAMED else 0,
             "ygap": 1, "colorbar": {"title": {"text": f"Mean {marker}", "side": "right"}, "x": 1.01}}]
    notes, lines = _marks(names, groups)
    raw = {"data": data, "layout": {
        "annotations": notes, "shapes": [{**s, "line": {"color": "#ffffff", "width": 5}} for s in lines],
        "xaxis": {**_column_names(names, groups), "title": {"text": "Image"}},
        "yaxis": {"type": "category", "categoryorder": "array", "categoryarray": kinds, "autorange": "reversed"}}}
    note = f"Reads {kw['reads']} · mean of the cells"
    if held.isna().any().any():
        note += f" · blank: fewer than {FEWEST} cells of that type"
    leads = held.idxmax().dropna()
    first = leads.value_counts()
    facts = {"n": len(names), "marker": marker, "first": str(first.index[0]), "in": int(first.iloc[0])} if len(first) else {}
    return {"figure": _finish(raw, spec), "shows": {"markers": [marker]}, "sampled": facts, "note": note}


DRAWN = {"density": density, "by_image": by_image, "by_type": by_type}


def entry(spec, path, c) -> dict:
    """One plot: `{figure, note, shows, call}`. `call` is the SCIMAP Pro line its numbers come from."""
    kw = spec["kwargs"]
    word = kw["per"] if kw.get("per") and kw["per"] != c.image else "image"
    made = DRAWN[kw["draw"]](spec, path, c, word)
    if kw["draw"] == "density":
        call = (f"sm.tl.cellDensity(adata, phenotype={c.source!r}, imageId={c.image!r}, xCoordinate={c.x!r}, "
                f"yCoordinate={c.y!r}, micronsPerUnit={(c.density or {}).get('microns')!r}, "
                f"binSize={float((c.density or {}).get('bin') or 50)!r})")
    elif kw["draw"] == "by_type":
        call = (f"sm.tl.pseudobulk(adata, groupBy=[{c.image!r}, {c.group!r}], layer={kw.get('layer')!r}, aggregate='mean', "
                f"minCells={FEWEST})[:, {kw['markers'][0]!r}]")
    else:
        of = f"adata[adata.obs[{c.group!r}] == {kw['within']!r}]" if kw.get("within") else "adata"
        call = f"sm.pl.heatmap({of}, groupBy={c.image!r}, layer={kw.get('layer')!r}, returnData=True)"
    return {**made, "call": call + "  # its numbers, drawn by the page"}


def export(spec, path, c, fmt, hidden=()) -> bytes:
    """The plot as a file, through matplotlib, less what a legend click hid."""
    import io

    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.figure import Figure

    fig = entry(spec, path, c)["figure"]
    gone = {str(v) for v in hidden or ()}
    data = [t for t in fig["data"] if str(t.get("name")) not in gone] or fig["data"]
    layout = fig["layout"]
    names = list(data[0]["x"])
    wide = max(4.0, min(24.0, 2.6 + 0.17 * len(names)))
    if data[0]["type"] == "heatmap":
        t = data[0]
        z = np.array([[np.nan if v is None else v for v in row] for row in t["z"]], dtype=float)
        plot = Figure(figsize=(wide, max(2.4, min(24, 1.6 + 0.22 * len(t["y"])))))
        ax = plot.subplots()
        cmap = LinearSegmentedColormap.from_list("brightness", [(a, b) for a, b in t["colorscale"]])
        drawn = ax.imshow(np.ma.masked_invalid(z), cmap=cmap, vmin=t["zmin"], vmax=t["zmax"], aspect="auto",
                          interpolation="nearest")
        ax.set_yticks(range(len(t["y"])), t["y"], fontsize=8)
        bar = plot.colorbar(drawn, ax=ax, fraction=0.03, pad=0.02)
        bar.set_label(t["colorbar"]["title"]["text"], fontsize=8)
        bar.ax.tick_params(labelsize=8)
        bar.outline.set_visible(False)
    else:
        plot = Figure(figsize=(wide, 3.8))
        ax = plot.subplots()
        below = np.zeros(len(names))
        for t in data:
            y = np.array(t["y"], dtype=float)
            ax.bar(range(len(names)), y, bottom=below, color=t["marker"]["color"], label=t["name"], width=0.85)
            below += y
        ax.set_ylabel("Cells per mm²", fontsize=9)
        ax.yaxis.set_major_formatter(lambda v, _at: f"{v:,.0f}")
        ax.set_xlim(-0.6, len(names) - 0.4)
        ax.tick_params(axis="y", labelsize=8)
        if len(data) > 1:
            handles, labels = ax.get_legend_handles_labels()
            ax.legend(handles[::-1], labels[::-1], frameon=False, fontsize=8, loc="center left", bbox_to_anchor=(1.01, 0.5))
    if len(names) > NAMED:
        ax.set_xticks([])
        ax.set_xlabel(f"{len(names)} {str((layout['xaxis'].get('title') or {}).get('text') or 'image').lower()}s", fontsize=9)
    else:
        ax.set_xticks(range(len(names)), names, rotation=45, ha="right", rotation_mode="anchor", fontsize=7)
    for mark in layout.get("annotations") or ():
        ax.text(float(mark["x"]), 1.01, mark["text"], ha="center", va="bottom", fontsize=8,
                transform=ax.get_xaxis_transform())
    for shape in layout.get("shapes") or ():
        ax.axvline(float(shape["x0"]), color=shape["line"]["color"], linewidth=0.8 if data[0]["type"] == "bar" else 3,
                   linestyle=":" if data[0]["type"] == "bar" else "-")
    for side in ("top", "right") if data[0]["type"] == "bar" else ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    if spec.get("title"):
        ax.set_title(str(spec["title"]), fontsize=9, loc="left", pad=18 if layout.get("annotations") else 6)
    out = io.BytesIO()
    plot.savefig(out, format=fmt, dpi=300, bbox_inches="tight")
    return out.getvalue()
