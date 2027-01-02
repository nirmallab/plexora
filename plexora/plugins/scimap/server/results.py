"""The numbers a step's plots are drawn from, read from the working file.

SCIMAP Pro writes results into the working AnnData; this module reads back
only what a plot needs -- one obs column, one obsm key, one uns table, and the
expression matrix in row chunks for group means -- with h5py, never loading
the whole file. Each summary is computed once per run and cached in the
notebook (store.put_result), so reopening a notebook draws at once.

Two things are kept honest here rather than in the page:

* **absent stays absent.** A distance to a cell type an image does not have
  is NaN in SCIMAP Pro's table and `null` here, drawn as a dash, never 0;
* **the unit is stated.** Every summary carries its experimental unit and the
  number of replicates, so "12 clusters across 184,112 cells" is never read as
  a cohort claim from one image.
"""

from __future__ import annotations

import functools
import json
import math
import os
import re

import numpy as np

from plexora.plugins.scimap.server import howtested, resultpairs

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


#: A row note SCIMAP Pro appends to a matrix label ("10 (n=12,576)").
_ROW_NOTE = re.compile(r"\s*\(n=[\d,]+\)$")
_DIGITS = re.compile(r"(\d+)")


def word_ranks(names):
    """SCIMAP Pro's `wordRanks`: the rank of each name when they are all words of one scale; None with one older
    than it (2026-12-25). The places around an edge (Boundaries) stand from inside out."""
    from plexora.plugins.scimap.server.palette import ZONES

    names = list(names)
    if names and set(names) <= set(ZONES):
        return {n: i for i, n in enumerate(ZONES)}
    try:
        from scimappro.pl._utils import wordRanks
    except ImportError:
        return None
    return wordRanks(names)


#: Proximity score's names for a cell of the zone that is of no chosen type, and for one outside it.
ZONE_REST = ("other type", "outside")


def natural(values):
    """Natural order, as SCIMAP Pro's `naturalOrder`: 0, 1, 2, ..., 10, and CD8
    before CD10; and grades as graded (absent, mild, moderate, marked). A label's "(n=...)" note is not part of its
    name, so rows with counts sort as their labels do (INTERPRETATION-R5-04). A zone's cells: the chosen types, then
    the rest of the zone, then the cells outside it."""
    values = list(values)
    if set(ZONE_REST) <= {v for v in values if isinstance(v, str)}:
        return natural([v for v in values if v not in ZONE_REST]) + [v for rest in ZONE_REST for v in values if v == rest]
    if any(isinstance(v, str) and v == BELOW_PURITY for v in values):  # the cells in no patch, after the patches
        rest = [v for v in values if v == BELOW_PURITY]
        return natural([v for v in values if v != BELOW_PURITY]) + rest
    ranks = word_ranks([_ROW_NOTE.sub("", str(v)) for v in values])
    if ranks:
        return sorted(values, key=lambda v: ranks[_ROW_NOTE.sub("", str(v))])

    def key(v):
        text = _ROW_NOTE.sub("", str(v))
        try:
            return (0, float(text), ())
        except ValueError:
            return (1, 0.0, tuple((0, int(part), "") if part.isdigit() else (1, 0, part.lower())
                                  for part in _DIGITS.split(text) if part != ""))
    return sorted(values, key=key)


def obs_column(path, name):
    """One obs column as strings (a cell without a value: "nan", as text) or numbers. pandas 3 leaves a missing value a
    float among the strings, which nothing can sort: a sample sheet with one empty field broke the steps that read it
    (2026-12-30)."""
    import pandas as pd

    with _open(path) as f:
        if name not in f["obs"]:
            raise KeyError(name)
        values = _read(f["obs"], name)
    held = np.asarray(values.astype(str) if isinstance(values, pd.Categorical) else values)
    if held.dtype != object:
        return held
    if pd.api.types.is_integer_dtype(values) or pd.api.types.is_float_dtype(values):    # whole numbers, some missing
        return pd.Series(values).astype(float).to_numpy()
    return np.where(pd.isna(held), "nan", held).astype(str)


def _var_names(f):
    import pandas as pd

    index_key = f["var"].attrs.get("_index", "_index")
    names = _read(f["var"], index_key)
    return [str(v) for v in (names.tolist() if isinstance(names, (pd.Index, np.ndarray)) else names)]


def scimappro_data(fn, path, **kwargs):
    """The table one of SCIMAP Pro's `pl` functions draws (`returnData=True`):
    every number a summary shows comes from SCIMAP Pro, not from Plexora."""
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


def summary_layer(work):
    """The layer a step summary's group means read (COMPUTATIONAL-15): the log layer whenever the data has one,
    the layer the heatmap draws by default (`views.default_reading`), so a "highest in" sentence reads the
    heatmap's own values. Without one: on counts data the normalized layer, never raw counts in X; on imaging
    the main matrix."""
    from plexora.plugins.scimap.server import tools

    layers = [str(v) for v in (work or {}).get("layers") or []]
    if "log" in layers:
        return "log"
    if not tools._rna(work):  # noqa: SLF001
        return None
    return "normalized" if "normalized" in layers else None


def reads_words(layer, work) -> str:
    """The values a summary's group means read, in the words a plot's note uses (`views.reads_text`)."""
    if layer == "log":
        return "the log layer (log1p values)"
    if layer in (None, "X"):
        return "the main matrix (log1p values)" if (work or {}).get("x_logged") else "the main matrix"
    return f"the {layer} layer"


def group_means(path, column, markers=None, layer=None):
    """Mean expression of each group, and each marker z-scored across the
    groups: `pl.heatmap`'s own numbers. `(means, scaled)` as DataFrames."""
    from plexora.plugins.scimap.server import install

    common = dict(groupBy=column, subsetMarkers=list(markers) if markers else None,
                  clusterRows=False, clusterColumns=False, layer=layer)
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


def labels_summary(path, column, work, *, heat=True, markers=None, by_image=False):
    """Sizes, mean expression and highest markers of each group of `column`,
    from `pl.barplot` and `pl.heatmap`."""
    table = counts_by_image(path, column, work)
    cats = natural(table.columns.tolist())
    pooled = table[cats].sum(axis=0)
    total = int(pooled.sum())
    sizes = [{"id": c, "count": int(pooled[c]), "pct": (100.0 * pooled[c] / total) if total else 0.0}
             for c in cats]
    out = {"column": column, "n_cells": total, "groups": sizes}
    if by_image:
        out["_by_image"] = table[cats]
    if heat:
        layer = summary_layer(work)
        means, scaled = group_means(path, column, markers, layer=layer)
        means, scaled = means.reindex(cats), scaled.reindex(cats)
        out["heat"] = {"markers": list(means.columns), "scaled": np.round(scaled.to_numpy(float), 3).tolist(),
                       "means": np.round(means.to_numpy(float), 4).tolist(), "layer": layer or "X",
                       "reads": reads_words(layer, work)}
        # The one picker (WP30, INTERPRETATION-02): a positive effect, a prevalence floor, never a stain or a
        # control probe; the D4 top-N of the heatmap and dot plot reads the same rule.
        out["top_markers"], out["top_notes"] = top_of_groups(path, column, list(means.columns), cats, work, layer)
    if total:
        biggest = max(sizes, key=lambda s: s["count"])
        smallest = min(sizes, key=lambda s: s["count"])
        out["largest_pct"], out["smallest_pct"] = biggest["pct"], smallest["pct"]
    return out


def top_of_groups(path, column, markers, cats, work, layer=None, n=3):
    """Each group's top `n` markers by `topmarkers.pick` from SCIMAP Pro's dot plot numbers (each group's
    mean and share expressing), and a note for a group where fewer pass."""
    from plexora.plugins.scimap.server import lexicon, topmarkers

    frame = scimappro_data("dotplot", path, markers=list(markers), groupBy=column, layer=layer)
    frame = frame.assign(group=frame["group"].astype(str), marker=frame["marker"].astype(str))
    logged = layer == "log" or (layer is None and bool((work or {}).get("x_logged")))
    tops = topmarkers.pick(frame, n=n, work=work, order=list(cats), logged=logged)
    word = lexicon.words((work or {}).get("data_mode")).get("features") or "markers"
    lists = [tops.get(str(c), []) for c in cats]
    return lists, [topmarkers.note(found, n, word) for found in lists]


#: A cluster "comes from one image" when this share of its cells does, and at
#: least twice that image's share of all cells.
FROM_ONE_IMAGE = 0.8


