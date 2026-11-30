"""The numbers a step's plots are drawn from, read from the working file.

Scimap Pro writes results into the working AnnData; this module reads back
only what a plot needs -- one obs column, one obsm key, one uns table, and the
expression matrix in row chunks for group means -- with h5py, never loading
the whole file. Each summary is computed once per run and cached in the
notebook (store.put_result), so reopening a notebook draws at once.

Two things are kept honest here rather than in the page:

* **absent stays absent.** A distance to a cell type an image does not have
  is NaN in Scimap Pro's table and `null` here, drawn as a dash, never 0;
* **the unit is stated.** Every summary carries its experimental unit and the
  number of replicates, so "12 clusters across 184,112 cells" is never read as
  a cohort claim from one image.
"""

from __future__ import annotations

import math

import numpy as np

#: The most points sent to the page for a scatter. Above it a stratified sample
#: is drawn and the page says so ("Showing 200,000 of 2,031,446").
SCATTER_MAX = 200_000
CHUNK_ROWS = 200_000


def clean(value):
    """JSON-safe: NaN and inf become None, numpy becomes Python."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, np.ndarray):
        return clean(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _open(path):
    import h5py

    return h5py.File(str(path), "r")


def _read(group, key):
    from anndata.io import read_elem

    return read_elem(group[key])


def natural(values):
    def key(v):
        text = str(v)
        try:
            return (0, float(text), "")
        except ValueError:
            return (1, 0.0, text.lower())
    return sorted(values, key=key)


def obs_column(path, name):
    """One obs column as strings (categorical) or floats."""
    import pandas as pd

    with _open(path) as f:
        if name not in f["obs"]:
            raise KeyError(name)
        values = _read(f["obs"], name)
    if isinstance(values, pd.Categorical):
        return np.asarray(values.astype(str))
    return np.asarray(values)


def _var_names(f):
    import pandas as pd

    index_key = f["var"].attrs.get("_index", "_index")
    names = _read(f["var"], index_key)
    return [str(v) for v in (names.tolist() if isinstance(names, (pd.Index, np.ndarray)) else names)]


def scimappro_data(fn, path, **kwargs):
    """The table one of Scimap Pro's `pl` functions draws (`returnData=True`):
    every number a summary shows comes from Scimap Pro, not from Plexora."""
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    out = getattr(sm.pl, fn)(str(path), returnData=True, show=False, verbose=False, progress=False,
                             **{k: v for k, v in kwargs.items() if v is not None})
    return out[0] if isinstance(out, tuple) else out


def counts_by_image(path, column, work):
    """Cells of each category of `column` in each image, by `pl.barplot`."""
    table = scimappro_data("barplot", path, xAxis=work.get("image_column") or "imageid", yAxis=column,
                           method="absolute")
    table.columns = [str(c) for c in table.columns]
    table.index = [str(i) for i in table.index]
    return table


def group_means(path, column, markers=None):
    """Mean expression of each group, and each marker z-scored across the
    groups: `pl.heatmap`'s own numbers. `(means, scaled)` as DataFrames."""
    from plexora.plugins.scimap.server import install

    common = dict(groupBy=column, subsetMarkers=list(markers) if markers else None,
                  clusterRows=False, clusterColumns=False)
    means = scimappro_data("heatmap", path, standardScale=None, **common)
    scaled = scimappro_data("heatmap", path, standardScale=install.heatmap_scale("marker"), **common)
    for frame in (means, scaled):
        frame.index = [str(i) for i in frame.index]
        frame.columns = [str(c) for c in frame.columns]
    return means, scaled


def _codes(values):
    cats = natural(np.unique(values.astype(str)))
    index = {c: i for i, c in enumerate(cats)}
    return np.asarray([index[v] for v in values.astype(str)], dtype=np.int64), cats


def unit_line(unit, n_images, work=None, **kw):
    """The unit line in words (`headlines.unit_line`)."""
    from plexora.plugins.scimap.server import headlines

    work = dict(work or {})
    work.setdefault("images", list(range(max(1, int(n_images or 1)))))
    return headlines.unit_line(unit, work, **kw)


# -- per tool -------------------------------------------------------------


