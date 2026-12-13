"""Cell polarization's Stage 5 views: At the contact, Each other and Around the cell.

SCIMAP Pro stores what they read (`sm.sp.spatialPolarization(interface=True, reciprocal=...)` and
`sm.im.polarization(contacts=True, sectors=16)`) but has no `pl` function that draws it, so they are drawn here from
what it stored, never recomputed as a statistic:

* **At the contact** is `uns[label + "_interface"]` as SCIMAP Pro's own polarization heatmap draws a table (its
  `_heatmapData`, `_heatmap` and the interactive `Matrix`): one marker, From x Toward, the difference between a
  cell's outline where it touches the target and where it touches other cells (log2), hatched where its adjusted
  p is 0.05 or more on one image.
* **Each other** is `uns[label + "_reciprocal"]`, one row per image, with each touching pair's two inward
  projections as dots. They are SCIMAP Pro's own (`sp._polarization.reciprocalImage`: `z_i = c_A . u`,
  `z_j = c_B . -u`), and their mean product is the stored `reciprocity`: a test holds the two equal.
* **Around the cell** is `obsm[values + "_profile"]`, each cell's signal in 16 slices of its outline, turned so
  that the slice facing its contact with the target is at 0 degrees (owner, 2026-12-13: the notebook turns them;
  SCIMAP Pro keeps the slices in the image's own frame). The turn is SCIMAP Pro's contact direction
  (`sp._polarization.contactDirection`), the one the test and the map's Toward use.
"""

from __future__ import annotations

import json
import math

import numpy as np

#: Adjusted p below which a pair is not hatched (SCIMAP Pro's `pVal`).
P_VALUE = 0.05
#: The share of the other type's cells carrying a marker above which Each other warns (SCIMAP Pro's docstring).
SPILL_SHARE = 0.2
#: At most this many pairs are drawn as dots; the numbers are over every pair.
DOTS_MOST = 4000


class ViewError(ValueError):
    """What a view cannot draw, said to the person as it is."""


def _core():
    from plexora.plugins.scimap.server.adapter import scimappro

    scimappro()
    import importlib

    # The module, not the function `scimappro.pl` exports under the same name.
    plot = importlib.import_module("scimappro.pl.spatialPolarization")
    core = importlib.import_module("scimappro.sp._polarization")

    return plot, core


def _frame(path, key):
    from plexora.plugins.scimap.server import results

    try:
        frame = results._uns_frame(path, key)
    except KeyError:
        return None
    return frame.reset_index(drop=True) if hasattr(frame, "columns") else None


def _restyled(figure, spec) -> dict:
    from plexora.plugins.scimap.server import figures

    raw = json.loads(figure.to_json()) if hasattr(figure, "to_json") else figure
    fig, _thinned = figures.restyle(raw, spec)
    return fig


# -- At the contact ----------------------------------------------------------------------------------------------


def _interface(path, label, marker, source=None, target=None):
    """The interface rows of one marker (and From / Toward when chosen), in SCIMAP Pro's heatmap columns:
    `effect` is the difference (target side minus other contacts, log2) and `pval_adj` its adjusted p."""
    frame = _frame(path, f"{label}_interface")
    if frame is None or frame.empty:
        raise ViewError("This run made no contact test: set Point toward to Where they touch and run the step again.")
    chosen = frame[frame["marker"].astype(str) == str(marker)]
    if source:
        chosen = chosen[chosen["source"].astype(str) == str(source)]
    if target:
        chosen = chosen[chosen["target"].astype(str) == str(target)]
    if chosen.empty:
        raise ViewError(f"No pair of cell types touched with {marker} measured: nothing was tested at the contact.")
    # SCIMAP Pro adjusts `pval` within each image as `pval_adj`; an older table without it falls back to `pval`.
    adjusted = chosen["pval_adj"] if "pval_adj" in chosen.columns else chosen["pval"]
    return chosen.assign(effect=chosen["difference"].astype(float), pval_adj=adjusted.astype(float))


def _contact_prepared(spec, path):
    plot = _core()[0]
    k = spec["kwargs"]
    chosen = _interface(path, k["label"], k["marker"], k.get("source"), k.get("target"))
    prepared = plot._heatmapData(chosen, None)
    # The title and the note say when it is a mean of images: the bar's label stays short enough to show.
    bar = "Brighter where they touch (log2)"
    marks = f"not significant in {prepared['image']} (adj. p ≥ {P_VALUE:g})"
    return chosen, prepared, bar, marks


