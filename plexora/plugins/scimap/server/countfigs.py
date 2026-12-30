"""The steps that prepare counts, drawn so that one can see whether they worked: how many counts each cell held and the
total it was scaled to, one gene at a time after that (Normalize), and what each principal component explains and
whether it follows the counts (PCA & neighbors). No `pl` function draws these, so the page does.

Every number is SCIMAP Pro's: `pp.qcMetrics`' counts per cell, the logged layer, `pp.pca`'s variance ratios and its
`covariate` table. The page only reads percentiles of the first. Nothing here is a test.
"""
from __future__ import annotations

import math

from plexora.plugins.scimap.server.samplefigs import GRAY, INK, MUTED, NAMED, _column_names, _count, _finish, _held, _marks, _said, ordered

BLUE, AMBER = "#4e79a7", "#c2742f"
#: The counts per cell `pp.qcMetrics` writes, which Normalize scales away.
TOTAL = "total_counts"
#: A leading component this close to the counts per cell (rank correlation) still sets cells apart by how much was read.
FOLLOWS = 0.7
#: The components looked at for that: the ones that weigh the most in who is whose neighbor.
LEADING = 3
#: A total this many times the middle cell's counts makes a gene seen once in a small cell read high.
FAR = 5.0
#: Genes drawn at once, and the bins of each.
GENES, BINS = 6, 40


def depth(path, image) -> dict:
    """Counts per cell before they were scaled, `{image: {n, p5, p25, p50, p75, p95}}`, and the same over every cell."""
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    def make():
        frame = pd.DataFrame({"i": np.asarray(results.obs_column(path, image)).astype(str),
                              "v": np.asarray(results.obs_column(path, TOTAL), dtype=float)})
        frame = frame[np.isfinite(frame["v"])]
        at = [0.05, 0.25, 0.5, 0.75, 0.95]
        names = ["p5", "p25", "p50", "p75", "p95"]
        table = frame.groupby("i")["v"].quantile(at).unstack()
        table.columns = names
        table["n"] = frame.groupby("i").size()
        whole = dict(zip(names, (float(v) for v in frame["v"].quantile(at))))
        return {"images": table.to_dict("index"), "all": {**whole, "n": int(len(frame))}}

    return _held(path, f"depth\0{image}", make)


def middle(path, layer="X") -> float:
    """What the middle cell holds in all of `layer` (raw counts), read a run of cells at a time."""
    import numpy as np

    from plexora.plugins.scimap.server import pyworker, working

    def make():
        with working.reading(path):
            return float(np.median(np.concatenate([np.asarray(part.sum(axis=1)).ravel()
                                                   for _a, _b, part in pyworker.blocks_of(path)(layer)])))

    return _held(path, f"middle\0{layer}", make)


def near(value) -> int:
    """A round total close to `value`: 189 -> 200, 340 -> 300, 1,450 -> 1,500."""
    if not value or value <= 0:
        return 0
    power = 10.0 ** math.floor(math.log10(value))
    return int(round(min((s * power for s in (1, 1.5, 2, 3, 5, 7.5, 10)), key=lambda s: abs(math.log(s / value)))))


def followed(rows) -> dict | None:
    """The leading component that follows the counts per cell the most: `{component, r}`; None when not measured."""
    lead = [r for r in rows or () if int(r["component"]) <= LEADING and r.get("r") is not None]
    return max(lead, key=lambda r: abs(r["r"])) if lead else None


def components(path) -> list:
    """`[{component, share, r}]` of the stored PCA: the share of the variance each explains, and its rank correlation
    with the counts per cell where SCIMAP Pro measured it (`pp.pca(covariate=)`)."""
    import numpy as np

    from plexora.plugins.scimap.server import results

    def make():
        table = None
        try:
            table = results._uns_frame(path, "X_pca_covariate")  # noqa: SLF001
        except KeyError:
            pass
        if table is not None and hasattr(table, "columns"):
            return [{"component": int(c), "share": _number(v), "r": _number(r)} for c, v, r in
                    zip(table["component"], table["varianceRatio"], table["spearman"])]
        held = results._uns_dict(path, "pca")  # noqa: SLF001
        if (held.get("label") or "X_pca") != "X_pca":
            return []       # one key for every PCA: Batch correction's own replaced it
        return [{"component": i + 1, "share": _number(v), "r": None}
                for i, v in enumerate(np.asarray(held.get("variance_ratio", ())).reshape(-1))]

    return _held(path, "components", make)