def _strict_report(path, label) -> dict:
    """What strict cell-type rules withheld, from SCIMAP Pro's report (`sm.hl.markerGraph.report`)."""
    from plexora.plugins.scimap.server.adapter import scimappro

    try:
        report = scimappro().hl.markerGraph.report(str(path), label)
    except Exception:  # noqa: BLE001 -- a missing report never hides the labels
        return {}
    req = report.get("requirements") or {}
    return {"not_met": list(req.get("not_met") or [])[:10], "skipped": req.get("skipped") or {},
            "read_as_spill": req.get("read_as_spill") or {}}


def labels_summary(path, column, work, *, heat=True, markers=None):
    """Sizes, mean expression and highest markers of each group of `column`,
    from `pl.barplot` and `pl.heatmap`."""
    table = counts_by_image(path, column, work)
    cats = natural(table.columns.tolist())
    pooled = table[cats].sum(axis=0)
    total = int(pooled.sum())
    sizes = [{"id": c, "count": int(pooled[c]), "pct": (100.0 * pooled[c] / total) if total else 0.0}
             for c in cats]
    out = {"column": column, "n_cells": total, "groups": sizes}
    if heat:
        means, scaled = group_means(path, column, markers)
        means, scaled = means.reindex(cats), scaled.reindex(cats)
        out["heat"] = {"markers": list(means.columns), "scaled": np.round(scaled.to_numpy(float), 3).tolist(),
                       "means": np.round(means.to_numpy(float), 4).tolist()}
        # Each marker z-scored across the groups: a group's top markers are the
        # ones it has more of than the other groups, half a deviation or more.
        out["top_markers"] = [[m for m in row.sort_values(ascending=False).index[:3] if row[m] > 0.5]
                              for _, row in scaled.iterrows()]
    if total:
        biggest = max(sizes, key=lambda s: s["count"])
        smallest = min(sizes, key=lambda s: s["count"])
        out["largest_pct"], out["smallest_pct"] = biggest["pct"], smallest["pct"]
    return out


def scatter(path, key, color=None, limit=SCATTER_MAX):
    """Embedding coordinates, sampled to `limit`, with codes for `color`."""
    with _open(path) as f:
        if key not in f["obsm"]:
            raise KeyError(key)
        coords = np.asarray(f["obsm"][key][:, :2], dtype=float)
    n = coords.shape[0]
    idx = np.arange(n)
    sampled = n > limit
    if sampled:
        rng = np.random.default_rng(0)
        idx = np.sort(rng.choice(n, limit, replace=False))
    pts = coords[idx]
    out = {"n_total": int(n), "n_shown": int(len(idx)), "sampled": bool(sampled),
           "x": np.round(pts[:, 0], 3).tolist(), "y": np.round(pts[:, 1], 3).tolist(),
           "extent": [float(np.nanmin(coords[:, 0])), float(np.nanmax(coords[:, 0])),
                      float(np.nanmin(coords[:, 1])), float(np.nanmax(coords[:, 1]))]}
    if color:
        out.update(color_codes(path, color, idx))
    return out


def color_codes(path, column, idx=None):
    values = obs_column(path, column)
    if values.dtype.kind in "fiu" and len(np.unique(values)) > 60:
        sel = values if idx is None else values[idx]
        return {"color": column, "color_kind": "number", "values": np.round(sel.astype(float), 4).tolist(),
                "range": [float(np.nanmin(values)), float(np.nanmax(values))]}
    codes, cats = _codes(values)
    counts = np.bincount(codes, minlength=len(cats))
    sel = codes if idx is None else codes[idx]
    return {"color": column, "color_kind": "category", "codes": sel.tolist(), "categories": cats,
            "pcts": (100.0 * counts / max(1, counts.sum())).tolist()}


def lasso(path, key, polygon, color=None):
    """Every cell of the embedding inside `polygon` (not only the shown ones):
    `{n, total, top: [{id, pct}]}` and the cell positions, for a selection."""
    from matplotlib.path import Path as MplPath

    with _open(path) as f:
        coords = np.asarray(f["obsm"][key][:, :2], dtype=float)
    inside = MplPath(np.asarray(polygon, dtype=float)).contains_points(coords)
    out = {"n": int(inside.sum()), "total": int(len(coords)), "top": []}
    if color and out["n"]:
        values = obs_column(path, color)[inside].astype(str)
        uniq, counts = np.unique(values, return_counts=True)
        order = np.argsort(-counts)[:3]
        out["top"] = [{"id": str(uniq[i]), "pct": 100.0 * counts[i] / out["n"]} for i in order]
    return out, inside