def follows_images(table, work=None) -> dict | None:
    """Clusters against images, as a description (COMPUTATIONAL-R4-14).

    Each cluster's largest image share against that image's share of all
    cells. When most images' cells sit mostly in clusters of their own, the
    clusters follow the images; when only some clusters do, the images differ
    in what they hold. Either can be biology (one patient's tumour cells) or
    staining, which this cannot tell apart; no integration is offered, since
    it would also erase the differences Compare reads.
    `{kind, text, clusters}` or None with one image."""
    if table is None or getattr(table, "shape", (0, 0))[0] < 2:
        return None
    from plexora.plugins.scimap.server import lexicon

    table = table.astype(float)
    total = float(table.values.sum())
    if not total:
        return None
    image_share = table.sum(axis=1) / total
    rows = []
    for cluster in table.columns:
        col = table[cluster]
        n = float(col.sum())
        if n < 10:
            continue
        top = col.idxmax()
        share = float(col[top]) / n
        if share >= FROM_ONE_IMAGE and share >= 2 * float(image_share[top]):
            rows.append({"cluster": str(cluster), "image": str(top), "share": round(100 * share, 1),
                         "image_share": round(100 * float(image_share[top]), 1)})
    image = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
    if not rows:
        return {"kind": "shared", "clusters": [],
                "text": f"Every cluster draws on several {image}s."}
    own = {}
    for row in rows:
        own.setdefault(row["image"], set()).add(row["cluster"])
    mostly_own = 0
    for img in table.index:
        cells = float(table.loc[img].sum())
        mine = float(table.loc[img, [c for c in table.columns if str(c) in own.get(str(img), ())]].sum()) \
            if own.get(str(img)) else 0.0
        if cells and mine / cells >= 0.5:
            mostly_own += 1
    first = rows[0] if len(rows) == 1 else max(rows, key=lambda r: r["share"] - r["image_share"])
    example = (f"cluster {first['cluster']}: {first['share']:g}% from {first['image']}, which holds "
               f"{first['image_share']:g}% of the cells")
    caution = (f"This can be biology (one patient's tumor cells) or staining and focus; compare a population "
               f"every {image} should share, such as immune cells, across {image}s before naming these.")
    if mostly_own >= max(2, (len(table.index) + 1) // 2):
        return {"kind": "follows", "clusters": rows,
                "text": f"Clusters follow {image}s: most {image}s' cells sit in clusters of their own ({example}). "
                        + caution}
    return {"kind": "composition", "clusters": rows,
            "text": f"{len(rows)} of {len(table.columns)} clusters {'comes' if len(rows) == 1 else 'come'} mostly from one {image} ({example}); "
                    f"the rest are shared, so the {image}s differ in what they hold. " + caution}


#: The cells a stability check samples, stratified by image, and its runs.
STABILITY_CELLS, STABILITY_SEEDS, STABILITY_NULLS = 5000, 3, 3
#: Below this separation over shuffled markers the groups may be a continuum
#: or one population (COMPUTATIONAL-R4-15).
SEPARATION_FLOOR = 1.5
#: Below this reseed agreement the clusters are not reproducible.
REPRODUCIBLE_ARI = 0.5
#: Per cluster (`tl.clusterQuality`'s `stability`: the share of its sampled
#: cells a reseeded run keeps together): under CLUSTER_LOOSE it is not re-found,
#: at or over CLUSTER_HOLDS it holds up (the usual reading of bootstrap
#: Jaccard-like scores: under 0.6 dissolved, over 0.75 a real pattern).
CLUSTER_LOOSE, CLUSTER_HOLDS = 0.6, 0.75
#: A cluster with at least this share of its sampled cells closer to another
#: cluster (`negativeShare`) sits between others rather than apart.
CLUSTER_BETWEEN = 0.5


#: What a stability check that could not run says (INTERPRETATION-R5-02): a plain sentence, no developer error.
STABILITY_FAILED = ("The stability check could not recluster a sample of these cells, so there is no verdict. "
                    "The clusters themselves are unchanged.")
#: The sample's own log layer, when the run logged its matrix on the fly.
_STABILITY_LOG = "_stability_log"


def _stability_recipe(sm, sample, eff, work) -> tuple[dict, dict]:
    """`(rerun, space)`: the step's own `tl.cluster` call as it can run on an
    in-memory sample, and where `tl.clusterQuality` measures the silhouette
    (INTERPRETATION-R5-02). The run's own layer and log; a graph the step
    partitioned is rebuilt the way it was made (kNN over the sample's rows of
    X_pca, or over the matrix, reduced first on counts), since a sample keeps
    no graph."""
    from plexora.plugins.scimap.server import tools

    kwargs = {k: v for k, v in (eff.get("kwargs") or {}).items() if k not in ("label", "recompute")}
    if "layer" not in kwargs:
        # A run made before the step named its matrix: the one it would read now.
        kwargs.update(tools.expression_layer(work))
    layer = kwargs.get("layer")
    if layer == "raw" and sample.raw is None and "raw" not in sample.layers:
        raise ValueError("the sample has no raw values")
    if kwargs.get("log"):
        sm.pp.transform(sample, method="log1p", layer=layer, targetLayer=_STABILITY_LOG,
                        recompute=True, verbose=False, progress=False)
        kwargs.update(layer=_STABILITY_LOG, log=False)
    graph = eff.get("graph") or {}
    leiden = kwargs.get("method") == "leiden"
    partitioned = leiden and bool(kwargs.get("useGraph")) and not kwargs.get("subsetMarkers")
    kwargs["useGraph"] = False
    kwargs.pop("graphKey", None)
    space = {"useRep": None, "layer": kwargs.get("layer")}
    rep = kwargs.get("useRep")
    if graph.get("from") == "rep" or (rep and not leiden):
        # A Batch correction's representation: reclustered and measured on the sample's rows of it.
        if rep not in sample.obsm:
            raise ValueError(f"the sample has no {rep}")
        if leiden:
            kwargs.setdefault("leidenNearestNeighbors", tools.CLUSTER_NEIGHBORS)
        return kwargs, {"useRep": rep, "layer": None}
    if partitioned and graph.get("from") != "file" and "X_pca" in sample.obsm:
        kwargs.update(useRep="X_pca", leidenNearestNeighbors=int(
            graph.get("neighbors") or kwargs.get("leidenNearestNeighbors") or tools.CLUSTER_NEIGHBORS))
        kwargs.pop("nPcs", None)
        space = {"useRep": "X_pca", "layer": None}
    elif leiden:
        kwargs["useRep"] = None
        kwargs.setdefault("leidenNearestNeighbors", tools.CLUSTER_NEIGHBORS)
        if tools._rna(work) and not kwargs.get("nPcs"):  # noqa: SLF001
            kwargs["nPcs"] = max(1, min(tools.CLUSTER_PCS, sample.n_vars - 1))
    return kwargs, space


def stability_check(path, eff, work) -> dict:
    """Reseeds and a shuffled-marker null for a clustering, by SCIMAP Pro's
    `tl.clusterQuality` on a stratified sample read into memory (`pp.subsample`):
    nothing is written to the data. The call is the step's own `tl.cluster`
    arguments (`rerun=`), since a sample carries the labels but not the
    record of the call. `{seed_ari, separation, silhouette, null_silhouette,
    n, text, verdict}`; a check that cannot run is `verdict: "failed"` with a
    plain sentence (INTERPRETATION-R5-02)."""
    import logging

    from plexora.plugins.scimap.server import install

    if not (install.supports("stability") and install.has_param("tl.clusterQuality", "nullRuns")):
        # An older SCIMAP Pro cannot rerun the step's call: say so, not "could not recluster".
        text = install.NEEDS["stability"][1]
        if eff.get("key") == "sp.spatialDomains":
            text = text.replace("clusters", "neighborhoods")
        return {"verdict": "failed", "text": text, "n": 0, "needs_newer": True}
    try:
        if eff.get("key") == "sp.spatialDomains":
            return _stability_domains(path, eff, work)
        return _stability(path, eff, work)
    except Exception:  # noqa: BLE001 -- said in words on the step, never as a traceback
        logging.getLogger(__name__).warning("stability check failed", exc_info=True)
        text = STABILITY_FAILED if eff.get("key") != "sp.spatialDomains" else \
            STABILITY_FAILED.replace("recluster", "regroup").replace("clusters", "neighborhoods")
        return {"verdict": "failed", "text": text, "n": 0}


def _stability(path, eff, work) -> dict:
    import pandas as pd

    from plexora.plugins.scimap.server.adapter import scimappro, stream_mode

    sm = scimappro()
    label = eff.get("label")
    image = work.get("image_column") or "imageid"
    n_cells = int(work.get("n_cells") or 0)
    take = STABILITY_CELLS + 1
    split = (eff.get("kwargs") or {}).get("subCluster")
    if split:
        # Only the cells that were divided are checked, as many of them as of a whole clustering (up to five times the
        # sample); the others kept a label nothing here found.
        groups = eff["kwargs"].get("subClusterGroup")
        held = pd.Series(obs_column(path, split)).astype(str)
        take = int(take * min(5.0, 1 / max(1e-9, float(held.isin(groups or held.unique()).mean()))))
    take = min(n_cells, take) if n_cells else take
    sample = sm.pp.subsample(str(path), n=take, method="stratified", groupBy=image, layers=True,
                             streamData=stream_mode(), verbose=False, progress=False)
    kwargs, space = _stability_recipe(sm, sample, eff, work)
    if split:
        divided = sample.obs[split].astype(str)
        sample = sample[divided.isin(groups or divided.unique()).to_numpy()].copy()
    # One fewer than the sample, so the reseeds always draw (and rebuild the
    # neighbor graph on) a sample of their own rather than reuse a graph the
    # sample did not keep.
    sm.tl.clusterQuality(sample, labels=label, rerun=kwargs, seeds=STABILITY_SEEDS, nullRuns=STABILITY_NULLS,
                         sampleSize=max(2, sample.n_obs - 1), imageId=image, label="_stability",
                         verbose=False, progress=False, **space)
    return _stability_verdict(dict(sample.uns.get("_stability_summary") or {}), per=sample.uns.get("_stability"))


#: The profile column a neighborhoods stability check clusters, on the in-memory sample.
_DOMAIN_PROFILE = "_domain_profile"


def _stability_domains(path, eff, work) -> dict:
    """Check stability for Neighborhood detection (WP32, COMPUTATIONAL-R5-08): the neighborhood profiles
    `sp.spatialDomains` kept (each cell's mix of neighbor kinds), standardised as it clustered them, are
    re-clustered with other seeds on a stratified sample, and their separation is measured against shuffled
    kinds, by SCIMAP Pro's `tl.clusterQuality`. Nothing is written to the data."""
    import pandas as pd

    from plexora.plugins.scimap.server.adapter import scimappro, stream_mode

    sm = scimappro()
    from scimappro.tl.cluster import standardiseColumns

    label = eff.get("label")
    params = _uns_dict(path, f"{label}_params")
    key = params.get("profileKey") or f"{label}_{params.get('method') or 'count'}"
    image = work.get("image_column") or "imageid"
    n_cells = int(work.get("n_cells") or 0)
    take = min(n_cells, STABILITY_CELLS + 1) if n_cells else STABILITY_CELLS + 1
    sample = sm.pp.subsample(str(path), n=take, method="stratified", groupBy=image, layers=None,
                             streamData=stream_mode(), verbose=False, progress=False)
    if key in sample.obsm:
        profile = np.asarray(sample.obsm[key], dtype=float)
    else:
        stored = sample.uns.get(key) if key in sample.uns else _uns_frame(path, key)
        stored = pd.DataFrame(stored)
        stored.index = stored.index.astype(str)
        profile = stored.reindex(sample.obs_names.astype(str)).fillna(0.0).to_numpy(float)
    if params.get("log"):
        profile = np.log1p(profile)
    sample.obsm[_DOMAIN_PROFILE] = standardiseColumns(profile) if params.get("scale", True) else profile
    method = params.get("clusterMethod") or "kmeans"
    rerun = {"mode": "expression", "useRep": _DOMAIN_PROFILE, "method": method,
             "k": int(params.get("nDomains") or (eff.get("kwargs") or {}).get("nDomains") or 6)}
    sm.tl.clusterQuality(sample, labels=label, useRep=_DOMAIN_PROFILE, rerun=rerun, seeds=STABILITY_SEEDS,
                         nullRuns=STABILITY_NULLS, sampleSize=max(2, sample.n_obs - 1), imageId=image,
                         label="_stability", verbose=False, progress=False)
    return _stability_verdict(dict(sample.uns.get("_stability_summary") or {}), groups="neighborhoods",
                              shuffled="shuffled neighbor mixes", per=sample.uns.get("_stability"))


def _per_cluster(per) -> list[dict]:
    """`tl.clusterQuality`'s one row per cluster, as plain numbers; [] when absent."""
    import pandas as pd

    if per is None:
        return []
    try:
        frame = per if isinstance(per, pd.DataFrame) else pd.DataFrame(per)
    except (TypeError, ValueError):
        return []
    rows = []
    for name, row in frame.iterrows():
        rows.append({"name": str(name), "cells": int(_num(row.get("nCells"), 0) or 0),
                     "stability": _num(row.get("stability"), 2), "silhouette": _num(row.get("silhouette"), 3),
                     "between": _num(row.get("negativeShare"), 2)})
    return rows


def _natural(name):
    """"2" before "10", "domain_2" before "domain_10"; names after numbers."""
    text = str(name)
    if re.fullmatch(r"-?\d+(\.\d+)?", text):
        return (0, float(text), "", 0)
    head, number = re.fullmatch(r"(.*?)(\d*)", text, re.S).groups()
    return (1, 0.0, head.lower(), int(number) if number else -1)


def cluster_calls(clusters) -> dict:
    """Which clusters a reseed does not re-find (`loose`), which sit between others (`between`), and which
    hold up (`held`: re-found and apart), by name in natural order."""
    loose = [c["name"] for c in clusters if c.get("stability") is not None and c["stability"] < CLUSTER_LOOSE]
    between = [c["name"] for c in clusters if c.get("between") is not None and c["between"] >= CLUSTER_BETWEEN]
    held = [c["name"] for c in clusters if c.get("stability") is not None and c["stability"] >= CLUSTER_HOLDS
            and c["name"] not in between]
    return {k: sorted(v, key=_natural) for k, v in (("loose", loose), ("between", between), ("held", held))}


def _named(names, groups, most=8) -> str:
    """"cluster 3", "clusters 3, 7 and 9", "clusters 1, 2, ... and 4 more"."""
    from plexora.plugins.scimap.server import headlines

    one = groups[:-1] if groups.endswith("s") else groups
    shown = list(names[:most])
    if len(names) > most:
        shown.append(f"{len(names) - most} more")
    return f"{one if len(names) == 1 else groups} {headlines._and(shown)}"  # noqa: SLF001


def _cluster_sentences(clusters, calls, groups) -> list[str]:
    """The clusters by name: which a reseed scatters, which sit between others, which hold up."""
    out = []
    loose, between, held = calls["loose"], calls["between"], calls["held"]
    if loose:
        many = len(loose) > 1
        out.append(f"{_named(loose, groups)} {'do' if many else 'does'} not hold together when reseeded "
                   f"(under {CLUSTER_LOOSE:.0%} of {'their' if many else 'its'} cells stay together)")
    if between:
        share = {c["name"]: c["between"] for c in clusters}
        many = len(between) > 1
        pcts = _and_pcts([share[n] for n in between[:8]])
        out.append(f"{_named(between, groups)} {'sit' if many else 'sits'} between others ({pcts} of "
                   f"{'their' if many else 'its'} cells are closer to another {groups[:-1]})")
    if held and (loose or between):
        out.append(f"{_named(held, groups)} {'hold' if len(held) > 1 else 'holds'} up")
    return [t[:1].upper() + t[1:] for t in out]


def _and_pcts(values) -> str:
    from plexora.plugins.scimap.server import headlines

    return headlines._and([f"{v:.0%}" for v in values])  # noqa: SLF001


def _stability_verdict(summary, groups="clusters", shuffled="shuffled markers", per=None) -> dict:
    """The verdict and its sentence, from `tl.clusterQuality`'s summary, and, from its one row per cluster
    (`per`), the clusters by name: those a reseed does not re-find, those between others, those that hold."""
    ari = _num(summary.get("seedAri"), 2)
    sep = _num(summary.get("separation"), 1)
    out = {"seed_ari": ari, "separation": sep, "silhouette": _num(summary.get("silhouette"), 3),
           "null_silhouette": _num(summary.get("nullSilhouette"), 3), "n": int(summary.get("nSampled") or 0),
           "seeds": STABILITY_SEEDS, "null_runs": STABILITY_NULLS}
    parts = []
    if ari is None:
        parts.append(f"The {groups} could not be re-found with other seeds")
    elif ari >= REPRODUCIBLE_ARI:
        parts.append(f"Reproducible: reseeded runs agree with these {groups} (ARI {ari:g}; 1 is identical)")
    else:
        parts.append(f"Not reproducible: a reseed regroups many cells (ARI {ari:g}; 1 is identical)")
    if sep is None:
        out["verdict"] = "unknown"
        parts.append(f"separation could not be measured against {shuffled}")
    elif sep < SEPARATION_FLOOR:
        out["verdict"] = "continuum"
        parts.append(f"separation is {sep:g}x what {shuffled} give, so these groups may be a continuum or "
                     "one population cut into pieces")
    else:
        out["verdict"] = "separated" if (ari or 0) >= REPRODUCIBLE_ARI else "unstable"
        parts.append(f"separation is {sep:g}x what {shuffled} give")
    clusters = _per_cluster(per)
    named = []
    if clusters:
        calls = cluster_calls(clusters)
        out.update(clusters=clusters, groups=groups, **calls)
        named = _cluster_sentences(clusters, calls, groups)
    out["text"] = "; ".join(parts) + "." + "".join(f" {t}." for t in named) + (
        f" On {out['n']:,} cells sampled across images, {STABILITY_SEEDS} reseeds and {STABILITY_NULLS} shuffles.")
    return clean(out)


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


def image_values(path, work, column):
    """`{image: value}` of a per-image obs column (a sample column Prepare wrote: patient, condition); blanks
    left out."""
    if not column:
        return {}
    try:
        values = obs_column(path, column)
        images = obs_column(path, work.get("image_column") or "imageid")
    except KeyError:
        return {}
    out = {}
    import pandas as pd

    pairs = pd.DataFrame({"image": images, "value": values}).drop_duplicates().dropna()
    for image, value in zip(pairs["image"].astype(str), pairs["value"].astype(str)):
        if image not in out and value not in ("", "nan", "None"):
            out[image] = value
    return out


def nested_values(path, label, work_images, feature, nested, by) -> list:
    """What a Mixed model read of one feature: `[(group, patient, image, value)]`, an image without a value left
    out. [] when the per-image table does not hold the feature under its own name."""
    try:
        frame = _samples_frame(path, label)
    except (KeyError, OSError):
        return []
    held = {str(c): c for c in frame.columns}
    if str(feature) not in held:
        return []
    work = {"image_column": work_images}
    patients, groups = (image_values(path, work, column) for column in (nested, by))
    values = zip((str(i) for i in frame.index), frame[held[str(feature)]])
    return [(groups[i], patients[i], i, float(v)) for i, v in values
            if i in groups and i in patients and _finite_num(v) is not None]


def paired_values(path, label, feature) -> dict:
    """`{image or patient: {place: value}}` of a comparison of two places of the same images ("img1::Inside")."""
    try:
        frame = _samples_frame(path, label)
    except (KeyError, OSError):
        return {}
    column = next((c for c in frame.columns if str(c) == str(feature)), None)
    out = {}
    for name, value in zip(map(str, frame.index), frame[column] if column is not None else ()):
        unit, _, place = name.partition("::")
        if place and _finite_num(value) is not None:
            out.setdefault(unit, {})[place] = float(value)
    return {u: held for u, held in out.items() if len(held) == 2}


#: What a cell without a value is counted as by `pl.barplot`.
_NO_VALUE = ("nan", "None", "", "<NA>")


def _with_value(table, pct) -> tuple:
    """`(counts, shares or None, cells left out)`: the cells whose column is empty taken out, as Compare groups leaves
    them out. They stood as a type of their own called "nan" (2026-12-30: "The largest share: nan, 95.0% of cells")."""
    empty = [c for c in table.columns if str(c) in _NO_VALUE]
    if not empty or len(empty) == len(table.columns):
        return table, pct, 0
    left = int(table[empty].to_numpy().sum())
    table = table.drop(columns=empty)
    return table, table.div(table.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0), left


def composition(path, column, work, by=None, name_by=None, density=None):
    """Cells of each kind per image (`pl.barplot`, counts and shares). With `by` (the confirmed condition
    column) the images are ordered by it and labelled "P01 · reactive" by `name_by` (BIOLOGIST-R5-11);
    `density` (`{microns, bin}`) adds cells per mm² from SCIMAP Pro's `tl.cellDensity` (BIOLOGIST-10)."""
    table = counts_by_image(path, column, work)
    cats = natural(table.columns.tolist())
    rows = natural(table.index.tolist())
    groups = image_values(path, work, by)
    names = image_values(path, work, name_by)
    if groups:
        order = natural(sorted(set(groups.values())))
        rows = sorted(rows, key=lambda i: (order.index(groups[i]) if i in groups else len(order), rows.index(i)))
    table = table.loc[rows, cats]
    pct = scimappro_data("barplot", path, xAxis=work.get("image_column") or "imageid", yAxis=column,
                         method="percent")
    pct.columns = [str(c) for c in pct.columns]
    pct.index = [str(i) for i in pct.index]
    table, pct, left = _with_value(table, pct)
    cats = [c for c in cats if c in table.columns]
    # SCIMAP Pro's shares are fractions of each image.
    pct = pct.reindex(index=rows, columns=cats).fillna(0.0) * 100.0
    pooled = table.sum(axis=0)
    out = {"column": column, "categories": cats, "images": rows, **({"no_value": left} if left else {}),
           "counts": table.values.tolist(), "pcts": pct.to_numpy(float).tolist(),
           "pooled_counts": pooled.values.tolist(),
           "pooled_pcts": np.round(100.0 * pooled.values / max(1, pooled.sum()), 3).tolist(),
           "n_cells": int(pooled.sum())}
    if groups:
        out["by"] = by
        out["image_groups"] = {i: groups[i] for i in rows if i in groups}
        out["image_labels"] = {i: f"{names.get(i, i)} · {groups[i]}" if i in groups else names.get(i, i)
                               for i in rows}
    if density:
        from plexora.plugins.scimap.server import install

        if install.supports("cell_density"):
            out["density"] = cell_density(path, column, work, density)
        else:
            # A run made on a newer SCIMAP Pro, opened on an older one: the ask, never an AttributeError.
            out["density_ask"] = install.why_not("cell_density")
    return out


def composition_split(path, column, work, split, density=None):
    """Cells of each kind per value of `split` (an ROI, a neighborhood, a cluster, a condition), every image's
    cells of that value together (`pl.barplot`, counts and shares). The views keep the images apart; cells per
    mm² stays per image (BIOLOGIST-10)."""
    table = scimappro_data("barplot", path, xAxis=split, yAxis=column, method="absolute")
    table.columns = [str(c) for c in table.columns]
    table.index = [str(i) for i in table.index]
    cats = natural(table.columns.tolist())
    rows = natural(table.index.tolist())
    rows = [r for r in rows if r not in _NO_VALUE] or rows    # cells the split says nothing of are in no part of it
    table = table.loc[rows, cats]
    pct = scimappro_data("barplot", path, xAxis=split, yAxis=column, method="percent")
    pct.columns = [str(c) for c in pct.columns]
    pct.index = [str(i) for i in pct.index]
    table, pct, left = _with_value(table, pct)
    cats = [c for c in cats if c in table.columns]
    pct = pct.reindex(index=rows, columns=cats).fillna(0.0) * 100.0
    pooled = table.sum(axis=0)
    out = {"column": column, "categories": cats, "split": split, "rows": rows, **({"no_value": left} if left else {}),
           "images": [str(i) for i in work.get("images") or []],
           "counts": table.values.tolist(), "pcts": pct.to_numpy(float).tolist(),
           "pooled_counts": pooled.values.tolist(),
           "pooled_pcts": np.round(100.0 * pooled.values / max(1, pooled.sum()), 3).tolist(),
           "n_cells": int(pooled.sum())}
    if density:
        from plexora.plugins.scimap.server import install

        if install.supports("cell_density"):
            out["density"] = cell_density(path, column, work, density)
        else:
            out["density_ask"] = install.why_not("cell_density")
    return out


def _measured_density(path, column, work, density):
    """`tl.cellDensity` run on an in-memory table of the four obs columns it reads: the working file is not
    written (BIOLOGIST-10). Its long table, its table of a row per image, and its record."""
    import anndata
    import pandas as pd

    from plexora.plugins.scimap.server.adapter import scimappro

    image = work.get("image_column") or "imageid"
    x, y = work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid"
    obs = pd.DataFrame({name: obs_column(path, name) for name in (image, column, x, y)})
    for name in (image, column):
        obs[name] = pd.Categorical(obs[name].astype(str))
    obs.index = [str(i) for i in range(len(obs))]
    adata = anndata.AnnData(obs=obs)
    scimappro().tl.cellDensity(adata, phenotype=column, imageId=image, xCoordinate=x, yCoordinate=y,
                               micronsPerUnit=density["microns"], binSize=float(density.get("bin") or 50.0),
                               label="density", verbose=False, progress=False)
    table, samples, params = adata.uns["density"], _as_frame(adata.uns["density_samples"]), dict(adata.uns["density_params"])
    if density.get("tissue"):
        # Some of the cells: counted over the tissue they were found in, not over the squares they happen to sit in.
        import json

        from plexora.plugins.scimap.server import tissuearea

        whole = tissuearea.areas(density["tissue"], density["microns"], density.get("bin") or 50.0, image, x, y)
        own = table[image].astype(str).map(whole).astype(float)
        table = table.assign(cellsPerMm2=table["cells"].to_numpy(float) / own.to_numpy(), tissueAreaMm2=own.to_numpy())
        held = table.pivot_table(index=image, columns="population", values="cellsPerMm2", aggfunc="first", observed=True)
        held.index, held.columns = [str(i) for i in held.index], [str(k) for k in held.columns]
        kinds = [c for c in samples.columns if str(c) in held.columns]
        samples = samples.copy()
        samples[kinds] = held.reindex(index=[str(i) for i in samples.index], columns=[str(k) for k in kinds]).to_numpy()
        params["tissueAreaMm2"] = json.dumps({i: whole[i] for i in map(str, samples.index)})
    return table, samples, params, image


def density_counts(path, column, work, density):
    """`(cells of each kind per image, tissue area in mm² per image)` behind Cells per mm², from `tl.cellDensity`:
    what adding up a patient's images takes."""
    table, samples, _params, image = _measured_density(path, column, work, density)
    cells = table.pivot_table(index=image, columns="population", values="cells", aggfunc="first", observed=True)
    cells.index, cells.columns = [str(i) for i in cells.index], [str(k) for k in cells.columns]
    area = table.groupby(image, observed=True)["tissueAreaMm2"].first()
    area.index = [str(i) for i in area.index]
    order = [str(i) for i in samples.index]
    return cells.reindex(order), area.reindex(order)


def cell_density(path, column, work, density):
    """Cells per mm² of each kind in each image, by SCIMAP Pro's `tl.cellDensity` on the cells' positions (the
    tissue area is the squares of `bin` µm holding a cell)."""
    import json

    _table, samples, params, _image = _measured_density(path, column, work, density)
    area = json.loads(params["tissueAreaMm2"]) if isinstance(params.get("tissueAreaMm2"), str) else {}
    kinds = [c for c in samples.columns if c not in ("nCells", *_NO_VALUE)]
    images = [str(i) for i in samples.index]
    return {"kinds": kinds, "images": images,
            # Whole cells per mm²: a decimal would claim a precision the area estimate does not have.
            "per_mm2": [[int(round(v)) if np.isfinite(v) else None for v in row]
                        for row in samples[kinds].to_numpy(float)],
            "area_mm2": [round(float(area.get(i, float("nan"))), 3) for i in images],
            "bin_um": float(params.get("binSize") or 50.0),
            "method": str(params.get("areaMethod") or "")}


def _uns_frame(path, key):
    with _open(path) as f:
        if key not in f["uns"]:
            raise KeyError(key)
        value = _read(f["uns"], key)
        return _as_frame(value) if key.endswith("_samples") else _own_names(f, value)


def _as_frame(value):
    """A table of samples as a DataFrame. SCIMAP Pro keeps one with a slash in a name ("CD8/T"), or with very many
    columns, as a matrix."""
    from scimappro._samples import asFrame

    frame = asFrame(value) if isinstance(value, dict) else None
    return value if frame is None else frame


def _own_names(f, value):
    """A stored table with its columns under the data's own names: a file holds a column per cell type as
    `CD8|T`, since a key cannot have the slash of `CD8/T` (scimappro `_samples.storedColumns`). Read from the
    labels in obs and the markers, so a name that really has a `|` keeps it."""
    if not hasattr(value, "columns") or not any("|" in str(c) for c in value.columns):
        return value
    names = set()
    for column in f["obs"].values():
        if hasattr(column, "keys") and "categories" in column:
            names.update(str(v) for v in _read(column, "categories"))
    names.update(str(v) for v in _read(f["var"], f["var"].attrs.get("_index", "_index")))
    own = {n.replace("/", "|"): n for n in names if "/" in n and n.replace("/", "|") not in names}
    value = value.copy(deep=False)
    value.columns = ["::".join(own.get(part, part) for part in str(c).split("::")) if "|" in str(c) else c
                     for c in value.columns]
    return value


def _samples_frame(path, label):
    """`uns[label_samples]` as a DataFrame. SCIMAP Pro stores a table wider than its `WIDE_COLUMNS` as one
    matrix (a dict), as Spatial distance's is with 17 or more cell types; `asFrame` reads either form."""
    frame = _uns_frame(path, f"{label}_samples")
    if not hasattr(frame, "columns"):
        raise KeyError(f"{label}_samples")
    return frame


def gmm_gate_notes(path, eff) -> list:
    """A Cell types run's notes on the gates pp.rescale fitted by GMM (`eff["gmm_gates"]`, tools.py): a warning
    for those its calls read, with each one's value as the file keeps it in `uns["gates"]` (the median over the
    images it was fitted in), and a plain line for the rest, which only shape the rescaled layer."""
    from plexora.plugins.scimap.server.tools import marker_list

    fit = (eff or {}).get("gmm_gates") or {}
    notes = []
    if fit.get("read"):
        try:
            table = _uns_frame(path, "gates")
        except Exception:  # noqa: BLE001 -- the markers are still named
            table = None
        rescale = next((b for b in (eff.get("before") or []) if b.get("key") == "pp.rescale"), {})
        scale = "log scale" if (rescale.get("kwargs") or {}).get("log") else "raw values"
        said = []
        for marker in sorted(fit["read"]):
            images = fit["read"][marker]
            values = []
            if table is not None and hasattr(table, "loc") and marker in getattr(table, "index", ()):
                for image in images:
                    try:
                        v = float(table.loc[marker, image])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if math.isfinite(v):
                        values.append(v)
            where = f", {len(images)} image{'' if len(images) == 1 else 's'}" if len(images) > 1 else ""
            said.append(f"{marker} at {float(np.median(values)):.3g}{where}" if values else marker)
        notes.append({"kind": "fitted",
                      "text": f"Gated by GMM, not by you ({scale}): {'; '.join(said)}. "
                              "These gates decide cell types; check them in Gating."})
    if fit.get("unread"):
        n = len(fit["unread"])
        notes.append({"text": f"{n} marker{'' if n == 1 else 's'} no cell type reads {'was' if n == 1 else 'were'} "
                              f"gated by GMM ({marker_list(sorted(fit['unread']), 4)}). They shape only the "
                              "rescaled layer, not the cell types."})
    return notes


def _uns_dict(path, key):
    try:
        value = _uns_frame(path, key)
    except KeyError:
        return {}
    return value if isinstance(value, dict) else {}


def _target_counts(path, label, column, image_column, images) -> dict:
    """`{image: {kind: cells}}`: the targets each distance was measured against, from SCIMAP Pro's
    `uns[label_counts]`, or counted from obs for a run from before that table."""
    try:
        frame = _uns_frame(path, f"{label}_counts")
        return {str(image): {str(k): int(v) for k, v in row.items() if v == v}
                for image, row in frame.iterrows()}
    except (KeyError, AttributeError, TypeError, ValueError):
        pass
    import pandas as pd

    try:
        labels = obs_column(path, column)
        where = obs_column(path, image_column)
    except (KeyError, OSError):
        return {}
    table = pd.crosstab(np.asarray(where).astype(str), np.asarray(labels).astype(str))
    return {str(image): {str(k): int(v) for k, v in row.items()} for image, row in table.iterrows()
            if not images or str(image) in images}


def distance(path, label, source, work, floor=None, min_cells=None):
    """Spatial distance per image and per pair; with shuffles, each pair
    against chance. `floor`: the headline's kind size floor, as Cell-cell
    interaction's (INTERPRETATION-R5-01). `min_cells`: an image whose target
    kind has fewer cells than this is left out of that pair's headline value
    (the views' `minCells`)."""
    from plexora.plugins.scimap.server import headlines

    min_cells = headlines.DISTANCE_MIN_CELLS if min_cells is None else max(0, int(min_cells))
    frame = _samples_frame(path, label)
    frame = frame.drop(columns=[c for c in frame.columns if "::" not in str(c)], errors="ignore")
    pairs = [str(c).split("::", 1) for c in frame.columns]
    cats = natural(sorted({a for a, _ in pairs} | {b for _, b in pairs}))
    images = [str(i) for i in frame.index.tolist()]
    per = {}
    at = {c: k for k, c in enumerate(cats)}
    cells = [(at[a], at[b]) for a, b in pairs]
    for image, row in zip(images, frame.itertuples(index=False)):
        matrix = [[None] * len(cats) for _ in cats]
        for (i, j), v in zip(cells, row):
            matrix[i][j] = None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
        per[image] = matrix
    params = _uns_dict(path, f"{label}_params")
    pixel = (work.get("pixel_size") or {})
    one = list(pixel.values())[0] if len(set(pixel.values())) == 1 and pixel else None
    # Distances are in the coordinates' own unit; with a scale on record
    # they are said in micrometres (WP04's unit from the reader record).
    # A run on the per-image µm columns (`pp.micronCoordinates`, WP29) is in micrometres already.
    from plexora.plugins.scimap.server import units, views

    converted = str(params.get("xCoordinate") or "") == units.X_UM
    scale = 1.0 if (work.get("coordinate_unit") == "um" or converted) else views._um_per_px(work)  # noqa: SLF001
    unit = "µm" if scale else "px"
    column = str(params.get("phenotype") or source or "")
    image_column = str(params.get("imageId") or (work or {}).get("image_column") or "imageid")
    targets = _target_counts(path, label, column, image_column, images)

    def low(image, kind):
        n = (targets.get(image) or {}).get(kind)
        return n is not None and n < min_cells

    pooled, sparse = [], set()
    for i, a in enumerate(cats):
        for j, b in enumerate(cats):
            vals = []
            for img in images:
                if low(img, b):
                    # Left out of the table itself (`sp.spatialDistance(minCells=)`), or of this value.
                    if per[img][i][j] is not None or measurable(targets.get(img), a, b):
                        sparse.add((a, b))
                elif per[img][i][j] is not None:
                    vals.append(per[img][i][j])
            pooled.append({"from": a, "to": b,
                           "distance": float(np.median(vals)) * (scale or 1.0) if vals else None})
    null = _distance_null(path, label, min_cells)
    floor = {**headlines.KIND_FLOOR, **(floor or {})}
    kinds = _kind_sizes(path, column, image_column, images, floor)
    left_out = sorted(sparse | {(p["from"], p["to"]) for p in (null or []) if p.get("left_out")})
    across = _across_images(path, f"{label}_across", null, False, work) if null else None
    made = headlines.distance(null or pooled, unit=unit, null=bool(null), hand=_hand(work), kinds=kinds,
                              floor=floor, column=column or None, left_out=len(left_out), min_cells=min_cells,
                              across=across, n_images=len(images),
                              model=headlines.chance_model(params))
    apart = _apart(work, converted, scale)
    if apart and made.get("notes") is not None:
        made["notes"].append({"text": f"Distances are between cell centers: neighboring cells are about {apart:.0f} {unit} "
                                      "apart here, and that is as close as touching gets.", "kind": "caveat"})
    return {**made, "categories": cats, "images": images, "matrices": per, "kinds": kinds, "kind_floor": floor,
            "statistic": params.get("summary", "median"), "distance_unit": "px", "pixel_size": one,
            "unit_scale": scale, "null": null, "min_cells": min_cells, "target_counts": targets,
            "left_out": [list(p) for p in left_out],
            "experimental_unit": interaction_unit(params, across)}


def _apart(work, converted, scale) -> float | None:
    """How far apart neighboring cells' centers are, in the unit a distance is said in."""
    if converted:
        return _float(((work or {}).get("spatial_scale") or {}).get("spacing"))
    median = _float(((work or {}).get("spacing") or {}).get("median"))
    return median * (scale or 1.0) if median else None


def measurable(cells, a, b) -> bool:
    """Whether an image with these cells of each kind (`target_counts`) has a distance from `a` to `b` at all."""
    cells = cells or {}
    return (cells.get(a) or 0) > (1 if a == b else 0) and (cells.get(b) or 0) > 0


def _float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _hand(work):
    return bool((work or {}).get("_hand"))


def _distance_null(path, label, min_cells=0):
    """SCIMAP Pro's label-shuffle expectation (`uns[label_null]`, written
    when the step ran with shuffles): per pair, the median over images of
    log2(observed / expected) nearest distance. An image whose target kind
    has fewer than `min_cells` cells (`nTarget`) is left out of the median;
    `left_out` says the pair lost one."""
    try:
        frame = _uns_frame(path, f"{label}_null")
    except KeyError:
        return None
    if not hasattr(frame, "columns") or not len(frame):
        return None
    out = []
    for (a, b), sub in frame.groupby([frame["source"].astype(str), frame["target"].astype(str)], sort=False):
        dropped = False
        if min_cells and "nTarget" in sub:
            thin = sub["nTarget"].astype(float) < min_cells
            dropped = bool((thin & sub["log2Ratio"].astype(float).notna()).any())
            sub = sub[~thin]
        ratio = sub["log2Ratio"].astype(float).dropna()
        out.append({"from": a, "to": b, "log_ratio": float(ratio.median()) if len(ratio) else None,
                    "observed": _num(sub["observed"].astype(float).median(), 4) if len(sub) else None,
                    "expected": _num(sub["expected"].astype(float).median(), 4) if len(sub) else None,
                    "n_images": int(len(ratio)), "below": int((ratio < 0).sum()), "above": int((ratio > 0).sum()),
                    "n_perms": int(sub["nPerms"].iloc[0]) if "nPerms" in sub and len(sub) else None,
                    "left_out": dropped})
    return out


def interaction(path, label, source, work, floor=None):
    """Cell-cell interaction per image, and per pair the median over images
    of SCIMAP Pro's stored log2((o+1)/(e+1)) with the count floor (A7): on the
    expected count only (COMPUTATIONAL-R5-01). `floor` is the headline's kind
    size floor (`{cells, share}`, INTERPRETATION-R5-01)."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label)
    cats = natural(sorted(set(frame["phenotype"].astype(str)) | set(frame["neighbour_phenotype"].astype(str))))
    images = natural(sorted(set(frame["image"].astype(str))))
    per = {}
    has = {c: c in frame.columns for c in ("logRatio", "observed", "expected")}
    # Positions by a dict and the rows by one groupby: `cats.index` per row and a filter of the whole frame per
    # image made this O(images x rows x kinds).
    at = {c: k for k, c in enumerate(cats)}
    by_image = {str(k): g for k, g in frame.groupby(frame["image"].astype(str), sort=False, observed=True)}
    for image in images:
        sub = by_image.get(image, frame.iloc[0:0])
        grids = {k: [[None] * len(cats) for _ in cats] for k in ("score", "log_ratio", "p", "observed", "expected")}
        for row in sub.itertuples(index=False):
            i, j = at[str(row.phenotype)], at[str(row.neighbour_phenotype)]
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
                          # Images where chance expected the pair and none was seen: SCIMAP Pro
                          # writes those rows (observed 0) since WP25.
                          "absent": int(sum(1 for v in obs if v == 0)),
                          "floored": bool(e is not None and e < headlines.COUNT_FLOOR)})
    across = _across_images(path, f"{label}_across", pairs, symmetric, work)
    floor = {**headlines.KIND_FLOOR, **(floor or {})}
    kinds = _kind_sizes(path, str(params.get("phenotype") or source or ""),
                        str(params.get("imageId") or (work or {}).get("image_column") or "imageid"),
                        images, floor)
    pieces = params.get("imageId") not in (None, (work or {}).get("image_column") or "imageid")
    made = headlines.interaction(pairs, n_images=len(images), symmetric=symmetric, hand=_hand(work),
                                 across=across, kinds=kinds, floor=floor,
                                 column=str(params.get("phenotype") or source or "") or None,
                                 pieces=pieces, model=headlines.chance_model(params))
    perms = params.get("nPerms", params.get("permutation", "?"))
    return {**made, "categories": cats, "images": images, "matrices": per, "statistic": "log_ratio",
            "aggregate": INTERACTION_AGGREGATE,
            "pairs": pairs, "pieces": pieces, "symmetric": symmetric, "count_floor": headlines.COUNT_FLOOR,
            "kinds": kinds, "kind_floor": floor,
            "null_model": f"Labels shuffled over the whole image, positions kept ({perms} label permutations per image)",
            "experimental_unit": interaction_unit(params, across)}


#: How the interaction matrix summarises its images, in the subtitle and on the
#: colour bar alike: SCIMAP Pro's `pl.spatialCooccurrence(value="logRatio")`
#: takes the median of the stored per-image log ratios (INTERPRETATION-R5-11).
INTERACTION_AGGREGATE = "median"


def interaction_unit(params, across) -> dict:
    """The interaction run's unit: the cross-image test's replicate and n when
    the step ran one, the neighbor-pair count kept as the descriptive n
    (POWER-USER-R5-01). Without the test, the pairs describe."""
    edges = {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")}
    if not across or not across.get("column"):
        return edges
    return {"unit": across["column"], "nReplicates": int(across.get("n") or 0), "descriptive": edges}


def _kind_sizes(path, column, image_column, images, floor) -> dict:
    """`{kind: {cells, large}}`: each kind's cells over the images read, and
    whether it reaches the headline floor in a typical image (the median over
    images of its count and of its percent of the image's cells)."""
    import pandas as pd

    try:
        labels = obs_column(path, column)
        where = obs_column(path, image_column)
    except (KeyError, OSError):
        return {}
    frame = pd.DataFrame({"kind": np.asarray(labels).astype(str), "image": np.asarray(where).astype(str)})
    frame = frame[frame["image"].isin([str(i) for i in images])] if images else frame
    if not len(frame):
        return {}
    table = pd.crosstab(frame["kind"], frame["image"])
    share = table / table.sum(axis=0).replace(0, 1) * 100.0
    out = {}
    for kind in table.index:
        if kind in ("nan", "None", ""):
            continue
        out[str(kind)] = {"cells": int(table.loc[kind].sum()),
                          "large": bool(float(np.median(table.loc[kind])) >= float(floor["cells"])
                                        and float(np.median(share.loc[kind])) >= float(floor["share"]))}
    return out


def _across_images(path, key, pairs, symmetric, work=None) -> dict | None:
    """Each pair's per-image log ratio tested against 0 across the replicates
    (SCIMAP Pro `tl.summarizeSamples`, signed-rank): `{n, unit, min_p,
    can_reach_alpha, adjusted_over}`, and `p`, `p_adjusted` and `n` set on
    each pair it tested. None when the step made no such test."""
    try:
        table = _uns_frame(path, key)
    except KeyError:
        return None
    params = _uns_dict(path, f"{key}_params")
    rows = {}
    for name, row in table.iterrows():
        a, _, b = str(name).partition("::")
        rows[(a, b)] = row
    tested = []
    for pair in pairs:
        row = rows.get((pair["from"], pair["to"]))
        if row is None and symmetric:
            row = rows.get((pair["to"], pair["from"]))
        if row is None or str(row.get("test", "")) == "insufficient":
            continue
        pair.update(p=_p_cell(row.get("pval")), p_adjusted=_p_cell(row.get("pval_adj")),
                    n_replicates=int(row.get("n") or 0))
        tested.append(pair)
    n = int(params.get("nReplicates") or params.get("nSamples") or (max((p["n_replicates"] for p in tested),
                                                                        default=0)))
    min_p = _num(params.get("minP"), 4)
    from plexora.plugins.scimap.server import lexicon

    column = str(params.get("unitOfReplication") or params.get("sampleBy") or "")
    unit = column
    if not unit or unit == (work or {}).get("image_column", "imageid"):
        unit = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
    return {"n": n, "unit": unit, "column": column or None,
            "min_p": min_p, "can_reach_alpha": bool(params.get("canReachAlpha")),
            "n_tested": len(tested), "test": "signed-rank, each pair's log ratio against 0"}


def interaction_evidence(path, label, across=None) -> dict:
    """What each cell of the interaction matrix rests on, for its hover: `{(from, to): (p, n)}`.

    With the step's test across images (`across`, the `tl.summarizeSamples` key): its adjusted p and the
    replicates it counted. One image: that image's own adjusted p (`sp.spatialCooccurrence`'s `pval_adj`).
    Otherwise: no p, and the images that have the pair. A pair is stored once on a radius graph (A-B is
    B-A), so each is also set under its mirror where that is not stored."""
    frame = _uns_frame(path, label)
    out = {}
    if hasattr(frame, "columns") and {"phenotype", "neighbour_phenotype", "image"} <= set(frame.columns):
        images = frame["image"].astype(str)
        single = images.nunique() == 1
        pairs = frame.assign(_a=frame["phenotype"].astype(str), _b=frame["neighbour_phenotype"].astype(str),
                             _i=images)
        for (a, b), sub in pairs.groupby(["_a", "_b"], sort=False):
            p = None
            if single and "pval_adj" in sub.columns:
                p = _num(sub["pval_adj"].astype(float).iloc[0], 12)
            out[(a, b)] = (p, int(sub["_i"].nunique()))
    if across:
        try:
            table = _uns_frame(path, across)
        except KeyError:
            table = None
        found = {}
        if table is not None and hasattr(table, "iterrows"):
            for name, row in table.iterrows():
                a, _, b = str(name).partition("::")
                tested = str(row.get("test", "")) != "insufficient"
                found[(a, b)] = (_num(row.get("pval_adj"), 12) if tested else None, int(row.get("n") or 0))
        for (a, b), value in found.items():
            out[(a, b)] = value
            if (b, a) not in found:
                out[(b, a)] = value
    for (a, b), value in list(out.items()):
        out.setdefault((b, a), value)
    return out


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
    out["composition"] = {"kinds": kinds, "fractions": np.round(table.to_numpy(float), 4).tolist(), "column": source}
    # WP32 (BIOLOGIST-13, BEGINNER-R5-09): SCIMAP Pro's sp.domainEnrichment, when the run made it.
    params = _uns_dict(path, f"{label}_enrichment_params")
    if params:
        found = params.get("nearDuplicates")
        # SCIMAP Pro stores the sets as {"0": [...], "1": [...]}.
        sets = [found[k] for k in sorted(found, key=int)] if isinstance(found, dict) else (
            found if found is not None else ())
        out["near_duplicates"] = [[str(m) for m in members] for members in sets]
        out["enrichment"] = {"threshold": params.get("threshold"), "reference": params.get("reference")}
        niches = _niches(path, label, params, out["groups"], source)
        if niches:
            from plexora.plugins.scimap.server import lexicon

            # The page's word for the unit ("image", or a spot array's own word).
            sample = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
            from plexora.plugins.scimap.server import headlines

            niches["word"], niches["words"] = headlines._replicate_word(niches["replicate"], sample)  # noqa: SLF001
            out["niches"] = niches
    return out


#: A neighborhood found in at least this share of images is "in most images"; under FEW_IMAGES, "in few".
MOST_IMAGES, FEW_IMAGES = 0.75, 0.5
#: A neighborhood with at least this share of its cells from one image or patient is that one's, not the tissue's,
#: asked only where ONE_MIN of them are counted (of two images, one always holds half).
ONE_SHARE, ONE_MIN = 0.5, 5
#: Defining types shown per neighborhood at most.
NICHE_TYPES = 3


def niche_name(suggested, source=None) -> str:
    """SCIMAP Pro's suggested neighborhood name made readable: a cell type that is only a number is named with its
    column and the neighborhood after it ("0 (1)" -> "Cluster 0-rich (1)"); a named type is kept ("Tumor (2)")."""
    from plexora.plugins.scimap.server import headlines

    text = str(suggested)
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)((?:\s*\(\d+\))?)", text.strip())
    if not m or not source:
        return text
    name = headlines.feature_name(m.group(1), source)
    return f"{name[:1].upper()}{name[1:]}-rich{(' ' + m.group(2).strip()) if m.group(2) else ''}"


def _niches(path, label, params, groups, source=None) -> dict | None:
    """Each neighborhood across images, from SCIMAP Pro's `sp.domainEnrichment(imageId=)`: its suggested
    name, its defining types with the median per-image ratio and "enriched in k of n images", the images it is present in, and which one holds the most of its cells. The
    image is the unit throughout, or the patient when the run counted each (`replicateBy`); no cell-level test
    is read, since the neighborhoods were built from these very mixes. None when the run
    made no such tables (an older SCIMAP Pro)."""
    import pandas as pd

    try:
        domains = pd.DataFrame(_uns_frame(path, f"{label}_enrichment_domains"))
        reproducible = pd.DataFrame(_uns_frame(path, f"{label}_enrichment_reproducible"))
        shares = pd.DataFrame(_uns_frame(path, f"{label}_enrichment_shares"))
    except KeyError:
        return None
    domains.index = domains.index.astype(str)
    shares.index = shares.index.astype(str)
    shares.columns = [str(c) for c in shares.columns]
    reproducible = reproducible.assign(domain=reproducible["domain"].astype(str),
                                       phenotype=reproducible["phenotype"].astype(str))
    by_pair = {(r["domain"], r["phenotype"]): r for r in reproducible.to_dict("records")}
    n_images = int(params.get("nImages") or (domains["nImages"].max() if "nImages" in domains else 0) or 0)
    # Counted by patient: a newer SCIMAP Pro's own columns. An older one has the image columns alone.
    by_unit = "nReplicates" in domains
    n_units = int(domains["nReplicates"].max() or 0) if by_unit else n_images
    min_test = int(params.get("minTestImages") or 6)
    rows = []
    for g in groups:
        gid = str(g["id"])
        if gid not in domains.index:
            continue
        d = domains.loc[gid]
        types = []
        for kind in [t.strip() for t in str(d.get("definingTypes") or "").split(",") if t.strip()][:NICHE_TYPES]:
            r = by_pair.get((gid, kind)) or {}
            median = _num(r.get("medianLog2Ratio"), 3)
            pooled = _num(r.get("pooledLog2Ratio"), 3)
            ratio = median if median is not None else pooled
            types.append({"kind": kind, "log2": ratio, "fold": None if ratio is None else round(2 ** ratio, 2),
                          "share": _num(shares.loc[gid, kind] if kind in shares.columns and gid in shares.index
                                        else None, 4),
                          "k": int(r.get("nEnriched") or 0),
                          "n": int(r.get("nReplicates" if by_unit else "nImages") or 0),
                          # No p: the neighborhoods were made from these cell types, so a test of whether they
                          # hold more of them is circular. How many images agree is a count, and is shown.
                          "pooled": median is None})
        rows.append({"id": gid, "name": niche_name(d.get("suggestedName") or gid, source),
                     "cells": int(d.get("nCells") or 0),
                     "share": _num(d.get("share"), 4),
                     "present": int(d.get("replicatesPresent" if by_unit else "imagesPresent") or 0),
                     "counted": int(d.get("replicatesCounted" if by_unit else "imagesCounted") or 0),
                     "n_images": n_units, "types": types,
                     "top": {"name": str(d.get("topReplicate")), "share": _num(d.get("topShare"), 3)}
                     if by_unit and str(d.get("topReplicate") or "") else None,
                     "near": [s.strip() for s in str(d.get("nearDuplicates") or "").split(",") if s.strip()]})
    if not rows:
        return None
    # Whether a defining type comes back image after image is a count (`k` of `n`), read from `min_test` images on.
    testable = n_units >= min_test
    reason = "One image: whether a neighborhood recurs cannot be seen." if n_images < 2 else None
    return {"rows": rows, "n_images": n_units, "replicate": str(params.get("replicateBy") or "") or None,
            "testable": testable, "no_test": reason,
            "min_cells": int(params.get("minCells") or 0), "presence": _num(params.get("presenceShare"), 3),
            "can_reach_alpha": bool(params.get("canReachAlpha")), "min_p": _num(params.get("minP"), 4),
            "unit": str(params.get("unitOfReplication") or "") or None}


def stability_calls(found) -> dict:
    """Each checked cluster or neighborhood's call from a stability check, by name: `held`, `between`, `loose`,
    or `partly` (re-found, but between the cut-offs). One both loose and between is said loose (not re-found).
    Empty before a check ran, or when it named none (an older SCIMAP Pro)."""
    found = found if isinstance(found, dict) else {}
    per = {name: call for call in ("held", "between", "loose") for name in found.get(call) or ()}
    return {str(c.get("name")): per.get(str(c.get("name"))) or "partly" for c in found.get("clusters") or ()}


def cluster_stable(names, found) -> tuple[list, bool]:
    """Clustering's suggested names (`names` records) with each cluster's stability call (`stable`: the call, the
    share of its sampled cells a reseed keeps together, and the share closer to another cluster), the words the
    neighborhoods table uses. `(rows, checked)`; rows unchanged when no check named a cluster. A cluster the
    check's sample did not reach has no call (None)."""
    calls = stability_calls(found)
    if not calls or not names:
        return list(names or []), False
    numbers = {str(c.get("name")): c for c in (found or {}).get("clusters") or ()}
    out = []
    for row in names:
        key = str(row.get("cluster"))
        c = numbers.get(key) or {}
        out.append({**row, "stable": {"call": calls.get(key), "stability": c.get("stability"),
                                      "between": c.get("between")} if key in calls else None})
    return out, True


def niche_calls(niches, stability=None) -> dict | None:
    """`niches` with each neighborhood's stability call (`held`, `loose`, `between` from the stability check,
    `partly` between its cut-offs, None before it ran) and a verdict word only where the signals agree: "Holds up" when it is stable, in
    most images (two images or more) and, with enough images, its top defining type is above its share of the image
    in most of them (a count: the types define the neighborhood, so no p is read); "Doubtful" when a reseed does not re-find it, it sits between
    others, it is in few images, or half its cells come from one. Otherwise no verdict. No composite score: the
    signals stay side by side."""
    if not isinstance(niches, dict) or not niches.get("rows"):
        return niches
    found = stability if isinstance(stability, dict) else {}
    calls = stability_calls(found)
    checked = bool(calls)
    rows = []
    for row in niches["rows"]:
        row = dict(row)
        call = calls.get(row["id"])
        n = int(row.get("n_images") or 0)
        share = (row.get("present") or 0) / n if n else 0.0
        top = (row.get("types") or [None])[0]
        reproduces = True
        if niches.get("testable"):
            reproduces = bool(top and top.get("n") and (top.get("k") or 0) / top["n"] >= MOST_IMAGES
                              and (top.get("log2") or 0) > 0)
        few = n >= 2 and share < FEW_IMAGES
        one = n >= ONE_MIN and ((row.get("top") or {}).get("share") or 0) >= ONE_SHARE
        verdict = None
        if call in ("loose", "between") or few or one:
            verdict = "Doubtful"
        elif call == "held" and n >= 2 and share >= MOST_IMAGES and reproduces:
            verdict = "Holds up"
        row.update(stability=call, verdict=verdict, few_images=few, mostly_one=one)
        rows.append(row)
    # `ran`: a check is kept, even one that failed or (an older SCIMAP Pro) named no neighborhood; the page
    # offers the check only when none is.
    return {**niches, "rows": rows, "checked": checked, "ran": bool(found.get("text"))}


def near_duplicate_clusters(path, label) -> list:
    """The pairs of clusters SCIMAP Pro's tl.groupDistinctness found alike (WP32, BIOLOGIST-R5-06):
    `[{groups: [a, b], left_out, r, same_without}]`, the closest first. `same_without`: they agree even with
    the left-out feature in."""
    params = _uns_dict(path, f"{label}_distinctness_params")
    if not params:
        return []
    import pandas as pd

    try:
        pairs = _uns_frame(path, f"{label}_distinctness")
    except KeyError:
        return []
    pairs = pd.DataFrame(pairs)
    if pairs.empty or "similar" not in pairs:
        return []
    alike = pairs[pairs["similar"].astype(bool)].sort_values("r", ascending=False)
    threshold = float(params.get("threshold") or 0.95)
    out = []
    for row in alike.to_dict("records"):
        r_all = _num(row.get("rAll"), 3)
        out.append({"groups": natural([str(row["groupA"]), str(row["groupB"])]),
                    "left_out": str(row.get("leftOut") or "") or None, "r": _num(row.get("r"), 3),
                    "same_without": r_all is not None and r_all >= threshold})
    return out


#: The tiers `tl.nameClusters` gives a suggestion, surest first.
NAME_TIERS = ("high", "likely", "low", "unknown", "mixed", "artifact")


def _plain(value):
    """A value read back from `uns` as plain Python: JSON text parsed, arrays and frames as lists."""
    import json

    import numpy as np
    import pandas as pd

    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in ("[", "{"):
            try:
                return _plain(json.loads(text))
            except ValueError:
                return value
        return value
    if isinstance(value, pd.DataFrame):
        return [_plain(r) for r in value.to_dict("records")]
    if isinstance(value, np.ndarray):
        return [_plain(v) for v in value.tolist()]
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, np.generic):
        return value.item()
    return value