def contact_entry(spec, path, c) -> dict:
    """At the contact on the page: SCIMAP Pro's polarization heatmap of the contact table."""
    plot = _core()[0]
    from scimappro.pl._interactive._finish import finishInteractive
    from scimappro.pl._interactive._spec import Matrix

    chosen, prepared, bar, marks_label = _contact_prepared(spec, path)
    matrix = prepared["plotData"]
    hover = {"cells": prepared["cells"]}
    marks = None
    if prepared["single"]:
        hover = {"adj. p": prepared["pval"], **hover}
        marks = (prepared["pval"] >= P_VALUE) & matrix.notna()
    limit = float(np.nanmax(np.abs(matrix.to_numpy()))) if matrix.notna().any().any() else 1.0
    made = Matrix(frame=matrix, kind="diverging", cmap=plot.DIRECTION_CMAP, center=0.0, vmin=-limit, vmax=limit,
                  cellHover=hover, marks=marks, marksLabel=marks_label, xlabel="Target", ylabel="Source",
                  colorbarLabel=bar, valueLabel="difference (log2)", naLabel="not tested", plotData=matrix,
                  title="Brighter where they touch",
                  note=(f"image {prepared['image']}" if prepared["single"]
                        else f"mean of {prepared['nImages']} images; not a test"))
    figure = finishInteractive(made, show=False, returnFig=True, verbose=False, watermark=False)
    figure = figure[0] if isinstance(figure, tuple) else figure
    images = sorted(str(i) for i in chosen["image"].astype(str).unique())
    note = ("Each cell against itself: its outline where it touches the target against where it touches other "
            "cells. Small numbers are the cells touching the target.")
    if prepared["single"]:
        note += f" Unit: spatial blocks within {images[0]}."
    else:
        note += " Several images: the mean difference, no p-value; By image has each one's."
    return {"figure": _restyled(figure, spec), "note": note,
            "shows": {"markers": [spec["kwargs"]["marker"]], "images": images},
            "call": (f"adata.uns[{spec['kwargs']['label'] + '_interface'!r}]  "
                     "# SCIMAP Pro's contact test, drawn as its polarization heatmap draws a table")}


def contact_export(spec, path, fmt) -> bytes:
    """At the contact as a file: SCIMAP Pro's own static heatmap of the same table."""
    plot = _core()[0]
    from scimappro.pl._export import exportFigure
    from scimappro.pl._theme import style

    _chosen, prepared, bar, _marks = _contact_prepared(spec, path)
    with style():
        fig, _ax = plot._heatmap(prepared, P_VALUE, None, None)
        for ax in fig.axes:
            if ax.get_label() == "<colorbar>" or (ax.get_ylabel() and "effect" in ax.get_ylabel()):
                ax.set_ylabel(bar)
        return _export_bytes(exportFigure, fig, fmt)


def _export_bytes(export_figure, fig, fmt) -> bytes:
    import tempfile
    from pathlib import Path

    import matplotlib.pyplot as plt

    with tempfile.TemporaryDirectory(prefix="scimap-polar-") as folder:
        target = Path(folder) / f"figure.{fmt}"
        try:
            # Its labels measured at save time: these few figures are not laid out by SCIMAP Pro's grid.
            export_figure(fig, str(target), dpi=300, tightFallback=True)
        finally:
            plt.close(fig)
        return target.read_bytes()


# -- Each other --------------------------------------------------------------------------------------------------


def _pair_of(eff) -> tuple:
    pair = ((eff or {}).get("kwargs") or {}).get("reciprocal") or {}
    if len(pair) != 2:
        raise ViewError("This run did not ask whether two types point at each other: switch on Each other in More "
                        "settings and run the step again.")
    (a, ma), (b, mb) = pair.items()
    return str(a), str(ma), str(b), str(mb)


