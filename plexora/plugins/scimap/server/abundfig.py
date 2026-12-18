"""View data > Abundance: the figure as a file (MOCKUP).

The page sends what it shows -- each population, its groups and one value
per image -- and this draws it with matplotlib under SCIMAP Pro's own figure
theme (`pl._theme`: journal scale, 7 pt type, nothing wider than 7.2 in) and
writes it with SCIMAP Pro's exporter (`pl._export.exportFigure`: the figure at
the size it was laid out at, vector text, dense layers rasterised), as every
figure of the notebook is written.

The mockup counts in the page, so the values arrive in the request; the build
counts on the server and draws from there, and the drawing belongs in
`scimappro.pl` beside the other plots.
"""

from __future__ import annotations

import importlib
import math
import re
import tempfile
from pathlib import Path

FORMATS = {"png": "image/png", "pdf": "application/pdf", "svg": "image/svg+xml"}
MM = 25.4
INK = "#344054"
MUTED = "#98a2b3"


def _wrap(name, width=16) -> str:
    """A name over several lines, broken at its spaces and underscores."""
    lines, cur = [], ""
    for part in re.split(r"(?<=[ _])", str(name)):
        if cur and len((cur + part).rstrip()) > width:
            lines.append(cur.rstrip())
            cur = part
        else:
            cur += part
    if cur.strip():
        lines.append(cur.rstrip())
    return "\n".join(lines)


def _levels(pairs) -> list:
    """A level for each bracket: the shortest first, sharing a level where they do not overlap."""
    placed, out = [], []
    for pair in sorted(pairs, key=lambda p: abs(p["xb"] - p["xa"])):
        inset = abs(pair["xb"] - pair["xa"]) * 0.04
        lo, hi = min(pair["xa"], pair["xb"]) + inset, max(pair["xa"], pair["xb"]) - inset
        pair = {**pair, "xa": lo, "xb": hi}
        level = 0
        while any(lv == level and lo < b and a < hi for lv, a, b in placed):
            level += 1
        placed.append((level, lo, hi))
        out.append((level, pair))
    return out


def _p(text) -> str:
    """`0.086` as the label over a bracket: the adjusted p value."""
    text = str(text)
    return r"$\mathit{p}_{\mathrm{adj}}$ " + (f"< {text[1:]}" if text.startswith("<") else f"= {text}")