def composition(path, column, work):
    """Cells of each kind per image (`pl.barplot`, counts and shares)."""
    table = counts_by_image(path, column, work)
    cats = natural(table.columns.tolist())
    rows = natural(table.index.tolist())
    table = table.loc[rows, cats]
    pct = scimappro_data("barplot", path, xAxis=work.get("image_column") or "imageid", yAxis=column,
                         method="percent")
    pct.columns = [str(c) for c in pct.columns]
    pct.index = [str(i) for i in pct.index]
    # Scimap Pro's shares are fractions of each image.
    pct = pct.reindex(index=rows, columns=cats).fillna(0.0) * 100.0
    pooled = table.sum(axis=0)
    return {"column": column, "categories": cats, "images": rows,
            "counts": table.values.tolist(), "pcts": pct.to_numpy(float).tolist(),
            "pooled_counts": pooled.values.tolist(),
            "pooled_pcts": np.round(100.0 * pooled.values / max(1, pooled.sum()), 3).tolist(),
            "n_cells": int(pooled.sum())}


def _uns_frame(path, key):
    with _open(path) as f:
        if key not in f["uns"]:
            raise KeyError(key)
        return _read(f["uns"], key)


def _uns_dict(path, key):
    try:
        value = _uns_frame(path, key)
    except KeyError:
        return {}
    return value if isinstance(value, dict) else {}


def distance(path, label, source, work):
    frame = _uns_frame(path, f"{label}_samples")
    frame = frame.drop(columns=[c for c in frame.columns if "::" not in str(c)], errors="ignore")
    pairs = [str(c).split("::", 1) for c in frame.columns]
    cats = natural(sorted({a for a, _ in pairs} | {b for _, b in pairs}))
    images = [str(i) for i in frame.index.tolist()]
    per = {}
    for image, row in zip(images, frame.itertuples(index=False)):
        matrix = [[None] * len(cats) for _ in cats]
        for (a, b), v in zip(pairs, row):
            matrix[cats.index(a)][cats.index(b)] = None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
        per[image] = matrix
    params = _uns_dict(path, f"{label}_params")
    pixel = (work.get("pixel_size") or {})
    one = list(pixel.values())[0] if len(set(pixel.values())) == 1 and pixel else None
    # Distances are in the coordinates' own unit; with a scale on record
    # they are said in micrometres (WP04's unit from the reader record).
    scale = 1.0 if work.get("coordinate_unit") == "um" else _float(work.get("microns_per_unit"))
    unit = "µm" if scale else "px"
    pooled = []
    for i, a in enumerate(cats):
        for j, b in enumerate(cats):
            vals = [per[img][i][j] for img in images if per[img][i][j] is not None]
            pooled.append({"from": a, "to": b,
                           "distance": float(np.median(vals)) * (scale or 1.0) if vals else None})
    null = _distance_null(path, label)
    from plexora.plugins.scimap.server import headlines

    made = headlines.distance(null or pooled, unit=unit, null=bool(null), hand=_hand(work))
    return {**made, "categories": cats, "images": images, "matrices": per,
            "statistic": params.get("summary", "median"), "distance_unit": "px", "pixel_size": one,
            "unit_scale": scale, "null": null,
            "experimental_unit": {"unit": params.get("unitOfReplication"),
                                  "nReplicates": params.get("nReplicates")}}


def _float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _hand(work):
    return bool((work or {}).get("_hand"))


def _distance_null(path, label):
    """SCIMAP Pro's label-shuffle expectation (`uns[label_null]`, written
    when the step ran with shuffles): per pair, the median over images of
    log2(observed / expected) nearest distance."""
    try:
        frame = _uns_frame(path, f"{label}_null")
    except KeyError:
        return None
    if not hasattr(frame, "columns") or not len(frame):
        return None
    out = []
    for (a, b), sub in frame.groupby([frame["source"].astype(str), frame["target"].astype(str)], sort=False):
        ratio = sub["log2Ratio"].astype(float).dropna()
        out.append({"from": a, "to": b, "log_ratio": float(ratio.median()) if len(ratio) else None,
                    "observed": _num(sub["observed"].astype(float).median(), 4),
                    "expected": _num(sub["expected"].astype(float).median(), 4),
                    "n_images": int(len(ratio)), "n_perms": int(sub["nPerms"].iloc[0]) if "nPerms" in sub else None})
    return out