def reciprocal_pairs(work, eff, image) -> dict:
    """Each touching pair of the two types on one image: `zi` (the first type's marker toward the second cell)
    and `zj` (the second's toward the first), SCIMAP Pro's `reciprocalImage` terms, over the pairs where both are
    measured. Pairs are touching cells (Point toward Where they touch); None otherwise."""
    from plexora.plugins.scimap.server import embedding, pairs, polar

    params = polar.step_params(work, eff)
    if params["direction"] != "contact":
        return None
    a, ma, b, mb = _pair_of(eff)
    rows = pairs._image_rows(work, image)
    cats, codes = embedding.categorical_codes(work["path"], params["column"])
    if a not in cats or b not in cats:
        raise ViewError(f"{a} or {b} is not a cell type of {params['column']}.")

    def centred(marker):
        x, y, _s = polar.vectors(work, params["values"], marker)
        x, y = x[rows], y[rows]
        ok = np.isfinite(x) & np.isfinite(y)
        out = np.full((rows.size, 2), np.nan)
        if ok.any():
            out[:, 0] = x - np.median(x[ok])
            out[:, 1] = y - np.median(y[ok])
        return out

    c_a, c_b = centred(ma), centred(mb)
    _plot, core = _core()
    length, dx, dy = polar.contacts(work)
    r, cc, (_w, ox, oy) = core.localPairs([length, dx, dy], rows, int(length.shape[0]))
    local = codes[rows]
    keep = (local[r] == cats.index(a)) & (local[cc] == cats.index(b))
    i, j = r[keep], cc[keep]
    u = np.stack([ox[keep], oy[keep]], axis=1)
    norm = np.hypot(u[:, 0], u[:, 1])
    with np.errstate(invalid="ignore", divide="ignore"):
        u = u / norm[:, None]
    zi = c_a[i, 0] * u[:, 0] + c_a[i, 1] * u[:, 1]
    zj = -(c_b[j, 0] * u[:, 0] + c_b[j, 1] * u[:, 1])
    ok = np.isfinite(zi) & np.isfinite(zj)
    return {"zi": zi[ok], "zj": zj[ok], "a": a, "b": b, "ma": ma, "mb": mb}


def _reciprocal_row(path, label, image):
    frame = _frame(path, f"{label}_reciprocal")
    if frame is None or frame.empty:
        return None
    rows = frame[frame["image"].astype(str) == str(image)]
    return None if rows.empty else rows.iloc[0].to_dict()


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def reciprocal_entry(spec, path, c, work, eff) -> dict:
    """Each other on the page: each touching pair as a dot (the first type's lean toward the second cell across,
    the second's toward the first up), and SCIMAP Pro's numbers for the image."""
    a, ma, b, mb = _pair_of(eff)
    image = spec["kwargs"].get("image") or (c.images[0] if c.images else None)
    row = _reciprocal_row(path, spec["kwargs"]["label"], image)
    if row is None:
        raise ViewError(f"Too few pairs to test in {image}: fewer than 3 neighboring pairs of {a} and {b} have "
                        f"both markers measured ({ma} in the {a} cell and {mb} in the {b} cell). A cell is "
                        "measured only where its own signal stands above the background.")
    got = reciprocal_pairs(work, eff, image)
    traces, said = [], []
    if got is not None and got["zi"].size:
        zi, zj = got["zi"], got["zj"]
        if zi.size > DOTS_MOST:
            pick = np.sort(np.random.default_rng(0).choice(zi.size, DOTS_MOST, replace=False))
            zi, zj = zi[pick], zj[pick]
            said.append(f"{DOTS_MOST:,} of {got['zi'].size:,} pairs drawn")
        both = (zi > 0) & (zj > 0)
        traces.append({"type": "scattergl" if zi.size > 1000 else "scatter", "mode": "markers",
                       "x": [round(float(v), 4) for v in zi], "y": [round(float(v), 4) for v in zj],
                       "name": "A touching pair",
                       "marker": {"size": 5, "opacity": 0.7,
                                  "color": ["#b2182b" if t else "#8b93a6" for t in both]},
                       "hovertemplate": (f"{a} {ma} toward the {b}: %{{x:.2f}}<br>"
                                         f"{b} {mb} toward the {a}: %{{y:.2f}}<extra></extra>")})
    elif got is None:
        said.append("pairs are graph neighbors here; the dots are drawn for touching pairs (Point toward Where "
                    "they touch)")
    shapes = [{"type": "line", "xref": "x", "yref": "paper", "x0": 0, "x1": 0, "y0": 0, "y1": 1,
               "line": {"color": "#98a2b3", "width": 1, "dash": "dot"}},
              {"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": 0, "y1": 0,
               "line": {"color": "#98a2b3", "width": 1, "dash": "dot"}}]
    layout = {"xaxis": {"title": {"text": f"{a}'s {ma} toward the {b} cell"}, "zeroline": False},
              "yaxis": {"title": {"text": f"{b}'s {mb} toward the {a} cell"}, "zeroline": False},
              "shapes": shapes, "showlegend": False, "height": 380,
              "annotations": [{"xref": "paper", "yref": "paper", "x": 1, "y": 1, "xanchor": "right",
                               "yanchor": "top", "showarrow": False, "text": "both toward",
                               "font": {"size": 11, "color": "#b2182b"}}]}
    fig, _thinned = _restyle_raw({"data": traces, "layout": layout}, spec)
    n = int(_num(row.get("nPairs")) or 0)
    blocks = int(_num(row.get("nBlocks")) or 0)
    mutual, expected = _num(row.get("mutualFraction")), _num(row.get("expectedMutual"))
    excess, p = _num(row.get("excess")), _num(row.get("pval_adj")) or _num(row.get("pval"))
    numbers = [f"{n:,} pairs, {blocks:,} spatial blocks"]
    if mutual is not None and expected is not None:
        numbers.append(f"both lean toward each other in {mutual:.0%}, {expected:.0%} by chance")
    if excess is not None:
        numbers.append(f"excess {excess:+.3f}" + (f", p {p:.2g}" if p is not None else ""))
    entry = {"figure": fig, "note": " · ".join(numbers + said),
             "shows": {"images": [str(image)]},
             "call": (f"adata.uns[{spec['kwargs']['label'] + '_reciprocal'!r}]  "
                      "# SCIMAP Pro's reciprocity test; the dots are its per-pair terms")}
    spill = [(m, t, _num(row.get(k))) for m, t, k in ((ma, b, "sourceMarkerOnTarget"), (mb, a, "targetMarkerOnSource"))]
    spill = [(m, t, v) for m, t, v in spill if v is not None and v > SPILL_SHARE]
    if spill:
        m, t, v = spill[0]
        entry["notice"] = {"kind": "warning",
                           "text": (f"{m} is measured in {v:.0%} of {t} cells too. It is not on one side only, and "
                                    "light spilling between touching cells looks like pointing at each other. "
                                    "Choose a marker only one type carries.")}
    return entry