def _grouped(ax, cats, series, cell, color, spec, clusters):
    """Bars, dots or boxes for categories along x and series within each; `cell(ci, si)` is a group or None."""
    kind, n_s = spec["kind"], len(series)
    width = 0.8 / n_s
    x0 = lambda ci, si: ci - 0.4 + width * (si + 0.5)  # noqa: E731
    tops, handles = [0.0], []
    slot_top = {}
    for si, name in enumerate(series):
        for ci in range(len(cats)):
            g = cell(ci, si)
            x, c = x0(ci, si), color(ci, si)
            values = [v for v in (g or {}).get("values") or [] if v is not None]
            if not values:
                ax.text(x, 0.01, "no gate", rotation=90, ha="center", va="bottom", color=MUTED,
                        fontsize=5, transform=ax.get_xaxis_transform())
                continue
            top = max(values)
            if kind == "bar":
                bar = width * (0.86 if n_s > 1 else 0.62 if len(cats) < 6 else 0.8)
                err = float(g.get("err") or 0)
                center = float(g.get("center") or 0)
                ax.bar(x, center, width=bar, color=c, alpha=0.9, linewidth=0, zorder=2)
                if err > 0:
                    ax.errorbar(x, center, yerr=[[min(err, max(center, 0))], [err]], color=INK, linewidth=0.6,
                                capsize=1.5, capthick=0.6, zorder=3)
                top = max(top, center + err)
                if spec.get("dots") and len(values) > 1:
                    xs = [x + (k / (len(values) - 1) - 0.5) * width * 0.5 for k in range(len(values))]
                    ax.scatter(xs, values, s=6, facecolors="white", edgecolors="#1d2939", linewidths=0.5, zorder=4)
            elif kind == "box":
                box = ax.boxplot([values], positions=[x], widths=width * 0.6, patch_artist=True, showfliers=False,
                                 medianprops={"color": c, "linewidth": 0.9}, zorder=2)
                for patch in box["boxes"]:
                    patch.set(facecolor=c, alpha=0.25, edgecolor=c, linewidth=0.7)
                for part in ("whiskers", "caps"):
                    for line in box[part]:
                        line.set(color=c, linewidth=0.7)
                if spec.get("dots"):
                    xs = [x + (k / max(1, len(values) - 1) - 0.5) * width * 0.4 for k in range(len(values))]
                    ax.scatter(xs, values, s=6, color=c, linewidths=0, zorder=4)
            else:
                xs = [x + (k / max(1, len(values) - 1) - 0.5) * width * 0.5 if len(values) > 1 else x
                      for k in range(len(values))]
                ax.scatter(xs, values, s=10, color=c, edgecolors="white", linewidths=0.4, zorder=3)
                mid = sorted(values)[len(values) // 2] if len(values) % 2 else sum(sorted(values)[len(values) // 2 - 1:len(values) // 2 + 1]) / 2
                ax.plot([x - width * 0.32, x + width * 0.32], [mid, mid], color="#1d2939", linewidth=1.0, zorder=4)
            slot_top[(ci, si)] = top
            tops.append(top)
        if n_s > 1:
            from matplotlib.patches import Patch

            handles.append(Patch(facecolor=color(0, si), label=str(name)))
    span = max(tops) or 1.0
    step, pad, tick, roof = span * 0.12, span * 0.05, span * 0.02, span
    for cluster in clusters(x0, slot_top):
        for level, pair in _levels(cluster["pairs"]):
            y = cluster["base"] + pad + level * step
            ax.plot([pair["xa"], pair["xa"], pair["xb"], pair["xb"]], [y - tick, y, y, y - tick], color="#475467",
                    linewidth=0.5, zorder=5)
            ax.text((pair["xa"] + pair["xb"]) / 2, y + tick * 0.3, _p(pair["p"]), ha="center", va="bottom", fontsize=5.5,
                    color=INK if pair.get("sig") else "#667085")
            roof = max(roof, y + step * 0.8)
    ax.set_ylim(0, roof * 1.02)
    many = len(cats) > 8
    ax.set_xticks(range(len(cats)))
    ax.set_xticklabels([str(c) if many else _wrap(c, 14) for c in cats], rotation=40 if many else 0,
                       ha="right" if many else "center")
    ax.set_xlim(-0.6, len(cats) - 0.4)
    ax.tick_params(axis="x", length=0)
    ax.grid(axis="y", color="#eef0f4", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    return handles


def _pairs(pop, index):
    """The population's brackets, `{a, b, p, sig}`, between groups that are drawn."""
    return [p for p in pop.get("pairs") or [] if p.get("a") in index and p.get("b") in index]


def _heat(fig, spec):
    import numpy as np

    pops = spec["pops"]
    names = [g["name"] for g in pops[0]["groups"]]
    z = np.array([[next((g.get("center") for g in p["groups"] if g["name"] == n and g.get("values")), None) for n in names]
                  for p in pops], dtype=float)
    shown = z.copy()
    label = "%" if spec.get("unit") else "Cells"
    if spec.get("scale") == "rows":
        mean = np.nanmean(z, axis=1, keepdims=True)
        sd = np.nanstd(z, axis=1, ddof=1, keepdims=True)
        shown = (z - mean) / np.where(sd > 0, sd, 1.0)
        label = "z-score of the row"
    ax = fig.subplots()
    cmap = importlib.import_module("matplotlib").colormaps["RdBu_r"].copy()
    cmap.set_bad("#f2f4f7")
    limit = float(np.nanmax(np.abs(shown))) if spec.get("scale") == "rows" else None
    image = ax.imshow(np.ma.masked_invalid(shown), cmap=cmap, aspect="auto",
                      vmin=-limit if limit else None, vmax=limit if limit else None)
    lo, hi = float(np.nanmin(shown)), float(np.nanmax(shown))
    for r in range(z.shape[0]):
        for c in range(z.shape[1]):
            v = z[r, c]
            if math.isnan(v):
                ax.text(c, r, "no gate", ha="center", va="center", fontsize=4.5, color=MUTED)
                continue
            t = (shown[r, c] - lo) / (hi - lo) if hi > lo else 0.5
            if len(names) <= 16:
                # As the page writes them: one decimal from 10% up, two below, no trailing zeros.
                ax.text(c, r, f"{v:.0f}" if not spec.get("unit") else (f"{v:.1f}" if abs(v) >= 10 else f"{v:.2f}").rstrip("0").rstrip("."),
                        ha="center", va="center", fontsize=5.5, color="white" if t < 0.15 or t > 0.85 else "#1d2939")
    ax.set_xticks(range(len(names)))
    many = len(names) > 6
    ax.set_xticklabels([str(n) if many else _wrap(n, 14) for n in names], rotation=40 if many else 0,
                       ha="right" if many else "center")
    ax.set_yticks(range(len(pops)))
    ax.set_yticklabels([_wrap(p["name"], 24) for p in pops])
    ax.tick_params(length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    bar = fig.colorbar(image, ax=ax, shrink=0.8, aspect=14, pad=0.02)
    bar.set_label(label)
    bar.outline.set_visible(False)


def draw(spec, fmt) -> bytes:
    """The figure the page shows, as `fmt` bytes."""
    if fmt not in FORMATS:
        raise ValueError(f"Unknown format {fmt!r}.")
    pops = [p for p in spec.get("pops") or [] if p.get("groups")]
    if not pops:
        raise ValueError("Nothing is shown to draw.")
    from matplotlib.figure import Figure

    from plexora.plugins.scimap.server.adapter import scimappro

    scimappro()
    theme = importlib.import_module("scimappro.pl._theme")
    export = importlib.import_module("scimappro.pl._export")
    width = min(theme.MAX_WIDTH_IN, max(2.0, float(spec.get("width_mm") or 180) / MM))
    height = min(theme.MAX_HEIGHT_IN, max(1.6, float(spec.get("height_mm") or 120) / MM))
    kind = spec.get("kind") or "bar"
    with theme.style():
        if kind == "heat":
            fig = Figure(figsize=(width, min(height, max(1.6, 0.9 + 0.34 * len(pops)))), layout="constrained")
            _heat(fig, spec)
        elif spec.get("one") and len(pops) > 1:
            fig = Figure(figsize=(width, height), layout="constrained")
            ax = fig.subplots()
            names = [g["name"] for g in pops[0]["groups"]]
            by_image = spec.get("level") == "image"
            find = lambda p, n: next((g for g in p["groups"] if g["name"] == n), None)  # noqa: E731
            if by_image:
                handles = _grouped(ax, names, [p["name"] for p in pops], lambda ci, si: find(pops[si], names[ci]),
                                   lambda ci, si: pops[si]["color"], spec, lambda x0, top: [])
            else:
                def clusters(x0, top):
                    out = []
                    for ci, p in enumerate(pops):
                        index = {n: si for si, n in enumerate(names)}
                        pairs = [{"xa": x0(ci, index[q["a"]]), "xb": x0(ci, index[q["b"]]), "p": q["p"], "sig": q.get("sig")} for q in _pairs(p, index)]
                        if pairs:
                            out.append({"base": max([v for (c, _s), v in top.items() if c == ci] or [0]), "pairs": pairs})
                    return out

                handles = _grouped(ax, [p["name"] for p in pops], names, lambda ci, si: find(pops[ci], names[si]),
                                   lambda ci, si: (find(pops[ci], names[si]) or {}).get("color") or pops[0]["groups"][si]["color"],
                                   spec, clusters)
            ax.set_ylabel(_wrap(pops[0]["ylabel"] if len({p["ylabel"] for p in pops}) == 1 else spec.get("measure") or "", 34))
            if handles:
                # On the axes, so the layout gives it its room over the plot: it is never cut at the figure's edge.
                ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncols=min(4, len(handles)),
                          frameon=False, borderaxespad=0.3)
        else:
            cols = 2 if len(pops) > 1 else 1
            rows = math.ceil(len(pops) / cols)
            fig = Figure(figsize=(width, min(theme.MAX_HEIGHT_IN, rows * height * (0.62 if cols == 2 else 1.0))), layout="constrained")
            axes = fig.subplots(rows, cols, squeeze=False)
            for k, ax in enumerate(axes.flat):
                if k >= len(pops):
                    ax.set_visible(False)
                    continue
                p = pops[k]
                names = [g["name"] for g in p["groups"]]

                def clusters(x0, top, p=p, names=names):
                    index = {n: ci for ci, n in enumerate(names)}
                    pairs = [{"xa": x0(index[q["a"]], 0), "xb": x0(index[q["b"]], 0), "p": q["p"], "sig": q.get("sig")} for q in _pairs(p, index)]
                    return [{"base": max(top.values() or [0]), "pairs": pairs}] if pairs else []

                _grouped(ax, names, [p["name"]], lambda ci, si, p=p: p["groups"][ci], lambda ci, si, p=p: p["groups"][ci]["color"], spec, clusters)
                ax.set_title(_wrap(p["name"], 30 if p.get("overall") else 44), loc="left")
                if p.get("overall"):
                    ax.set_title((p.get("overallTest") or "Kruskal-Wallis") + " " + _p(p["overall"]), loc="right", fontsize=5.5, color="#667085")
                ax.set_ylabel(_wrap(p["ylabel"], 30))
        with tempfile.TemporaryDirectory(prefix="scimap-abund-") as folder:
            path = Path(folder) / f"abundance.{fmt}"
            export.exportFigure(fig, path, dpi=300)
            return path.read_bytes()