def _number(v):
    v = float(v)
    return v if math.isfinite(v) else None


def draw_depth(spec, path, c) -> dict:
    """Counts per cell, a column per image: the middle half of its cells, the middle cell, and nine cells in ten."""
    from plexora.plugins.scimap.server import samplefigs

    kw = spec["kwargs"]
    held = depth(path, c.image)
    rows, whole = held["images"], held["all"]
    groups = samplefigs.groups_of(path, c, kw.get("by"), {i: [i] for i in rows})
    names = ordered(list(rows), groups, {i: r["p50"] for i, r in rows.items()} if kw.get("sort") else None)
    at, target = list(range(len(names))), float(kw["target"])
    floor = lambda v: max(1.0, float(v))  # noqa: E731 -- a log axis has no zero
    hover = [f"{_said(i, groups)}<br><b>{rows[i]['p50']:,.0f}</b> counts in the middle cell<br>"
             f"{rows[i]['p25']:,.0f} to {rows[i]['p75']:,.0f} in the middle half<br>{int(rows[i]['n']):,} cells" for i in names]
    ends = {"x": [], "y": []}
    for i in names:
        ends["x"] += [i, i, None]
        ends["y"] += [floor(rows[i]["p5"]), floor(rows[i]["p95"]), None]
    data = [
        {"type": "scatter", "mode": "lines", "name": "Nine cells in ten", "x": ends["x"], "y": ends["y"],
         "line": {"color": GRAY, "width": 3}, "hoverinfo": "skip"},
        {"type": "bar", "name": "The middle half", "x": names, "base": [floor(rows[i]["p25"]) for i in names],
         "y": [max(0.0, floor(rows[i]["p75"]) - floor(rows[i]["p25"])) for i in names],
         "marker": {"color": BLUE, "opacity": 0.45}, "width": 0.6, "customdata": hover,
         "hovertemplate": "%{customdata}<extra></extra>"},
        # A thin bar, as wide as its box at any number of images: a marker would keep its size.
        {"type": "bar", "name": "The middle cell", "x": names, "base": [0.98 * floor(rows[i]["p50"]) for i in names],
         "y": [0.04 * floor(rows[i]["p50"]) for i in names], "marker": {"color": INK}, "width": 0.6, "customdata": hover,
         "hovertemplate": "%{customdata}<extra></extra>"}]
    notes, lines = _marks(names, groups)
    low = min((floor(r["p5"]) for r in rows.values()), default=1.0)
    high = max([target] + [floor(r["p95"]) for r in rows.values()])
    span = [math.log10(low) - 0.12, math.log10(high) + 0.18]
    lines.append({"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": target, "y1": target,
                  "line": {"color": AMBER, "width": 2, "dash": "dash"}})
    if target > 1.2 * max((floor(r["p95"]) for r in rows.values()), default=1.0):
        notes.append({"name": "target", "text": f"Every cell scaled to {target:,.0f}", "x": 0, "xref": "paper",
                      "xanchor": "left", "y": math.log10(target), "yref": "y", "yanchor": "bottom", "showarrow": False,
                      "font": {"size": 12, "color": AMBER}})
    else:  # the line runs through the boxes: words on it would cover them
        data.append({"type": "scatter", "mode": "lines", "name": f"Scaled to {target:,.0f}", "x": [None], "y": [None],
                     "line": {"color": AMBER, "width": 2, "dash": "dash"}, "hoverinfo": "skip"})
    ticks = [v for p in range(0, 8) for v in (10 ** p, 3 * 10 ** p) if span[0] <= math.log10(v) <= span[1]]
    raw = {"data": data, "layout": {
        "hovermode": "closest", "showlegend": True, "annotations": notes, "shapes": lines, "bargap": 0.3, "barmode": "overlay",
        "xaxis": {**_column_names(names, groups), "title": {"text": "Image"}, "range": [-0.6, len(at) - 0.4]},
        "yaxis": {"type": "log", "range": span, "tickvals": ticks, "ticktext": [f"{t:,}" for t in ticks],
                  "title": {"text": "Counts per cell, before scaling"}}}}
    most, least = max(rows, key=lambda i: rows[i]["p50"]), min(rows, key=lambda i: rows[i]["p50"])
    facts = {"n": len(rows), "middle": whole["p50"], "p25": whole["p25"], "p75": whole["p75"], "target": target,
             "most": [most, rows[most]["p50"]], "least": [least, rows[least]["p50"]]}
    return {"figure": _finish(raw, spec), "shows": {}, "counted": facts,
            "note": f"{_count(len(rows), 'image')}, {whole['n']:,} cells · the counts are kept as they were in "
                    f"{kw.get('source') or 'X'}"}