def _strings(value) -> list:
    value = _plain(value)
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(v) for v in value if v is not None and str(v).strip()] if isinstance(value, list) else [str(value)]


def _name_record(raw) -> dict | None:
    """One cluster of `tl.nameClusters`' contract, checked and trimmed for the page."""
    raw = _plain(raw)
    if not isinstance(raw, dict) or raw.get("cluster") is None:
        return None
    candidates = []
    for c in (_plain(raw.get("candidates")) or [])[:3]:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        against = []
        for a in _plain(c.get("against")) or []:
            if isinstance(a, dict) and a.get("marker"):
                against.append({"marker": str(a["marker"]), "spill": bool(a.get("spill")),
                                "why": str(a.get("why") or "")})
            elif isinstance(a, str) and a.strip():
                against.append({"marker": a, "spill": False, "why": ""})
        candidates.append({"name": str(c["name"]), "type": str(c.get("type") or c["name"]),
                           "confidence": _num(c.get("confidence"), 2) or 0.0,
                           "support": _strings(c.get("support")), "against": against,
                           "missing": _strings(c.get("missing"))})
    images = _plain(raw.get("images"))
    sibling = _plain(raw.get("sibling"))
    tier = str(raw.get("tier") or "unknown").lower()
    other = _num(raw.get("other"), 2)
    if other is None and candidates:
        other = round(max(0.0, 1.0 - sum(c["confidence"] for c in candidates)), 2)
    name = str(raw.get("name") or "").strip()
    return {"cluster": str(raw["cluster"]), "nCells": int(_num(raw.get("nCells"), 0) or 0),
            "name": name or "Unknown", "tier": tier if tier in NAME_TIERS else "unknown",
            "type": None if raw.get("type") in (None, "") else str(raw.get("type")),
            "clId": None if raw.get("clId") in (None, "") else str(raw.get("clId")),
            "candidates": candidates, "other": other,
            "images": ({"agree": int(_num(images.get("agree"), 0) or 0), "of": int(_num(images.get("of"), 0) or 0)}
                       if isinstance(images, dict) and images.get("of") else None),
            "sibling": ({"group": str(sibling.get("group") or ""), "name": str(sibling.get("name") or ""),
                         "by": str(sibling.get("by") or "")}
                        if isinstance(sibling, dict) and (sibling.get("name") or sibling.get("group")) else None),
            "notes": _strings(raw.get("notes"))[:4]}


#: The notes the hover's one line says first (tl.nameClusters' words): a cell state, spillover, a mixture, images
#: that disagree, an artifact. Otherwise the first note.
LEAD_NOTES = ("cell state", "spill", "two populations", "named differently", "artifact", "autofluorescence",
              "doublet")


#: Tiers that name no type: only there may a note call the cluster a cell state.
NO_TYPE_TIERS = ("unknown", "mixed", "artifact")
#: How many supporting markers the hover lists under the top candidate.
HOVER_MARKERS = 3


def lead_note(notes, tier=None) -> str | None:
    """The one note the hover table shows (`LEAD_NOTES` first), or None. Beside a named type it never says "a cell
    state, not a type" (an older SCIMAP Pro wrote it whatever the cluster was named)."""
    notes = [str(n) for n in notes or () if str(n).strip()]
    if tier is not None and str(tier).lower() not in NO_TYPE_TIERS:
        notes = [n for n in notes if "a cell state, not a type" not in n.lower()]
    for word in LEAD_NOTES:
        found = next((n for n in notes if word in n.lower()), None)
        if found:
            return found
    return notes[0] if notes else None


def cluster_names(path, label) -> list:
    """Clustering's suggested names (`tl.nameClusters`, kept at `uns["<label>_names"]`): one record per cluster in
    the contract's words, in the clusters' natural order. Empty when the run made none (an older SCIMAP Pro)."""
    from plexora.plugins.scimap.server import tools

    try:
        found = _plain(_uns_frame(path, tools.names_label(label)))
    except KeyError:
        return []
    rows = found.get("clusters") if isinstance(found, dict) else found
    rows = _plain(rows)
    if isinstance(rows, dict):
        # Keyed by cluster ({"0": {...}}), or columns of a table ({"cluster": [...], "name": [...]}).
        if rows and all(isinstance(v, list) for v in rows.values()) and "cluster" in rows:
            keys = list(rows)
            rows = [dict(zip(keys, values)) for values in zip(*(rows[k] for k in keys))]
        else:
            rows = [{"cluster": k, **v} if isinstance(v, dict) and "cluster" not in v else v
                    for k, v in rows.items()]
    out = [r for r in (_name_record(r) for r in rows or []) if r]
    order = {c: i for i, c in enumerate(natural([r["cluster"] for r in out]))}
    return sorted(out, key=lambda r: order[r["cluster"]])


def _p_cell(value):
    """A p as a table keeps it: four decimals, and one under 0.0001 still under it (never 0.0001 or 0), so the table,
    the step's line, its plot and the Research page all say `< 0.0001` of it (`headlines.p_text`)."""
    v = _num(value, 12)
    return v if v is None else round(v, 4) if v >= 0.0001 else min(float(f"{v:.2g}"), 9.9e-05) if v > 0 else 0.0


def _num(value, digits=3):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else round(v, digits)


def _markers_across(path, eff) -> dict | None:
    """Find markers' test across samples (`tools._markers_across`): `{unit, n, min_p, can_reach_alpha, rows}`, a row
    per group and feature as SCIMAP Pro keys them, with in how many samples the group was compared, in how many the
    feature was higher in it, the median AUROC and the adjusted p. None when the step made no such test."""
    import pandas as pd

    step = next((s for s in (eff or {}).get("after") or () if s.get("key") == "tl.summarizeSamples"), None)
    if not step:
        return None
    try:
        test, params = _uns_frame(path, step["label"]), _uns_dict(path, f"{step['label']}_params")
        held = _samples_frame(path, step["label"]).drop(columns="nCells", errors="ignore").astype(float)
    except KeyError:
        return None  # no group had cells enough in any image: the step said so
    if "feature" in test.columns:
        test = test.set_index("feature")
    test.index = test.index.astype(str)
    held.columns = held.columns.astype(str)
    rows = pd.DataFrame({"scored": held.notna().sum(), "higher": (held > 0.5).sum(), "median": held.median()})
    rows["padj"] = pd.to_numeric(test["pval_adj"], errors="coerce").reindex(rows.index)
    return {"unit": str(((eff or {}).get("inputs") or {}).get("replicate") or ""), "n": len(held),
            "min_p": _finite_num(params.get("minP")), "can_reach_alpha": bool(params.get("canReachAlpha")),
            "n_tested": int(rows["padj"].notna().sum()), "rows": rows}


def markers_key(group, feature) -> str:
    """The column a group's feature has in the ranking's per-sample table: `8::EPCAM`."""
    return f"{group}{resultpairs.SEPARATOR}{str(feature).replace('/', '|')}"


#: A step's leading marker, by file: `(path, label, mtime) -> (group, feature)`.
_MARKERS_TOP = {}


def markers_top(path, label, work) -> tuple | None:
    """`(group, feature)`: the first group with a marker and its top one, what the views of one gene open on."""
    from plexora.plugins.scimap.server import topmarkers

    if not path or not label:
        return None
    key = (str(path), label, os.path.getmtime(path))
    if key not in _MARKERS_TOP:
        frame = _uns_frame(path, label)
        tops = topmarkers.leaders(frame, work)
        _MARKERS_TOP.clear()
        _MARKERS_TOP[key] = next(((g, tops[g]) for g in natural(sorted(tops))), None)
    return _MARKERS_TOP[key]


def markers_summary(path, label, source, work, top=5, method=None, eff=None):
    """Find markers: each group's top markers by AUROC (the chance a cell of
    the group is higher than one of the rest), and the full table. logFC is
    shown, never ranked on (COMPUTATIONAL-R4-08). A SCIMAP Pro without AUROC
    ranks by its score, as before."""
    from plexora.plugins.scimap.server import headlines

    from plexora.plugins.scimap.server import topmarkers

    frame = _uns_frame(path, label)
    frame = frame.assign(group=frame["group"].astype(str), feature=frame["feature"].astype(str))
    groups = natural(sorted(set(frame["group"])))
    by = "auroc" if "auroc" in frame.columns and frame["auroc"].notna().any() else "score"
    # The one rule (WP30, INTERPRETATION-R5-13): never a stain or a control probe, a positive effect, and
    # a feature most of the group does not express never leads it.
    drop = topmarkers.excluded(set(frame["feature"]), work)
    share = "pctGroup" if "pctGroup" in frame.columns else None
    tops, rows, scores, best = {}, [], {}, {}
    across = _markers_across(path, eff)
    tested = across["rows"] if across else None
    scored, holds = {}, {}
    for g in groups:
        sub = frame[frame["group"] == g].sort_values(by, ascending=False, na_position="last")
        floor = 0.5 if by == "auroc" else 0.0
        kept = sub[~sub["feature"].isin(drop)]
        if share:
            kept = kept[kept[share].fillna(0.0).astype(float) >= topmarkers.PREVALENCE]
        tops[g] = [f for f, sc in zip(kept["feature"], kept[by]) if _num(sc) is not None and float(sc) > floor][:top]
        if by == "auroc" and len(kept):
            best[g] = _num(kept["auroc"].max(), 3)
        seen = None
        if across:
            seen = tested.reindex([markers_key(g, f) for f in sub["feature"]]).set_axis(sub["feature"])
            scored[g] = int(seen["scored"].max()) if seen["scored"].notna().any() else 0
            lead = seen.loc[[f for f in kept["feature"]]]
            holds[g] = [str(f) for f in lead.index[(lead["padj"] < headlines.ALPHA) & (lead["median"] > 0.5)]]
            seen = [[_num(v, 4) for v in r] for r in seen[["higher", "scored", "median", "padj"]].to_numpy()]
        for rank, row in enumerate(sub.itertuples(index=False), start=1):
            scores[(g, row.feature)] = _num(getattr(row, by), 2)
            rows.append([g, rank, row.feature, _num(getattr(row, "auroc", None), 3), _num(row.score, 2),
                         _num(getattr(row, "logFC", None), 2),
                         _num(100 * float(getattr(row, "pctGroup", float("nan"))), 1),
                         _num(100 * float(getattr(row, "pctDifference", float("nan"))), 1),
                         *(seen[rank - 1] if seen else ())])
    words = _words(work)
    weak = [g for g in groups if best.get(g) is not None and best[g] < WEAK_AUROC]
    shared = shared_leader(tops)
    made = headlines.markers(tops, scores, len(groups), source, measure="AUROC" if by == "auroc" else "score",
                             hand=_hand(work), weak=weak, shared=shared, word=words.get("feature") or "marker",
                             method={"wilcoxon": "Wilcoxon"}.get(str(method), "t-test"),
                             across={**{k: v for k, v in across.items() if k != "rows"}, "scored": scored,
                                     "holds": {g: len(v) for g, v in holds.items()}} if across else None,
                             sample_word=words.get("sample") or "image")
    columns = [{"key": "group", "label": "Group"}, {"key": "rank", "label": "Rank", "num": True},
               {"key": "marker", "label": "Marker"},
               {"key": "auroc", "label": "AUROC", "num": True},
               {"key": "score", "label": "Score", "num": True},
               {"key": "fc", "label": "log fold change", "num": True},
               {"key": "pct", "label": "% of group", "num": True},
               {"key": "pctdiff", "label": "% difference", "num": True}]
    if across:
        many = headlines._replicate_word(across["unit"], words.get("sample") or "image")[1]  # noqa: SLF001
        columns += [{"key": "higher", "label": f"{many.capitalize()} higher", "num": True},
                    {"key": "scored", "label": f"{many.capitalize()} compared", "num": True},
                    {"key": "median", "label": "Median AUROC", "num": True},
                    {"key": "padj", "label": "Adjusted p", "num": True}]
        made["contract"]["across"]["many"] = many
    columns, rows = _drop_constant(columns, rows, keep=3)
    out = {**made, "tops": tops, "column": source, "ranked_by": by, "table": {"columns": columns, "rows": rows},
           # The page's Top markers view applies the same rule as `tops`: never these (stains, control probes),
           # a group's top only from `prevalence` of its cells up.
           "hidden": sorted(drop), "prevalence": topmarkers.PREVALENCE if share else None}
    if weak:
        out["weak"] = weak
    if shared:
        out["shared_leader"] = shared
    return out


#: A group whose best AUROC is under this has no feature that sets it apart (BEGINNER-R5-13).
WEAK_AUROC = 0.6
#: One feature leading more groups than this is a technical feature or one population split (BIOLOGIST-R5-06).
SHARED_LEADS = 3


def shared_leader(tops) -> dict | None:
    """`{feature, groups}` when one feature is the top of more than `SHARED_LEADS` groups, else None."""
    led = {}
    for g, found in tops.items():
        if found:
            led.setdefault(found[0], []).append(g)
    feature, groups = max(led.items(), key=lambda kv: len(kv[1]), default=(None, []))
    if len(groups) <= SHARED_LEADS:
        return None
    return {"feature": feature, "groups": groups}


def _words(work):
    from plexora.plugins.scimap.server import lexicon

    return lexicon.words((work or {}).get("data_mode"))



def _drop_constant(columns, rows, keep=0):
    """A number column with one value on every row says nothing (PR-5: "% of group" read 100.0 on every
    imaging row): left out. The first `keep` columns always stay."""
    if len(rows) < 2:
        return columns, rows
    drop = {i for i in range(keep, len(columns))
            if len({json.dumps(row[i]) for row in rows if i < len(row)}) <= 1}
    if not drop:
        return columns, rows
    return ([c for i, c in enumerate(columns) if i not in drop],
            [[v for i, v in enumerate(row) if i not in drop] for row in rows])


def _reason_word(reason) -> str:
    """A reason as a column heading: its first letter raised, the rest as written ("faint nucleus")."""
    text = str(reason)
    return text[:1].upper() + text[1:]


def _quality_checks_note(eff, images=None) -> str:
    """What Check quality's other checks did, in a sentence: which images had
    Plexora QC to bring back, what the size, stain and (spatial RNA) transcript
    checks read, and which images failed as a whole."""
    checks = (eff or {}).get("checks") or {}
    if checks.get("missing"):
        return f" {checks['missing']}"
    parts = []
    if "image" in checks:
        n = len(checks["image"])
        parts.append(f"Plexora's image QC for {n} image" + ("" if n == 1 else "s") if n
                     else "no image QC in Plexora yet (run QC in the viewer to add it)")
    measured = [w for w in ("size" if checks.get("size") else None,
                            f"{checks['dna']} stain" if checks.get("dna") else None,
                            "transcript count" if checks.get("transcripts") else None,
                            "control-probe share" if checks.get("controls") else None) if w]
    if measured and checks.get("per_image"):
        parts.append(" and ".join(measured) + f", each against its own image ({checks.get('mads', 5.0):g} MADs "
                     "from the image's median)")
    elif measured:
        parts.append(f"the extreme {checks.get('tail', 1.0):g}% of " + " and ".join(measured)
                     + " (flagged by definition)")
    elif "tail" in checks or checks.get("per_image"):
        parts.append("no area column or nuclear stain to check size and stain")
    if (checks.get("cycles") or {}).get("column"):
        parts.append(f"cycles from {checks['cycles'].get('said') or 'the channel names'}")
    if checks.get("artifacts"):
        parts.append("cells bright across the panel, for folds and artifacts")
    if checks.get("no_stain") and not checks.get("dna"):
        parts.append(f"no faint-nucleus check: {checks['no_stain']}")
    if checks.get("cycle_note"):
        parts.append(str(checks["cycle_note"]).rstrip(".")[:1].lower() + str(checks["cycle_note"]).rstrip(".")[1:])
    out = f" Also read: {'; '.join(parts)}." if parts else ""
    images = images or {}
    if images.get("failed"):
        out += " " + images["text"]
    elif images.get("text"):
        out += " " + images["text"]
    return out


def _skipped_checks(eff) -> list:
    """The checks Check quality could not make, for its headline (PR-2-3): what the notes' "Also read" leaves out
    stays said where it is seen."""
    checks = (eff or {}).get("checks") or {}
    if checks.get("missing"):
        return [str(checks["missing"]).strip()]
    out = []
    measured = any(checks.get(k) for k in ("size", "dna", "transcripts", "controls"))
    if not measured and ("tail" in checks or checks.get("per_image")):
        out.append("Size and stain not checked: no area column or nuclear stain.")
    if checks.get("no_stain") and not checks.get("dna"):
        out.append(f"No faint-nucleus check: {checks['no_stain']}" + ("" if str(checks["no_stain"]).endswith(".")
                                                                       else "."))
    if checks.get("artifact_note"):
        out.append(str(checks["artifact_note"]))
    if checks.get("pieces_skipped"):
        out.append(str(checks["pieces_skipped"]))
    if checks.get("cycle_problem"):
        out.append(str(checks["cycle_problem"]))
    return out


def _image_check(path, eff) -> dict:
    """The whole-image check's verdict (COMPUTATIONAL-R4-13): `{failed: [..],
    rows, text, pooled}` from `pp.filterCells`' per-image table."""
    checks = (eff or {}).get("checks") or {}
    out = {}
    pooled = 0
    for key in ("size", "small", "large", "dna", "transcripts"):
        params = _uns_dict(path, f"{eff.get('label')}_{key}_params")
        if params:
            pooled = max(pooled, int(params.get("nPooled") or 0))
    if pooled:
        from plexora.plugins.scimap.server.tools import MIN_IMAGE_CELLS

        out["pooled"] = pooled
        out["text"] = (f"{pooled} image{'' if pooled == 1 else 's'} with fewer than {MIN_IMAGE_CELLS} cells "
                       "were judged together.")
    column = checks.get("images")
    if not column:
        n = int(checks.get("n_images") or 0)
        if checks.get("per_image") and 0 < n < 3:
            out["text"] = (out.get("text", "") + " Whole images were not compared: that needs 3 images "
                           "or more.").strip()
        return out
    try:
        table = _uns_frame(path, f"{column}_groups")
    except KeyError:
        return out
    if not len(table):
        return out
    failed = []
    for group, rows in table.groupby("group", sort=False):
        bad = rows[rows["groupFail"].astype(bool)]
        if not len(bad):
            continue
        what = []
        for _, row in bad.iterrows():
            others = table[(table["name"] == row["name"]) & ~table["pooled"].astype(bool)
                           & (table["group"] != group)]["median"]
            ref = float(np.median(others)) if len(others) else float("nan")
            ratio = float(row["median"]) / ref if ref and np.isfinite(ref) and ref != 0 else float("nan")
            word = "transcripts" if row["name"] == "total_counts" else str(row["name"])
            what.append(f"{word} median {_num(ratio, 2)}x the other images'" if np.isfinite(ratio)
                        else f"{word} median far from the other images'")
        failed.append({"image": str(group), "why": what})
    out["failed"] = failed
    if failed:
        names = "; ".join(f"{f['image']} ({', '.join(f['why'])})" for f in failed[:4])
        more = f" and {len(failed) - 4} more" if len(failed) > 4 else ""
        whole = (f"Flagged as a whole: {names}{more}. A whole image this different is usually staining, "
                 "focus or a different tissue; look at it before leaving it out.")
        out["text"] = (whole + " " + out.get("text", "")).strip()
    else:
        out["text"] = ("No image stands out from the others as a whole. " + out.get("text", "")).strip()
    return out


def flags_by_type(path, label, types):
    """SCIMAP Pro's count of each flag value (`keep` and every reason) per cell
    type, as `{type: {value: n}}`, or None when it cannot be read."""
    if not types or types == label:
        return None
    try:
        table = scimappro_data("barplot", path, xAxis=types, yAxis=label, method="absolute")
    except Exception:  # noqa: BLE001 -- a column that cannot be read gives no per-type report
        return None
    table.columns = [str(c) for c in table.columns]
    table.index = [str(i) for i in table.index]
    return {name: {col: int(table.loc[name, col]) for col in table.columns} for name in table.index}


def _flagged_by_type(path, label, types, work, keep=()) -> dict | None:
    """Flagged share per cell type (COMPUTATIONAL-R2-01): a check that removes
    one type more than the rest changes composition before any analysis.
    `keep`: reasons whose cells stay (BIOLOGIST-R5-04). Data with no cell
    labels is read per image (`notebooks._types_column`), titled "Image"."""
    counts = flags_by_type(path, label, types)
    image = (work or {}).get("image_column") or "imageid"
    title = "Image" if types and types == image else None
    return by_type_report(counts, types, keep, title=title) if counts is not None else None


def by_type_report(counts, types, keep=(), title=None) -> dict | None:
    """The per-type report from SCIMAP Pro's counts (`flags_by_type`): the share
    each type would lose when the cells flagged for a reason not in `keep`
    are left out. `text` (the headline's sentence) and `warn` (the leave-out
    panel's: "Leaving these out removes 16.3% of T cell and 6.4% of
    Epithelial") speak only when one type loses at least twice the average."""
    import pandas as pd

    if not counts:
        return None
    table = pd.DataFrame.from_dict(counts, orient="index").fillna(0)
    kept_cols = [c for c in table.columns if c == "keep" or c in set(keep or ())]
    kept = table[kept_cols].sum(axis=1) if kept_cols else 0
    n = table.sum(axis=1)
    flagged = n - kept
    total, all_flagged = float(n.sum()), float(flagged.sum())
    if not total or (not all_flagged and not keep):
        return None
    overall = 100.0 * all_flagged / total
    rows = []
    for name in natural(table.index.tolist()):
        pct = 100.0 * float(flagged[name]) / float(n[name]) if n[name] else 0.0
        rows.append({"type": name, "n": int(n[name]), "flagged": int(flagged[name]), "pct": _num(pct, 1)})
    worst = max(rows, key=lambda r: (r["pct"] or 0) if r["n"] >= 20 else -1)
    line = warn = ""
    if worst["n"] >= 20 and (worst["pct"] or 0) >= 2 * overall and (worst["pct"] or 0) - overall >= 1:
        line = (f"Leaving the flagged cells out would remove {worst['pct']:g}% of {worst['type']}, against "
                f"{overall:.1f}% of all cells: the share of {worst['type']} would drop.")
        others = [r for r in rows if r["n"] >= 20 and r is not worst]
        least = min(others, key=lambda r: r["pct"] or 0) if others else None
        warn = f"Leaving these out removes {worst['pct']:g}% of {worst['type']}" + (
            f" and {least['pct'] or 0:g}% of {least['type']}." if least else ".")
    from plexora.plugins.scimap.server import headlines

    return {"column": types, "column_title": title or (headlines.column_title(types) if types else types),
            "by": "image" if title == "Image" else "type",
            "overall": _num(overall, 1), "rows": rows, "text": line, "warn": warn,
            "kept": sorted(set(keep or ()))}


#: The slide effect check's verdicts, by how much they ask of the analysis.
SLIDE_RANK = {"not assessed": 0, "none": 0, "some": 1, "strong": 2}
#: Images named in a line before "and N more".
SLIDE_NAMED = 2


def slide_effect(path, label) -> dict | None:
    """`pp.detectBatchEffect`'s result at `uns[label]`, read back by SCIMAP Pro's own `report`, as the page's
    record (`slide_record`). None when the file holds none."""
    from types import SimpleNamespace

    from plexora.plugins.scimap.server.adapter import scimappro

    try:
        stored = _uns_frame(path, label)
    except KeyError:
        return None
    report = getattr(getattr(scimappro().pp, "detectBatchEffect", None), "report", None)
    if report is None:
        return None
    return slide_record(report(SimpleNamespace(uns={label: stored}), label))


def _rows(frame, key) -> list:
    """A report table as records, its index as the column `key` when the index holds it."""
    if frame is None:
        return []
    if key not in frame.columns:
        frame = frame.reset_index()
        first = frame.columns[0]
        if first != key:
            frame = frame.rename(columns={first: key})
    return [_plain(r) for r in frame.to_dict("records")]


def slide_record(report) -> dict:
    """SCIMAP Pro's report (`pp.detectBatchEffect.report`) as the page reads it: the verdict and recommendation
    as computed, the images and markers involved, each image's row and each marker's, the cluster names split by
    image, and the headline and one short reason line (`slide_headline`, `slide_why`)."""
    summary = report.get("summary") or {}
    params = report.get("params") or {}
    images = []
    for r in _rows(report.get("images"), "image"):
        images.append({"image": str(r.get("image")), "cells": int(r.get("cells") or 0),
                       "judged": bool(r.get("judged")), "shift": _num(r.get("shift"), 2),
                       "direction": _num(r.get("direction"), 2), "markers": str(r.get("topMarkers") or ""),
                       "mixing": _num(r.get("mixing"), 2), "clusters": int(r.get("specificClusters") or 0)})
    markers = []
    for r in _rows(report.get("markers"), "marker"):
        markers.append({"marker": str(r.get("marker")), "spread": _num(r.get("spread"), 2),
                        "shifted": int(r.get("imagesShifted") or 0), "judged": bool(r.get("judged"))})
    flagged = [str(i) for i in summary.get("flaggedImages") or []]
    # The markers involved: first those driving the flagged images' shifts ("CD3 +0.41", SCIMAP Pro's own order),
    # then the other shifted markers by how far their backgrounds spread across images.
    involved = []
    by_image = {r["image"]: r for r in images}
    for image in flagged:
        for part in str((by_image.get(image) or {}).get("markers") or "").split(","):
            name = part.strip().rsplit(" ", 1)[0].strip() if part.strip() else ""
            if name and name not in involved:
                involved.append(name)
    involved += [m["marker"] for m in sorted((m for m in markers if m["shifted"]), key=lambda m: -(m["spread"] or 0))
                 if m["marker"] not in involved]
    mixing = _num(summary.get("mixing"), 2)
    splits = []
    for s in report.get("splits") or []:
        clusters = {str(k): str(v) for k, v in ((s or {}).get("clusters") or {}).items()}
        if (s or {}).get("name") and clusters:
            splits.append({"name": str(s["name"]), "clusters": clusters})
    out = {"verdict": str(report.get("verdict") or "not assessed"),
           "recommendation": str(report.get("recommendation") or "none"),
           "reasons": [str(r) for r in report.get("reasons") or []],
           "n_images": int(summary.get("nImages") or len(images)), "n_judged": int(summary.get("nJudged") or 0),
           "flagged": flagged, "markers": involved, "mixing": mixing,
           "background": bool(summary.get("backgroundJudged")), "splits": splits,
           "specific": int(summary.get("specificClusters") or 0), "nested": bool(summary.get("conditionNested")),
           "group_by": params.get("groupBy") or None, "condition": params.get("condition") or None,
           "images": images, "marker_rows": markers}
    if out["verdict"] not in SLIDE_RANK:
        out["verdict"] = "not assessed"
    out["headline"] = slide_headline(out)
    out["why"] = slide_why(out)
    return out


def slide_not_assessed(why="One image: nothing to compare.") -> dict:
    """The record of a check that was not made (one image)."""
    out = {"verdict": "not assessed", "recommendation": "none", "reasons": [why], "n_images": 1, "n_judged": 0,
           "flagged": [], "markers": [], "mixing": None, "background": False, "splits": [], "specific": 0,
           "nested": False, "group_by": None, "condition": None, "images": [], "marker_rows": []}
    out["headline"] = slide_headline(out)
    out["why"] = why
    return out


def _few(names, most=SLIDE_NAMED) -> str:
    names = [str(n) for n in names]
    if len(names) <= most:
        return " and ".join(names) if len(names) <= 2 else ", ".join(names)
    return ", ".join(names[:most]) + f" and {len(names) - most} more"


def slide_headline(found) -> dict:
    """`{strong, rest}`: "Slide effect: strong" and " in 2 of 4 images (background shifted in CD3, CD45…)"."""
    verdict = found.get("verdict") or "not assessed"
    strong = f"Slide effect: {verdict}"
    if verdict == "not assessed":
        return {"strong": strong, "rest": ""}
    judged = int(found.get("n_judged") or 0)
    if verdict == "none":
        return {"strong": strong, "rest": f" across {judged} images" if judged else ""}
    flagged = found.get("flagged") or []
    rest = f" in {len(flagged)} of {judged} images" if flagged and judged else ""
    markers = found.get("markers") or []
    splits = found.get("splits") or []
    if markers and found.get("background"):
        rest += f" (background shifted in {', '.join(markers[:2])}{'…' if len(markers) > 2 else ''})"
    elif splits:
        rest += f" ({len(splits)} cluster name{'' if len(splits) == 1 else 's'} split by image)"
    return {"strong": strong, "rest": rest}


def slide_why(found) -> str:
    """One short reason line, from the computed numbers; SCIMAP Pro's own sentences go in the fold."""
    verdict = found.get("verdict")
    reasons = found.get("reasons") or []
    mixing = found.get("mixing")
    if verdict == "not assessed":
        return reasons[0] if reasons else "Not assessed."
    images = {r["image"]: r for r in found.get("images") or []}
    flagged = [i for i in found.get("flagged") or [] if i in images]
    parts = []
    if flagged and found.get("background"):
        brighter = [i for i in flagged if (images[i].get("direction") or 0) > 0]
        dimmer = [i for i in flagged if (images[i].get("direction") or 0) <= 0]
        said = [f"brighter in {_few(brighter)}" if brighter else "", f"dimmer in {_few(dimmer)}" if dimmer else ""]
        parts.append("Negative cells read " + ", ".join(s for s in said if s))
    if found.get("splits"):
        parts.append(f"{len(found['splits'])} suggested name{'' if len(found['splits']) == 1 else 's'} split by image")
    elif found.get("specific"):
        n = int(found["specific"])
        parts.append(f"{n} cluster{'' if n == 1 else 's'} mostly from one image")
    if verdict == "none":
        parts.append("Backgrounds agree" if found.get("background") else "No background reading")
    if mixing is not None:
        poor = mixing < 0.75
        if verdict == "none" and poor:
            parts.append(f"the images separate (mixing {mixing:.2f}), consistent with biology")
        else:
            parts.append(f"images mix {'poorly' if poor else 'well'} ({mixing:.2f}, where 1 is fully mixed)")
    text = "; ".join(p for p in parts if p)
    return (text[:1].upper() + text[1:] + ".") if text else (reasons[0] if reasons else "")


def cycle_panel(path, label, work, checks) -> dict | None:
    """What the leave-out's Lost across cycles section reads, from SCIMAP Pro's `pp.cycleRetention` tables
    (`<label>_cycles`): `{column, cycles: [{index, stain, markers, failed}], images: [{image, n, kept}],
    image_column, said, suggest_through, suggest_out, options, keep_share, image_out, warnings}`. None when no
    cycle was checked or the tables are gone."""
    plan = (checks or {}).get("cycles") or {}
    column = plan.get("column")
    if not column:
        return None
    try:
        images = _uns_frame(path, column)
        table = _uns_frame(path, f"{column}_cycles")
        opts = _uns_frame(path, f"{column}_options")
    except KeyError:
        return None
    params = _uns_dict(path, f"{column}_params") or {}
    cycles = [{"index": int(i), "stain": str(r["stain"]),
               "markers": [m for m in str(r["markers"]).split(",") if m] if int(r["nMarkers"]) >= 0 else None,
               "failed": bool(r["failed"])} for i, r in table.iterrows()]
    keys = [f"cycle{c['index']}" for c in cycles]
    rows = [{"image": str(i), "n": int(r["nCells"]), "kept": [round(float(r[k]), 4) for k in keys]}
            for i, r in images.iterrows()]
    warnings = []
    failed = [c["stain"] for c in cycles if c["failed"]]
    if failed:
        warnings.append(", ".join(failed) + " looks failed in every image: check the stain.")
    if any(c["markers"] is None for c in cycles):
        warnings.append("Markers not placed in cycles: no channel order.")
    return {"column": column, "cycles": cycles, "images": rows,
            "image_column": (work or {}).get("image_column") or "imageid", "said": plan.get("said") or "",
            "suggest_through": int(params.get("suggestThrough") or cycles[0]["index"]),
            "suggest_out": [x for x in str(params.get("suggestOut") or "").split(",") if x],
            "options": [{"kind": str(r["kind"]), "through": int(r["through"]),
                         "out": [x for x in str(r["out"] or "").split(",") if x], "markers": int(r["markers"]),
                         "of_markers": int(r["ofMarkers"]), "cells": int(r["cells"]), "of_cells": int(r["ofCells"]),
                         "images": int(r["images"]), "of_images": int(r["ofImages"]), "data": float(r["data"])}
                        for _, r in opts.iterrows()],
            "keep_share": float(params.get("keepShare") or 0.95), "image_out": float(params.get("imageOut") or 0.7),
            "warnings": warnings}


#: A marker whose brightest cells (the 99th percentile) are under this many times its dimmest (the 1st) in an image:
#: fewer than 1 cell in 100 stands out there.
FLAT_RANGE = 1.5