def _restyle_raw(raw, spec):
    from plexora.plugins.scimap.server import figures

    return figures.restyle(raw, spec)


def reciprocal_export(spec, path, c, work, eff, fmt) -> bytes:
    """Each other as a file: the same dots in SCIMAP Pro's theme."""
    import matplotlib.pyplot as plt
    from scimappro.pl._export import exportFigure
    from scimappro.pl._theme import style

    a, ma, b, mb = _pair_of(eff)
    image = spec["kwargs"].get("image") or (c.images[0] if c.images else None)
    if _reciprocal_row(path, spec["kwargs"]["label"], image) is None:
        raise ViewError(f"Too few pairs to test in {image}.")
    got = reciprocal_pairs(work, eff, image)
    with style():
        fig, ax = plt.subplots(figsize=(3.2, 3.0))
        if got is not None and got["zi"].size:
            both = (got["zi"] > 0) & (got["zj"] > 0)
            ax.scatter(got["zi"][~both], got["zj"][~both], s=4, color="#8b93a6", alpha=0.7, linewidths=0)
            ax.scatter(got["zi"][both], got["zj"][both], s=4, color="#b2182b", alpha=0.8, linewidths=0)
        ax.axhline(0, color="#98a2b3", linewidth=0.6, linestyle=":")
        ax.axvline(0, color="#98a2b3", linewidth=0.6, linestyle=":")
        ax.set_xlabel(f"{a}'s {ma} toward the {b} cell")
        ax.set_ylabel(f"{b}'s {mb} toward the {a} cell")
        return _export_bytes(exportFigure, fig, fmt)


# -- Around the cell ---------------------------------------------------------------------------------------------


def _profile_block(work, values, marker):
    """`(n, sectors)` of one marker's slices, NaN where not measured, and the number of slices."""
    import h5py

    from plexora.plugins.scimap.server import results

    params = results._uns_dict(work["path"], f"{values}_params")
    found = params.get("profileColumns")  # an array when read from the file
    columns = [str(c) for c in (found if found is not None else [])]
    sectors = int(params.get("sectors") or 0)
    if not sectors or f"{marker}::0" not in columns:
        raise ViewError("This run kept no slices around the outline: set Point toward to Where they touch and run "
                        "the step again.")
    first = columns.index(f"{marker}::0")
    with h5py.File(str(work["path"]), "r") as f:
        key = f"{values}_profile"
        if key not in f.get("obsm", {}):
            raise ViewError("The working file holds no slices around the outline; run the step again.")
        block = np.asarray(f["obsm"][key][:, first:first + sectors], dtype=np.float64)
    return block, sectors