def draw_genes(spec, path, c) -> dict:
    """One panel per gene: the cells that carry it, by their value after scaling and the log. The cells without it are a
    number, not a bar: they are most of the cells of most genes, and one bar of them flattens the rest."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding, results

    kw = spec["kwargs"]
    genes = [g for g in kw["markers"] if g in c.markers][:GENES]
    work = {"path": str(path), "markers": c.markers, "layers": c.layers}
    keep, images = None, set(kw.get("images") or ())
    if images:
        keep = np.isin(np.asarray(results.obs_column(path, c.image)).astype(str), list(images))
    across = min(3, len(genes)) or 1
    down = math.ceil(len(genes) / across) or 1
    data, notes, axes, facts = [], [], {}, []
    values = [embedding.marker_values(work, g, kw["layer"]) for g in genes]
    values = [v[keep] if keep is not None else v for v in values]
    top = max((float(v.max()) for v in values if len(v)), default=1.0) or 1.0
    edges = np.linspace(0, top, BINS + 1)
    gap_x, gap_y = 0.06, 0.24 if down > 1 else 0.0
    head = 0.06  # the first row's names, inside the plot
    wide, tall = (1 - gap_x * (across - 1)) / across, (1 - head - gap_y * (down - 1)) / down
    for i, (g, v) in enumerate(zip(genes, values)):
        have = v[v > 0]
        share = len(have) / max(1, len(v))
        counts, _ = np.histogram(have, bins=edges)
        s, a, b = "" if i == 0 else str(i + 1), i % across, i // across
        x0, y1 = a * (wide + gap_x), 1 - head - b * (tall + gap_y)
        data.append({"type": "bar", "name": g, "x": ((edges[1:] + edges[:-1]) / 2).round(3).tolist(), "y": counts.tolist(),
                     "width": float(edges[1] - edges[0]), "marker": {"color": BLUE}, "xaxis": "x" + s, "yaxis": "y" + s,
                     "hovertemplate": f"<b>{g}</b><br>Value %{{x:.1f}}: %{{y:,}} cells<extra></extra>"})
        axes["xaxis" + s] = {"domain": [x0, x0 + wide], "anchor": "y" + s, "range": [0, top * 1.02],
                             "title": {"text": "Value after the log"} if b == down - 1 else {"text": ""}}
        axes["yaxis" + s] = {"domain": [y1 - tall, y1], "anchor": "x" + s, "rangemode": "tozero",
                             "title": {"text": "Cells" if a == 0 else ""}}
        notes.append({"name": "gene", "text": f"<b>{g}</b> in {100 * share:.0f}% of cells", "x": x0, "xref": "paper",
                      "xanchor": "left", "y": y1, "yref": "paper", "yanchor": "bottom", "showarrow": False,
                      "font": {"size": 12, "color": INK}})
        facts.append([g, 100 * share])
    raw = {"data": data, "layout": {"showlegend": False, "bargap": 0, "annotations": notes, "hovermode": "closest", **axes}}
    n = int(keep.sum()) if keep is not None else (len(values[0]) if values else 0)
    return {"figure": _finish(raw, spec), "shows": {"markers": genes}, "carried": facts,
            "note": f"{n:,} cells · reads {kw['reads']} · the cells with none of a gene are counted, not drawn"}


def draw_components(spec, path, c) -> dict:
    """The share of the variance each component explains, in order; the ones that follow the counts per cell apart."""
    rows = components(path)
    if not rows:
        raise ValueError("The components' variance is no longer stored: run PCA & neighbors again.")
    shares = [100 * (r["share"] or 0.0) for r in rows]
    measured = any(r["r"] is not None for r in rows)
    data = []
    for name, color, held in (("Component", BLUE, [r for r in rows if r["r"] is None or abs(r["r"]) < FOLLOWS]),
                              ("Follows the counts per cell", AMBER, [r for r in rows if r["r"] is not None and abs(r["r"]) >= FOLLOWS])):
        if not held:
            continue
        hover = [f"<b>Component {r['component']}</b><br>{100 * (r['share'] or 0):.2f}% of the variance<br>"
                 f"{sum(shares[:r['component']]):.1f}% with the ones before it"
                 + (f"<br>Follows the counts per cell: {abs(r['r']):.2f} (0 not at all, 1 fully)" if r["r"] is not None else "") for r in held]
        data.append({"type": "bar", "name": name, "x": [r["component"] for r in held],
                     "y": [round(100 * (r["share"] or 0), 3) for r in held], "marker": {"color": color}, "width": 0.7,
                     "customdata": hover, "hovertemplate": "%{customdata}<extra></extra>"})
    n = len(rows)
    step = 1 if n <= 30 else 5 if n <= 100 else 20
    raw = {"data": data, "layout": {
        "barmode": "overlay", "bargap": 0.3, "hovermode": "closest", "showlegend": len(data) > 1,
        "xaxis": {"title": {"text": "Component"}, "range": [0.4, n + 0.6],
                  "tickvals": [v for v in range(1, n + 1) if step == 1 or v == 1 or v % step == 0]},
        "yaxis": {"title": {"text": "Share of the variance (%)"}, "rangemode": "tozero"}}}
    facts = {"n": n, "kept": sum(shares), "first": shares[0], "last": shares[-1], "follows": followed(rows), "measured": measured}
    return {"figure": _finish(raw, spec), "shows": {}, "explained": facts,
            "note": f"{n} components kept, {sum(shares):.1f}% of the variance in all"}


DRAWN = {"depth": draw_depth, "genes": draw_genes, "components": draw_components}


def entry(spec, path, c) -> dict:
    """One plot: `{figure, note, shows, call}`. `call` is the SCIMAP Pro line its numbers come from."""
    what = spec["kwargs"]["draw"]
    call = {"depth": f"sm.pp.qcMetrics(adata, imageId={c.image!r})  # obs['{TOTAL}'], drawn by the page",
            "genes": f"sm.pl.distPlot(adata, layer={spec['kwargs'].get('layer')!r}, markers={spec['kwargs'].get('markers')!r})",
            "components": "sm.pl.pca(adata, showVariance=True)  # uns['pca']['variance_ratio'], drawn by the page"}[what]
    return {**DRAWN[what](spec, path, c), "call": call}


def top_genes(path, markers, n=GENES) -> list:
    """The genes with the most counts (`pp.qcMetrics`' table), which open the Genes view: [] when it is not stored."""
    from plexora.plugins.scimap.server import results

    def make():
        for key in ("counts_qc",):
            try:
                table = results._uns_frame(path, key)  # noqa: SLF001
            except KeyError:
                continue
            if hasattr(table, "columns") and TOTAL in table.columns:
                order = table[TOTAL].sort_values(ascending=False)
                return [str(g) for g in order.index]
        return []

    known = set(markers)
    return [g for g in _held(path, "top genes", make) if g in known][:n]


def export(spec, path, c, fmt, hidden=()) -> bytes:
    """The plot as a file, through matplotlib, from the figure the page draws."""
    import io

    from matplotlib.figure import Figure

    fig = entry(spec, path, c)["figure"]
    layout, what = fig["layout"], spec["kwargs"]["draw"]
    gone = {str(v) for v in hidden or ()}
    data = [t for t in fig["data"] if str(t.get("name")) not in gone] or fig["data"]
    if what == "genes":
        across = min(3, len(data)) or 1
        down = math.ceil(len(data) / across) or 1
        plot = Figure(figsize=(3.0 * across, 2.2 * down))
        heads = [a["text"] for a in layout["annotations"] if a.get("name") == "gene"]
        for i, t in enumerate(fig["data"]):
            ax = plot.add_subplot(down, across, i + 1)
            ax.bar(t["x"], t["y"], width=t["width"], color=BLUE)
            ax.set_title(heads[i].replace("<b>", "").replace("</b>", ""), fontsize=9, loc="left")
            ax.set_xlabel("Value after the log", fontsize=8)
            ax.set_ylabel("Cells", fontsize=8)
            _plain(ax)
        plot.tight_layout()
    else:
        names = {str(v) for t in fig["data"] for v in t["x"] if v is not None}
        wide = max(4.2, min(24.0, 2.4 + (0.17 if what == "depth" else 0.2) * len(names)))
        plot = Figure(figsize=(wide, 3.6))
        ax = plot.subplots()
        if what == "depth":
            order = layout["xaxis"]["categoryarray"]
            at = {n: i for i, n in enumerate(order)}
            for t in data:
                if t["x"] and t["x"][0] is None:
                    ax.plot([], [], color=AMBER, linestyle="--", linewidth=1.2, label=t["name"])
                elif t["type"] == "bar":
                    ax.bar([at[x] for x in t["x"]], t["y"], bottom=t["base"], width=0.6, color=t["marker"]["color"],
                           alpha=t["marker"].get("opacity", 1), label=t["name"])
                else:
                    for i in range(0, len(t["x"]), 3):
                        ax.plot([at[t["x"][i]]] * 2, t["y"][i:i + 2], color=GRAY, linewidth=1.6, zorder=0,
                                label=t["name"] if i == 0 else None)
            target = float(spec["kwargs"]["target"])
            ax.axhline(target, color=AMBER, linestyle="--", linewidth=1.2)
            for note in (n for n in layout.get("annotations") or () if n.get("name") == "target"):
                ax.text(-0.5, target * 1.05, note["text"], color=AMBER, fontsize=8, va="bottom")
            ax.set_yscale("log")
            ax.set_ylim(*(10 ** v for v in layout["yaxis"]["range"]))
            ax.yaxis.set_major_formatter(lambda v, _at: f"{v:,.0f}")
            ax.set_ylabel("Counts per cell, before scaling", fontsize=9)
            ax.set_xlim(-0.6, len(order) - 0.4)
            if len(order) > NAMED:
                ax.set_xticks([])
                ax.set_xlabel(f"{len(order)} images", fontsize=9)
            else:
                ax.set_xticks(range(len(order)), order, rotation=45, ha="right", rotation_mode="anchor", fontsize=7)
            for mark in layout["annotations"]:
                if mark.get("name") == "column group":
                    ax.text(float(mark["x"]), 1.01, mark["text"], ha="center", va="bottom", fontsize=8, color=MUTED,
                            transform=ax.get_xaxis_transform())
        else:
            for t in data:
                ax.bar(t["x"], t["y"], width=0.7, color=t["marker"]["color"], label=t["name"])
            ax.set_xlabel("Component", fontsize=9)
            ax.set_ylabel("Share of the variance (%)", fontsize=9)
        if len(data) > 1:
            ax.legend(frameon=False, fontsize=8, loc="center left", bbox_to_anchor=(1.01, 0.5))
        _plain(ax)
        if spec.get("title"):
            ax.set_title(str(spec["title"]), fontsize=9, loc="left", pad=18 if what == "depth" else 6)
    out = io.BytesIO()
    plot.savefig(out, format=fmt, dpi=300, bbox_inches="tight")
    return out.getvalue()


def _plain(ax) -> None:
    ax.tick_params(labelsize=8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