def stain_check(path, checks) -> dict | None:
    """How each marker's staining reads, image by image: `{table, notes}` from the per-marker table and the flags
    SCIMAP Pro's `pp.imageQcMetrics` writes with the fold check. None when that check did not run."""
    import pandas as pd

    column = ((checks or {}).get("artifacts") or {}).get("column")
    if not column:
        return None
    try:
        each = pd.DataFrame(_uns_frame(path, f"{column}_markers"))
        flags = pd.DataFrame(_uns_frame(path, f"{column}_flags"))
    except KeyError:
        return None
    if not len(each) or "dynamicRange" not in each:
        return None
    odd, brief = {}, {}
    for _, row in flags.iterrows():
        marker, image, value = str(row["marker"]), str(row["image"]), float(row["value"])
        if not marker:
            continue
        said = {"medianRatio": f"{image}: the typical cell is {value:.1f} times the other images'",
                "dynamicRange": f"{image}: positive cells stand out {'less' if row['direction'] == 'low' else 'more'} than elsewhere",
                "saturation": f"{image}: {100 * value:.1f}% of cells at the detector's limit",
                "dropout": f"{image}: {100 * value:.0f}% of cells near zero"}.get(str(row["metric"]))
        if said:
            odd.setdefault(marker, []).append(said)
            brief.setdefault(marker, []).append(f"{image} (" + {
                "medianRatio": f"{value:.1f} times as bright", "saturation": "saturated", "dropout": "many cells near zero",
                "dynamicRange": f"{'less' if row['direction'] == 'low' else 'more'} contrast"}[str(row["metric"])] + ")")
    rows, flat = [], []
    for marker, part in each.groupby("marker", sort=False):
        reach = part.set_index("image")["dynamicRange"].astype(float).dropna()
        weak = [str(i) for i in reach.index[reach < FLAT_RANGE]]
        if len(weak) * 2 > len(reach):
            flat.append((str(marker), len(weak), len(reach)))
        rows.append([str(marker), _num(reach.median(), 2) if len(reach) else None, len(weak), len(reach),
                     "; ".join(odd.get(str(marker), []))])
    low = {m for m, _, _ in flat}
    rows.sort(key=lambda r: (r[0] not in low, not r[4], r[1] if r[1] is not None else float("inf")))
    notes = []
    if odd:
        notes.append("Stained unlike the other images: " + "; ".join(f"{m} in {', '.join(v)}" for m, v in brief.items()) + ".")
    if flat:
        notes.append(f"Bright cells under {FLAT_RANGE:g} times the dim ones: "
                     + "; ".join(f"{m} in {k} of {n} images" for m, k, n in flat) + ".")
    return {"notes": notes,
            "table": {"name": "Stains", "rows": rows,
                      "columns": [{"key": "marker", "label": "Marker"},
                                  {"key": "range", "label": "Bright to dim cells, times (typical image)", "num": True},
                                  {"key": "flat", "label": "Images where it hardly rises above background", "num": True},
                                  {"key": "images", "label": "Images", "num": True},
                                  {"key": "odd", "label": "Unlike the other images"}]}}


def quality_summary(path, label, work, eff=None):
    """Check quality: how many cells were flagged, and why, per image; which
    images failed as a whole; and, when cell types exist, the share flagged
    in each (COMPUTATIONAL-R2-01, COMPUTATIONAL-R4-13)."""
    eff = eff or {}
    table = counts_by_image(path, label, work)
    kinds = [k for k in table.columns if k != "keep"]
    rows = []
    for image, row in table.iterrows():
        n = int(row.sum())
        bad = int(sum(row[k] for k in kinds))
        rows.append([str(image), n, bad] + [int(row[k]) for k in kinds] + [_num(100 * bad / max(n, 1), 1)])
    total = int(table.values.sum())
    flagged = int(sum(table[k].sum() for k in kinds))
    why = ", ".join(f"{int(table[k].sum()):,} {k}" for k in sorted(kinds, key=lambda k: -int(table[k].sum()))
                    if int(table[k].sum())) if kinds else "none"
    why = why or "none"
    images = _image_check(path, eff) if (eff.get("checks") or {}).get("per_image") else {}
    by_type = _flagged_by_type(path, label, eff.get("types_column"), work)
    rest = f" ({100 * flagged / max(total, 1):.1f}%): {why}. Nothing was deleted."
    for said in _skipped_checks(eff):
        rest += " " + said
    if images.get("failed"):
        rest += " " + images["text"]
    if by_type and by_type.get("text"):
        rest += " " + by_type["text"]
    # What the other checks read, and an image check that found nothing, go under the headline as notes.
    notes = [_quality_checks_note(eff, None).strip(),
             images.get("text") if images.get("text") and not images.get("failed") else None,
             "The flags are a column of their own, for Color by and the leave-out below."]
    checks = eff.get("checks") or {}
    stains = stain_check(path, checks)
    notes[:0] = stains["notes"] if stains else []
    slide = None
    if checks.get("slide"):
        try:
            slide = slide_effect(path, checks["slide"])
        except Exception:  # noqa: BLE001 -- the flags are still shown
            slide = None
    elif checks.get("slide_skipped"):
        slide = slide_not_assessed()
    cycles = cycle_panel(path, label, work, checks)
    from plexora.plugins.scimap.server.tools import QUALITY_CATEGORIES, quality_category

    sizes = {str(k): int(table[k].sum()) for k in kinds}
    categories = []
    for category in [*QUALITY_CATEGORIES, {"key": "other", "title": "Other", "reasons": [], "help": ""}]:
        mine = [k for k in kinds if quality_category(k) == category["key"] and sizes[str(k)]]
        if not mine:
            continue
        categories.append({"key": category["key"], "title": category["title"], "help": category["help"],
                           "n": sum(sizes[str(k)] for k in mine),
                           "reasons": [{"value": str(k), "label": _reason_word(k), "n": sizes[str(k)]}
                                       for k in sorted(mine, key=lambda k: -sizes[str(k)])]})
    # One row per image for the Whole images section: its cells, the share flagged, and why the whole-image check
    # failed it (None when it did not).
    why = {f["image"]: f.get("why") for f in images.get("failed") or []}
    image_review = [{"image": r[0], "n": r[1], "flagged": r[2], "pct": r[-1], "odd": why.get(r[0])} for r in rows]
    return {"headline": {"strong": f"{flagged:,} of {total:,} cells flagged", "rest": rest},
            "categories": categories, "image_review": image_review,
            # The slide effect check (pp.detectBatchEffect): computed per image, the image the unit.
            **({"slide_effect": slide} if slide else {}),
            # Nuclei kept through each imaging cycle, per image, for the leave-out's cycle and image choices.
            **({"cycles": cycles} if cycles else {}),
            "notes": [{"text": t, "kind": "caveat"} for t in notes if t],
            "flagged": flagged, "n_cells": total, "column": label,
            # The reasons a "Leave flagged out" can choose from, largest first.
            "reasons": sorted(({"value": str(k), "label": _reason_word(k), "n": int(table[k].sum())}
                               for k in kinds if int(table[k].sum())), key=lambda r: -r["n"]),
            "images_failed": [f["image"] for f in images.get("failed") or []],
            "by_type": by_type,
            **({"tables": [stains["table"]]} if stains else {}),
            "table": {"columns": [{"key": "image", "label": "Image"}, {"key": "n", "label": "Cells", "num": True},
                                  {"key": "flagged", "label": "Flagged", "num": True}]
                      + [{"key": k, "label": _reason_word(k), "num": True} for k in kinds]
                      + [{"key": "pct", "label": "% flagged", "num": True}],
                      "rows": rows}}


#: The effect column's heading for each of SCIMAP Pro's effect measures.
EFFECT_LABELS = {"log2ShareRatio": "Share ratio (log2)", "hodgesLehmann": "Difference", "adjustedDifference": "Adjusted difference",
                 "hodgesLehmannPaired": "Paired difference", "meanPairedDifference": "Mean paired difference"}


def _result_pairs(eff, work) -> dict:
    """What a comparison of a spatial result reads (`resultpairs.describe`, stored with the run), with its unit."""
    from plexora.plugins.scimap.server import views

    read = ((eff or {}).get("display") or {}).get("result") or {}
    return {**read, "unit": views.unit_of(work or {}), "um_per_px": views._um_per_px(work),  # noqa: SLF001
            "logged": read.get("tool") in ("interaction", "hotspots_overlap", "proximity_overlap")
            or bool(read.get("chance")) and read.get("tool") == "distance"}


def compare_order(path, label, *, by_p=False) -> tuple:
    """`(features, baseline, one_test)` of a comparison: its features as SCIMAP Pro names them, in the order the
    headline and the table read them (`headlines.rank_compare`), the group the differences are read against, and
    whether three or more groups went into one test (no baseline was chosen)."""
    from plexora.plugins.scimap.server import headlines

    try:
        records, params = _stat_records(path, label)
    except (KeyError, OSError):
        return [], None, False
    baseline = str(params.get("reference") or "") or next(
        (str(r["effect_reference"]) for r in records if r.get("effect_reference")), "")
    return list(dict.fromkeys(r["feature"] for r in headlines.rank_compare(records, by_p=by_p))), baseline or None, \
        any(str(r.get("effect_group") or "nan") != "nan" for r in records)


def compare_tests(path, label) -> dict | None:
    """The adjusted p of each test of a comparison, for its plots: `{baseline, omnibus, rows: {feature: {group: p}},
    pairs: {feature: [(group, reference, p, effect)]}}`. `omnibus`: one test across every group per feature, so one
    p, under the group its difference is of; `pairs`, the test of every pair of groups beside it. None when each
    level of a column was tested on its own (one feature then has several)."""
    try:
        records, params = _stat_records(path, label)
    except (KeyError, OSError):
        return None
    if not records or "pval_adj" not in records[0] or "stratum" in records[0]:
        return None
    omnibus = any(str(r.get("effect_group") or "nan") != "nan" for r in records)
    baseline = str(params.get("reference") or "") or next(
        (str(r["effect_reference"]) for r in records if r.get("effect_reference")), "")
    rows = {}
    for r in records:
        group = str(r.get("effect_group") if omnibus else r.get("group") or "")
        rows.setdefault(r["feature"], {})[group] = _finite_num(r.get("pval_adj"))
    # The coverage each row's interval reached (`ci_level`: 5 against 6 samples reach 97%, never 95): what the plots'
    # axis calls it. 0 where the rows differ.
    levels = {round(100 * v) for r in records if (v := _finite_num(r.get("ci_level"))) is not None}
    return {"baseline": baseline, "omnibus": omnibus, "rows": rows,
            **({"level": levels.pop() if len(levels) == 1 else 0} if levels else {}),
            "pairs": compare_pairs(path, label) if params.get("pairwise") else {}}


def outcome_tests(path, label) -> dict | None:
    """The adjusted p of each feature of an Association step, as `compare_tests` gives a comparison's: one test per
    feature, the responding outcome against the other."""
    try:
        records, params = _stat_records(path, label)
    except (KeyError, OSError):
        return None
    if not records or "pval_adj" not in records[0]:
        return None
    group = str(params.get("responder") or "")
    from plexora.plugins.scimap.server import headlines

    held = headlines.outcome_adjusted(records, params)
    out = {"baseline": str(params.get("nonResponder") or ""), "omnibus": False, "pairs": {},
           "words": headlines.outcome_words(params), "adjusted": held,
           "rows": {r["feature"]: {group: _finite_num(r.get("pval_adj"))} for r in records}}
    if held:
        # What the plot of an adjusted result draws: the adjusted effect and its interval, in the headline's order.
        known = [r for r in records if _finite_num(r.get("effect")) is not None]
        known.sort(key=lambda r: (*headlines._by_p(r), -abs(_finite_num(r.get("effect")) or 0.0)))  # noqa: SLF001
        out["effects"] = {r["feature"]: [_finite_num(r.get(k)) for k in ("effect", "ci_low", "ci_high")] for r in known}
        out["scale"] = association_scale(known)
        level = {round(100 * v) for r in known if (v := _finite_num(r.get("ci_level"))) is not None}
        out["level"] = level.pop() if len(level) == 1 else 95
    return out


def association_scale(records, share=None) -> str:
    """What an adjusted Association's effects are: "ratio" (log2 of the ratio of two shares), "points" (a difference of
    shares, older SCIMAP Pro) or "difference" (in the feature's own unit)."""
    kinds = {str(r.get("effectType") or "") for r in records if _finite_num(r.get("effect")) is not None}
    return "ratio" if kinds == {"log2ShareRatio"} else "points" if share and kinds == {"adjustedDifference"} else "difference"


def survival_tests(path, label) -> dict:
    """`{feature: p}` of a Survival step's rows: corrected for the number of tests, a single test's its own."""
    try:
        records, _params = _stat_records(path, label)
    except (KeyError, OSError):
        return {}
    return {r["feature"]: _finite_num(r.get("pval_adj")) for r in records}


def compare_pairs(path, label) -> dict:
    """`{feature: [(group, reference, adjusted p, effect)]}` of a comparison that tested every pair of groups, the
    effect the group's over the reference's; {} when it did not."""
    try:
        frame = _uns_frame(path, f"{label}_pairs").reset_index()
    except (KeyError, OSError):
        return {}
    out = {}
    for r in frame.to_dict("records"):
        out.setdefault(str(r.get("feature", r[frame.columns[0]])), []).append(
            (str(r["group"]), str(r["reference"]), _finite_num(r.get("pval_adj")), _finite_num(r.get("effect"))))
    return out


def left_out(path, label) -> dict | None:
    """What leaving out one sample at a time did to a comparison (`tl.leaveOneOut`): `{unit, passing, tests, flips}`,
    the replicate left out and how many differences change direction, counted among those that pass an adjusted p
    when any does (a difference near none changes direction by chance). None when it was not run."""
    try:
        frame, params = _uns_frame(path, label), _uns_dict(path, f"{label}_params")
    except (KeyError, OSError):
        return None
    if "directionStable" not in frame.columns or not len(frame):
        return None
    if "effectFull" in frame.columns:
        frame = frame[np.isfinite(frame["effectFull"].astype(float))]  # a type with no ratio has no direction to change
        if not len(frame):
            return None
    pass_ = frame["pvalAdjFull"].astype(float) < 0.05
    if pass_.any():
        frame = frame[pass_]
    return {"unit": str(params.get("replicateBy") or ""), "passing": bool(pass_.any()), "tests": len(frame),
            "flips": int((frame["directionStable"] == 0).sum())}


def mixed_order(path, label) -> list:
    """Mixed model's features in its headline's order: the lowest adjusted p, then the largest effect."""
    try:
        records, _params = _stat_records(path, label)
    except (KeyError, OSError):
        return []

    def key(r):
        p, e = _finite_num(r.get("pval_adj")), _finite_num(r.get("effect"))
        return (e is None, 1.0 if p is None else p, -abs(e or 0.0))
    return list(dict.fromkeys(r["feature"] for r in sorted(records, key=key)))


def _one_apart(path, label, params, features) -> list:
    """`headlines.one_apart` of a comparison of cell shares, read from the values SCIMAP Pro stored for its test."""
    from plexora.plugins.scimap.server import headlines

    by, unit = str(params.get("groupBy") or ""), str(params.get("replicateBy") or "") or "imageid"
    if str(params.get("what") or "") != "proportion" or not by:
        return []
    try:
        frame = _samples_frame(path, label)
        groups = dict(zip(map(str, obs_column(path, unit)), map(str, obs_column(path, by))))
        values = {str(c): {str(r): _finite_num(v) for r, v in frame[c].items()} for c in frame.columns if c != "nCells"}
    except (KeyError, OSError, ValueError):
        return []
    keep = {str(g) for g in (params.get("groups") if params.get("groups") is not None else [])}
    return headlines.one_apart(values, {r: g for r, g in groups.items() if not keep or g in keep}, features,
                               one=headlines._replicate_word(unit, "image")[0])  # noqa: SLF001


def compare_summary(path, label, work, eff=None):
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
    what = str(params.get("what") or "")
    said_as = _result_pairs(eff, work) if what == "result" else None
    noun ={"result": resultpairs.noun(said_as, markers=headlines._words(work).get("features") or "markers"),  # noqa: SLF001
            "expression": headlines._words(work).get("features") or "markers",  # noqa: SLF001
            "score": "measures"}.get(what, "cell types")
    values = str(params.get("values") or "")
    if what == "proportion" and headlines._name_base(values):  # noqa: SLF001 -- "None of 7 clusters", not "cell types"
        noun = headlines.column_title(values)
    sample = (headlines._words(work).get("sample") or "image")  # noqa: SLF001
    pairs = said_as
    if pairs:
        records = [{**r, "feature": resultpairs.name(r["feature"], pairs)} for r in records]
    records = [{**r, "feature": headlines.without_place(r["feature"], params)} for r in records]
    made = headlines.compare(records, params, hand=hand, noun=noun, sample_word=sample, pairs=pairs,
                             column=str(params.get("values") or "") if what == "proportion" else None)
    # The headline's order: a type absent from one arm first, never a fold against the pseudocount
    # (COMPUTATIONAL-R5-02).
    records = headlines.rank_compare(records, by_p=headlines.ranked_by(pairs))
    notes = headlines.abundance_notes(records, params, pairs) if pairs and not hand else []
    kept = (pairs or {}).get("leading")
    if kept:
        # Every group has a value for every gene: only those that mark it are tested.
        notes.append({"text": f"{kept['n']:,} of {kept['of']:,} are tested: a {noun[:-1]} with an AUROC of "
                              f"{WEAK_AUROC:g} or more over all cells. Values tests the ones you name.", "kind": "caveat"})
        who = headlines._replicate_word(params.get("replicateBy"), sample)[0]  # noqa: SLF001
        notes.append({"text": f"Each value compares the group with the other cells of the same {who}: a {noun[:-1]} "
                              "that rises in every cell does not show here.", "kind": "caveat"})
    kept = (pairs or {}).get("patterned")
    if kept:
        notes.append({"text": f"{kept['of'] - kept['n']:,} of {kept['of']:,} {resultpairs.noun(pairs, markers=noun)} are "
                              f"left out: no more patterned than the control probes in {kept['least']} {sample}s or more. "
                              "Values tests the ones you name.", "kind": "caveat"})
    notes = [*_one_apart(path, label, params, [r["feature"] for r in records]), *notes]
    chosen = ((eff or {}).get("display") or {}).get("paired_by_code")
    if chosen:
        notes.insert(0, {"text": chosen, "kind": "caveat"})
    lacking = int(_finite_num(params.get("nWithoutCovariates")) or 0)
    if lacking:
        one, many = headlines._replicate_word(params.get("replicateBy"), sample)  # noqa: SLF001
        notes.append({"text": f"{lacking} {one if lacking == 1 else many} left out: no {' or '.join(map(str, params.get('covariates')))} is known for "
                              f"{'it' if lacking == 1 else 'them'}.", "kind": "caveat"})
    if notes:
        made["notes"] = [*(made.get("notes") or ()), *notes]
    follows = "share_rho" in frame.columns
    means = [c for c in frame.columns if str(c).startswith("mean_")]
    # The replicates behind each row's own test, per group (Statistics: n beside every result).
    counts = [c for c in frame.columns if str(c).startswith("n_") or c in ("nGroup", "nReference")]
    strata = "stratum" in frame.columns
    # Three or more groups: which one a row's difference is of (each its own row, or the furthest from the baseline).
    said = headlines.group_words(params)
    arm = (lambda r: said.get(a := headlines._other_arm(r, groups, str(params.get("reference") or "")  # noqa: SLF001
                                                        or r.get("effect_reference")), a)) if len(groups) > 2 else None
    kind = str(params.get("effectMeasure") or (records[0].get("effectType") if records else "") or "")
    shares = "share_difference" in frame.columns
    told = 2 if kind == "log2ShareRatio" else 4
    percent = what == "proportion"  # the means as the plots and the differences beside them say them
    floors = any(headlines.floored(r) for r in records)
    plain = "unadjusted_pval" in frame.columns    # with columns held equal: the same row without them, beside it
    # Every pair of groups, tested beside the one test of them all: which ones differ, in a column of its own.
    tested = compare_pairs(path, label) if params.get("pairwise") and not hand else {}
    if tested:
        tested = {resultpairs.name(k, pairs) if pairs else k: v for k, v in tested.items()}
        headlines.say_pairs(made, records, tested, params, values if what == "proportion" else None)
    rows = []
    for row in records:
        rows.append([row["feature"]] + ([arm(row)] if arm else [])
                    + ([headlines.pairs_differ(tested.get(row["feature"]), said)] if tested else [])
                    + ([str(row.get("stratum") or "")] if strata else [])
                    + [_num(row.get("effect"), told), _num(row.get("ci_low"), told), _num(row.get("ci_high"), told)]
                    + ([_num(row.get("share_difference"), 2)] if shares else [])
                    # Beside the difference, in view: past the means and counts they were off the table's edge.
                    + ([] if hand else [_p_cell(row.get("pval_adj")), _p_cell(row.get("pval"))])
                    + ([_num(row.get("unadjusted_effect"), told), _p_cell(row.get("unadjusted_pval"))] if plain else [])
                    + [_num(100 * v if percent and (v := _finite_num(row.get(m))) is not None else row.get(m),
                            2 if percent else 4) for m in means]
                    + [_num(row.get(m), 0) for m in counts]
                    + [howtested.test_words(row.get("test"))]
                    + ([_follows(row)] if follows else [])
                    + ([_no_fold(row, groups, params, sample)] if floors else []))
    n = params.get("nReplicates")
    # The level the rows' intervals reached, as the plot's axis and the headline name it: with few samples it is not the
    # one asked for (5 against 6 reach 97%). Rows that reached different levels: no number.
    reached = {round(100 * v) for r in records if (v := _finite_num(r.get("ci_level"))) is not None}
    bounds = f"{reached.pop()}%" if len(reached) == 1 else "Interval" if reached \
        else f"{round(100 * (_num(params.get('ciLevel'), 2) or 0.95))}%"
    reference = str(params.get("reference") or "")

    other = next((said.get(g, g) for g in groups if g != reference), "group") if len(groups) == 2 and reference in groups else "group"
    arms = {**said, "group": other, "reference": said.get(reference, reference) or "reference"}

    def n_label(column):
        if column == "nReference":
            return f"n {reference or 'reference'}"
        if column == "nGroup":
            return f"n {other}"
        return "n " + said.get(str(column)[2:], str(column)[2:])
    first = {"result": resultpairs.noun(pairs, many=False, markers=headlines._words(work).get("features") or "markers"),  # noqa: SLF001
             "expression": headlines._capital(headlines.one_of(headlines._words(work).get("features") or "markers")),  # noqa: SLF001
             "score": "Measure"}.get(
        what, headlines._capital(headlines.one_of(values)))  # noqa: SLF001
    # Against chance these are log2: read as they stand, 2.9 was told as "3 times what chance gives" and is 7.5 times.
    log2 = " (log2)" if (pairs or {}).get("logged") and "log2" not in EFFECT_LABELS.get(kind, "") else ""
    columns = ([{"key": "type", "label": first}]
               + ([{"key": "group", "label": "Group"}] if arm else [])
               + ([{"key": "pairs", "label": "Pairs that differ"}] if tested else [])
               + ([{"key": "stratum", "label": f"Within {params.get('strataBy')}"}] if strata else [])
               + [{"key": "effect", "label": EFFECT_LABELS.get(kind, "Effect") + log2, "num": True},
                {"key": "lo", "label": f"{bounds} low", "num": True},
                {"key": "hi", "label": f"{bounds} high", "num": True}]
               + ([{"key": "points", "label": "Difference (points)", "num": True}] if shares else [])
               + ([] if hand else [{"key": "padj", "label": "Adjusted p", "num": True},
                                   {"key": "p", "label": "p", "num": True}])
               + ([{"key": "plain_effect", "label": "Not adjusted: " + EFFECT_LABELS.get(kind, "difference").replace("Adjusted ", "").lower(),
                    "num": True}, {"key": "plain_p", "label": "Not adjusted: p", "num": True}] if plain else [])
               + [{"key": m, "label": ("Mean % " if percent else "Mean ") + arms.get(str(m)[5:], str(m)[5:]) + log2, "num": True}
                  for m in means]
               + [{"key": m, "label": n_label(m), "num": True} for m in counts]
               + [{"key": "test", "label": "Test"}]
               + ([{"key": "follows", "label": "Follows"}] if follows else [])
               + ([{"key": "note", "label": "Note"}] if floors else []))
    columns, rows = _said_only(columns, rows)
    per = params.get("nPerGroup")
    return {**made, "groups": groups, **({"spatial": pairs} if pairs else {}),
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": n},
            "per_group": [int(v) for v in per] if per is not None and len(per) else None,
            "table": {"columns": columns, "rows": rows}}


def _follows(row) -> str:
    """The cell type whose share a pair's score follows within the groups, when it does: "CD8 T cell (−0.67)"."""
    rho = _finite_num(row.get("share_rho"))
    if rho is None or abs(rho) <= 0.5 or not row.get("share_of"):
        return ""
    return f"{row['share_of']} ({rho:+.2f})".replace("-", "−")