def interaction(path, label, source, work):
    """Cell-cell interaction per image, and per pair the median over images
    of SCIMAP Pro's stored log2((o+1)/(e+1)) with the count floor (A7)."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label)
    cats = natural(sorted(set(frame["phenotype"].astype(str)) | set(frame["neighbour_phenotype"].astype(str))))
    images = natural(sorted(set(frame["image"].astype(str))))
    per = {}
    has = {c: c in frame.columns for c in ("logRatio", "observed", "expected")}
    for image in images:
        sub = frame[frame["image"].astype(str) == image]
        grids = {k: [[None] * len(cats) for _ in cats] for k in ("score", "log_ratio", "p", "observed", "expected")}
        for row in sub.itertuples(index=False):
            i, j = cats.index(str(row.phenotype)), cats.index(str(row.neighbour_phenotype))
            grids["score"][i][j] = clean(float(row.score))
            grids["log_ratio"][i][j] = clean(float(row.logRatio)) if has["logRatio"] else None
            grids["p"][i][j] = clean(float(row.pval_adj))
            grids["observed"][i][j] = clean(float(row.observed)) if has["observed"] else None
            grids["expected"][i][j] = clean(float(row.expected)) if has["expected"] else None
        per[image] = grids
    params = _uns_dict(path, f"{label}_params")
    # Radius and Delaunay graphs are symmetric: (A, B) and (B, A) are one
    # pair, counted once (COMPUTATIONAL-R4-05). kNN keeps both directions.
    symmetric = str(params.get("graphMethod", params.get("method", "radius"))) in ("radius", "delaunay")
    pairs = []
    for i, a in enumerate(cats):
        for j, b in enumerate(cats):
            if symmetric and j < i:
                continue
            ratios = [per[img]["log_ratio"][i][j] for img in images if per[img]["log_ratio"][i][j] is not None]
            obs = [per[img]["observed"][i][j] for img in images if per[img]["observed"][i][j] is not None]
            exp = [per[img]["expected"][i][j] for img in images if per[img]["expected"][i][j] is not None]
            if not ratios:
                continue
            o = float(np.median(obs)) if obs else None
            e = float(np.median(exp)) if exp else None
            pairs.append({"from": a, "to": b, "log_ratio": float(np.median(ratios)), "observed": o, "expected": e,
                          "n_images": len(ratios), "above": int(sum(1 for r in ratios if r > 0)),
                          "floored": bool((e is not None and e < headlines.COUNT_FLOOR)
                                          or (o is not None and o < headlines.COUNT_FLOOR))})
    made = headlines.interaction(pairs, n_images=len(images), symmetric=symmetric, hand=_hand(work))
    perms = params.get("nPerms", params.get("permutation", "?"))
    return {**made, "categories": cats, "images": images, "matrices": per, "statistic": "log_ratio",
            "pairs": pairs, "symmetric": symmetric, "count_floor": headlines.COUNT_FLOOR,
            "null_model": f"Labels shuffled over the whole image, positions kept ({perms} label permutations per image)",
            "experimental_unit": {"unit": params.get("unitOfReplication"),
                                  "nReplicates": params.get("nReplicates")}}


def neighborhoods(path, label, source, work):
    """Sizes of each neighborhood, and what it holds: the share of each cell
    kind among its cells (`pl.barplot`)."""
    out = labels_summary(path, label, work, heat=False)
    if not source:
        return out
    table = scimappro_data("barplot", path, xAxis=label, yAxis=source, method="percent")
    table.columns = [str(c) for c in table.columns]
    table.index = [str(i) for i in table.index]
    kinds = natural(table.columns.tolist())
    cats = [g["id"] for g in out["groups"]]
    table = table.reindex(index=cats, columns=kinds).fillna(0.0)  # fractions
    out["composition"] = {"kinds": kinds, "fractions": np.round(table.to_numpy(float), 4).tolist()}
    return out


def _num(value, digits=3):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else round(v, digits)


def markers_summary(path, label, source, work, top=5):
    """Find markers: each group's top markers by AUROC (the chance a cell of
    the group is higher than one of the rest), and the full table. logFC is
    shown, never ranked on (COMPUTATIONAL-R4-08). A SCIMAP Pro without AUROC
    ranks by its score, as before."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label)
    frame = frame.assign(group=frame["group"].astype(str), feature=frame["feature"].astype(str))
    groups = natural(sorted(set(frame["group"])))
    by = "auroc" if "auroc" in frame.columns and frame["auroc"].notna().any() else "score"
    tops, rows, scores = {}, [], {}
    for g in groups:
        sub = frame[frame["group"] == g].sort_values(by, ascending=False, na_position="last")
        floor = 0.5 if by == "auroc" else 0.0
        tops[g] = [f for f, sc in zip(sub["feature"], sub[by]) if _num(sc) is not None and float(sc) > floor][:top]
        for rank, row in enumerate(sub.itertuples(index=False), start=1):
            scores[(g, row.feature)] = _num(getattr(row, by), 2)
            rows.append([g, rank, row.feature, _num(getattr(row, "auroc", None), 3), _num(row.score, 2),
                         _num(getattr(row, "logFC", None), 2),
                         _num(100 * float(getattr(row, "pctGroup", float("nan"))), 1),
                         _num(100 * float(getattr(row, "pctDifference", float("nan"))), 1)])
    made = headlines.markers(tops, scores, len(groups), source, measure="AUROC" if by == "auroc" else "score",
                             hand=_hand(work))
    return {**made, "tops": tops, "column": source, "ranked_by": by,
            "table": {"columns": [{"key": "group", "label": "Group"}, {"key": "rank", "label": "Rank", "num": True},
                                  {"key": "marker", "label": "Marker"},
                                  {"key": "auroc", "label": "AUROC", "num": True},
                                  {"key": "score", "label": "Score", "num": True},
                                  {"key": "fc", "label": "log fold change", "num": True},
                                  {"key": "pct", "label": "% of group", "num": True},
                                  {"key": "pctdiff", "label": "% difference", "num": True}],
                      "rows": rows}}