def around(work, eff, image, marker, source, target) -> dict:
    """The mean signal around the outline of `source` cells, each turned so its contact with `target` cells faces
    0 degrees (`toward`), and the same turned toward its contacts with any other cell (`other`): `{angles, toward:
    (mean, se, n), other: (mean, se, n)}`. Each cell's slices are divided by its own mean first."""
    from plexora.plugins.scimap.server import embedding, pairs, polar

    params = polar.step_params(work, eff)
    if params["direction"] != "contact":
        raise ViewError("Around the cell turns each cell toward its contact: set Point toward to Where they touch "
                        "and run the step again.")
    block, sectors = _profile_block(work, params["values"], marker)
    rows = pairs._image_rows(work, image)
    cats, codes = embedding.categorical_codes(work["path"], params["column"])
    if source not in cats or target not in cats:
        raise ViewError("Choose a From and a Toward cell type.")
    x, y, _s = polar.vectors(work, params["values"], marker)
    measured = (np.isfinite(x) & np.isfinite(y))[rows]
    local = codes[rows]
    is_target = local == cats.index(target)
    if params["negative"]:
        is_target &= ~measured
    src = np.flatnonzero((local == cats.index(source)) & measured)
    _plot, core = _core()
    length, dx, dy = polar.contacts(work)
    r, c, (w, ox, oy) = core.localPairs([length, dx, dy], rows, int(length.shape[0]))
    out = {"angles": [round(360.0 * k / sectors - (360.0 if k > sectors // 2 else 0.0), 2) for k in range(sectors)],
           "sectors": sectors}
    other = np.zeros(rows.size, dtype=bool)
    other[np.unique(c)] = True
    for name, toward_set in (("toward", is_target), ("other", other & ~is_target)):
        has, tdir = core.contactDirection(r, c, w, ox, oy, toward_set, src, rows.size)
        cells = src[has]
        prof = block[rows[cells]]
        mean = np.nanmean(prof, axis=1) if prof.size else np.zeros(0)
        ok = np.all(np.isfinite(prof), axis=1) & (mean > 0) if prof.size else np.zeros(0, dtype=bool)
        prof, d = prof[ok] / mean[ok, None], tdir[has][ok]
        k0 = np.mod(np.round(np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi / sectors)).astype(np.int64), sectors)
        turned = np.stack([np.roll(p, -k) for p, k in zip(prof, k0)]) if len(prof) else np.zeros((0, sectors))
        n = len(turned)
        out[name] = {"n": n, "mean": turned.mean(axis=0).tolist() if n else [None] * sectors,
                     "se": (turned.std(axis=0, ddof=1) / math.sqrt(n)).tolist() if n > 1 else [None] * sectors}
    return out


def _around_series(got):
    """The slices from -180 to 180 degrees, 0 (the contact) in the middle; the far side drawn at both ends."""
    order = sorted(range(got["sectors"]), key=lambda k: got["angles"][k])
    back = order[-1]  # the slice facing away, at 180 degrees, drawn again at -180
    xs = [-180.0] + [got["angles"][k] for k in order]

    def line(part):
        ys = [part["mean"][back]] + [part["mean"][k] for k in order]
        se = [part["se"][back]] + [part["se"][k] for k in order]
        return ys, se
    return xs, line


def around_entry(spec, path, c, work, eff) -> dict:
    """Around the cell on the page: the turned mean, toward the target and toward other contacts, with a band of
    one standard error."""
    k = spec["kwargs"]
    got = around(work, eff, k["image"], k["marker"], k["source"], k["target"])
    xs, line = _around_series(got)
    traces = []
    for name, part, color in ((f"Toward {k['target']}", got["toward"], "#b2182b"),
                              ("Toward other contacts", got["other"], "#526075")):
        if not part["n"]:
            continue
        ys, se = line(part)
        hi = [None if m is None or s is None else m + s for m, s in zip(ys, se)]
        lo = [None if m is None or s is None else m - s for m, s in zip(ys, se)]
        traces.append({"type": "scatter", "mode": "lines", "x": xs, "y": hi, "line": {"width": 0},
                       "hoverinfo": "skip", "showlegend": False})
        traces.append({"type": "scatter", "mode": "lines", "x": xs, "y": lo, "line": {"width": 0},
                       "fill": "tonexty", "fillcolor": _alpha(color, 0.14), "hoverinfo": "skip", "showlegend": False})
        traces.append({"type": "scatter", "mode": "lines+markers", "x": xs, "y": ys, "name": f"{name} ({part['n']:,})",
                       "line": {"color": color, "width": 2}, "marker": {"size": 4, "color": color},
                       "hovertemplate": f"{name}<br>%{{x:.1f}}°: %{{y:.3f}} of the cell's mean<extra></extra>"})
    if not traces:
        raise ViewError(f"No {k['source']} cell with {k['marker']} measured touches a {k['target']} cell in "
                        f"{k['image']}.")
    layout = {"xaxis": {"title": {"text": "Around the outline (degrees; 0 faces the contact)"},
                        "tickvals": [-180, -90, 0, 90, 180]},
              "yaxis": {"title": {"text": f"{k['marker']}, relative to the cell's mean"}},
              "shapes": [{"type": "line", "xref": "x", "yref": "paper", "x0": 0, "x1": 0, "y0": 0, "y1": 1,
                          "line": {"color": "#98a2b3", "width": 1, "dash": "dot"}},
                         {"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": 1, "y1": 1,
                          "line": {"color": "#c9d0db", "width": 1}}],
              "height": 360, "showlegend": True, "legend": {"orientation": "h", "y": -0.25}}
    fig, _thinned = _restyle_raw({"data": traces, "layout": layout}, spec)
    note = (f"Each cell of {k['source']} turned so its border with {k['target']} faces 0°, and again toward its other "
            f"contacts; {got['sectors']} slices of the outline, each cell divided by its own mean. A description: "
            "nothing is tested here; At the contact has the test.")
    return {"figure": fig, "note": note, "shows": {"markers": [k["marker"]], "images": [str(k["image"])]},
            "call": (f"adata.obsm[{(polar_values(eff) or 'polarization') + '_profile'!r}]  "
                     "# the slices SCIMAP Pro kept, each cell turned toward its contact here")}


def polar_values(eff):
    return ((eff or {}).get("display") or {}).get("vectors") or ((eff or {}).get("kwargs") or {}).get("values")


def _alpha(hex_color, a):
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def around_export(spec, path, c, work, eff, fmt) -> bytes:
    """Around the cell as a file: the same lines in SCIMAP Pro's theme."""
    import matplotlib.pyplot as plt
    from scimappro.pl._export import exportFigure
    from scimappro.pl._theme import style

    k = spec["kwargs"]
    got = around(work, eff, k["image"], k["marker"], k["source"], k["target"])
    xs, line = _around_series(got)
    with style():
        fig, ax = plt.subplots(figsize=(3.6, 2.6))
        for name, part, color in ((f"Toward {k['target']}", got["toward"], "#b2182b"),
                                  ("Toward other contacts", got["other"], "#526075")):
            if not part["n"]:
                continue
            ys, se = line(part)
            ys_f = np.array([np.nan if v is None else v for v in ys], dtype=float)
            se_f = np.array([np.nan if v is None else v for v in se], dtype=float)
            ax.fill_between(xs, ys_f - se_f, ys_f + se_f, color=color, alpha=0.14, linewidth=0)
            ax.plot(xs, ys_f, color=color, linewidth=1.2, marker="o", markersize=2.5, label=f"{name} ({part['n']:,})")
        ax.axvline(0, color="#98a2b3", linewidth=0.6, linestyle=":")
        ax.axhline(1, color="#c9d0db", linewidth=0.6)
        ax.set_xticks([-180, -90, 0, 90, 180])
        ax.set_xlabel("Around the outline (degrees; 0 faces the contact)")
        ax.set_ylabel(f"{k['marker']}, relative to the cell's mean")
        ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.28), ncol=1)
        return _export_bytes(exportFigure, fig, fmt)


# -- dispatch ----------------------------------------------------------------------------------------------------


def entry(view_id, spec, path, c, work, eff) -> dict:
    if view_id == "contact":
        return contact_entry(spec, path, c)
    if view_id == "each":
        return reciprocal_entry(spec, path, c, work, eff)
    if view_id == "around":
        return around_entry(spec, path, c, work, eff)
    raise ViewError("This step does not offer that view.")


def export(view_id, spec, path, c, work, eff, fmt) -> bytes:
    if view_id == "contact":
        return contact_export(spec, path, fmt)
    if view_id == "each":
        return reciprocal_export(spec, path, c, work, eff, fmt)
    if view_id == "around":
        return around_export(spec, path, c, work, eff, fmt)
    raise ViewError("This step does not offer that view.")