def _finite_num(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _sig(v, digits=3):
    """A ratio to `digits` significant figures: 0.000012 stays 1.2e-05, never 0.0."""
    return float(f"{v:.{digits}g}")


def stat_top(path, label):
    """The feature a Statistics result ranks first (lowest p): the one its curves and samples views open on."""
    return next(iter(stat_order(path, label)), None)


def stat_order(path, label) -> list:
    """An Association or Survival result's features in the headline's order, the lowest p first."""
    try:
        frame = _uns_frame(path, label)
    except (KeyError, OSError):
        return []
    if not hasattr(frame, "columns") or "pval" not in frame.columns or not len(frame):
        return []
    import numpy as np

    frame = frame.reset_index()
    feature = "feature" if "feature" in frame.columns else frame.columns[0]
    # The headline's order (headlines.survival / association): the adjusted p, then the effect furthest from no
    # effect. By the raw p alone the curve opened on cluster 1 under a headline about cluster 5.
    p = frame["pval_adj"] if "pval_adj" in frame.columns else frame["pval"]
    size = np.zeros(len(frame))
    if "hazardRatio" in frame.columns:
        hr = frame["hazardRatio"].astype(float).where(lambda v: v > 0)
        size = np.abs(np.log(hr)).fillna(0.0).to_numpy()
    elif "auc" in frame.columns:
        size = (frame["auc"].astype(float) - 0.5).abs().fillna(0.0).to_numpy()
    ranked = frame.assign(_p=p.astype(float).fillna(2.0), _size=-size).sort_values(["_p", "_size"], kind="stable")
    return [str(v) for v in ranked[feature]]


def _stat_records(path, label):
    frame = _uns_frame(path, label).reset_index()
    feature = "feature" if "feature" in frame.columns else frame.columns[0]
    return [{**r, "feature": str(r.get(feature))} for r in frame.to_dict("records")], \
        _uns_dict(path, f"{label}_params")


#: What a Statistics table calls one of the things it tested.
TESTED_WORD = {"composition": "Label", "expression": "Marker", "measure": "Measure", "result": "Pair"}


def _tested_word(what, pairs) -> str:
    return resultpairs.noun(pairs, many=False) if what == "result" else TESTED_WORD[what]


def _outcome_read(records, eff, work):
    """`(what, column, pairs, records)` of an Association or Survival result: what it tested, the label column whose
    groups it names, and a spatial result's pairs, their rows named in words."""
    inputs, shown = (eff or {}).get("inputs") or {}, (eff or {}).get("display") or {}
    what = str(shown.get("what") or ("measure" if inputs.get("measure") else "composition"))
    if what != "result":
        return what, inputs.get("source") if what == "composition" else None, None, records
    pairs = _result_pairs(eff, work)
    return what, None, pairs, [{**r, "feature": resultpairs.name(r["feature"], pairs)} for r in records]


def association_summary(path, label, work, eff):
    """Association with outcome: one row per feature, the best separation first, with its interval, the medians
    of the two outcomes and the samples in each; p only where it may be read."""
    from plexora.plugins.scimap.server import headlines

    records, params = _stat_records(path, label)
    what, column, pairs, records = _outcome_read(records, eff, work)
    hand = _hand(work)
    sample = headlines._words(work).get("sample") or "image"  # noqa: SLF001
    made = headlines.association(records, params, column=column, what=what, pairs=pairs, hand=hand,
                                 sample_word=sample)
    responder, other = str(params.get("responder") or "responding"), str(params.get("nonResponder") or "other")
    said = headlines.outcome_words(params)
    share = what == "composition"  # medians in percent, as the plot beside them
    held = headlines.outcome_adjusted(records, params)
    if held:
        return {**made, **_association_adjusted(records, params, what, pairs, hand, share, said, held, work)}
    order = sorted(records, key=lambda r: (_num(r.get("pval_adj"), 6) if _num(r.get("pval_adj"), 6) is not None
                                           else 1.0, -abs((_num(r.get("auc"), 6) or 0.5) - 0.5)))

    def median(v):
        return _num(100 * v, 2) if share and (v := _finite_num(v)) is not None else _num(v, 4)

    def named(v):
        text = "" if v is None else str(v)
        return text[:-2] if text.endswith(".0") else text    # arms written 0 and 1
    rows = [[r["feature"], named(r.get("higherIn")), _num(r.get("auc"), 2), _num(r.get("auc_low"), 2),
             _num(r.get("auc_high"), 2)]
            + ([] if hand else [_p_cell(r.get("pval_adj")), _p_cell(r.get("pval"))])
            + [median(r.get("medianResponder")), median(r.get("medianNonResponder")),
               _num(r.get("nResponder"), 0), _num(r.get("nNonResponder"), 0), howtested.test_words(r.get("test"))]
            for r in order]
    columns = ([{"key": "feature", "label": _tested_word(what, pairs)},
                {"key": "higher", "label": "Higher in"},
                {"key": "auc", "label": f"Chance {said.get(responder, responder)} is higher (0.5 = chance)", "num": True},
                {"key": "lo", "label": "95% low", "num": True}, {"key": "hi", "label": "95% high", "num": True}]
               + ([] if hand else [{"key": "padj", "label": "Adjusted p", "num": True},
                                   {"key": "p", "label": "p", "num": True}])
               + [{"key": "med_r", "label": f"Median{' %' if share else ''} {said.get(responder, responder)}", "num": True},
                {"key": "med_o", "label": f"Median{' %' if share else ''} {said.get(other, other)}", "num": True},
                {"key": "n_r", "label": f"n {said.get(responder, responder)}", "num": True},
                {"key": "n_o", "label": f"n {said.get(other, other)}", "num": True}]
               + [{"key": "test", "label": "Test"}])
    n_r = params.get("nResponder")
    per = [int(n_r), int(params["nSamples"]) - int(n_r)] if n_r is not None and params.get("nSamples") is not None \
        else None
    return {**made, "groups": [responder, other],
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "per_group": per, "table": {"columns": columns, "rows": rows}}


def _association_adjusted(records, params, what, pairs, hand, share, said, held, work) -> dict:
    """Association with samples alike in some columns: the adjusted difference, its interval and its p lead each row;
    the separation and the p of the groups as they are stand beside them, named as not adjusted."""
    from plexora.plugins.scimap.server import headlines

    responder, other = str(params.get("responder") or "responding"), str(params.get("nonResponder") or "other")
    order = sorted(records, key=lambda r: (*headlines._by_p(r), -abs(_finite_num(r.get("effect")) or 0.0)))  # noqa: SLF001
    kind = association_scale(records, share)
    ratio = kind == "ratio"    # a share, adjusted as the ratio of the groups' shares (as Compare groups)
    points = kind == "points"
    scale = 100 if share else 1

    def told(v, places=2 if share else 4):
        return _num(scale * v, places) if (v := _finite_num(v)) is not None else None

    def size(v):
        return told(v) if points else _num(v, 2 if ratio else 4)

    def named(v):
        text = "" if v is None else str(v)
        return text[:-2] if text.endswith(".0") else text
    rows = [[r["feature"], named(headlines.outcome_higher(r, responder, other)), size(r.get("effect")),
             size(r.get("ci_low")), size(r.get("ci_high"))]
            + ([] if hand else [_p_cell(r.get("pval_adj")), _p_cell(r.get("pval")), _p_cell(r.get("unadjusted_pval"))])
            + [_num(r.get("auc"), 2), told(r.get("medianResponder")), told(r.get("medianNonResponder")),
               _num(r.get("nResponder"), 0), _num(r.get("nNonResponder"), 0), howtested.test_words(r.get("test"))]
            for r in order]
    reached = {round(100 * v) for r in records if (v := _finite_num(r.get("ci_level"))) is not None}
    bounds = f"{reached.pop()}%" if len(reached) == 1 else "Interval" if reached else "95%"
    yes, no = said.get(responder, responder), said.get(other, other)
    columns = ([{"key": "feature", "label": _tested_word(what, pairs)},
                {"key": "higher", "label": "Higher in"},
                {"key": "effect", "label": "Adjusted share ratio (log2)" if ratio else "Adjusted difference (points)" if points
                 else "Adjusted difference", "num": True},
                {"key": "lo", "label": f"{bounds} low", "num": True}, {"key": "hi", "label": f"{bounds} high", "num": True}]
               + ([] if hand else [{"key": "padj", "label": "Corrected p", "num": True},
                                   {"key": "p", "label": "p", "num": True},
                                   {"key": "plain_p", "label": "Not adjusted: p", "num": True}])
               + [{"key": "plain_auc", "label": f"Not adjusted: chance {yes} is higher", "num": True},
                  {"key": "med_r", "label": f"Median{' %' if share else ''} {yes}", "num": True},
                  {"key": "med_o", "label": f"Median{' %' if share else ''} {no}", "num": True},
                  {"key": "n_r", "label": f"n {yes}", "num": True}, {"key": "n_o", "label": f"n {no}", "num": True},
                  {"key": "test", "label": "Test"}])
    n_r = params.get("nResponder")
    per = [int(n_r), int(params["nSamples"]) - int(n_r)] if n_r is not None and params.get("nSamples") is not None \
        else None
    out = {"groups": [responder, other], "adjusted_for": held, "effect_scale": kind,
           "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
           "per_group": per, "table": {"columns": columns, "rows": rows}}
    lacking = int(_finite_num(params.get("nNoCovariate")) or 0)
    if lacking:
        sample = headlines._words(work).get("sample") or "image"  # noqa: SLF001
        one, many = headlines._replicate_word(params.get("replicateBy"), sample)  # noqa: SLF001
        out["notes"] = [{"text": f"{lacking} {one if lacking == 1 else many} left out: no {' or '.join(held)} is known "
                                 f"for {'it' if lacking == 1 else 'them'}.", "kind": "caveat"}]
    # SCIMAP Pro gives no ratio where a group's median sample holds under one cell of the type (`ci_note`).
    bare = [str(r["feature"]) for r in order if _finite_num(r.get("effect")) is None
            and "under one cell" in str(r.get("ci_note") or "")]
    if bare:
        out["notes"] = [*(out.get("notes") or ()), {
            "text": f"No ratio for {headlines._and(bare)}: a group's median sample holds under one cell of "  # noqa: SLF001
                    f"{'it' if len(bare) == 1 else 'them'}.", "kind": "caveat"}]
    return out


def _said_only(columns, rows) -> tuple:
    """A table without its columns of the interval when no row has one: three samples a group give none."""
    empty = {i for i, col in enumerate(columns) if col["key"] in ("lo", "hi")
             and all(row[i] is None for row in rows)}
    return ([c for i, c in enumerate(columns) if i not in empty],
            [[v for i, v in enumerate(row) if i not in empty] for row in rows]) if rows and empty else (columns, rows)


def survival_summary(path, label, work, eff):
    """Survival: one row per feature with its hazard ratio (per its own SD, given beside it; per whole share with
    the per-10-points columns beside it from an older SCIMAP Pro), its interval, the samples and events, and p only
    where it may be read. Sample groups: a row per group."""
    from plexora.plugins.scimap.server import headlines

    records, params = _stat_records(path, label)
    inputs = (eff or {}).get("inputs") or {}
    params = {**params, "covariateNoEvents": [plain_covariate(v) for v in _listed(params.get("covariateNoEvents"))]}
    if inputs.get("group"):
        return _survival_groups(path, label, work, records, params, inputs["group"])
    what, column, pairs, records = _outcome_read(records, eff, work)
    hand = _hand(work)
    sample = headlines._words(work).get("sample") or "image"  # noqa: SLF001
    made = headlines.survival(records, params, column=column, what=what, pairs=pairs, hand=hand, sample_word=sample,
                              adjust=((eff or {}).get("display") or {}).get("adjust") or ())

    # SCIMAP Pro 0.1.35 fits on the step it names in `perUnit` (the row's own SD here); an older one fits per
    # whole share, and the per-10-points columns are derived beside it.
    step = headlines.hazard_step(records)
    share = what == "composition"
    sds = str(step or "").startswith("1 SD")

    def spread(r):
        v = _finite_num(r.get("per"))
        return None if v is None else _sig(100 * v if share else v)

    derive = what == "composition" and step is None

    def tenth(v):
        v = _finite_num(v)
        return None if v is None or v <= 0 or not derive else _sig(v ** 0.1)

    def sig(v):
        v = _finite_num(v)
        return None if v is None else _sig(v)

    order = sorted(records, key=lambda r: _num(r.get("pval"), 8) if _num(r.get("pval"), 8) is not None else 2.0)
    rows = [[r["feature"], sig(r.get("hazardRatio")), sig(r.get("ci_low")), sig(r.get("ci_high"))]
            + ([tenth(r.get("hazardRatio")), tenth(r.get("ci_low")), tenth(r.get("ci_high"))] if derive else [])
            + ([] if hand else [_p_cell(r.get("pval_adj")), _p_cell(r.get("pval"))])
            + ([spread(r)] if sds else []) + [_num(r.get("nSamples"), 0), _num(r.get("nEvents"), 0)]
            + [str(r.get("note") or "") if str(r.get("note") or "") != "nan" else ""]
            for r in order]
    per = "per SD" if sds else f"per {step}" if step else ("per whole share" if what == "composition" else "per unit")
    columns = ([{"key": "feature", "label": _tested_word(what, pairs)},
                {"key": "hr", "label": f"Hazard ratio ({per})", "num": True},
                {"key": "lo", "label": "95% low", "num": True}, {"key": "hi", "label": "95% high", "num": True}]
               + ([] if not derive else [{"key": "hr10", "label": "Per 10 points of share", "num": True},
                                      {"key": "lo10", "label": "95% low", "num": True},
                                      {"key": "hi10", "label": "95% high", "num": True}])
               + ([] if hand else [{"key": "padj", "label": "Corrected p" if (made.get("contract") or {}).get("adjusted")
                                    else "Adjusted p", "num": True},
                                   {"key": "p", "label": "p", "num": True}])
               + ([{"key": "sd", "label": "SD (points of share)" if share else "SD", "num": True}] if sds else [])
               + [{"key": "n", "label": "n", "num": True}, {"key": "events", "label": "Events", "num": True}]
               + [{"key": "note", "label": "Note"}])
    return {**made, "events": params.get("nEvents"),
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "table": {"columns": columns, "rows": rows}}


def _listed(value) -> list:
    return [] if value is None else [value] if isinstance(value, str) else [str(v) for v in value]


def plain_covariate(name) -> str:
    """An Adjusted for column without the start the notebook gives it when it hands it over."""
    from plexora.plugins.scimap.server import tools

    return str(name).removeprefix(tools.CLINICAL_ADJUST)


def survival_group_rows(path, label, params, column) -> list:
    """`[{group, n, events, median}]` of a Survival by sample groups, in reading order: the replicates and events in
    each, and the time by which half had the event (None when fewer did)."""
    table, curves = _uns_frame(path, f"{label}_features"), _uns_frame(path, f"{label}_curves")
    named = table[column].astype("string")
    had = table[str(params.get("event"))].astype(float)
    out = []
    for group in sorted(curves["group"].astype(str).unique(), key=_natural):
        mine = curves[curves["group"].astype(str) == group].sort_values("time")
        half = mine[mine["survival"] <= 0.5]
        held = (named == group).fillna(False).to_numpy(dtype=bool)
        out.append({"group": group, "n": int(held.sum()), "events": int(had[held].sum()),
                    "median": _sig(half["time"].iloc[0]) if len(half) else None})
    return out


def _survival_groups(path, label, work, records, params, column):
    from plexora.plugins.scimap.server import headlines

    hand = _hand(work)
    groups = survival_group_rows(path, label, params, column)
    made = headlines.survival_groups(records[0] if records else None, params, groups, column=column, hand=hand,
                                     sample_word=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    return {**made, "events": params.get("nEvents"), "groups": [g["group"] for g in groups],
            "per_group": [g["n"] for g in groups],
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "table": {"columns": [{"key": "feature", "label": column}, {"key": "n", "label": "n", "num": True},
                                  {"key": "events", "label": "Events", "num": True},
                                  {"key": "median", "label": "Median time to the event", "num": True}],
                      "rows": [[g["group"], g["n"], g["events"], g["median"]] for g in groups]}}


def _reach(eff, work) -> str:
    """", within 30 px": an Advanced spatial step's radius, in µm where the size of a pixel is known."""
    from plexora.plugins.scimap.server import tools

    k = (eff or {}).get("kwargs") or {}
    radius = _finite_num(k.get("radius"))
    return "" if radius is None else f", within {tools.length_said(radius, k, work)}"


def _count(value) -> int:
    v = _finite_num(value)
    return int(round(v)) if v is not None else 0


def _tested_across(path, key, work, test) -> tuple:
    """`(rows, across)` of a `tl.summarizeSamples` a step ran after itself: its table, and what it counted once
    (`{n, unit, column, min_p, can_reach_alpha, test}`). `(None, None)` when it made no such test."""
    from plexora.plugins.scimap.server import lexicon

    try:
        tests = _uns_frame(path, key)
        params = _uns_dict(path, f"{key}_params")
    except KeyError:
        return None, None
    unit = str(params.get("unitOfReplication") or params.get("sampleBy") or "")
    column = unit
    if not unit or unit == (work or {}).get("image_column", "imageid"):
        unit = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
    return tests, {"n": int(params.get("nReplicates") or 0), "unit": unit, "column": column,
                   "min_p": _num(params.get("minP"), 4), "can_reach_alpha": bool(params.get("canReachAlpha")),
                   "tested": True, "test": test}


def proximity_overlap(path, label, work, eff) -> dict | None:
    """What a Proximity score says of its zone against chance, as SCIMAP Pro stored it: a row for the whole set and
    one per pair (`{label}_overlap`, one value per image, tested across the replicates in `{label}_across`), and the
    whole set at each radius (`{label}_radii`). None from a SCIMAP Pro without it."""
    import numpy as np

    try:
        long = _uns_frame(path, f"{label}_overlap")
    except KeyError:
        return None
    said = "signed-rank, each one's log ratio against 0"
    tests, across = _tested_across(path, f"{label}_across", work, said)
    k = (eff or {}).get("kwargs") or {}

    def record(name, rows, tested, key):
        ratio = np.asarray(rows["log2Ratio"], dtype=float)
        held = np.isfinite(ratio)
        out = {"key": str(name), "types": int(rows["nTypes"].iloc[0]), "images": int(held.sum()),
               "above": int((ratio[held] > 0).sum()), "log2": float(np.median(ratio[held])) if held.any() else None,
               "p_adjusted": None, "n": None}
        if tested is not None and key in tested.index:
            row = tested.loc[key]
            if str(row.get("test", "")) != "insufficient":
                out.update(p_adjusted=_finite_num(row.get("pval_adj")), n=_count(row.get("n")),
                           log2=_finite_num(row.get("median")))
        return out

    long["types"] = long["types"].astype(str)
    sets = [record(name, rows, tests, name) for name, rows in long.groupby("types", sort=False)]
    radii = []
    try:
        wide = _uns_frame(path, f"{label}_radii")
        at_tests, _ = _tested_across(path, f"{label}_radii_across", work, said)
        wide = wide[wide["types"].astype(str) == sets[0]["key"]]
        radii = [{**record(sets[0]["key"], rows, at_tests, f"{sets[0]['key']}::{float(r):g}"), "radius": float(r)}
                 for r, rows in wide.groupby("radius")]
    except KeyError:
        pass
    params = _uns_dict(path, f"{label}_overlap_params")
    whole = long[long["types"] == sets[0]["key"]]
    return {"whole": sets[0], "pairs": sets[1:], "across": across, "radii": radii,
            "fixed": [str(n) for n in k.get("fixed") or ()], "least": int(params.get("minCells") or 0),
            "images": {str(r["image"]): {"zone": int(r["zone"]), "expected": _finite_num(r["expected"]),
                                         "cells": int(r["nCells"]), "log2": _finite_num(r["log2Ratio"])}
                       for r in whole.to_dict("records")}}


def proximity_summary(path, label, work, eff):
    """Proximity score: SCIMAP Pro's table (`uns[label]`), one row per image: the cells in the zone where
    every chosen type is in the neighborhood, over all cells (volume) and over the chosen types' cells
    (density), and that zone against chance (`proximity_overlap`)."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label)
    params = _uns_dict(path, f"{label}_params")
    kinds = [str(t) for t in (params.get("proximity") if params.get("proximity") is not None
                              else ((eff or {}).get("kwargs") or {}).get("proximity") or [])]
    known = {"All Cells", "Proximity Volume", "Celltype of interest", "Proximity Density"}
    zone = next((c for c in frame.columns if str(c) not in known), None)
    rows, records = [], []
    for image, r in zip([str(i) for i in frame.index], frame.to_dict("records")):
        record = {"image": image, "zone": _count(r.get(zone)) if zone is not None else None,
                  "cells": _count(r.get("All Cells")), "volume": _finite_num(r.get("Proximity Volume")),
                  "chosen": _count(r.get("Celltype of interest")), "density": _finite_num(r.get("Proximity Density"))}
        records.append(record)
        rows.append([image, record["zone"], record["cells"], _num(100 * record["volume"], 2)
                     if record["volume"] is not None else None, record["chosen"],
                     _num(100 * record["density"], 2) if record["density"] is not None else None])
    shared = proximity_overlap(path, label, work, eff)
    made = headlines.proximity(records, kinds, reach=_reach(eff, work), shared=shared,
                               column=((eff or {}).get("inputs") or {}).get("source"),
                               sample_word=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    columns = [{"key": "image", "label": "Image"}, {"key": "zone", "label": "Cells in the zone", "num": True},
               {"key": "cells", "label": "All cells", "num": True},
               {"key": "volume", "label": "% of all cells in the zone", "num": True},
               {"key": "chosen", "label": "Cells of the chosen types", "num": True},
               {"key": "density", "label": "% of the chosen types in the zone", "num": True}]
    if shared:
        columns[4:4] = [{"key": "expected", "label": "% by chance", "num": True},
                        {"key": "times", "label": "Times chance", "num": True}]
        for row in rows:
            one = shared["images"].get(row[0]) or {}
            row[4:4] = [_num(100 * one["expected"] / one["cells"], 2)
                        if one.get("expected") is not None and one.get("cells") else None,
                        _num(2 ** one["log2"], 3) if one.get("log2") is not None else None]
    return {**made, "kinds": kinds, "images": [r["image"] for r in records], "shared": shared,
            "experimental_unit": interaction_unit(params, (shared or {}).get("across")),
            "table": {"columns": columns, "rows": rows}}


#: Markers of `im.polarization`'s shared-direction check named before the rest are counted.
SHARED_NAMED = 4


def _polar_shared(path, values) -> list:
    """`im.polarization`'s shared-direction check (`uns[values_params]["images"]`): "CD3e in A1 (0.31)" for each
    marker and image whose cells point one way above SCIMAP Pro's warning level (a mask shift or a stain
    gradient). Over many images each marker is named once with its count ("SMA in 14 images"), the most first:
    one line per marker and image runs to a paragraph. [] for Segment & Quantify's layers, which keep no such
    record."""
    params = _uns_dict(path, f"{values}_params") if values else {}
    out, seen = [], {}
    for image, record in (params.get("images") or {}).items():
        if not isinstance(record, dict):
            continue
        # Arrays when read from the file: `or []` would ask an array of two markers for its truth.
        markers, ratios = record.get("markers"), record.get("sharedDirection")
        for marker, ratio in zip(list(markers if markers is not None else []),
                                 list(ratios if ratios is not None else [])):
            r = _finite_num(ratio)
            if r is not None and r > 0.1:
                out.append(f"{marker} in {image} ({r:.2f})")
                seen[str(marker)] = seen.get(str(marker), 0) + 1
    if len(out) <= SHARED_NAMED:
        return out
    most = sorted(seen, key=lambda m: -seen[m])
    named = [f"{m} in {seen[m]} {'image' if seen[m] == 1 else 'images'}" for m in most[:SHARED_NAMED]]
    left = len(most) - len(named)
    return named + ([f"{left} more {'marker' if left == 1 else 'markers'}"] if left else [])


def _polar_passes(across) -> list:
    """The pairs that pass the step's test across images, in all cells and in each cell type, the lowest p first."""
    if not across or not across.get("can_reach_alpha"):
        return []
    from plexora.plugins.scimap.server import headlines

    kept = [{"marker": m, "toward": t, "group": g, "effect": r["effect"], "p_adjusted": r["p_adjusted"],
             "n_replicates": r["n"]} for (m, t, g), r in across["rows"].items()
            if r["effect"] is not None and r["p_adjusted"] < headlines.ALPHA]
    return sorted(kept, key=lambda r: r["p_adjusted"])


def _polar_across(path, label, work=None) -> dict | None:
    """The step's test across images (`tl.summarizeSamples` under `{label}_across`): `{n, unit, min_p,
    can_reach_alpha, n_tested, rows: {(marker, toward, group): {p_adjusted, n, effect}}}`. None without one (under
    3 images, or an older step)."""
    try:
        table = _uns_frame(path, f"{label}_across")
        params = _uns_dict(path, f"{label}_across_params")
    except KeyError:
        return None
    if not hasattr(table, "columns") or "pval_adj" not in table.columns:
        return None
    from plexora.plugins.scimap.server import lexicon

    rows = {}
    for name, row in table.iterrows():
        parts = tuple(str(name).split("::"))
        if len(parts) != 3 or str(row.get("test", "")) == "insufficient":
            continue
        p = _finite_num(row.get("pval_adj"))
        if p is not None:
            rows[parts] = {"p_adjusted": p, "n": int(row.get("n") or 0), "effect": _finite_num(row.get("mean"))}
    unit = str(params.get("unitOfReplication") or params.get("sampleBy") or "")
    if not unit or unit == (work or {}).get("image_column", "imageid"):
        unit = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
    return {"n": int(params.get("nReplicates") or 0), "unit": unit, "min_p": _num(params.get("minP"), 4),
            "can_reach_alpha": bool(params.get("canReachAlpha")), "n_tested": len(rows), "rows": rows}


def _polar_frame(path, label):
    frame = _uns_frame(path, label)
    if not hasattr(frame, "columns") or not {"marker", "toward", "effect"} <= set(frame.columns):
        raise KeyError(label)
    frame = frame.reset_index(drop=True)
    if "group" not in frame.columns:
        frame["group"] = "all"
    return frame


def polarization_summary(path, label, work, eff):
    """Cell polarization: SCIMAP Pro's test table (`uns[label]`: image, roi, marker, toward, group, nCells,
    nBlocks, effect, excess, effectWithin, control, pval, pval_adj, with Neighbors Touching interface*), the
    headline from the largest effect over all cells (the mean over images when there are several, as its
    heatmap); for a step that only measured (before 2026-12-14), how many cells carry a vector per marker."""
    from plexora.plugins.scimap.server import headlines, polar

    display = (eff or {}).get("display") or {}
    if (eff or {}).get("key") != "sp.spatialPolarization":
        markers = [str(m) for m in display.get("markers") or ((eff or {}).get("kwargs") or {}).get("markers") or []]
        values = display.get("vectors") or label
        n_cells = int((work or {}).get("n_cells") or 0)
        rows, records = [], []
        for marker in markers:
            try:
                x = polar.vectors(work, values, marker)[0]
                measured = int(np.isfinite(x).sum())
                n_cells = n_cells or len(x)
            except Exception:  # noqa: BLE001 -- a marker the run left out counts as none measured
                measured = 0
            records.append({"marker": marker, "measured": measured, "cells": n_cells})
            rows.append([marker, measured, n_cells, _num(100 * measured / n_cells, 1) if n_cells else None])
        made = headlines.polarization_measured(records, shared=_polar_shared(path, values))
        columns = [{"key": "marker", "label": "Marker"}, {"key": "measured", "label": "Cells measured", "num": True},
                   {"key": "cells", "label": "All cells", "num": True},
                   {"key": "share", "label": "% measured", "num": True}]
        return {**made, "tested": False, "markers": markers, "measured": records,
                "images": list(display.get("measured_images") or []),
                "unmeasured": dict(display.get("unmeasured") or {}),
                "experimental_unit": {"unit": None, "nReplicates": None},
                "table": {"columns": columns, "rows": rows}}
    params = _uns_dict(path, f"{label}_params")
    toward_column = str(params.get("towardColumn") or "") or None
    group_column = str(params.get("groupBy") or "") or None
    roi = str(params.get("roi") or "") or None
    try:
        frame = _polar_frame(path, label)
    except KeyError:
        frame = None
    images = [str(i) for i in frame["image"].astype(str).unique()] if frame is not None else []
    many = len(images) > 1
    lead_rows, interface = [], None
    if frame is not None and len(frame):
        every = frame[frame["group"].astype(str) == "all"]
        every = every if len(every) else frame
        keys = ["marker", "toward", "group"]
        padj = every["pval_adj"].astype(float)
        grouped = (every.assign(padj=padj, passed=(padj < headlines.ALPHA).astype(int),
                                img=every["image"].astype(str))
                   .groupby(keys, sort=False)
                   .agg(effect=("effect", "mean"), padj=("padj", "min"), cells=("nCells", "sum"),
                        blocks=("nBlocks", "sum"), images=("img", "nunique"), passed=("passed", "sum"))
                   .reset_index())
        lead_rows = [{"marker": str(r["marker"]), "toward": str(r["toward"]), "group": str(r["group"]),
                      "effect": _finite_num(r["effect"]), "padj": None if many else _finite_num(r["padj"]),
                      "cells": _count(r["cells"]), "blocks": _count(r["blocks"]),
                      "images": int(r["images"]), "passed": int(r["passed"])}
                     for r in grouped.to_dict("records")]
        if "interface" in every.columns:
            ip = every["interface_pval_adj"] if "interface_pval_adj" in every.columns else every["interface_pval"]
            got = (every.assign(padj=ip.astype(float), difference=every["interface"].astype(float))
                   .groupby(keys, sort=False)
                   .agg(difference=("difference", "mean"), padj=("padj", "min"), cells=("nInterface", "sum"))
                   .reset_index())
            interface = [{"marker": str(r["marker"]), "toward": str(r["toward"]), "group": str(r["group"]),
                          "difference": _finite_num(r["difference"]),
                          "padj": None if many else _finite_num(r["padj"]), "cells": _count(r["cells"])}
                         for r in got.to_dict("records")]
    across = _polar_across(path, label, work) if many and frame is not None and len(frame) else None
    for r in lead_rows if across else ():
        got = across["rows"].get((r["marker"], r["toward"], r["group"]))
        if got:
            r.update(p_adjusted=got["p_adjusted"], n_replicates=got["n"])
    blocks = int(frame["nBlocks"].sum()) if frame is not None and "nBlocks" in frame.columns else 0
    untested = params.get("untested") if isinstance(params.get("untested"), dict) else None
    made = headlines.polarization(lead_rows, images=len(images), blocks=blocks, toward_column=toward_column,
                                  group_column=group_column, shared=_polar_shared(path, params.get("values")),
                                  tested=0 if frame is None else len(frame), untested=untested, across=across)
    note = headlines.polar_interface(interface or [], images=len(images), toward_column=toward_column,
                                     group_column=group_column)
    left = None
    if toward_column and frame is not None and len(frame):
        info = next((c for c in (work or {}).get("columns") or [] if c.get("name") == toward_column), None)
        tested_types = {str(t) for t in frame["toward"].astype(str).unique()}
        left = headlines.polar_untested_types(
            [str(v) for v in (info or {}).get("categories") or () if str(v) not in tested_types],
            min_cells=int(params.get("minCells") or 30))
    alike = headlines.polar_alike(across, toward_column=toward_column, group_column=group_column)
    made["notes"] = made["notes"] + ([alike] if alike else []) + ([note] if note else []) + (
        [left] if left else []) + [
        {"text": headlines.POLAR_COLOR_NOTE, "kind": "caveat"}]
    head = [{"key": "image", "label": "Image"}] + ([{"key": "roi", "label": "ROI"}] if roi else []) + [
        {"key": "marker", "label": "Marker"}, {"key": "toward", "label": "Toward"}] + (
        [{"key": "group", "label": "Cells"}] if group_column else []) + [
        {"key": "cells", "label": "Cells scored", "num": True}, {"key": "blocks", "label": "Blocks", "num": True},
        {"key": "effect", "label": "Mean score", "num": True}, {"key": "excess", "label": "Share toward", "num": True},
        {"key": "control", "label": "Removed as shared", "num": True},
        {"key": "p", "label": "p", "num": True}, {"key": "padj", "label": "Adjusted p", "num": True}]
    rows = []
    for r in (frame.to_dict("records") if frame is not None else []):
        rows.append([str(r["image"])] + ([str(r.get("roi"))] if roi else []) + [str(r["marker"]), str(r["toward"])]
                    + ([str(r.get("group"))] if group_column else [])
                    + [_count(r.get("nCells")), _count(r.get("nBlocks")), _num(r.get("effect"), 4),
                       _num(r.get("excess")), _num(r.get("control"), 4), _p_cell(r.get("pval")),
                       _p_cell(r.get("pval_adj"))])
    return {**made, "tested": True, "markers": [str(m) for m in np.atleast_1d(params.get("markers", []))],
            "pairs": lead_rows, "passes": _polar_passes(across), "images": images,
            "direction": "contact" if str(params.get("graph") or "") == "contact" else "nearest",
            "interface": interface, "toward_column": toward_column, "group_column": group_column, "roi": roi,
            "unmeasured": dict(display.get("unmeasured") or {}),
            "experimental_unit": ({"unit": across["unit"], "nReplicates": across["n"]} if across else
                                  {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")}),
            "table": {"columns": head, "rows": rows}}


def pd_unique(series) -> list:
    """The values of `series` in their first order."""
    seen, out = set(), []
    for v in series:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def polarization_top(path, label, *, least=30):
    """`(marker, toward)` the Cell polarization views open on: over all cells, the largest |mean effect| over
    the images among pairs with at least `least` scored cells and tested in the most images, a significant one
    first: in the image's own test when there is one image, in the step's test across them when it made one.
    None when nothing qualifies."""
    frame = _polar_frame(path, label)
    every = frame[frame["group"].astype(str) == "all"]
    frame = every if len(every) else frame
    if "nCells" in frame.columns:
        frame = frame[frame["nCells"].astype(float) >= least]
    frame = frame[np.isfinite(frame["effect"].astype(float).to_numpy())]
    if frame.empty:
        return None
    single = frame["image"].astype(str).nunique() == 1
    if single and "pval_adj" in frame.columns:
        hits = frame[frame["pval_adj"].astype(float) < 0.05]
        frame = hits if not hits.empty else frame
    by = frame.groupby(["marker", "toward"], sort=False)
    mean, seen = by["effect"].mean(), by["image"].nunique()
    across = None if single else _polar_across(path, label)
    if across and across["can_reach_alpha"]:
        # The headline's pair: the first look at a result is never at a pair its own test leaves out.
        kept = [k for k in mean.index
                if (across["rows"].get((str(k[0]), str(k[1]), "all")) or {}).get("p_adjusted", 1.0) < 0.05]
        if kept:
            best = mean.loc[kept].abs().idxmax()
            return str(best[0]), str(best[1])
    # As the headline: among the pairs tested in the most images (one image's 35 cells is no lead over four).
    mean = mean[seen == seen.max()]
    best = mean.abs().idxmax()
    return str(best[0]), str(best[1])


def _polar_pairs(frame) -> dict:
    """What each marker was tested toward, for each cells read ("all" or a cell type): `{marker: {group:
    [toward, ...]}}`, strongest mean effect over the images first. A pair with too few scored cells or blocks in
    every image has no row, so it is not offered (owner 2026-12-16: "just show what is available")."""
    if frame is None or not len(frame):
        return {}
    rows = frame[np.isfinite(frame["effect"].astype(float).to_numpy())]
    means = (rows.assign(size=rows["effect"].astype(float).abs())
             .groupby(["marker", "group", "toward"], sort=False)["size"].mean().reset_index()
             .sort_values("size", ascending=False, kind="stable"))
    out: dict = {}
    for r in means.itertuples(index=False):
        out.setdefault(str(r.marker), {}).setdefault(str(r.group), []).append(str(r.toward))
    return out


def polarization_axes(path, label) -> dict:
    """What a Cell polarization result's views pick among: the markers and what they were tested toward (in the
    run's order), the cell types it was split by, the ROI column, and the pair it opens on (`top`)."""
    params = _uns_dict(path, f"{label}_params")
    groups, images, pairs, none = [], [], {}, False
    try:
        frame = _polar_frame(path, label)
        none = not len(frame)
        groups = [str(g) for g in pd_unique(frame["group"].astype(str)) if str(g) != "all"]
        pairs = _polar_pairs(frame)
        if "image" in frame.columns:
            images = [str(i) for i in pd_unique(frame["image"].astype(str))]
        top = polarization_top(path, label)
    except KeyError:
        top = None
    return {"markers": [str(m) for m in np.atleast_1d(params.get("markers", []))],
            "towards": [str(t) for t in np.atleast_1d(params.get("toward", []))],
            "groups": groups if params.get("groupBy") else [],
            "roi": str(params.get("roi") or "") or None, "top": top, "pairs": pairs, "none": none,
            # The images it was tested in: each tissue piece when the step ran per piece (pieces.spatial_key).
            "images": images}


#: What `sp.spatialAggregate` stores for a cell below the purity threshold: its spelling, not a test result.
BELOW_PURITY = "non-significant"


def aggregates_patches(path, label, work, eff) -> dict | None:
    """What Cell aggregates counted, as SCIMAP Pro stored it: a record per cell type (its cells, the share in a patch
    of their own and by chance, its patches and their sizes, tested across the replicates in `{label}_across`), those
    furthest above chance first; and that difference at the settings around the one chosen (`{label}_settings`). None
    from a SCIMAP Pro that only labels the cells."""
    import numpy as np

    try:
        table, long = _uns_frame(path, label), _uns_frame(path, f"{label}_chance")
        sizes = _uns_frame(path, f"{label}_patches")
    except KeyError:
        return None
    said = "signed-rank, each one's difference from chance against 0"
    tests, across = _tested_across(path, f"{label}_across", work, said)
    k = (eff or {}).get("kwargs") or {}
    fixed = [str(n) for n in k.get("fixed") or ()]

    def middle(values):
        values = np.asarray(values, dtype=float)
        values = values[np.isfinite(values)]
        return float(np.median(values)) if len(values) else None

    def tested(rows, key):
        row = rows.loc[key] if rows is not None and key in rows.index else None
        if row is None or str(row.get("test", "")) == "insufficient":
            return {"p_adjusted": None, "n": None}
        return {"p_adjusted": _finite_num(row.get("pval_adj")), "n": _count(row.get("n")),
                "beyond": _finite_num(row.get("median"))}

    records = []
    for kind, rows in table.groupby(table["type"].astype(str), sort=False):
        if not int(rows["cells"].sum()):
            continue
        chance = long[long["type"].astype(str) == kind]
        mine = sizes[sizes["type"].astype(str) == kind]
        largest = mine.loc[mine["cells"].idxmax()] if len(mine) else None
        scored = chance["beyond"].dropna()
        records.append({"key": kind, "cells": int(rows["cells"].sum()), "in_patch": int(rows["inPatch"].sum()),
                        "patches": int(rows["patches"].sum()), "median": middle(mine["cells"]),
                        "largest": int(largest["cells"]) if largest is not None else 0,
                        "largest_in": str(largest["image"]) if largest is not None else None,
                        "images": int((rows["cells"] > 0).sum()), "images_with": int((rows["patches"] > 0).sum()),
                        "scored": int(len(scored)), "above": int((scored > 0).sum()),
                        "share": middle(rows["share"]), "expected": middle(chance["expected"]),
                        "beyond": middle(scored), "mean": float(scored.mean()) if len(scored) else None,
                        "held": kind in fixed, **tested(tests, kind)})
    records.sort(key=lambda r: (r["beyond"] is None, -(r["beyond"] or 0), -(r["mean"] or 0)))
    settings = {}
    try:
        wide = _uns_frame(path, f"{label}_settings")
        at, _ = _tested_across(path, f"{label}_settings_across", work, said)
        for (kind, radius, purity), rows in wide.groupby([wide["type"].astype(str), "radius", "purity"], sort=True):
            if kind not in fixed:
                one = {"beyond": middle(rows["beyond"]), **tested(at, f"{kind}::{radius:g}::{purity:g}")}
                settings.setdefault(kind, []).append(
                    [float(radius), float(purity), _num(one["beyond"], 5), _num(one["p_adjusted"], 6)])
    except KeyError:
        pass
    return {"types": records, "across": across, "settings": settings, "fixed": fixed,
            "least": int(k.get("minPatch") or 1), "purity": k.get("purity"), "radius": _finite_num(k.get("radius"))}


def aggregates_summary(path, label, work, eff):
    """Cell aggregates: each cell type's cells in a patch of their own, image by image, beside the share chance gives,
    and its patches (`aggregates_patches`). From an older SCIMAP Pro, the cells in each aggregate per image, and
    nothing tested."""
    from plexora.plugins.scimap.server import headlines

    table = counts_by_image(path, label, work)
    kinds = natural([c for c in table.columns if c != BELOW_PURITY]) + \
        ([BELOW_PURITY] if BELOW_PURITY in table.columns else [])
    rows, per_image = [], {}
    for image in natural(table.index):
        total = float(table.loc[image].sum())
        per_image[image] = {k: int(table.loc[image, k]) for k in kinds}
        for k in kinds:
            n = int(table.loc[image, k])
            if n:
                rows.append([image, "below purity" if k == BELOW_PURITY else k, n,
                             _num(100 * n / total, 2) if total else None])
    k = (eff or {}).get("kwargs") or {}
    found = aggregates_patches(path, label, work, eff)
    made = headlines.aggregates(per_image, purity=k.get("purity"), reach=_reach(eff, work), below=BELOW_PURITY,
                                column=((eff or {}).get("inputs") or {}).get("source"), found=found,
                                sample_word=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    columns = [{"key": "image", "label": "Image"}, {"key": "aggregate", "label": "Aggregate of"},
               {"key": "cells", "label": "Cells", "num": True}, {"key": "share", "label": "% of the image", "num": True}]
    out = {**made, "images": list(per_image), "kinds": [k for k in kinds if k != BELOW_PURITY]}
    if found:
        columns, rows = _patch_table(path, label)
        params = _uns_dict(path, f"{label}_params")
        out.update(patches=found, experimental_unit=interaction_unit(params, found["across"]))
    return {**out, "table": {"columns": columns, "rows": rows}}


def _patch_table(path, label) -> tuple:
    """One row per image and cell type: its cells, the share of them in a patch and by chance, and its patches."""
    table, chance = _uns_frame(path, label), _uns_frame(path, f"{label}_chance")
    table = table.assign(expected=chance["expected"].to_numpy(), beyond=chance["beyond"].to_numpy())
    columns = [{"key": "image", "label": "Image"}, {"key": "type", "label": "Cell type"},
               {"key": "cells", "label": "Cells", "num": True},
               {"key": "share", "label": "% in a patch", "num": True},
               {"key": "expected", "label": "% by chance", "num": True},
               {"key": "beyond", "label": "Points above chance", "num": True},
               {"key": "patches", "label": "Patches", "num": True},
               {"key": "median", "label": "Cells in the median patch", "num": True},
               {"key": "largest", "label": "Cells in the largest", "num": True}]
    try:
        density = _uns_frame(path, f"{label}_density_samples")
        columns.insert(7, {"key": "density", "label": "Patches per mm²", "num": True})
    except KeyError:
        density = None
    order = {name: i for i, name in enumerate(natural(set(table["image"].astype(str))))}
    rows = []
    for r in sorted(table[table["cells"] > 0].to_dict("records"), key=lambda r: order[str(r["image"])]):
        row = [str(r["image"]), str(r["type"]), int(r["cells"])]
        row += [None if _finite_num(r[c]) is None else _num(100 * float(r[c]), 2) for c in ("share", "expected", "beyond")]
        row.append(int(r["patches"]))
        if density is not None:
            row.append(_num(density.loc[row[0], row[1]], 3) if row[0] in density.index else None)
        rows.append(row + [_num(r["median"], 1), int(r["largest"]) or None])
    return columns, rows


def patches_held(path, label) -> dict:
    """What a Cell aggregates step's views open with: its cell types, those furthest above chance first (`types`), the
    ones that can be compared with it (`scored`), and how many have a patch (`formed`)."""
    out = {"types": [], "scored": [], "formed": 0}
    try:
        long, sizes = _uns_frame(path, f"{label}_chance"), _uns_frame(path, f"{label}_patches")
    except KeyError:
        return out
    beyond = long.assign(type=long["type"].astype(str)).groupby("type", sort=False)["beyond"]
    order = beyond.median().to_frame("median").assign(mean=beyond.mean()).sort_values(
        ["median", "mean"], ascending=False, kind="stable")
    out["types"] = [str(t) for t in order.index]
    out["scored"] = [str(t) for t in order.index[order["median"].notna()]]
    out["formed"] = int(sizes["type"].astype(str).nunique())
    return out


def hotspots_shared(path, label, work, eff) -> dict | None:
    """What a Hotspots step found about several at once, as SCIMAP Pro stored it: the places where the chosen are hot
    together (`{label}_together`), how often each pair's hotspots meet against chance (`{label}_overlap`, a median
    over the images), and the test of that across the replicates (`{label}_across`). None for one mapped alone or a
    SCIMAP Pro without it."""
    try:
        meets = _uns_frame(path, f"{label}_overlap")
    except KeyError:
        return None
    from plexora.plugins.scimap.server import lexicon

    shown, k = (eff or {}).get("display") or {}, (eff or {}).get("kwargs") or {}
    across, tests = None, None
    try:
        tests = _uns_frame(path, f"{label}_across")
        params = _uns_dict(path, f"{label}_across_params")
        unit = str(params.get("unitOfReplication") or params.get("sampleBy") or "")
        if not unit or unit == (work or {}).get("image_column", "imageid"):
            unit = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
        across = {"n": int(params.get("nReplicates") or 0), "unit": unit,
                  "column": str(params.get("unitOfReplication") or params.get("sampleBy") or ""), "min_p": _num(params.get("minP"), 4),
                  "can_reach_alpha": bool(params.get("canReachAlpha")), "tested": True,
                  "test": "signed-rank, each pair's log ratio against 0"}
    except KeyError:
        pass

    def record(name, row):
        out = {"key": str(name), "a": str(row.get("a")), "b": str(row.get("b") or ""),
               "log2": _finite_num(row.get("log2Ratio")), "overlap": _finite_num(row.get("overlap")),
               "expected": _finite_num(row.get("expected")), "images": _count(row.get("nImages")),
               "above": _count(row.get("nAbove")), "p_adjusted": None, "n": None}
        if tests is not None and name in tests.index:
            test = tests.loc[name]
            if str(test.get("test", "")) != "insufficient":
                out.update(p_adjusted=_finite_num(test.get("pval_adj")), n=int(test.get("n") or 0),
                           log2=_finite_num(test.get("median")))
        return out

    records = [record(name, row) for name, row in meets.iterrows()]
    members = [str(n) for n in k.get("together") or ()]
    out = {"pairs": [r for r in records if r["b"]], "across": across, "members": members,
           "least": int(shown.get("at_least") or len(members)), "name": shown.get("together"),
           "fixed": [str(n) for n in k.get("fixed") or ()], "marker": shown.get("what") == "marker"}
    if members:
        held = _uns_frame(path, f"{label}_together")
        hot, cells = held["hot"].astype(int), held["nCells"].astype(int)
        whole = next((r for r in records if not r["b"]), None)
        if whole is None:
            whole = next((r for r in out["pairs"] if {r["a"], r["b"]} == set(members)), None)
        out.update(whole=whole, set={
            "images": len(held), "images_with": int((hot > 0).sum()), "hot": int(hot.sum()),
            "share": float(hot.sum() / max(int(cells.sum()), 1)),
            "rows": [{"image": str(i), "hot": int(h), "cells": int(n)} for i, h, n in zip(held["image"], hot, cells)]})
    return out


#: How far below the expected count, in standard errors, a neighborhood with none of a type has to be to stand out
#: among thousands of cells.
COLD_Z = 3.5


def _neighbors_within(path, radius, k, work, cells=400, images=6) -> float:
    """The other cells within `radius` of a cell, the median over some cells of a few images."""
    from scipy.spatial import cKDTree

    xy = np.column_stack([np.asarray(obs_column(path, k.get(key) or work.get(held) or usual), dtype=float) for key, held, usual in (
        ("xCoordinate", "x_column", "X_centroid"), ("yCoordinate", "y_column", "Y_centroid"))])
    image = np.asarray(obs_column(path, k.get("imageId") or work.get("image_column") or "imageid")).astype(str)
    names, rng, found = np.unique(image), np.random.default_rng(0), []
    for name in names[np.unique(np.linspace(0, len(names) - 1, min(images, len(names))).astype(int))]:
        here = xy[(image == name) & np.isfinite(xy).all(axis=1)]
        if len(here) > 1:
            some = here[rng.choice(len(here), min(cells, len(here)), replace=False)]
            found.append(cKDTree(here).query_ball_point(some, radius, return_length=True) - 1)
    return float(np.median(np.concatenate(found))) if found else 0.0


def cold_unseen(path, names, eff, work, alpha=0.05) -> str | None:
    """What to say when no cell can be cold for a type: with few neighbors, none of a type that is a small part of the
    cells is nothing unusual, so an empty map of cold spots says nothing. The radius that would show them is named."""
    from scipy.stats import norm

    from plexora.plugins.scimap.server import headlines, tools, views

    k = (eff or {}).get("kwargs") or {}
    radius, source = _finite_num(k.get("radius")), ((eff or {}).get("inputs") or {}).get("source")
    if not radius or not source:
        return None
    try:
        kinds = np.asarray(obs_column(path, source)).astype(str)
        neighbors = _neighbors_within(path, radius, k, work)
    except KeyError:
        return None
    if not neighbors or not len(kinds):
        return None
    least, unseen = float(norm.isf(alpha / 2)), []
    for name in names:
        share = float((kinds == name).mean())
        if 0 < share < 1 and (neighbors * share / (1 - share)) ** 0.5 < least:
            unseen.append((share, name))
    if not unseen:
        return None
    share, name = min(unseen)
    more = radius * (COLD_Z ** 2 * (1 - share) / share / neighbors) ** 0.5
    um = views._um_per_px(work)  # noqa: SLF001
    step = 5 / um if um else 5
    more = float(np.ceil(more / step) * step)
    who = headlines._and([n for _s, n in sorted(unseen, reverse=True)][:4])  # noqa: SLF001
    return (f"This radius cannot show cold spots of {who}: a cell has about {neighbors:.0f} neighbors, and none of them "
            f"being {name} is usual for a type that is {100 * share:.0f}% of the cells. " if share >= 0.005 else
            f"This radius cannot show cold spots of {who}: they are too few to be missed. ") + (
            f"About {tools.length_said(more, k, work)} would show them.")


def hotspots_summary(path, label, work, eff):
    """Hotspots: SCIMAP Pro's table (`uns[label]`), one row per thing mapped and image: the hot and cold cells
    after the false discovery rate within that image, and their shares."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label).reset_index()
    params = _uns_dict(path, f"{label}_params")
    feature = "feature" if "feature" in frame.columns else frame.columns[0]
    records = [{"feature": str(r.get(feature)), "image": str(r.get("image")), "hot": _count(r.get("hot")),
                "cold": _count(r.get("cold")), "cells": _count(r.get("nCells"))} for r in frame.to_dict("records")]
    records.sort(key=lambda r: (r["feature"], r["image"]))
    rows = [[r["feature"], r["image"], r["hot"], r["cold"],
             _num(100 * r["hot"] / r["cells"], 2) if r["cells"] else None,
             _num(100 * r["cold"] / r["cells"], 2) if r["cells"] else None, r["cells"]] for r in records]
    k = (eff or {}).get("kwargs") or {}
    marker = bool(((eff or {}).get("inputs") or {}).get("marker"))
    shared = hotspots_shared(path, label, work, eff)
    made = headlines.hotspots(records, alpha=_finite_num(params.get("alpha")) or _finite_num(k.get("alpha")) or 0.05,
                              reach=_reach(eff, work), marker=marker, shared=shared,
                              column=((eff or {}).get("inputs") or {}).get("source"),
                              sample_word=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    # Type by type: a common one with cold cells says nothing of a rare one with none, or a stray few.
    cold, over = {}, {}
    for r in records:
        cold[r["feature"]] = cold.get(r["feature"], 0) + (r["cold"] or 0)
        over[r["feature"]] = over.get(r["feature"], 0) + (r["cells"] or 0)
    without = sorted(name for name, n in cold.items() if n <= 0.001 * over[name])
    unseen = cold_unseen(path, without, eff, work) if without and not marker else None
    if unseen:
        made["notes"] = [{"text": unseen, "kind": "caveat"}, *(made.get("notes") or ())]
    columns = [{"key": "feature", "label": "Marker" if marker else "Cell type"}, {"key": "image", "label": "Image"},
               {"key": "hot", "label": "Hot cells", "num": True}, {"key": "cold", "label": "Cold cells", "num": True},
               {"key": "pct_hot", "label": "% hot", "num": True}, {"key": "pct_cold", "label": "% cold", "num": True},
               {"key": "cells", "label": "Cells", "num": True}]
    if shared and shared.get("members"):
        # The shared hotspots as rows of the same table, first.
        rows = [[shared["name"], r["image"], r["hot"], None,
                 _num(100 * r["hot"] / r["cells"], 2) if r["cells"] else None, None, r["cells"]]
                for r in shared["set"]["rows"]] + rows
    return {**made, "names": sorted({r["feature"] for r in records}), "shared": shared,
            "experimental_unit": interaction_unit(params, (shared or {}).get("across")),
            "table": {"columns": columns, "rows": rows}}


#: Labels that name no cell type: an interaction map does not open on them.
from plexora.plugins.scimap.server.headlines import NOT_A_TYPE as _NOT_A_TYPE  # noqa: E402


@functools.lru_cache(maxsize=8)
def _ranked(path, stamp, label, floor) -> tuple:
    import pandas as pd

    frame = _uns_frame(path, label)
    if not hasattr(frame, "columns") or not {"phenotype", "neighbour_phenotype", "logRatio"} <= set(frame.columns):
        return ()
    # By code, not by string: 40 cell types over 300 images are half a million rows.
    a, b = (frame[k].astype("category") for k in ("phenotype", "neighbour_phenotype"))
    names = sorted({*map(str, a.cat.categories), *map(str, b.cat.categories)})
    place = {name: i for i, name in enumerate(names)}
    a, b = (np.array([place[str(v)] for v in k.cat.categories] + [-1])[k.cat.codes.to_numpy()] for k in (a, b))
    skip = np.array([name.lower() in _NOT_A_TYPE for name in names] + [True])
    ratio = frame["logRatio"].to_numpy(dtype=float)
    keep = np.isfinite(ratio) & ~skip[a] & ~skip[b]
    if "expected" in frame.columns:
        keep &= frame["expected"].to_numpy(dtype=float) >= floor
    if not keep.any():
        return ()
    low, high = np.minimum(a, b)[keep], np.maximum(a, b)[keep]
    grouped = pd.Series(ratio[keep]).groupby(low.astype(np.int64) * len(names) + high)
    image = frame["image"].astype("category").cat.codes.to_numpy()[keep] if "image" in frame.columns \
        else np.zeros(int(keep.sum()), dtype=int)
    images = pd.Series(image).groupby(low.astype(np.int64) * len(names) + high).nunique()
    table = pd.DataFrame({"median": grouped.median(), "images": images}).sort_values("median", ascending=False)
    return tuple((names[key // len(names)], names[key % len(names)], float(row.median), int(row.images))
                 for key, row in zip(table.index, table.itertuples()))


def interaction_ranked(path, label, *, floor=3.0) -> tuple:
    """Every pair of a Cell-cell interaction step, most together first: `(kind, kind, median log ratio, images)`
    over the images where chance expects at least `floor` neighbor pairs (SCIMAP Pro's own floor for a square it
    can judge). A pair and its mirror are one."""
    path = str(path)
    return _ranked(path, os.stat(path).st_mtime_ns, label, floor)


@functools.lru_cache(maxsize=8)
def _distance_ranked(path, stamp, label, least) -> tuple:
    import pandas as pd

    frame = _uns_frame(path, f"{label}_null")
    if not hasattr(frame, "columns") or not {"source", "target", "log2Ratio"} <= set(frame.columns):
        return ()
    ratio = frame["log2Ratio"].to_numpy(dtype=float)
    keep = np.isfinite(ratio)
    if "nTarget" in frame.columns:
        keep &= frame["nTarget"].to_numpy(dtype=float) >= least
    if not keep.any():
        return ()
    # Categories, not strings: 40 cell types over 300 images are half a million rows.
    held = pd.DataFrame({"a": frame["source"].astype("category").cat.as_unordered(),
                         "b": frame["target"].astype("category").cat.as_unordered(), "ratio": ratio})[keep]
    table = held.groupby(["a", "b"], observed=True)["ratio"].agg(["median", "size"]).sort_values("median")
    return tuple((str(a), str(b), -float(row.median), int(row.size))
                 for (a, b), row in zip(table.index, table.itertuples())
                 if not {str(a).lower(), str(b).lower()} & _NOT_A_TYPE)


def distance_ranked(path, label, *, least=20) -> tuple:
    """Every pair of a Spatial distance step with shuffles, closest against chance first: `(from, to, -median log2
    ratio, images)` over the images with at least `least` cells to measure to. The sign is turned so that above 0 is
    together, as `interaction_ranked` has it."""
    path = str(path)
    return _distance_ranked(path, os.stat(path).st_mtime_ns, label, least)


def distance_evidence(path, label, across=None, least=20) -> dict:
    """What each cell of the distance matrix against chance rests on, for its hover: `{(from, to): (p, n)}`. With the
    step's test across images (`across`), its adjusted p and the replicates counted; otherwise the images read. Each
    direction is its own pair."""
    out = {(a, b): (None, n) for a, b, _median, n in distance_ranked(path, label, least=least)}
    if across:
        try:
            table = _uns_frame(path, across)
        except KeyError:
            return out
        for name, row in table.iterrows():
            a, _, b = str(name).partition("::")
            tested = str(row.get("test", "")) != "insufficient"
            out[(a, b)] = (_num(row.get("pval_adj"), 12) if tested else None, int(row.get("n") or 0))
    return out


def leading_pairs(ranked, count, firsts=None, seconds=None, directed=False) -> list:
    """The `count` pairs furthest from chance, half together and half apart (one side's spare places go to the
    other), most together first. Of two different types, read in at least half as many images as the best-read
    pair. `firsts` and `seconds` keep the pairs with one of the first on one side and one of the second on the
    other (`directed`: from one of the first to one of the second); a type beside itself only when it is named on
    both."""
    firsts, seconds = (set(map(str, v)) if v else None for v in (firsts, seconds))

    def fits(a, b):
        if a == b and not (firsts and seconds):
            return False
        return any((firsts is None or x in firsts) and (seconds is None or y in seconds)
                   for x, y in (((a, b),) if directed else ((a, b), (b, a))))

    held = [row for row in ranked if fits(row[0], row[1])]
    most = max((row[3] for row in held), default=0)
    held = [row for row in held if row[3] * 2 >= most]
    up, down = [row for row in held if row[2] > 0], [row for row in held if row[2] <= 0]
    half = (count + 1) // 2
    n = min(len(up), max(half, count - len(down)))
    return [(row[0], row[1]) for row in up[:n] + (down[-(count - n):] if count > n else [])]


def interaction_top(path, label, *, least=10):
    """The pair of two cell types the Cell-cell interaction step found most enriched against chance: the highest
    median `logRatio` over the images where the pair met at least `least` times. Its Image overlay and Tissue map
    open on it (owner, 2026-12-11: the overlay opened on every type, which drew no pair). None when nothing
    qualifies."""
    frame = _uns_frame(path, label)
    if not hasattr(frame, "columns") or not {"phenotype", "neighbour_phenotype", "logRatio"} <= set(frame.columns):
        return None
    a = frame["phenotype"].astype(str)
    b = frame["neighbour_phenotype"].astype(str)
    kinds = {name: re.sub(r" \(likely\)$", "", name) for name in {*a.unique(), *b.unique()}}
    keep = (a.map(kinds) != b.map(kinds)) & ~a.str.lower().isin(_NOT_A_TYPE) & ~b.str.lower().isin(_NOT_A_TYPE)
    if "observed" in frame.columns:
        keep &= frame["observed"].astype(float) >= least
    ratio = frame["logRatio"].astype(float)
    keep &= np.isfinite(ratio.to_numpy())
    if not keep.any():
        return None
    grouped = ratio[keep].groupby([a[keep], b[keep]], sort=False)
    median, images = grouped.median(), grouped.size()
    # A pair met in one image of twenty is not the step's finding: at least half of the most any pair has.
    median = median[images * 2 >= images.max()]
    best = median.idxmax()
    return (str(best[0]), str(best[1])) if median[best] > 0 else None


def distance_top(path, label, *, least=20):
    """The pair of two cell types the Spatial distance step found closest against chance: the lowest median
    `log2Ratio` over the images holding at least `least` cells of the To type. Its Image overlay and Tissue map open
    on it, as interaction's do. None without shuffles, or when no pair is closer than chance."""
    from plexora.plugins.scimap.server import headlines

    try:
        frame = _uns_frame(path, f"{label}_null")
    except KeyError:
        return None
    if not hasattr(frame, "columns") or not {"source", "target", "log2Ratio"} <= set(frame.columns):
        return None
    a = frame["source"].astype(str)
    b = frame["target"].astype(str)
    ratio = frame["log2Ratio"].astype(float)
    keep = (a != b) & ~a.str.lower().isin(_NOT_A_TYPE) & ~b.str.lower().isin(_NOT_A_TYPE)
    keep &= np.isfinite(ratio.to_numpy())
    if "nTarget" in frame.columns:
        keep &= frame["nTarget"].astype(float) >= least
    if not keep.any():
        return None
    grouped = ratio[keep].groupby([a[keep], b[keep]], sort=False)
    median, images = grouped.median(), grouped.size()
    if {"nSource", "nTarget"} <= set(frame.columns):
        # Two types the headline would name (enough cells in a typical image), when any are closer than chance.
        cells = frame.loc[keep, ["nSource", "nTarget"]].astype(float).min(axis=1)
        filled = cells.groupby([a[keep], b[keep]], sort=False).median() >= headlines.KIND_FLOOR["cells"]
        if ((median < 0) & filled).any():
            median, images = median[filled], images[filled]
    # A pair met in one image of twelve is not the step's finding: at least half of the most any pair has.
    median = median[images * 2 >= images.max()]
    best = median.idxmin()
    return (str(best[0]), str(best[1])) if median[best] < 0 else None


def hotspots_top(path, label):
    """The cell type or marker the Hotspots headline names first: its tissue map opens on it."""
    from plexora.plugins.scimap.server import headlines

    frame = _uns_frame(path, label).reset_index()
    feature = "feature" if "feature" in frame.columns else frame.columns[0]
    rows = [{"feature": str(r.get(feature)), "hot": _count(r.get("hot")), "cold": _count(r.get("cold")),
             "cells": _count(r.get("nCells"))} for r in frame.to_dict("records")]
    ranked = headlines.hotspot_rank(rows)
    return ranked[0][0] if ranked and (ranked[0][1]["hot"] or ranked[0][1]["cold"]) else None


def zone_held(path, label, across=None) -> dict:
    """What a Proximity score's views open with: whether any two of its types (`any`) and all of them (`whole`) could be
    compared with chance somewhere, how many replicates the whole set's test counts (`n`), and its images, largest zone
    first (`images`)."""
    out = {"any": False, "whole": False, "n": None, "images": []}
    try:
        shares = _uns_frame(path, label)["Proximity Volume"].fillna(-1.0)
        out["images"] = [str(i) for i in shares.sort_values(ascending=False, kind="stable").index]
        frame = _uns_frame(path, f"{label}_overlap")
        held = frame["log2Ratio"].notna()
        whole = frame["nTypes"] == frame["nTypes"].max()
        out.update(any=bool(held.any()), whole=bool(held[whole].any()))
        if across and len(frame):
            tests = _uns_frame(path, across)
            name = str(frame.loc[whole, "types"].iloc[0])
            out["n"] = _count(tests.loc[name, "n"]) if name in tests.index else None
    except KeyError:
        pass
    return out


def _gradient_records(path, label) -> list:
    """SCIMAP Pro's trend table (`uns[label]`), one row per marker, kind of cell and image: `{feature, group, image,
    rho, p, cells}`, `p` adjusted within the image."""
    frame = _uns_frame(path, label).reset_index()
    feature = "feature" if "feature" in frame.columns else frame.columns[0]
    group = frame["group"].astype(str) if "group" in frame.columns else ["all"] * len(frame)
    return [{"feature": str(f), "group": str(g), "image": str(i), "rho": _finite_num(r), "p": _finite_num(p),
             "cells": _count(n)} for f, g, i, r, p, n in zip(frame[feature], group, frame["image"], frame["rho"],
                                                             frame["pval_adj"], frame["nCells"])]


def _gradient_trends(path, label) -> list:
    """The step's test across patients, one entry a trend: `{marker, cells, n, median, p, near, far, light, carrier}`;
    empty without one."""
    from plexora.plugins.scimap.server import gradientfigs

    test = gradientfigs.across(path, label)
    carry = gradientfigs.carriers(path, label) if test else {}
    return [{"marker": m, "cells": g, **row, "light": gradientfigs.own_light(path, label, m, g, row["median"]),
             "carrier": carry.get(m) == g}
            for (m, g), row in (test or {"rows": {}})["rows"].items() if row["median"] is not None]


def gradients_top(path, label):
    """`(marker, cells)` a Distance gradients headline names: its views open on it. The cells as the page lists
    them ("All cells")."""
    from plexora.plugins.scimap.server import gradientfigs, headlines

    trends = headlines.trend_rank(_gradient_trends(path, label))
    if trends:
        return trends[0]["marker"], gradientfigs.said_cells(trends[0]["cells"])
    ranked = headlines.gradient_rank([r for r in _gradient_records(path, label) if r["group"] == "all"])
    return (ranked[0][0] if ranked else None), gradientfigs.EVERY_SAID


def gradients_summary(path, label, work, eff):
    """Distance gradients: each marker's trend against the distance to the structure, over all cells and inside each
    cell type, tested across the patients (`tl.summarizeSamples`); with fewer than three images, each image's own
    trends (Spearman), described and not tested. And the images left out (no structure there, or too few cells)."""
    from plexora.plugins.scimap.server import gradientfigs, headlines, units

    params = _uns_dict(path, f"{label}_params")
    k = (eff or {}).get("kwargs") or {}
    inputs = (eff or {}).get("inputs") or {}
    reference = inputs.get("reference") or k.get("referenceValue") or params.get("referenceValue")
    measured = natural(gradientfigs.samples(path, label).index)
    left_out = [str(i) for i in work.get("images") or [] if str(i) not in set(measured)]
    um = (work or {}).get("coordinate_unit") == "um" or k.get("xCoordinate") == units.X_UM
    unit = "µm" if um else "px"
    words = headlines._words(work)  # noqa: SLF001
    sample, feature = words.get("sample") or "image", words.get("feature") or "marker"
    near, far = _finite_num(k.get("minDistance")), _finite_num(k.get("maxDistance"))
    reach = (f", cells {near:g} to {far:g} {unit} away" if near and far else f", cells within {far:g} {unit}" if far
             else f", cells beyond {near:g} {unit}" if near else "")
    measured_cells = params.get("nCells")
    base = {"reference": reference, "images": measured, "left_out": left_out,
            **({"n_cells": int(measured_cells)} if isinstance(measured_cells, (int, np.integer)) else {})}
    test, trends = gradientfigs.across(path, label), _gradient_trends(path, label)
    if trends:
        word = test["unit"] if test["unit"] and test["unit"] != (work.get("image_column") or "imageid") else sample
        made = headlines.trends(trends, reference, n=test["n"], unit=word, min_p=test["min_p"], reach=reach,
                                left_out=left_out, min_cells=k.get("minCells"), column=inputs.get("source"),
                                types=inputs.get("labels") if k.get("groupBy") else None, feature_word=feature,
                                sample_word=sample)
        many = headlines.plural(2, word)
        rows = [[t["marker"], gradientfigs.said_cells(t["cells"]), _num(t["median"], 3), t["near"], t["far"], t["n"],
                 _sig(t["p"]), "yes" if t["light"] else ""] for t in headlines.trend_rank(trends)]
        columns = [{"key": "feature", "label": feature.capitalize()}, {"key": "cells", "label": "In cells"},
                   {"key": "rho", "label": "Median trend (ρ)", "num": True},
                   {"key": "near", "label": "Falls in", "num": True},
                   {"key": "far", "label": "Rises in", "num": True},
                   {"key": "n", "label": many.capitalize(), "num": True},
                   {"key": "p", "label": "Adjusted p", "num": True},
                   {"key": "light", "label": f"Could be light from {headlines.feature_name(reference, inputs.get('source'))}"}]
        return {**made, **base, "names": list(dict.fromkeys(t["marker"] for t in headlines.trend_rank(trends))),
                "trends": [{key: t[key] for key in ("marker", "cells", "median", "p", "n", "near", "far", "light", "carrier")}
                           for t in headlines.trend_rank(trends)][:MAX_TRENDS], "tested_unit": word,
                "experimental_unit": {"unit": word, "nReplicates": test["n"]},
                "table": {"columns": columns, "rows": rows}}
    records = [r for r in _gradient_records(path, label) if r["rho"] is not None]
    over_all = [r for r in records if r["group"] == "all"]
    made = headlines.gradients(over_all, reference, far=reach, left_out=left_out, min_cells=k.get("minCells"),
                               column=inputs.get("source"), sample_word=sample, feature_word=feature)
    order = {f: i for i, (f, _rows) in enumerate(headlines.gradient_rank(over_all))}
    place = {img: i for i, img in enumerate(measured)}
    typed = any(r["group"] != "all" for r in records)
    records.sort(key=lambda r: (order.get(r["feature"], len(order)), place.get(r["image"], 0)))
    # No p: SCIMAP Pro's is over the cells of one image, which are not independent samples.
    rows = [[r["feature"], *([gradientfigs.said_cells(r["group"])] if typed else []), r["image"], _num(r["rho"], 3),
             r["cells"]] for r in records]
    columns = [{"key": "feature", "label": feature.capitalize()},
               *([{"key": "group", "label": "In cells"}] if typed else []),
               {"key": "image", "label": "Image"},
               {"key": "rho", "label": "Trend with distance (Spearman ρ)", "num": True},
               {"key": "cells", "label": "Cells measured", "num": True}]
    return {**made, **base, "names": list(order),
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "table": {"columns": columns, "rows": rows}}


#: The most trends the "In your result" lines read (the table holds them all).
MAX_TRENDS = 4000


def edge_types(path, label) -> list:
    """The cell types a Boundaries step scored at its region's edge, commonest first; [] for a step without one."""
    from plexora.plugins.scimap.server import resultpairs

    try:
        frame = _uns_frame(path, f"{label}{resultpairs.EDGE}")
    except KeyError:
        return []
    here = frame[frame["place"].astype(str) != "inner edge"]
    return [str(k) for k in here.groupby(here["phenotype"].astype(str))["cells"].sum()
            .sort_values(ascending=False, kind="stable").index]


def _edge_rows(path, label) -> tuple:
    """`(rows, across)` of a Boundaries step around one region: per cell type and place the typical log ratio, how
    many images or patients have more and fewer, and the adjusted p of the test across them (None without one)."""
    from plexora.plugins.scimap.server import headlines, resultpairs

    key = f"{label}_across"
    try:
        test, params = _uns_frame(path, key), _uns_dict(path, f"{key}_params")
        units = _samples_frame(path, key)
    except KeyError:
        test, params = None, {}
        units = _samples_frame(path, f"{label}{resultpairs.EDGE}")
    rows = []
    for name in units.columns:
        kind, _, place = str(name).rpartition(resultpairs.SEPARATOR)
        values = units[name].astype(float).dropna()
        if not kind or not len(values):
            continue
        held = test.loc[name] if test is not None and name in test.index else {}
        tested = len(held) and str(held.get("test", "")) != "insufficient"
        rows.append({"type": kind, "place": place, "log_ratio": float(values.median()),
                     "more": int((values > 0).sum()), "fewer": int((values < 0).sum()), "n": int(len(values)),
                     "p": _finite_num(held.get("pval")) if tested else None,
                     "p_adjusted": _finite_num(held.get("pval_adj")) if tested else None})
    n = int(params.get("nReplicates") or len(units))
    across = None if test is None else {
        "n": n, "min_p": _finite_num(params.get("minP")), "can_reach_alpha": bool(params.get("canReachAlpha")),
        "n_tested": sum(r["p_adjusted"] is not None for r in rows),
        "hits": sum(r["p_adjusted"] is not None and r["p_adjusted"] < headlines.ALPHA for r in rows)}
    return rows, across


def region_edge_summary(path, label, work, eff):
    """Boundaries around one region: which cell types stand at its edge more or less than their share of that side
    (`uns[label_edge]`), tested across patients when there are three images or more, and how much of the region is
    edge."""
    from plexora.plugins.scimap.server import headlines, lexicon, resultpairs

    k = (eff or {}).get("kwargs") or {}
    focus = str(k.get("focus"))
    params = _uns_dict(path, f"{label}{resultpairs.EDGE}_params")
    rows, across = _edge_rows(path, label)
    image = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
    unit = str(((eff or {}).get("across") or {}).get("replicate") or "")
    unit = image if not unit or unit == (work or {}).get("image_column", "imageid") else unit
    if across:
        across["unit"] = unit
    whole = _uns_frame(path, label)
    mine = whole[whole["region"].astype(str) == focus]
    shares = [float(v) for v in mine["shareOfRegion"]]
    made = headlines.region_edge(rows, across, focus=focus, shares=shares, reach=_reach(eff, work),
                                 foreign=_finite_num(k.get("minForeign")), sample_word=image,
                                 left_out=[v for v in str(params.get("exclude") or "").split(", ") if v],
                                 labels=((eff or {}).get("inputs") or {}).get("labels") or k.get("phenotype"))
    places = {p: i for i, p in enumerate(("outer edge", "inner edge", "inside"))}
    rows.sort(key=lambda r: (places.get(r["place"], 9), -r["log_ratio"]))
    said = {"inside": f"Inside {focus}", "inner edge": "Inner edge", "outer edge": "Outer edge"}
    columns = [{"key": "type", "label": "Cell type"}, {"key": "place", "label": "Where"},
               {"key": "ratio", "label": "Times expected", "num": True},
               {"key": "more", "label": f"{unit.capitalize()}s with more", "num": True},
               {"key": "fewer", "label": f"{unit.capitalize()}s with fewer", "num": True}]
    table = [[r["type"], said.get(r["place"], r["place"]), _num(2.0 ** r["log_ratio"], 2), r["more"], r["fewer"]]
             + ([_p_cell(r["p"]), _p_cell(r["p_adjusted"])] if across else []) for r in rows]
    if across:
        columns += [{"key": "p", "label": "p", "num": True}, {"key": "padj", "label": "Adjusted p", "num": True}]
    images = [str(i) for i in _uns_dict(path, f"{label}_rings").get("images", ())]
    return {**made, "images": images, "edges": rows, "focus": focus,
            "experimental_unit": {"unit": unit if across else params.get("unitOfReplication"),
                                  "nReplicates": across["n"] if across else params.get("nReplicates")},
            "table": {"columns": columns, "rows": table}}


def _say_areas(body, tool_id, path, label, work, eff, lead, column) -> None:
    """In how much of the tissue (or along how much of the edge), when the step looked: a sentence at the end of its
    headline, and the numbers for its views, "In your result" and the assistant."""
    from plexora.plugins.scimap.server import headlines, tissueshare

    held = tissueshare.found(path, label, tool_id, work, eff)
    if held is None:
        return
    said = tissueshare.note(held, tool_id, lead if isinstance(lead, (list, tuple)) else None, focus=body.get("focus"),
                            column=column, sample=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    body["share_of"] = {**held, "table": tissueshare.lead_table(held, tool_id, focus=body.get("focus"), column=column)}
    if said and body.get("headline"):
        body["headline"] = {**body["headline"], "rest": body["headline"]["rest"].rstrip() + " " + said}


def _say_cover(body, path, label, work, what, name=None) -> None:
    """How much of the tissue a step's places cover, beside its share of the cells: a line first among the notes, a
    column in the table where it has a row per image, and `cover` for the assistant."""
    from plexora.plugins.scimap.server import headlines, tissueshare

    held = tissueshare.covered(path, label)
    if not held:
        return
    body["cover"] = held
    name = name if name in held else next(iter(held))
    said = tissueshare.covered_said(held[name], what.format(name),
                                    sample=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    if said:
        body["notes"] = [{"text": said, "kind": "result"}, *(body.get("notes") or ())]


def _cover_column(table, held, after, image, name) -> dict:
    """`% of the tissue` in a step's table, right of the column `after`: `image` and `name` say, from a row by its
    column keys, whose it is."""
    keys = [c["key"] for c in table["columns"]]
    if not held or after not in keys:
        return table
    at = keys.index(after) + 1

    def share(row):
        by = dict(zip(keys, row))
        v = (held.get(str(name(by))) or {}).get("by_image", {}).get(str(image(by)))
        return None if v is None else _num(100 * v, 2)

    return {**table, "columns": [*table["columns"][:at], {"key": "tissue", "label": "% of the tissue", "num": True},
                                 *table["columns"][at:]],
            "rows": [[*row[:at], share(row), *row[at:]] for row in table["rows"]]}


def boundary_summary(path, label, work, eff):
    """Boundaries: SCIMAP Pro's interfaces (`uns[label]`), one row per image and ordered pair of regions -- the
    region's cells on its edge with the other, and their share of the region -- with the interface cells per
    image (its `obs[label]` column, counted by `pl.barplot`) and, given cell labels, what each interface holds
    (`uns[label_composition]`). Directed: a thin rim around a large region is most of the rim and little of it."""
    from plexora.plugins.scimap.server import headlines, tools

    if ((eff or {}).get("kwargs") or {}).get("focus") and edge_types(path, label):
        return region_edge_summary(path, label, work, eff)
    try:
        frame = _uns_frame(path, label)
        records = [{"image": str(r.get("image")), "region": str(r.get("region")), "faces": str(r.get("faces")),
                    "cells": _count(r.get("cells")), "share": _finite_num(r.get("shareOfRegion"))}
                   for r in frame.to_dict("records")]
    except (KeyError, AttributeError):
        records = []
    params = _uns_dict(path, f"{label}_params")
    counts = counts_by_image(path, label, work)
    per_image = {}
    for image in natural(counts.index):
        total = int(counts.loc[image].sum())
        inside = int(counts.loc[image, tools.INTERFACE]) if tools.INTERFACE in counts.columns else 0
        per_image[image] = (inside, total)
    try:
        composition = _uns_frame(path, f"{label}_composition").to_dict("records")
    except (KeyError, AttributeError):
        composition = None
    k = (eff or {}).get("kwargs") or {}
    made = headlines.boundary(records, per_image, composition=composition, regions=k.get("region") or "",
                              reach=_reach(eff, work), foreign=_finite_num(k.get("minForeign")),
                              labels=((eff or {}).get("inputs") or {}).get("labels") or k.get("phenotype"),
                              below=BELOW_PURITY,
                              sample_word=headlines._words(work).get("sample") or "image")  # noqa: SLF001
    order = {img: i for i, img in enumerate(natural({r["image"] for r in records}))}
    records.sort(key=lambda r: (order.get(r["image"], 0), -r["cells"], r["region"], r["faces"]))
    rows = [[r["image"], r["region"], r["faces"], r["cells"], _num(100 * r["share"], 2) if r["share"] is not None
             else None] for r in records]
    columns = [{"key": "image", "label": "Image"}, {"key": "region", "label": "Region"},
               {"key": "faces", "label": "Faces"}, {"key": "cells", "label": "Interface cells", "num": True},
               {"key": "share", "label": "% of the region's cells", "num": True}]
    return {**made, "images": list(per_image),
            "interface": {img: {"interface": i, "cells": t} for img, (i, t) in per_image.items()},
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "table": {"columns": columns, "rows": rows}}


def mixed_model_summary(path, label, work, eff):
    """Mixed model: SCIMAP Pro's table (`uns[label]`), one row per feature and non-reference group: the effect
    against the reference with its interval, the patients and images behind it, the variance between patients,
    and p only where it may be read; features not fitted say why (`test`)."""
    from plexora.plugins.scimap.server import headlines

    records, params = _stat_records(path, label)
    inputs, display = (eff or {}).get("inputs") or {}, (eff or {}).get("display") or {}
    composition = not inputs.get("result")
    pairs = None if composition else _result_pairs(eff, work)
    if pairs:
        records = [{**r, "feature": resultpairs.name(r["feature"], pairs)} for r in records]
    hand = _hand(work)
    sample = headlines._words(work).get("sample") or "image"  # noqa: SLF001
    groups = {str(g): int(n) for g, n in (display.get("groups") or {}).items()}
    made = headlines.mixed_model(records, params, pairs=pairs, groups=groups, images=display.get("images"),
                                 per_patient=display.get("per_patient"), composition=composition,
                                 column=inputs.get("source") if composition else None, hand=hand,
                                 sample_word=sample)
    order = sorted(records, key=lambda r: (_num(r.get("pval_adj"), 8) if _num(r.get("pval_adj"), 8) is not None
                                           else 2.0, -abs(_finite_num(r.get("effect")) or 0.0)))
    scale, digits = (100.0, 2) if composition else (1.0, 3)

    def scaled(v, digits):
        v = _finite_num(v)
        return None if v is None else _num(scale * v, digits)

    def _spread(variance):
        """How far the patients' own baselines lie apart, in the effect's unit (a standard deviation)."""
        v = _finite_num(variance)
        return None if v is None or v < 0 else _num(scale * math.sqrt(v), digits)

    test_words = {"randomIntercept": "Fitted", "varianceComponents": "Fitted",
                  "insufficient": "Too few patients", "failed": "No fit"}
    rows = [[r["feature"], str(r.get("group") or ""), scaled(r.get("effect"), digits), scaled(r.get("ci_low"), digits),
             scaled(r.get("ci_high"), digits)]
            + ([] if hand else [_p_cell(r.get("pval")), _p_cell(r.get("pval_adj"))])
            + [_num(r.get("nGroups"), 0), _num(r.get("nObs"), 0), _spread(r.get("groupVariance"))]
            + [test_words.get(str(r.get("test")), str(r.get("test") or ""))
               + ("; did not settle" if str(r.get("test")) in headlines.MIXED_FITTED
                  and str(r.get("converged")).lower() in ("false", "0") else "")]
            for r in order]
    word = headlines._replicate_word(str(params.get("nestedIn") or "patient"), "image")[0]  # noqa: SLF001
    patient = "patient" if word.startswith("value of ") else word
    columns = ([{"key": "type", "label": "Cell type" if composition else _tested_word("result", pairs)},
                {"key": "group", "label": f"Against {params.get('reference') or 'the reference'}"},
                {"key": "effect", "label": "Difference (points)" if composition else "Difference", "num": True},
                {"key": "lo", "label": "95% low", "num": True}, {"key": "hi", "label": "95% high", "num": True}]
               + ([] if hand else [{"key": "p", "label": "p", "num": True},
                                   {"key": "padj", "label": "Adjusted p", "num": True}])
               + [{"key": "patients", "label": f"n {patient}s", "num": True},
                {"key": "images", "label": f"n {sample}s", "num": True},
                {"key": "between", "label": f"{patient[:1].upper()}{patient[1:]} spread (SD)", "num": True},
                  {"key": "test", "label": "Fit"}])
    return {**made, "groups": list(groups), "per_group": list(groups.values()) or None,
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "table": {"columns": columns, "rows": rows}}


def fold_records(path, label, k=None) -> tuple:
    """Fold change's rows, `[{sample, feature, ratio, share, reference}]` (shares as fractions; the ratio infinite
    when the reference has none of the type, None when neither has any), and whether they are ratios of shares."""
    frame = _uns_frame(path, label)
    params = _uns_dict(path, f"{label}_params")
    try:
        shares = _samples_frame(path, label)
        shares.index = [str(i) for i in shares.index]
        shares.columns = [str(c) for c in shares.columns]
    except (KeyError, AttributeError):
        shares = None
    normalize = bool(params.get("normalize", (k or {}).get("normalize", True)))
    records = []

    def as_ratio(value):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return None
        return None if math.isnan(v) else v

    for sample, row in zip([str(i) for i in frame.index], frame.to_dict("records")):
        for feature, ratio in row.items():
            feature, ratio, share, reference = str(feature), as_ratio(ratio), None, None
            if shares is not None and sample in shares.index and feature in shares.columns:
                share = _finite_num(shares.at[sample, feature])
            if normalize and ratio is not None and share is not None:
                reference = 0.0 if ratio == math.inf else (share / ratio if ratio > 0 else None)
            records.append({"sample": sample, "feature": feature, "ratio": ratio, "share": share,
                            "reference": reference})
    return records, normalize


def _images_read(path, column, values, image) -> tuple:
    """The images holding any of a column's `values` and how many cells they give: what a Fold change set side by
    side, which can be two images of forty."""
    try:
        held = obs_column(path, column).astype(str)
        images = held if column == image else obs_column(path, image).astype(str)
    except KeyError:
        return None, None
    taken = np.isin(held, [str(v) for v in values])
    return natural(np.unique(images[taken]).tolist()), int(taken.sum())


def fold_change_summary(path, label, work, eff):
    """Fold change: SCIMAP Pro's ratios (`uns[label]`, one row per sample set against the reference, one column
    per cell type), with each sample's share from its compositions (`uns[label_samples]`) and the reference's
    share the ratio implies. Nothing is tested."""
    from plexora.plugins.scimap.server import headlines

    params = _uns_dict(path, f"{label}_params")
    k = (eff or {}).get("kwargs") or {}
    records, normalize = fold_records(path, label, k)
    inputs = (eff or {}).get("inputs") or {}
    image = (work or {}).get("image_column") or "imageid"
    by = k.get("imageId") or params.get("imageId") or image
    tally = None
    if by != image:
        # How many images each group set side by side holds: whether a test across them could have run.
        try:
            held, images = obs_column(path, by).astype(str), obs_column(path, image).astype(str)
            tally = {str(v): int(len(np.unique(images[held == str(v)])))
                     for v in dict.fromkeys([*(params.get("fromGroup") or k.get("fromGroup") or ()),
                                             *(str(r["sample"]) for r in records)])}
        except KeyError:
            tally = None
    made = headlines.fold_change(records, {**params, "fromGroup": params.get("fromGroup") or k.get("fromGroup"),
                                           "normalize": normalize, "imageId": by},
                                 pooled=by != image, sample_word=headlines._words(work).get("sample") or "image",  # noqa: SLF001
                                 column=inputs.get("source"), tally=tally)

    def log2(ratio):
        if ratio is None or ratio <= 0 or ratio == math.inf:
            return None
        return _num(math.log2(ratio), 3)

    order = sorted(records, key=lambda r: (r["sample"], -abs(log2(r["ratio"]) or 0.0), r["feature"]))
    rows = [[r["sample"], r["feature"], _sig(r["ratio"]) if r["ratio"] not in (None, math.inf) else None,
             log2(r["ratio"]), _num(100 * r["share"], 2) if r["share"] is not None else None,
             _num(100 * r["reference"], 2) if r["reference"] is not None else None,
             "Absent from the reference" if r["ratio"] == math.inf else
             ("Absent from both" if r["ratio"] is None and r["share"] == 0 else "")]
            for r in order]
    word = "Share" if normalize else "Count"
    columns = [{"key": "sample", "label": str(by) if by != image else "Image"},
               {"key": "type", "label": "Cell type"},
               {"key": "ratio", "label": f"{word} ratio", "num": True},
               {"key": "log2", "label": "log2 ratio", "num": True},
               {"key": "share", "label": "% here", "num": True},
               {"key": "ref", "label": "% in the reference", "num": True},
               {"key": "note", "label": "Note"}]
    ref = [str(v) for v in params.get("fromGroup") or k.get("fromGroup") or ()]
    samples = list(dict.fromkeys(r["sample"] for r in records))
    if len(samples) == 1 and len(ref) == 1:
        # One against one: the two are named over their own shares, not on every row.
        said = headlines.fold_words(by, samples, ref) if by != image else {}
        columns[4]["label"], columns[5]["label"] = (f"% in {said.get(v, v)}" for v in (samples[0], ref[0]))
        columns, rows = columns[1:], [r[1:] for r in rows]
    if not any(r[-1] for r in rows):
        columns, rows = columns[:-1], [r[:-1] for r in rows]
    images, cells = _images_read(path, by, [*(params.get("fromGroup") or k.get("fromGroup") or ()),
                                            *(r["sample"] for r in records)], image)
    return {**made, "samples": sorted({r["sample"] for r in records}),
            **({"images_read": images, "n_cells": cells} if images else {}),
            "experimental_unit": {"unit": params.get("unitOfReplication"), "nReplicates": params.get("nReplicates")},
            "table": {"columns": columns, "rows": rows}}


def _no_fold(row, groups, params, sample):
    """The table's note on a row SCIMAP Pro gave no fold (COMPUTATIONAL-R5-02)."""
    from plexora.plugins.scimap.server import headlines

    if not headlines.floored(row):
        return ""
    reference = str(params.get("reference") or "") or str(row.get("effect_reference") or "")
    replicate = str(params.get("unitOfReplication") or params.get("replicateBy") or "")
    _one, many = headlines._replicate_word(replicate, sample)  # noqa: SLF001
    return "No fold: " + headlines._absent(row, groups, reference, many)  # noqa: SLF001


def compare_described(path, eff, work):
    """Compare groups added with fewer than 3 samples per group (owner D14, UX-R5-19): each image's shares side
    by side by the group column, from SCIMAP Pro's `pl.barplot` numbers; no test, no p, no fold."""
    from plexora.plugins.scimap.server import headlines

    inputs = eff.get("inputs") or {}
    source, by = inputs.get("source"), inputs.get("by")
    body = composition(path, source, work, by=by, name_by=inputs.get("name_by"))
    groups = {}
    for image in body["images"]:
        g = (body.get("image_groups") or {}).get(image)
        if g:
            groups[g] = groups.get(g, 0) + 1
    # The gap between the group medians of each type, largest first: a description, not an effect.
    gaps = []
    if len(groups) >= 2:
        names = list(groups)
        for k, kind in enumerate(body["categories"]):
            medians = []
            for g in names:
                vals = [body["pcts"][i][k] for i, image in enumerate(body["images"])
                        if (body.get("image_groups") or {}).get(image) == g]
                medians.append(float(np.median(vals)) if vals else 0.0)
            gaps.append({"type": kind, "gap": max(medians) - min(medians)})
        gaps.sort(key=lambda r: -abs(r["gap"]))
    sample = headlines._words(work).get("sample") or "image"  # noqa: SLF001
    shown = eff.get("display") or {}
    counted = {"units": shown.get("groups"), "unit": shown["unit"]} if shown.get("unit") else {}
    body.update(headlines.compare_described(gaps, by, groups, sample_word=sample, hand=_hand(work), **counted))
    body["described"] = True
    return body


#: Most rows a ranked-gene table sends; the rest stay in the working file.
SVG_ROWS = 2000
#: The adjusted p below which SCIMAP Pro's plot marks a gene as patterned (its own default).
SVG_P = 0.05


_SVG_TOP = {}


def _svg_cohort(path, label, work, eff=None):
    """`(frame, params, controls)` of a run SCIMAP Pro can read over many images: one row per gene, most patterned
    first, with its median over the images (or patients), its lowest and highest, in how many it is past the control
    probes and the adjusted p of the test across them. None for an older SCIMAP Pro, or a run made by one."""
    from plexora.plugins.scimap.server import install

    if not install.variable_across():
        return None
    after = next((s for s in (eff or {}).get("after") or () if s.get("key") == "tl.summarizeSamples"), None)
    replicate = ((eff or {}).get("inputs") or {}).get("replicate")
    try:
        frame = scimappro_data("spatiallyVariableFeatures", path, label=label, kind="ranking",
                               nFeatures=max(1, len(work.get("markers") or ()) or SVG_ROWS),
                               significance=after["label"] if after else None, replicateBy=replicate)
    except (KeyError, ValueError):
        return None
    if "n" not in getattr(frame, "columns", ()):   # one row an image, not one over them
        return None
    return frame, _uns_dict(path, f"{label}_params"), after


def svg_top(path, label, work):
    """The step's most patterned feature, never a control probe: what the headline names first and the
    tissue map opens on (INTERPRETATION-R5-15). Cached on the file's mtime."""
    import os

    if not path or not label:
        return None
    key = (str(path), label, os.path.getmtime(path))
    if key not in _SVG_TOP:
        cohort = _svg_cohort(path, label, work)
        tops = [str(f) for f in cohort[0].index[:1]] if cohort else _svg_ranked(path, label, work)[2]
        _SVG_TOP.clear()
        _SVG_TOP[key] = tops[0] if tops else None
    return _SVG_TOP[key]


def _svg_ranked(path, label, work):
    """`(frame, params, tops, ranked)` of a Spatially variable genes run."""
    n = len(work.get("markers") or ()) or SVG_ROWS
    frame = scimappro_data("spatiallyVariableFeatures", path, label=label, nFeatures=n, pVal=SVG_P)
    params = _uns_dict(path, f"{label}_params")
    # Control probes are background, never a top gene (INTERPRETATION-11).
    controls = {str(c) for c in (params.get("controls") if params.get("controls") is not None else [])}
    ranked = frame.sort_values("rank")
    ranked = ranked[~ranked["feature"].astype(str).isin(controls)]
    # The rank is within each image: read in its order, the list jumped between images, each value from another
    # one ("CD4 (0.0086), CD68 (0.0071), PANCK (0.0041), SMA (0.0031), KI67 (0.0063)"). Ranked here by the
    # feature's median over the images instead (Geary's C: lower is more patterned).
    geary = bool(len(ranked)) and str(ranked["statistic"].iloc[0]) == "C"
    medians = ranked.groupby(ranked["feature"].astype(str))["value"].median().sort_values(ascending=geary)
    tops = [str(f) for f in medians.index[:10]]
    return frame, params, tops, ranked


def svg_cohort_summary(path, label, work, eff, cohort):
    """Spatially variable genes, one row per gene over every image: how patterned, in how many patients past the
    control probes, and whether that holds across them (`tl.summarizeSamples`). Within the cell types, beside the
    same gene with every cell as it is."""
    from plexora.plugins.scimap.server import headlines, lexicon

    frame, params, after = cohort
    words = _words(work)
    word = "Geary's C" if str(params.get("method")) == "geary" else "Moran's I"
    image = lexicon.words((work or {}).get("data_mode")).get("sample") or "image"
    unit = str(((eff or {}).get("inputs") or {}).get("replicate") or "")
    unit = image if not unit or unit == (work or {}).get("image_column", "imageid") else unit
    n_images = len(work.get("images") or ()) or 1
    n_units = int(frame["n"].max()) if len(frame) else 0
    across = None
    if after:
        test = _uns_dict(path, f"{after['label']}_params")
        across = {"n": int(test.get("nReplicates") or n_units), "unit": unit, "min_p": _finite_num(test.get("minP")),
                  "can_reach_alpha": bool(test.get("canReachAlpha")),
                  "n_tested": int(frame["pval_adj"].notna().sum()) if "pval_adj" in frame else 0,
                  "hits": int(frame["passes"].sum())}
    plain = ((eff or {}).get("inputs") or {}).get("against")
    beside = None
    if plain:
        other = _svg_cohort(path, plain, work, {"inputs": {"replicate": (eff["inputs"] or {}).get("replicate")}})
        beside = other[0] if other else None
    controls = "pastControls" in frame
    tops = [str(f) for f in frame.index[:10]]
    values = {str(f): _num(v, 4) for f, v in frame["value"].items()}
    made = headlines.svg_cohort(
        frame, word, params, across, features=words.get("features") or "genes", n_images=n_images,
        unit=unit, n_units=n_units, beside=beside, sample_word=image)
    columns = [{"key": "gene", "label": (words.get("feature") or "gene").capitalize()},
               {"key": "stat", "label": word + (" (median)" if n_units > 1 else ""), "num": True}]
    if beside is not None:
        columns.append({"key": "plain", "label": "Every cell", "num": True})
    if n_units > 1:
        columns += [{"key": "low", "label": "Lowest", "num": True}, {"key": "high", "label": "Highest", "num": True}]
    if controls:
        columns.append({"key": "past", "label": f"Past controls, of {n_units}" if n_units > 1 else "Past controls",
                        "num": n_units > 1})
    if across:
        columns.append({"key": "padj", "label": "Adjusted p", "num": True})
    rows = []
    for name, r in frame.head(SVG_ROWS).iterrows():
        row = [str(name), _num(r["value"], 4)]
        if beside is not None:
            row.append(_num(beside["value"].get(name), 4))
        if n_units > 1:
            row += [_num(r["low"], 4), _num(r["high"], 4)]
        if controls:
            row.append(int(r["pastControls"]) if n_units > 1 else "yes" if r["pastControls"] else "no")
        if across:
            row.append(_p_cell(r["pval_adj"]))
        rows.append(row)
    if len(frame) > SVG_ROWS:
        made["notes"].append({"text": f"The table shows the first {SVG_ROWS:,} of {len(frame):,}.", "kind": "caveat"})
    return {**made, "tops": tops, "column": None, "medians": {f: values.get(f) for f in tops}, "n_images": n_images,
            "experimental_unit": {"unit": unit if across else image, "nReplicates": across["n"] if across else n_images},
            "table": {"columns": columns, "rows": rows}}


def svg_summary(path, label, work, eff=None):
    """Spatially variable genes: SCIMAP Pro's ranked table (`pl.spatiallyVariableFeatures`, `returnData`), most
    organised first in each sample, with what it marks as patterned (adjusted p below `pVal`)."""
    from plexora.plugins.scimap.server import headlines

    cohort = _svg_cohort(path, label, work, eff)
    if cohort is not None:
        return svg_cohort_summary(path, label, work, eff, cohort)
    frame, params, tops, ranked = _svg_ranked(path, label, work)
    word = {"I": "Moran's I", "C": "Geary's C"}.get(str(frame["statistic"].iloc[0]) if len(frame) else "", "Statistic")
    values = {str(f): _num(v, 4) for f, v in
              ranked.groupby(ranked["feature"].astype(str))["value"].median().items()}
    n_images = int(ranked["image"].astype(str).nunique()) if "image" in ranked.columns else 1
    rows = [[str(r["feature"]), str(r["image"]), int(r["rank"]), _num(r["value"], 4), _num(r["zscore"], 3),
             _p_cell(r["pval_adj"])] for r in frame.head(SVG_ROWS).to_dict("records")]
    more = f" Showing the first {SVG_ROWS:,} rows." if len(frame) > SVG_ROWS else ""
    # SCIMAP Pro's own mark for a patterned feature in an image: adjusted p below its pVal (SVG_P).
    padj = ranked["pval_adj"].astype(float) if "pval_adj" in ranked.columns else None
    patterned = int(ranked.loc[padj < SVG_P, "feature"].astype(str).nunique()) if padj is not None else None
    made = headlines.svg(tops, values, word, params, len(set(ranked["feature"].astype(str))),
                         features=_words(work).get("features") or "genes", n_images=n_images, patterned=patterned)
    made["headline"]["rest"] += more
    return {**made,
            "tops": tops, "column": None, "medians": {f: values.get(f) for f in tops}, "n_images": n_images,
            "table": {"columns": [{"key": "gene", "label": "Gene"}, {"key": "image", "label": "Sample"},
                                  {"key": "rank", "label": "Rank", "num": True},
                                  {"key": "stat", "label": word, "num": True},
                                  {"key": "z", "label": "z-score", "num": True},
                                  {"key": "padj", "label": "Adjusted " + RANKS_ONLY, "num": True}],
                      "rows": rows}}


#: Rows a region analysis shows; the CSV of the table has them all.
REGION_ROWS = 500
#: How a p computed with cells as the observations is headed in a table (COMPUTATIONAL-R5-07): it orders the
#: rows and is not a finding.
RANKS_ONLY = "p (cells as observations; ranks only)"


def pooled_names(path, roi) -> dict:
    """`{category: [names]}` for the categories of a Regions column that hold
    several named regions (`<roi>_name` beside it): pooled when compared by
    category (BIOLOGIST-R5-12)."""
    if not roi or str(roi).endswith("_name"):
        return {}
    try:
        cats = np.asarray(obs_column(path, roi)).astype(str)
        names = np.asarray(obs_column(path, f"{roi}_name")).astype(str)
    except (KeyError, OSError):
        return {}
    out = {}
    for cat, name in set(zip(cats.tolist(), names.tolist())):
        if name in ("", "nan", "None") or cat in ("Outside", "No regions", "nan", ""):
            continue
        out.setdefault(cat, set()).add(name)
    return {cat: natural(sorted(v)) for cat, v in sorted(out.items()) if len(v) > 1}


def region_table(path, label, effect, noun, rest, p=0.05, headline=None, ranks_only=False, words=None):
    """A region analysis' table (`uns[label]`, SCIMAP Pro's own columns), the
    largest effects first. `ranks_only`: its p counts cells, and is left out. `headline(records, params)` writes the headline
    (`headlines.region_*`); without it, how many pass an adjusted p below `p`. `words(params)`: the columns shown and
    how each is headed, in order; every column by its own name without it."""
    frame = _uns_frame(path, label)
    if not hasattr(frame, "columns"):
        return {"headline": {"strong": "No table", "rest": " was written."}}
    import pandas as pd

    # SCIMAP Pro indexes a pseudobulk table by gene: keep the names as `feature`, the headline reads them.
    if not isinstance(frame.index, pd.RangeIndex) and "feature" not in frame.columns:
        frame = frame.rename_axis("feature").reset_index()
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
    names = {}
    whole = frame
    if ranks_only:
        # A p with the cells of one image as its observations is no test of the tissue (clumped cell types alone
        # pass it 66% of the time, 2027-01-01): the table holds the sizes, and no p.
        frame = frame.drop(columns=[c for c in ("pval", "pval_adj", "padj", "fdr", "qval") if c in frame.columns])
    if words is not None:
        names = words(_uns_dict(path, f"{label}_params"))
        frame = frame[[c for c in names if c in frame.columns]]
    columns = [{"key": str(c), "label": names.get(str(c), str(c)), "num": bool(str(frame[c].dtype)[0] in "fiu")}
               for c in frame.columns]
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
                   for r in whole.to_dict("records")]
        made = headline(records, _uns_dict(path, f"{label}_params"))
        made["headline"]["rest"] += more
        return {**made, "table": {"columns": columns, "rows": rows}}
    strong = (f"{hits:,} of {len(frame):,} {noun}" if hits is not None else f"{len(frame):,} rows")
    return {"headline": {"strong": strong, "rest": f" at an adjusted p below {p:g}, {rest}.{more}"
                         if hits is not None else f", {rest}.{more}"},
            "table": {"columns": columns, "rows": rows}}


def pseudobulk_table(path, label, kwargs, drawn=False) -> dict:
    """An `sp.roiPseudobulkDE` run's table and headline (Expression between ROIs; Marker expression comparing
    two values of its Group by column)."""
    from plexora.plugins.scimap.server import headlines

    target, reference = kwargs.get("target"), kwargs.get("reference")

    def words(params):
        kinds, mean = str(params.get("cellType") or ""), str(params.get("aggregate") or "") == "mean"
        what = "Mean log intensity" if mean else "Mean log CPM"
        few = (_finite_num(params.get("nReplicates")) or headlines.ACROSS_MIN) < headlines.ACROSS_MIN
        return {"feature": "Marker", **({kinds: "In cells"} if kinds else {}), "logFC": "Log difference",
                "meanTarget": f"{what}, {target}", "meanReference": f"{what}, {reference}",
                "nPairs": f"{(kwargs.get('replicateBy') or 'image').replace('imageid', 'image').capitalize()}s with both",
                # No p under the house minimum: the step describes.
                **({} if few else {"pval": "p", "pval_adj": "Adjusted p"})}

    return region_table(path, label, "logFC", "markers differ",
                        f"between {target} and {reference}, each "
                        f"{kwargs.get('replicateBy') or 'image'} counted once"
                        + (f", paired by {kwargs['pairBy']}" if kwargs.get("pairBy") else ""),
                        headline=lambda rows, params: headlines.region_expression(rows, target, reference,
                                                                                params, hand=drawn), words=words)


@functools.lru_cache(maxsize=16)
def _region_contrast(path, _stamp, label, across):
    from plexora.plugins.scimap.server import headlines, resultpairs

    if across:
        rows = _uns_frame(path, across)
        rows = rows[rows["test"].astype(str) != "insufficient"] if "test" in rows else rows
        held = [(*str(name).split(resultpairs.SEPARATOR, 1), _finite_num(r.get("median")), _finite_num(r.get("pval_adj")))
                for name, r in zip(rows.index, rows.to_dict("records")) if resultpairs.SEPARATOR in str(name)]
    else:
        rows = _uns_frame(path, label)
        middle = rows.groupby([rows["roi"].astype(str), rows["feature"].astype(str)])["log2Ratio"].median()
        held = [(roi, kind, _finite_num(v), None) for (roi, kind), v in middle.items()]
    best = {}
    for roi, kind, middle, p in held:
        # The strongest that passes, before a larger one that does not.
        rank = ((p is not None and p < headlines.ALPHA), abs(middle or 0.0))
        if roi not in best or rank > best[roi][0]:
            best[roi] = (rank, kind)
    return {"regions": natural({r for r, *_ in held}), "kinds": natural({k for _r, k, *_ in held}),
            "top": {roi: kind for roi, (_rank, kind) in best.items()}}


def region_contrast(path, label, across=None) -> dict | None:
    """The values of a split and the cell types Cell composition compared, and each value's strongest type; None for a
    run without its table."""
    import os

    try:
        return _region_contrast(str(path), os.stat(path).st_mtime_ns, label, across)
    except (KeyError, OSError, AttributeError):
        return None


def expression_contrast(path, label, by_type) -> dict:
    """The markers and cell types Marker expression compared between two regions, and the clearest of them."""
    try:
        frame = _uns_frame(path, label)
        genes = [str(g) for g in frame.index]
        kinds = [str(v) for v in frame[by_type]] if by_type and by_type in frame.columns else [None] * len(genes)
        size = frame["logFC"].astype(float).abs().fillna(0.0).to_numpy()
        passes = (frame["pval_adj"].astype(float) < 0.05).to_numpy()
    except (KeyError, AttributeError, OSError):
        return {"markers": [], "within": [], "top": None, "top_within": None}
    lead = max(range(len(genes)), key=lambda i: (passes[i], size[i]), default=None)
    return {"markers": natural(set(genes)), "within": natural({k for k in kinds if k is not None}),
            "top": None if lead is None else genes[lead], "top_within": None if lead is None else kinds[lead]}


def _region_rows(path, label) -> tuple:
    """`(rows, across)` of a split tested across the images (`tl.summarizeSamples` on its log ratios): per region and
    cell type the typical log ratio, how many patients are higher and lower, the median share or density on both
    sides, and the adjusted p. `([], None)` without the test."""
    from plexora.plugins.scimap.server import headlines, resultpairs

    key = f"{label}_across"
    try:
        test, params, units = _uns_frame(path, key), _uns_dict(path, f"{key}_params"), _samples_frame(path, key)
        each = _uns_frame(path, label)
    except KeyError:
        return [], None
    if "valueReference" in each.columns:
        middle = each.assign(roi=each["roi"].astype(str), feature=each["feature"].astype(str)) \
            .groupby(["roi", "feature"])[["value", "valueReference"]].median()
        middle = {k: (float(v.iloc[0]), float(v.iloc[1])) for k, v in middle.iterrows()}
    else:
        middle = {}
    rows = []
    for name in units.columns:
        region, _, kind = str(name).partition(resultpairs.SEPARATOR)
        values = units[name].astype(float).dropna()
        if not kind or not len(values):
            continue
        held = test.loc[name] if name in test.index else {}
        tested = len(held) and str(held.get("test", "")) != "insufficient"
        there, beside = middle.get((region, kind), (None, None))
        rows.append({"region": region, "type": kind, "log_ratio": float(values.median()),
                     "higher": int((values > 0).sum()), "lower": int((values < 0).sum()), "n": int(len(values)),
                     "there": there, "beside": beside,
                     "low": _finite_num(held.get("ci_low")) if tested else None,
                     "high": _finite_num(held.get("ci_high")) if tested else None,
                     "p": _finite_num(held.get("pval")) if tested else None,
                     "p_adjusted": _finite_num(held.get("pval_adj")) if tested else None})
    across = {"n": int(params.get("nReplicates") or len(units)), "min_p": _finite_num(params.get("minP")),
              "can_reach_alpha": bool(params.get("canReachAlpha")),
              "unit": headlines._replicate_word(params.get("unitOfReplication"), "image")[0],  # noqa: SLF001
              "n_tested": sum(r["p_adjusted"] is not None for r in rows),
              "hits": sum(r["p_adjusted"] is not None and r["p_adjusted"] < headlines.ALPHA for r in rows)}
    return rows, across


def regions_across(path, label, split, noun, column, sample_word) -> dict | None:
    """Cell composition's split read across the patients: `{headline, contract, notes, table, rows}`, or None when the
    step made no such test."""
    from plexora.plugins.scimap.server import headlines

    rows, across = _region_rows(path, label)
    if not across:
        return None
    if across["unit"] == "image":
        across["unit"] = sample_word
    params = _uns_dict(path, f"{label}_params")
    reference, dense = str(params.get("reference") or "") or None, str(params.get("measure") or "") == "density"
    omit = params.get("omit")
    omit = [v for v in (str(omit).split(", ") if isinstance(omit, str) else list(omit if omit is not None else ())) if v]
    small = params.get("tooSmall")
    made = headlines.regions_across(rows, across, noun=noun, reference=reference,
                                    measure="density" if dense else "share", omit=omit, sample_word=sample_word,
                                    too_small=list(small) if small is not None else None, column=column)
    place = {v: i for i, v in enumerate(natural({r["region"] for r in rows}))}
    rows.sort(key=lambda r: (place[r["region"]], r["log_ratio"]))
    who = across["unit"].capitalize() + "s"
    what = "Cells per mm²" if dense else "Median %"
    several, sides = len({r["region"] for r in rows}) > 1, any(r["there"] is not None for r in rows)
    columns = ([{"key": "region", "label": noun[:1].upper() + noun[1:]}] if several else []) \
        + [{"key": "type", "label": "Cell type"}] \
        + ([{"key": "there", "label": f"{what}, " + ("there" if several else rows[0]["region"]), "num": True},
            {"key": "beside", "label": f"{what}, {reference}", "num": True}] if sides else []) \
        + [{"key": "times", "label": f"Times {reference}" if reference else "Times the whole image", "num": True},
           {"key": "higher", "label": f"{who} with more", "num": True},
           {"key": "lower", "label": f"{who} with fewer", "num": True},
           {"key": "p", "label": "p", "num": True}, {"key": "padj", "label": "Adjusted p", "num": True}]
    table = [([r["region"]] if several else []) + [r["type"]]
             + ([_num(r["there"], 3), _num(r["beside"], 3)] if sides else [])
             + [_num(2.0 ** r["log_ratio"], 2), r["higher"], r["lower"],
                *(None if v is None else _sig(v) for v in (r["p"], r["p_adjusted"]))]
             for r in rows]
    return {**made, "rows": rows, "table": {"columns": columns, "rows": table[:REGION_ROWS]},
            "experimental_unit": {"unit": across["unit"], "nReplicates": across["n"]}}


def composition_enrichment(path, label, split, body, drawn=False) -> dict:
    """Cell composition split by ROIs, neighborhoods or aggregates: SCIMAP Pro's `sp.roiEnrichment` table under
    `label` (as Cell types by ROI reads it), and the headline leading with its strongest pairs, then the shares.
    `{headline, contract, enrichment}`. Tested across the images, the test leads instead (`regions_across`)."""
    from plexora.plugins.scimap.server import headlines

    tested = None if drawn else regions_across(path, label, split, body.get("split_noun") or "group",
                                               body.get("column"), body.get("sample_word") or "image")
    if tested:
        rows = tested.pop("rows")
        contract = {**(body.get("contract") or {}), **tested["contract"], "describes": False,
                    "enrichment": tested["contract"]}
        return {"headline": tested["headline"], "contract": contract,
                "notes": tested["notes"] + list(body.get("notes") or ()),
                "experimental_unit": tested["experimental_unit"], "regions": rows,
                "enrichment": {"headline": tested["headline"], "contract": tested["contract"],
                               "table": tested["table"], "regions": rows}}
    made = region_table(path, label, "log2Ratio", "pairs over- or under-represented",
                        f"in {split}, each image on its own",
                        headline=lambda rows, params: headlines.region_enrichment(
                            rows, split, hand=drawn, too_small=(params or {}).get("tooSmall"),
                            min_cells=(params or {}).get("minCells"), pooled=pooled_names(path, split),
                            split_hint=f"Split by {split}_name", reference=(params or {}).get("reference") or None),
                        ranks_only=True)
    shares = body.get("headline") or {}
    said = made.get("headline") or {}
    # The enrichment leads; of the shares only their first sentence, the count, follows (the bars show the rest).
    count = f"{shares.get('strong') or ''}{shares.get('rest') or ''}".split(". ")[0].strip().rstrip(".")
    headline = {"strong": said.get("strong") or shares.get("strong") or "",
                "rest": (said.get("rest") or "") + (f" {count}." if count else "")}
    contract = {**(body.get("contract") or {}), "enrichment": made.get("contract") or {}}
    return {"headline": headline, "contract": contract, "enrichment": made}


def pca_summary(eff, work, path=None):
    """PCA & neighbors: what was run, as it was called, and whether a leading component follows the counts per cell
    (SCIMAP Pro's rank correlation), which is what Normalize was to take out."""
    pca = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.pca"), {})
    genes = "the most variable genes" if pca.get("useHighlyVariable") else "every gene"
    # Imaging data has markers, not genes ("10 principal components of every gene" on a 12-marker panel).
    feature = _words(work).get("feature") or "gene"
    said = genes.replace("genes", feature + "s").replace("gene", feature)
    k = (eff.get("kwargs") or {}).get("nNeighbors")
    # WP19: the numbers "In your result" reads.
    return {"n_comps": pca.get("nComps"), "k": k, "layer": pca.get("layer") or "X", "genes": genes,
            **_depth_left(pca, work, path),
            "headline": {"strong": f"{pca.get('nComps')} principal components of {said}",
                         "rest": f", from the {pca.get('layer') or 'X'} layer, and a graph of each cell's {k} "
                                 "nearest neighbors in them. Clustering and UMAP read the graph."}}


def _depth_left(pca, work, path) -> dict:
    """`{explained, follows, notes}` of a PCA held against the counts per cell; {} for one that was not."""
    from plexora.plugins.scimap.server import countfigs, headlines

    if not path:
        return {}
    try:
        rows = countfigs.components(path)
        middle = countfigs.depth(path, work.get("image_column") or "imageid")["all"]["p50"] if pca.get("covariate") else None
        total = _uns_dict(path, "normalizeTotal").get("targetSum") if pca.get("covariate") else None
    except (KeyError, OSError, ValueError):
        return {}
    out = {"explained": sum(100 * (r["share"] or 0.0) for r in rows)} if rows else {}
    found = countfigs.followed(rows) if pca.get("covariate") else None
    if found is None:
        return out
    return {**out, "follows": found, "notes": headlines.depth_left(found, middle, work, total)}


def normalize_summary(eff, work, path=None):
    """Normalize: what was written, and where, and how the total compares with what the cells held."""
    scaled = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.normalizeTotal"),
                  {})
    target = float(scaled.get("targetSum") or 10000)
    source = (eff.get("inputs") or {}).get("layer") or "X"
    layer = (eff.get("kwargs") or {}).get("targetLayer") or eff.get("label")
    from plexora.plugins.scimap.server import lexicon

    unit = lexicon.words(work.get("data_mode"))["unit"]
    held = {}
    if path and any(s.get("key") == "pp.qcMetrics" for s in eff.get("before") or ()):
        from plexora.plugins.scimap.server import countfigs, headlines

        try:
            held = headlines.depth(countfigs.depth(path, work.get("image_column") or "imageid"), target, work)
        except (KeyError, OSError, ValueError):
            held = {}
    return {"target_sum": target, "source": source, "layer": layer, **held,
            "headline": {"strong": f"Counts scaled to {target:,.0f} per {unit} and logged",
                         "rest": f", from {source} into the layer {layer}, which the next steps read."
                                 + (f" {held['said']}" if held else "")}}


#: `pp.batchMetrics`' metrics in the order the table lists them, with their names in words.
BATCH_METRICS = (("batchMixing", "Mixing (1 is as if shuffled)"), ("ownLabel", "Neighbors of a cell's own type"),
                 ("iLISI", "Batch mixing (iLISI)"), ("batchSilhouette", "Batch overlap (silhouette)"),
                 ("cLISI", "Cell-type purity (cLISI)"), ("labelSilhouette", "Cell-type separation (silhouette)"),
                 ("graphConnectivity", "Cell-type connectivity"))


def _metric_rows(path, key) -> dict:
    """`{metric: {value, higher, range, n}}` of one `pp.batchMetrics` table, as SCIMAP Pro stored it."""
    try:
        frame = _uns_frame(path, key)
    except KeyError:
        return {}
    out = {}
    if not hasattr(frame, "iterrows"):
        return out
    for name, row in frame.iterrows():
        value = row.get("value")
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = None
        out[str(name)] = {"value": None if value is None or not math.isfinite(value) else value,
                          "higher": bool(row.get("higherIsBetter")), "range": str(row.get("range") or ""),
                          "n": int(row.get("nCells") or 0)}
    return out


def batch_design(path, work, by, condition) -> str | None:
    """Whether a correction by `by` could tell it from `condition`: "same" when they are one column, "inside" when
    every batch holds one value of it, "crossed" when a batch holds several. None when there is nothing to read."""
    if not by or not condition:
        return None
    if by == condition:
        return "same"
    batches, held = image_values(path, work, by), image_values(path, work, condition)
    sets = {}
    for image, value in held.items():
        if image in batches:
            sets.setdefault(batches[image], set()).add(value)
    if len(sets) < 2 or len(set().union(*sets.values())) < 2:
        return None
    return "inside" if all(len(v) == 1 for v in sets.values()) else "crossed"


def batch_summary(path, label, work, eff) -> dict:
    """Batch correction: SCIMAP Pro's `pp.batchMetrics` before and after `pp.integrate`, side by side, and the
    headline read from them. Nothing here is computed: each number is a stored table's."""
    from plexora.plugins.scimap.server import headlines

    display = eff.get("display") or {}
    keys = display.get("metrics") or {"before": f"{label}_before", "after": f"{label}_after"}
    before, after = _metric_rows(path, keys.get("before")), _metric_rows(path, keys.get("after"))
    params = _uns_dict(path, f"{keys.get('after')}_params")
    n = int(params.get("nBatches") or display.get("n_batches") or 0)
    rows = []
    for metric, name in BATCH_METRICS:
        if metric not in before and metric not in after:
            continue
        b, a = before.get(metric) or {}, after.get(metric) or {}
        rows.append({"metric": metric, "name": name, "before": b.get("value"), "after": a.get("value"),
                     "higher": bool(a.get("higher", b.get("higher"))), "range": a.get("range") or b.get("range")})
    columns = [{"key": "name", "label": "Measure", "num": False}, {"key": "before", "label": "Before", "num": True},
               {"key": "after", "label": "After", "num": True}, {"key": "better", "label": "Better", "num": False},
               {"key": "range", "label": "Range", "num": False}]
    table = {"columns": columns,
             "rows": [[r["name"], _num(r["before"], 3) if r["before"] is not None else None,
                       _num(r["after"], 3) if r["after"] is not None else None,
                       "higher" if r["higher"] else "lower", r["range"]] for r in rows]}
    body = {"method": display.get("method"), "batch": display.get("batch"), "n_batches": n,
            "rep": display.get("rep"), "uncorrected": display.get("uncorrected"), "labels": display.get("labels"),
            "metrics": rows, "table": table}
    lost = None
    if display.get("groups") and display.get("labels"):
        from plexora.plugins.scimap.server import batchfigs

        lost = batchfigs.lost(batchfigs.pairs(path, keys, "label"))
    condition = display.get("condition")
    design = batch_design(path, work, display.get("batch"), condition)
    body.update({"lost": lost, "design": design, "condition": condition})
    body.update(headlines.batch(rows, n, display.get("batch"), work, method=display.get("method"),
                                labels=display.get("labels"), rep=display.get("rep"), lost=lost, design=design,
                                condition=condition))
    return body


#: Tools whose result is a test across replicates: the unit line names them.
TESTED = frozenset({"compare", "region_expression", "association", "survival", "mixed_model"})


def pairs_regions(eff) -> bool:
    """Whether a run set the regions of each image against one another and counted each patient once: Cell
    composition's split with its test across the images, Marker expression between two regions paired by image."""
    key = (eff or {}).get("key")
    if key == "sp.roiPseudobulkDE":
        return bool(((eff or {}).get("kwargs") or {}).get("pairBy"))
    return key == "sp.roiEnrichment" and any(s.get("key") == "tl.summarizeSamples" for s in (eff or {}).get("after") or ())


def hand_used(eff, hand) -> bool:
    """Whether a step reads a label drawn by hand: any column it was given."""
    if not hand:
        return False
    inputs = [v for v in (eff.get("inputs") or {}).values() if isinstance(v, str)]
    kwargs = eff.get("kwargs") or {}
    inputs += [kwargs.get(k) for k in ("groupBy", "values", "phenotype", "roiColumn", "cellType", "features",
                                       "feature")
               if isinstance(kwargs.get(k), str)]
    return any(c in hand for c in inputs)


def summarize(tool_id, eff, path, work, hand=(), warnings=()) -> dict:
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
        body = labels_summary(path, label, work, by_image=tool_id == "cluster")
        body.update(headlines.labels(body, tool_id))
        if tool_id == "cluster":
            note = follows_images(body.get("_by_image"), work)
            if note:
                body["notes"] = [note]
            # QA-R5-08: an over-split clustering says so in its headline.
            from plexora.plugins.scimap.server import tools

            used = len(kwargs.get("subsetMarkers") or []) or len(work.get("markers") or [])
            body["warnings"] = headlines.cluster_warnings(
                body.get("groups"), body.get("n_cells"), used,
                "genes" if tools._rna(work) else "markers")  # noqa: SLF001
            # WP32 (BIOLOGIST-R5-06): after the over-splitting warnings, the pairs that agree but for one feature.
            near = near_duplicate_clusters(path, label)
            if near:
                body["near_duplicates"] = near
                body["warnings"] = body["warnings"] + headlines.near_duplicate_clusters(near)
            # Suggested names (tl.nameClusters, run after the clustering): an interpretation, said as one.
            # Only a run that asked for them (an expression clustering, `tools.clusters_expression`): a name left in
            # the file by an earlier run is never read for a clustering of a spatial or aggregated layer.
            asked = any(c.get("key") == "tl.nameClusters" for c in eff.get("after") or ())
            names = cluster_names(path, label) if asked else []
            if names:
                body["names"] = names
                if any((n or {}).get("name") not in (None, "", "Unknown") for n in names):
                    body["names_note"] = {"kind": "interpretation", "text": headlines.NAMES_INFERRED}
            body["headline"] = headlines.with_cluster_checks(body.get("headline"), body["warnings"], None)
            # The slide effect check on these clusters (pp.detectBatchEffect with groupBy), when the run made it.
            check = next((c for c in eff.get("after") or () if c.get("role") == "slide" and c.get("label")), None)
            if check:
                try:
                    found = slide_effect(path, check["label"])
                except Exception:  # noqa: BLE001 -- the clusters are still shown
                    found = None
                if found:
                    body["slide_effect"] = found
        if tool_id == "name_groups" and source:
            body["mapping"] = kwargs.get("rename")
        from plexora.plugins.scimap.server import phenostep

        # Merged in Related cell types: what the calls rest on is written beside the step's own column.
        own = (eff.get("edited") or {}).get("from") or label
        if tool_id == "celltypes" and phenostep.is_graph(eff):
            body["sure"] = _strict_report(path, own)
        if tool_id == "celltypes":
            # WP36 (BIOLOGIST-R5-02, BIOLOGIST-R5-10): what the labels rest on, from SCIMAP Pro's counts; the
            # labels are unchanged.
            from plexora.plugins.scimap.server import labelbasis

            found = labelbasis.read(path, own) if phenostep.is_graph(eff) else None
            try:
                gone = labelbasis.absent(path, own, (work or {}).get("image_column") or "imageid") if found else None
            except Exception:  # noqa: BLE001 -- the older lines still say it
                gone = None
            lines = labelbasis.check_these(found, body.get("groups"), n_images, gone)
            try:
                bare = labelbasis.unnamed(path, own, kwargs.get("unknown") or "Unknown") if phenostep.is_graph(eff) else None
            except Exception:  # noqa: BLE001 -- the labels stand without it
                bare = None
            if bare and bare["cells"]:
                body["unnamed"], body["unnamed_as"] = bare, str(kwargs.get("unknown") or "Unknown")
                body.update(headlines.labels(body, tool_id))
                if bare["share"] < labelbasis.MANY_UNNAMED:    # more is the check line's
                    lines = [*lines, {"kind": "computed", "text": labelbasis.unnamed_line(bare)}]
            if lines:
                body["check_these"] = lines
            fitted = gmm_gate_notes(path, eff)
            if fitted:
                body["notes"] = list(body.get("notes") or []) + fitted
    elif tool_id == "markers":
        body = markers_summary(path, label, source, work, method=kwargs.get("method"), eff=eff)
    elif tool_id == "compare":
        described = bool((eff.get("display") or {}).get("described"))
        body = compare_described(path, eff, work) if described else compare_summary(path, label, work, eff)
    elif tool_id == "association":
        body = association_summary(path, label, work, eff)
    elif tool_id == "survival":
        body = survival_summary(path, label, work, eff)
    elif tool_id == "quality":
        body = quality_summary(path, label, work, eff)
    elif tool_id == "proximity":
        body = proximity_summary(path, label, work, eff)
        whole = " + ".join(str(k) for k in kwargs.get("proximity") or ())
        _say_cover(body, path, label, work, "The zone covers", whole)
        body["table"] = _cover_column(body["table"], body.get("cover"), "volume", lambda r: r["image"], lambda r: whole)
    elif tool_id == "polarization":
        body = polarization_summary(path, label, work, eff)
    elif tool_id == "aggregates":
        body = aggregates_summary(path, label, work, eff)
        lead = next((r["key"] for r in (body.get("patches") or {}).get("types") or () if not r.get("held")), None)
        _say_cover(body, path, label, work, "Patches of {0} cover", lead)
        body["table"] = _cover_column(body["table"], body.get("cover"), "beyond", lambda r: r["image"],
                                      lambda r: r["type"])
    elif tool_id == "hotspots":
        body = hotspots_summary(path, label, work, eff)
        name = (eff.get("display") or {}).get("together")
        _say_cover(body, path, label, work, "The places where {0} are hot at once cover", name)
        body["table"] = _cover_column(body["table"], body.get("cover"), "pct_hot", lambda r: r["image"],
                                      lambda r: r["feature"])
    elif tool_id == "gradients":
        body = gradients_summary(path, label, work, eff)
    elif tool_id == "boundary":
        body = boundary_summary(path, label, work, eff)
        _say_areas(body, tool_id, path, label, work, eff, (body.get("contract") or {}).get("lead"),
                   (eff.get("inputs") or {}).get("labels"))
    elif tool_id == "mixed_model":
        body = mixed_model_summary(path, label, work, eff)
    elif tool_id == "fold_change":
        body = fold_change_summary(path, label, work, eff)
    elif tool_id == "svg":
        body = svg_summary(path, label, work, eff)
    elif tool_id == "normalize":
        body = normalize_summary(eff, work, path)
    elif tool_id == "pca":
        body = pca_summary(eff, work, path)
    elif tool_id == "batch":
        body = batch_summary(path, label, work, eff)
    elif tool_id == "umap":
        # The points are in SCIMAP Pro's figure (figures.py); the summary
        # carries only what the page prints.
        with _open(path) as f:
            n = int(f["obsm"][label].shape[0])
        from plexora.plugins.scimap.server import lexicon

        w = lexicon.words(work.get("data_mode"))
        body = {"n_total": n, "color": (eff.get("display") or {}).get("color"),
                "headline": {"strong": f"{n:,} {w['units']} on one map",
                             "rest": f". Neighbors on it have similar {w['features']}. How far apart two islands lie, and "
                                     "how large they are, says little: a map is for looking, not for testing."}}
        cats = {str(c.get("name")): int(c.get("n") or 0) for c in work.get("columns") or []
                if isinstance(c, dict) and c.get("kind") == "category"}
        if body["color"] and str(body["color"]) in cats and cats[str(body["color"])] <= 200:
            # WP19: the sizes of the colouring groups, for "In your result"; a marker or number column has none.
            try:
                body["color_groups"] = labels_summary(path, body["color"], work, heat=False)["groups"][:200]
            except Exception:  # noqa: BLE001 -- a continuous or missing colour has no groups
                pass
    elif tool_id == "composition":
        inputs = eff.get("inputs") or {}
        display = eff.get("display") or {}
        split = inputs.get("split")
        if split:
            body = composition_split(path, source, work, split, density=display.get("density"))
            body["split_noun"] = display.get("split_noun") or "group"
        else:
            body = composition(path, source, work, by=inputs.get("by"), name_by=inputs.get("name_by"),
                               density=display.get("density"))
        if display.get("density_ask"):
            body["density_ask"] = display["density_ask"]
        body.update(headlines.composition(body, sample_word=headlines._words(work).get("sample") or "image",  # noqa: SLF001
                                          column=source))
        if split and eff.get("key") == "sp.roiEnrichment":
            body["sample_word"] = headlines._words(work).get("sample") or "image"  # noqa: SLF001
            body.update(composition_enrichment(path, label, split, body, drawn))
    elif tool_id == "expression":
        folded = eff.get("key") == "sp.roiPseudobulkDE"
        markers = (eff.get("display") or {}).get("markers") if folded else kwargs.get("markers")
        body = labels_summary(path, source, work, markers=markers)
        if folded:
            # Two values of the Group by column compared, each sample counted once (Expression between ROIs'
            # table, headline and refusals).
            body.update(pseudobulk_table(path, label, kwargs, drawn))
            body["compared"] = {"column": source, "target": kwargs.get("target"),
                                "reference": kwargs.get("reference")}
    elif tool_id == "distance":
        body = distance(path, label, source, work, floor=(eff.get("display") or {}).get("headline_floor"))
    elif tool_id == "interaction":
        body = interaction(path, label, source, work, floor=(eff.get("display") or {}).get("headline_floor"))
        _say_areas(body, tool_id, path, label, work, eff, (body.get("contract") or {}).get("lead"), source)
    elif tool_id == "neighborhoods":
        body = neighborhoods(path, label, source, work)
        body.update(headlines.labels(body, tool_id))
        said = headlines.near_duplicate_domains(body.get("near_duplicates"), len(body.get("groups") or ()))
        if said:
            body["warnings"] = said
            body["headline"] = {**body["headline"],
                                "rest": body["headline"]["rest"].rstrip() + " " + " ".join(said)}
    elif tool_id == "region_enrichment":
        roi = kwargs.get("roiColumn") or kwargs.get("roi") or (eff.get("inputs") or {}).get("roi")
        body = region_table(path, label, "log2Ratio", "ROI–cell type pairs over- or under-represented",
                            f"in {roi}, each image on its own",
                            headline=lambda rows, params: headlines.region_enrichment(
                                rows, roi, hand=drawn, too_small=(params or {}).get("tooSmall"),
                                min_cells=(params or {}).get("minCells"),
                                pooled=pooled_names(path, roi), column=source),
                            ranks_only=True)
    elif tool_id == "region_expression":
        body = pseudobulk_table(path, label, kwargs, drawn)
    else:
        from plexora.plugins.scimap.server import registry

        entry = registry.added(tool_id)
        body = entry.summarize(eff, path, work) if entry is not None and entry.summarize else {}
    from plexora.plugins.scimap.server import labelbasis

    if tool_id in labelbasis.SPATIAL:
        # WP36: on a leave-out Subset made earlier, both cell counts on the headline (the share is Cell types' own).
        labelbasis.annotate(body, tool_id, eff, path, work)
    labelbasis.absent_note(body, tool_id, path, work, (eff.get("inputs") or {}).get("labels") or source)
    body.pop("_by_image", None)
    # The column whose values the result's sentences name, so "In your result" says "cluster 7" and never a bare
    # "7" (reading._namer): the cell labels, else the step's source.
    labels_in = (eff.get("inputs") or {}).get("labels") or source
    if labels_in and tool_id not in ("cluster", "celltypes", "name_groups", "neighborhoods", "markers"):
        body.setdefault("label_column", labels_in)
    unit = body.pop("experimental_unit", None) or eff.get("experimental_unit")
    described = bool(body.get("described"))
    groups = body.get("groups") if tool_id in ("compare", "association", "mixed_model") and not described else None
    words = (body.get("contract") or {}).get("group_words") or {}
    if groups and words:
        groups = [words.get(str(g), g) for g in groups]  # "(7 dead = 0, 5 dead = 1)", not "(7 0.0, 5 1.0)"
    per = body.pop("per_group", None)
    # Marker expression comparing two values runs Expression between ROIs' test.
    # Cell polarization's test across images, when the step made one.
    tested = (tool_id in TESTED or eff.get("key") == "sp.roiPseudobulkDE"
              or (tool_id in ("polarization", "boundary", "gradients", "svg", "markers", "composition") and (body.get("contract") or {}).get("p_read")
                  and (body.get("contract") or {}).get("across"))
              or (tool_id == "function" and (body.get("contract") or {}).get("tested"))) and not described \
        and not (eff.get("key") == "sp.roiPseudobulkDE" and (body.get("contract") or {}).get("tested") is False)
    read = body.pop("images_read", None)
    kept = tool_id == "mixed_model" and not described   # every image, each patient's together: both are said
    if kept and (body.get("contract") or {}).get("images"):
        read = read or range(int(body["contract"]["images"]))
    body["unit"] = headlines.unit_line(unit, {**work, "images": read} if read else work, n_cells=body.get("n_cells"), tested=tested,
                                       groups=groups, per_group=per, hand=drawn, kept=kept,
                                       paired=tool_id == "compare" and headlines.in_pairs(eff.get("kwargs")))
    if isinstance(body.get("enrichment"), dict):
        body["enrichment"]["unit"] = body["unit"]
    contract = body.get("contract")
    if isinstance(contract, dict):
        contract.setdefault("unit", body["unit"]["unit"])
        contract.setdefault("n", body["unit"]["n"])
        contract["unit_text"] = body["unit"]["text"]
    if tool_id in ("compare", "association", "survival", "mixed_model") and label:
        missed = not_estimated(_uns_dict(path, f"{label}_params"), warnings)
        # Not what a note of the step's own already says of the same column and value.
        said = [str(n.get("text") or "") for n in body.get("notes") or () if isinstance(n, dict)]
        missed = [m for m in missed if not ((named := re.findall(r"'([^']+)'", m["text"])) and any(
            all(re.search(rf"\b{re.escape(q)}\b", text) for q in named) for text in said))]
        if missed:
            body["notes"] = [*(body.get("notes") or ()), *missed]
    if tool_id == "interaction" and label:
        # What SCIMAP Pro's record says the data show against its chance model (`cautions`, a newer one).
        try:
            said = str(_uns_dict(path, f"{label}_params").get("cautions") or "").strip()
        except KeyError:
            said = ""
        if said and said != "nan":
            body["notes"] = [*(body.get("notes") or ()), {"text": said.replace("`", ""), "kind": "caveat"}]
    return clean(body)


#: A function saying one of its numbers could not be worked out, in whatever words it has for it.
_NOT_ESTIMATED = re.compile(r"\b(?:could|can)\s?not be (?:estimated|fitted|fit)\b|\bnot estimable\b|\b(?:was|were|is|are) not estimated\b", re.I)


def not_estimated(params, warnings=()) -> list:
    """What a test's function said it could not estimate (a stage with one patient and no event), each as one plain
    line for the result. Read from its warnings and from any words its record holds, whatever their key: no name of a
    setting is known here."""
    from plexora.plugins.scimap.server import errors, tools

    texts = [str(w) for w in warnings or ()]
    for value in (params or {}).values():
        items = [value] if isinstance(value, str) else list(value) if isinstance(value, (list, tuple)) or hasattr(value, "tolist") else []
        texts += [str(v) for v in items if isinstance(v, str)]
    said = []
    for text in texts:
        if not _NOT_ESTIMATED.search(text):
            continue
        line = next((part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if _NOT_ESTIMATED.search(part)), text.strip())
        # Without the argument it is filed under ("covariates: ") and the numbers of the fit that failed.
        line = re.sub(r"^[a-z][A-Za-z_]*:\s+", "", line.replace(tools.CLINICAL_ADJUST, "").replace("`", ""))
        line = re.sub(r"\s*\((?:fitted|coef)[^)]*\)|;\s*(?:fitted|coef)[^)]*(?=\))", "", line)
        line = errors.held_words(line)
        line = line[0].upper() + line[1:] + ("" if line.endswith((".", "!", "?")) else ".")
        if line not in said:
            said.append(line)
    return [{"text": line, "kind": "caveat"} for line in said[:3]]


# -- the per-image grids, kept on the server ---------------------------------------
#
# An interaction or distance result holds a grid per image (five for an
# interaction): at a thousand images and thirty kinds, tens of megabytes the
# page never draws. The page gets the result without them; its CSV comes from
# here, and the reading lines and exports read them on the server.

#: Tools whose result carries per-image `matrices`.
GRID_TOOLS = ("interaction", "distance")


def for_page(body) -> dict:
    """The result as the page gets it: without the per-image grids, with
    `grids_csv` saying the server has them."""
    if not isinstance(body, dict) or "matrices" not in body:
        return body
    out = {k: v for k, v in body.items() if k != "matrices"}
    out["grids_csv"] = bool(body.get("matrices"))
    return out


def _csv_cell(v) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(float(v)) if isinstance(v, float) else str(v)
    s = str(v)
    # A text cell starting = + - @ is a formula to a spreadsheet (as the page's own CSV).
    if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.match(r"-?\d", s):
        s = "'" + s
    return '"' + s.replace('"', '""') + '"' if any(c in s for c in '",\n\r') else s


def grids_csv(tool, body) -> tuple[str, str]:
    """`(file name, CSV text)`: every image's grid, one row per image and pair."""
    cats = [str(c) for c in body.get("categories") or []]
    mats = body.get("matrices") or {}
    images = [str(i) for i in body.get("images") or mats]
    rows = []
    if tool == "distance":
        scale = body.get("unit_scale")
        head = ["image", "from", "to", "distance_px"] + (["distance_um"] if scale else [])
        for img in images:
            grid = mats.get(img) or []
            for i, a in enumerate(cats):
                for j, b in enumerate(cats):
                    v = grid[i][j] if i < len(grid) and j < len(grid[i]) else None
                    rows.append([img, a, b, v] + ([None if v is None else float(v) * float(scale)] if scale else []))
        name = "spatial_distance.csv"
    else:
        keys = ("log_ratio", "observed", "expected", "score", "p")
        head = ["image", "cell", "neighbor", "log_ratio", "observed", "expected", "score", "p_adjusted"]
        for img in images:
            grids = mats.get(img) or {}

            def at(key, i, j):
                g = grids.get(key) or []
                return g[i][j] if i < len(g) and j < len(g[i]) else None

            for i, a in enumerate(cats):
                for j, b in enumerate(cats):
                    rows.append([img, a, b] + [at(k, i, j) for k in keys])
        name = "interaction.csv"
    lines = [",".join(_csv_cell(h) for h in head)] + [",".join(_csv_cell(v) for v in r) for r in rows]
    # The byte-order mark: Excel otherwise reads µm and other non-ASCII names as Latin-1.
    return name, "﻿" + "\r\n".join(lines)