def _reason_word(reason) -> str:
    """A reason as a column heading: its first letter raised, the rest as written ("faint nucleus")."""
    text = str(reason)
    return text[:1].upper() + text[1:]


def _quality_checks_note(eff) -> str:
    """What Check quality's other checks did, in a sentence: which images had
    Plexora QC to bring back, and what the size and stain cut-offs read."""
    checks = (eff or {}).get("checks") or {}
    if checks.get("missing"):
        return f" {checks['missing']}"
    parts = []
    if "image" in checks:
        n = len(checks["image"])
        parts.append(f"Plexora's image QC for {n} image" + ("" if n == 1 else "s") if n
                     else "no image QC in Plexora yet (run QC in the viewer to add it)")
    measured = [w for w in ("size" if checks.get("size") else None,
                            f"{checks['dna']} stain" if checks.get("dna") else None) if w]
    if measured:
        parts.append(f"the extreme {checks.get('tail', 1.0):g}% of " + " and ".join(measured)
                     + " (flagged by definition)")
    elif "tail" in checks:
        parts.append("no area column or nuclear stain to check size and stain")
    return f" Also read: {'; '.join(parts)}." if parts else ""


def quality_summary(path, label, work, eff=None):
    """Check quality: how many cells were flagged, and why, per image."""
    table = counts_by_image(path, label, work)
    kinds = [k for k in table.columns if k != "keep"]
    rows = []
    for image, row in table.iterrows():
        n = int(row.sum())
        bad = int(sum(row[k] for k in kinds))
        rows.append([str(image), n, bad] + [int(row[k]) for k in kinds] + [_num(100 * bad / max(n, 1), 1)])
    total = int(table.values.sum())
    flagged = int(sum(table[k].sum() for k in kinds))
    why = ", ".join(f"{int(table[k].sum()):,} {k}" for k in kinds) if kinds else "none"
    return {"headline": {"strong": f"{flagged:,} of {total:,} cells flagged",
                         "rest": f" ({100 * flagged / max(total, 1):.1f}%): {why}. Nothing was deleted; the "
                                 f"flags are in {label}." + _quality_checks_note(eff)},
            "flagged": flagged, "n_cells": total, "column": label,
            "table": {"columns": [{"key": "image", "label": "Image"}, {"key": "n", "label": "Cells", "num": True},
                                  {"key": "flagged", "label": "Flagged", "num": True}]
                      + [{"key": k, "label": _reason_word(k), "num": True} for k in kinds]
                      + [{"key": "pct", "label": "% flagged", "num": True}],
                      "rows": rows}}


#: The effect column's heading for each of SCIMAP Pro's effect measures.
EFFECT_LABELS = {"log2ShareRatio": "Share ratio (log2)", "hodgesLehmann": "Shift",
                 "hodgesLehmannPaired": "Paired shift", "meanPairedDifference": "Mean paired difference"}


def compare_summary(path, label, work):
    """Compare groups: one row per cell type, the largest effect first, with
    its interval, and the p-values only where they may be read (A7)."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label)
    params = _uns_dict(path, f"{label}_params")
    groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else [])]
    frame = frame.reset_index()
    feature = "feature" if "feature" in frame.columns else frame.columns[0]
    records = [{**r, "feature": str(r.get(feature))} for r in frame.to_dict("records")]
    hand = _hand(work)
    made = headlines.compare(records, params, hand=hand)
    records.sort(key=lambda r: -abs(_num(r.get("effect"), 6)) if _num(r.get("effect"), 6) is not None else 1.0)
    means = [c for c in frame.columns if str(c).startswith("mean_")]
    kind = str(params.get("effectMeasure") or (records[0].get("effectType") if records else "") or "")
    shares = "share_difference" in frame.columns
    rows = []
    for row in records:
        rows.append([row["feature"], _num(row.get("effect"), 4), _num(row.get("ci_low"), 4),
                     _num(row.get("ci_high"), 4)]
                    + ([_num(row.get("share_difference"), 2)] if shares else [])
                    + [_num(row.get(m), 4) for m in means]
                    + ([] if hand else [_num(row.get("pval"), 4), _num(row.get("pval_adj"), 4)])
                    + [str(row.get("test") or "")])
    n = params.get("nReplicates")
    level = _num(params.get("ciLevel"), 2) or 0.95
    columns = ([{"key": "type", "label": "Cell type"},
                {"key": "effect", "label": EFFECT_LABELS.get(kind, "Effect"), "num": True},
                {"key": "lo", "label": f"{round(100 * level)}% low", "num": True},
                {"key": "hi", "label": f"{round(100 * level)}% high", "num": True}]
               + ([{"key": "points", "label": "Difference (points)", "num": True}] if shares else [])
               + [{"key": m, "label": "Mean " + str(m)[5:], "num": True} for m in means]
               + ([] if hand else [{"key": "p", "label": "p", "num": True},
                                   {"key": "padj", "label": "Adjusted p", "num": True}])
               + [{"key": "test", "label": "Test"}])
    per = params.get("nPerGroup")
    return {**made, "groups": groups,
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": n},
            "per_group": [int(v) for v in per] if per is not None and len(per) else None,
            "table": {"columns": columns, "rows": rows}}


#: Most rows a ranked-gene table sends; the rest stay in the working file.
SVG_ROWS = 2000
#: The adjusted p below which Scimap Pro's plot marks a gene as patterned (its own default).
SVG_P = 0.05


def svg_summary(path, label, work):
    """Spatially variable genes: Scimap Pro's ranked table (`pl.spatiallyVariableFeatures`, `returnData`), most
    organised first in each sample, with what it marks as patterned (adjusted p below `pVal`)."""
    from plexora.plugins.scimap.server import headlines

    n = len(work.get("markers") or ()) or SVG_ROWS
    frame = scimappro_data("spatiallyVariableFeatures", path, label=label, nFeatures=n, pVal=SVG_P)
    word = {"I": "Moran's I", "C": "Geary's C"}.get(str(frame["statistic"].iloc[0]) if len(frame) else "", "Statistic")
    params = _uns_dict(path, f"{label}_params")
    # Control probes are background, never a top gene (INTERPRETATION-11).
    controls = {str(c) for c in (params.get("controls") if params.get("controls") is not None else [])}
    ranked = frame.sort_values("rank")
    ranked = ranked[~ranked["feature"].astype(str).isin(controls)]
    tops = [str(f) for f in ranked["feature"].astype(str).drop_duplicates().head(10)]
    values = {}
    for r in ranked.to_dict("records"):
        values.setdefault(str(r["feature"]), _num(r["value"], 4))
    rows = [[str(r["feature"]), str(r["image"]), int(r["rank"]), _num(r["value"], 4), _num(r["zscore"], 3),
             _num(r["pval_adj"], 4)] for r in frame.head(SVG_ROWS).to_dict("records")]
    more = f" Showing the first {SVG_ROWS:,} rows." if len(frame) > SVG_ROWS else ""
    made = headlines.svg(tops, values, word, params, len(set(ranked["feature"].astype(str))))
    made["headline"]["rest"] += more
    return {**made,
            "tops": tops, "column": None,
            "table": {"columns": [{"key": "gene", "label": "Gene"}, {"key": "image", "label": "Sample"},
                                  {"key": "rank", "label": "Rank", "num": True},
                                  {"key": "stat", "label": word, "num": True},
                                  {"key": "z", "label": "z-score", "num": True},
                                  {"key": "padj", "label": "Adjusted p", "num": True}],
                      "rows": rows}}


#: Rows a region analysis shows; the CSV of the table has them all.
REGION_ROWS = 500


def region_table(path, label, effect, noun, rest, p=0.05, headline=None):
    """A region analysis' table (`uns[label]`, Scimap Pro's own columns), the
    largest effects first. `headline(records, params)` writes the headline
    (`headlines.region_*`); without it, how many pass an adjusted p below `p`."""
    frame = _uns_frame(path, label)
    if not hasattr(frame, "columns"):
        return {"headline": {"strong": "No table", "rest": " was written."}}
    frame = frame.reset_index(drop=True)
    import pandas as pd

    for column in frame.columns:  # counts read back from h5ad as text
        if frame[column].dtype == object:
            numbers = pd.to_numeric(frame[column], errors="coerce")
            if numbers.notna().all():
                frame[column] = numbers
    padj = next((c for c in ("pval_adj", "padj", "fdr", "qval") if c in frame.columns), None)
    if effect in frame.columns:
        frame = frame.iloc[(-frame[effect].abs()).argsort(kind="stable")]
    hits = int((frame[padj] < p).sum()) if padj else None
    columns = [{"key": str(c), "label": str(c), "num": bool(str(frame[c].dtype)[0] in "fiu")} for c in frame.columns]
    import numpy as np

    def cell(v):
        if isinstance(v, (bool, np.bool_)):
            return bool(v)
        if isinstance(v, (int, np.integer)):
            return int(v)
        if isinstance(v, (float, np.floating)):
            return _num(float(v), 4)
        return str(v)

    rows = [[cell(v) for v in record] for record in frame.head(REGION_ROWS).itertuples(index=False)]
    more = f" Showing the {REGION_ROWS:,} largest effects." if len(frame) > REGION_ROWS else ""
    if headline is not None:
        records = [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()}
                   for r in frame.to_dict("records")]
        made = headline(records, _uns_dict(path, f"{label}_params"))
        made["headline"]["rest"] += more
        return {**made, "table": {"columns": columns, "rows": rows}}
    strong = (f"{hits:,} of {len(frame):,} {noun}" if hits is not None else f"{len(frame):,} rows")
    return {"headline": {"strong": strong, "rest": f" at an adjusted p below {p:g}, {rest}.{more}"
                         if hits is not None else f", {rest}.{more}"},
            "table": {"columns": columns, "rows": rows}}


def pca_summary(eff, work):
    """PCA & neighbours: what was run, as it was called."""
    pca = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.pca"), {})
    genes = "the most variable genes" if pca.get("useHighlyVariable") else "every gene"
    k = (eff.get("kwargs") or {}).get("nNeighbors")
    return {"headline": {"strong": f"{pca.get('nComps')} principal components of {genes}",
                         "rest": f", from the layer {pca.get('layer') or 'X'}, and a graph of each cell's {k} "
                                 "nearest neighbours in them. Clustering and UMAP read the graph."}}


def normalize_summary(eff, work):
    """Normalize: what was written, and where."""
    scaled = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.normalizeTotal"),
                  {})
    target = float(scaled.get("targetSum") or 10000)
    source = (eff.get("inputs") or {}).get("layer") or "X"
    layer = (eff.get("kwargs") or {}).get("targetLayer") or eff.get("label")
    from plexora.plugins.scimap.server import lexicon

    unit = lexicon.words(work.get("data_mode"))["unit"]
    return {"headline": {"strong": f"Counts scaled to {target:,.0f} per {unit} and logged",
                         "rest": f", from {source} into the layer {layer}. Clustering, markers and the other "
                                 "steps read it from here on."}}


#: Tools whose result is a test across replicates: the unit line names them.
TESTED = frozenset({"compare", "region_expression"})


def hand_used(eff, hand) -> bool:
    """Whether a step reads a label drawn by hand: any column it was given."""
    if not hand:
        return False
    inputs = [v for v in (eff.get("inputs") or {}).values() if isinstance(v, str)]
    kwargs = eff.get("kwargs") or {}
    inputs += [kwargs.get(k) for k in ("groupBy", "values", "phenotype", "roiColumn", "cellType")
               if isinstance(kwargs.get(k), str)]
    return any(c in hand for c in inputs)


def summarize(tool_id, eff, path, work, hand=()) -> dict:
    """The summary of one completed step, ready to cache and send. `hand`:
    the columns labelled by hand in this notebook (Label cells runs with
    `drawn_by_hand`); a step grouped by one describes (BEGINNER-R4-12)."""
    from plexora.plugins.scimap.server import headlines

    drawn = hand_used(eff, set(hand or ()))
    work = {**work, "_hand": drawn}
    label = eff.get("label")
    source = (eff.get("inputs") or {}).get("source")
    n_images = max(1, len(work.get("images") or []))
    kwargs = eff.get("kwargs") or {}
    if tool_id in ("cluster", "celltypes", "name_groups"):
        body = labels_summary(path, label, work)
        body.update(headlines.labels(body, tool_id))
        if tool_id == "name_groups" and source:
            body["mapping"] = kwargs.get("rename")
        if tool_id == "celltypes" and eff.get("key") == "tl.autoPhenotype":
            body["sure"] = _strict_report(path, label)
    elif tool_id == "markers":
        body = markers_summary(path, label, source, work)
    elif tool_id == "compare":
        body = compare_summary(path, label, work)
    elif tool_id == "quality":
        body = quality_summary(path, label, work, eff)
    elif tool_id == "svg":
        body = svg_summary(path, label, work)
    elif tool_id == "normalize":
        body = normalize_summary(eff, work)
    elif tool_id == "pca":
        body = pca_summary(eff, work)
    elif tool_id == "umap":
        # The points are in Scimap Pro's figure (figures.py); the summary
        # carries only what the page prints.
        with _open(path) as f:
            n = int(f["obsm"][label].shape[0])
        body = {"n_total": n, "color": (eff.get("display") or {}).get("color")}
    elif tool_id == "composition":
        body = composition(path, source, work)
        body.update(headlines.composition(body))
    elif tool_id == "expression":
        body = labels_summary(path, source, work, markers=kwargs.get("markers"))
    elif tool_id == "distance":
        body = distance(path, label, source, work)
    elif tool_id == "interaction":
        body = interaction(path, label, source, work)
    elif tool_id == "neighborhoods":
        body = neighborhoods(path, label, source, work)
        body.update(headlines.labels(body, tool_id))
    elif tool_id == "region_enrichment":
        roi = kwargs.get("roiColumn") or kwargs.get("roi") or (eff.get("inputs") or {}).get("roi")
        body = region_table(path, label, "log2Ratio", "region–cell type pairs over- or under-represented",
                            f"in {roi}, each image on its own",
                            headline=lambda rows, params: headlines.region_enrichment(rows, roi, hand=drawn))
    elif tool_id == "region_expression":
        target, reference = kwargs.get("target"), kwargs.get("reference")
        body = region_table(path, label, "logFC", "markers differ",
                            f"between {target} and {reference}, each "
                            f"{kwargs.get('replicateBy') or 'image'} counted once",
                            headline=lambda rows, params: headlines.region_expression(rows, target, reference,
                                                                                    params, hand=drawn))
    else:
        body = {}
    unit = body.pop("experimental_unit", None) or eff.get("experimental_unit")
    groups, per = body.get("groups") if tool_id == "compare" else None, body.pop("per_group", None)
    body["unit"] = headlines.unit_line(unit, work, n_cells=body.get("n_cells"), tested=tool_id in TESTED,
                                       groups=groups, per_group=per, hand=drawn)
    contract = body.get("contract")
    if isinstance(contract, dict):
        contract.setdefault("unit", body["unit"]["unit"])
        contract.setdefault("n", body["unit"]["n"])
        contract["unit_text"] = body["unit"]["text"]
    return clean(body)
