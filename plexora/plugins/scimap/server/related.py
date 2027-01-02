"""Related clusters: which clusters of a clustering look alike, as a tree over their mean expression.

The cluster step's "Related clusters" view (views.py, kind "related"), drawn by the page (scimapRelated.js) from
what this module sends: each cluster's mean of every marker on the layer the heatmap reads, the default markers,
and the tree built from them. The cut of the tree and the groups it proposes are the page's: nothing here is
written to the data, and nothing is reclustered.

- Means: SCIMAP Pro's group means (`pl.dotplot(returnData=True)`, the numbers the heatmap's and dot plot's top-N
  pick reads, figures.top_markers), on the layer and log of the heatmap's reading (`views.resolve`). SCIMAP Pro
  reads the file in chunks when it is large (its `streamData="auto"`); the page gets one number per cluster and
  marker, never a cell.
- Default markers, by the plot's Show (`pick`, owner 2026-12-22): All, every marker, the default for a panel of
  `ALL_MOST` or fewer; or Differing, each cluster's top marker against the rest (the log-scale difference of its
  mean over the mean of the other clusters, `topmarkers.folds`, from markers at least `topmarkers.PREVALENCE` of
  its cells express), then the second markers they share most, `MOST_DEFAULT` at most -- the only choice on a
  larger panel (spatial RNA).
- Tree: the cluster means of the tree's markers, z-scored per marker across the clusters, correlation distance
  (1 - Pearson between two clusters' profiles), average linkage (scipy). The tree's markers are the default ones
  ("Default markers", the default), or the markers shown ("Markers shown").

The module reads groups from a column and features from a table, so Neighborhoods reuses it (owner, 2026-12-16):
"Related neighborhoods" compares each neighborhood by its cell-type make-up (`kinds_payload`: the share of each
cell type among its cells, SCIMAP Pro's `pl.barplot(method="percent")`, the step's own "What each holds"), or by
its marker means (`payload`, as clusters are), switched by the view's Compare by. Shares are not logged, and a
cell type under `topmarkers.PREVALENCE` of a neighborhood never leads it.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np

#: The most differing markers (Show: Differing).
MOST_DEFAULT = 16
#: A panel of up to this many features opens on every one (Show: All, owner 2026-12-22); a larger one (spatial RNA)
#: shows its differing ones only.
ALL_MOST = 100
#: What Show offers: every feature, or those that set the groups apart.
PICKS = ("all", "differing")


def pick_of(pick, n) -> str:
    """Show as asked (`all` or `differing`), else All; always Differing above ALL_MOST features."""
    if n > ALL_MOST:
        return "differing"
    return pick if pick in PICKS else "all"
#: Up to this many markers the page gets every marker's mean (for "most different inside" a group); above it, the
#: shown, default and each cluster's leading markers only.
SEND_ALL = 300
#: Each cluster's leading markers sent when not every marker is.
LEADING = 5
#: Where the tree is built from.
TREE_FROM = ("default", "shown")

_MEANS: dict = {}
_LOCK = threading.Lock()


def _stamp(path):
    try:
        return (str(path), os.stat(path).st_mtime_ns)
    except OSError:
        return None


def cluster_means(path, column, markers, layer=None, log=False, image=None):
    """`(means, share)`: each cluster's mean of each marker and the share of its cells expressing it, as
    DataFrames (clusters x markers, natural order), from SCIMAP Pro's `pl.dotplot(returnData=True)`. Kept per
    file, column and reading while the file is unchanged."""
    from plexora.plugins.scimap.server import figures
    from plexora.plugins.scimap.server.results import natural

    stamp = _stamp(path) if isinstance(path, (str, Path)) else None
    key = (stamp, column, layer, bool(log), tuple(markers))
    with _LOCK:
        if stamp is not None and key in _MEANS:
            return _MEANS[key]
    kwargs = {"markers": list(markers), "groupBy": column, "layer": None if layer in (None, "X") else layer,
              "log": bool(log)}
    if image:
        kwargs["imageId"] = image
    frame = figures._call({"fn": "dotplot", "kwargs": kwargs}, str(path) if stamp else path,  # noqa: SLF001
                          returnData=True)
    means = frame.pivot_table(index="group", columns="marker", values="mean", aggfunc="first")
    means.index = [str(i) for i in means.index]
    means.columns = [str(c) for c in means.columns]
    order = natural(list(means.index))
    cols = [str(m) for m in markers if str(m) in set(means.columns)]
    means = means.reindex(index=order, columns=cols)
    share = None
    if "fraction" in frame.columns:
        share = frame.pivot_table(index="group", columns="marker", values="fraction", aggfunc="first")
        share.index = [str(i) for i in share.index]
        share.columns = [str(c) for c in share.columns]
        share = share.reindex(index=order, columns=cols).fillna(0.0)
    out = (means, share)
    if stamp is not None:
        with _LOCK:
            if len(_MEANS) > 8:
                _MEANS.clear()
            _MEANS[key] = out
    return out


def _effects(means, share, logged):
    """Each cluster's log-scale difference over the rest, a marker too rare in it (under PREVALENCE) never leading."""
    from plexora.plugins.scimap.server import topmarkers

    effect = topmarkers.folds(means.fillna(0.0), logged)
    if share is not None:
        effect = effect.where(share.reindex_like(effect).fillna(0.0) >= topmarkers.PREVALENCE, -np.inf)
    return effect


def default_markers(means, share=None, logged=True, most=MOST_DEFAULT) -> list:
    """The differing markers (Show: Differing): each cluster's top marker against the rest, then the second
    markers the clusters share most (ties: the marker panel's order), `most` at most, in the panel's order."""
    if means is None or not means.shape[0] or not means.shape[1]:
        return []
    effect = _effects(means, share, logged)
    columns = list(means.columns)
    firsts, tally = [], {}
    for _g, row in effect.iterrows():
        ranked = row.replace([np.inf], np.nan).dropna().sort_values(ascending=False, kind="stable")
        ranked = ranked[np.isfinite(ranked.to_numpy(float))]
        if len(ranked) and str(ranked.index[0]) not in firsts:
            firsts.append(str(ranked.index[0]))
        if len(ranked) > 1:
            tally[str(ranked.index[1])] = tally.get(str(ranked.index[1]), 0) + 1
    chosen = firsts[:most]
    for marker in sorted(tally, key=lambda m: (-tally[m], columns.index(m))):
        if len(chosen) >= most:
            break
        if marker not in chosen:
            chosen.append(marker)
    if len(chosen) < 2:
        # Nothing sets the clusters apart (or one cluster): the panel's first markers, so a tree can still be read.
        for marker in columns:
            if len(chosen) >= min(most, len(columns), 2):
                break
            if marker not in chosen:
                chosen.append(marker)
    return [m for m in columns if m in set(chosen)]


def zscores(means):
    """Each marker's cluster means as z-scores across the clusters (a marker equal everywhere: 0)."""
    values = means.to_numpy(float)
    mu = np.nanmean(values, axis=0) if values.size else values
    sd = np.nanstd(values, axis=0) if values.size else values
    sd = np.where(sd > 0, sd, 1.0)
    z = (values - mu) / sd
    return np.nan_to_num(z, nan=0.0)


def tree(means, markers) -> dict:
    """The clusters' tree over `markers`: z-scores per marker, correlation distance, average linkage.
    `{linkage: [[a, b, height, size], ...], order: [cluster index, ...], markers}`; no linkage under two
    clusters."""
    from scipy.cluster.hierarchy import leaves_list, linkage
    from scipy.spatial.distance import pdist

    cols = [m for m in markers if m in set(means.columns)]
    n = means.shape[0]
    if n < 2 or not cols:
        return {"linkage": [], "order": list(range(n)), "markers": cols}
    z = zscores(means[cols])
    with np.errstate(invalid="ignore", divide="ignore"):
        d = pdist(z, metric="correlation") if len(cols) > 1 else pdist(z, metric="euclidean")
    # A flat profile (every marker at the mean) has no correlation: as far as uncorrelated.
    d = np.clip(np.nan_to_num(d, nan=1.0, posinf=2.0), 0.0, 2.0)
    link = linkage(d, method="average")
    return {"linkage": [[int(a), int(b), round(float(h), 6), int(k)] for a, b, h, k in link],
            "order": [int(i) for i in leaves_list(link)], "markers": cols}


def _leading(means, share, logged, k=LEADING) -> list:
    effect = _effects(means, share, logged)
    out = []
    for _g, row in effect.iterrows():
        for marker in row.sort_values(ascending=False, kind="stable").index[:k]:
            if str(marker) not in out:
                out.append(str(marker))
    return out


def payload(path, column, markers, *, layer=None, log=False, logged=True, image=None, shown=None,
            tree_from="default", counts=None, pick=None) -> dict:
    """What the page draws: clusters (natural order) with their cell counts, the default markers (every one, or
    the differing ones: `pick`, `pick_of`), the markers shown (`shown`, else the default), the tree from the
    default markers or from the shown ones, and the means (plus their z-scores) of the markers the page needs."""
    means, share = cluster_means(path, column, markers, layer=layer, log=log, image=image)
    pick = pick_of(pick, means.shape[1])
    defaults = [str(m) for m in means.columns] if pick == "all" else default_markers(means, share, logged)
    picked = [m for m in (shown or []) if m in set(means.columns)]
    shown = picked or list(defaults)
    from_shown = tree_from == "shown" and bool(picked)
    built = tree(means, shown if from_shown else defaults)
    every = list(means.columns)
    if len(every) <= SEND_ALL:
        sent = every
    else:
        wanted = set(defaults) | set(shown) | set(_leading(means, share, logged))
        sent = [m for m in every if m in wanted]
    z_all = zscores(means)
    index = {m: i for i, m in enumerate(every)}
    clusters = list(means.index)
    return {
        "column": column, "clusters": clusters,
        "cells": [int((counts or {}).get(g, 0)) for g in clusters],
        "markers": sent, "shown": shown, "default": defaults, "all": len(every),
        "means": np.round(means[sent].to_numpy(float), 4).tolist(),
        "z": np.round(z_all[:, [index[m] for m in sent]], 3).tolist() if sent else [[] for _ in clusters],
        "logged": bool(logged), "tree_from": "shown" if from_shown else "default",
        "tree": built, "compare": "markers", "control": "related_markers", "words": words("clusters"),
        "pick": pick, "picks": len(every) <= ALL_MOST,
    }


#: The words the page writes for each kind of tree (scimapRelated.js `words`).
#: What the tree views send, versioned on its own (notebooks._view_key). 4: genes by their word (2026-12-29); 3: Show, every feature by default or the
#: differing ones (2026-12-22); 5: cell types, with what each is a kind of (2027-01-02); 2: neighborhoods by cell type or marker, the words of each (2026-12-16).
VERSION = 5

WORDS = {
    "clusters": {"group": "cluster", "groups": "clusters", "feature": "{feature}", "features": "{features}",
                 "step": "Name the clusters", "scale": "Mean expression, scaled per {feature}"},
    "celltypes": {"group": "cell type", "groups": "cell types", "feature": "{feature}", "features": "{features}",
                  "step": "Name the cell types", "scale": "Mean expression, scaled per {feature}"},
    "neighborhoods": {"group": "neighborhood", "groups": "neighborhoods", "feature": "{feature}", "features": "{features}",
                      "step": "Name the neighborhoods", "scale": "Mean expression, scaled per {feature}"},
    "kinds": {"group": "neighborhood", "groups": "neighborhoods", "feature": "cell type", "features": "cell types",
              "step": "Name the neighborhoods", "scale": "Share of the neighborhood, scaled per cell type"},
}


def words(kind, mode=None) -> dict:
    """What the page writes for one kind of tree, a feature being a marker or a gene."""
    from plexora.plugins.scimap.server import lexicon

    return {key: lexicon.fill(text, mode) for key, text in WORDS[kind].items()}


#: Ancestors no one names cells by: what they hold is under the next one up.
_UNSAID = frozenset({"Alpha-beta T cell"})


def families(types, call=None) -> dict:
    """What the cell types of a Cell types run can be joined into at once: `{likely: {label: its type}, parents:
    [{name, members}], untyped: [label]}`. `likely`: each "<type> (likely)". `parents`: the types two or more of them are kinds of, the
    smallest group first, from the run's own table (`call["workflow"]`) and then the knowledge base's tree; one every
    type is a kind of joins nothing apart, so it is left out. `untyped`: the cells with no type, which no cut of the
    tree puts in a group: only a person does."""
    from plexora.plugins.scimap.server import naming, phenostep

    call = call or {}
    said = {k: call[k] if k in call else v for k, v in phenostep.LABELS.items()}
    suffix = said["likely"] or ""
    bare = {str(said["unknown"]), str(said["conflict"]), *phenostep.LABELS.values(), "nan"}
    kept = [str(t) for t in types if str(t) not in bare]
    likely = {t: t[:-len(suffix)] for t in kept if suffix and t.endswith(suffix) and len(t) > len(suffix)}
    above = {}
    if isinstance(call.get("workflow"), dict):
        above = {row["name"]: row["parent"] for row in phenostep.rows_from_tree(call["workflow"]) if row["parent"] != "all"}

    def known(name):
        found = naming.cell_type(name)
        # A tumor is a kind of whatever it came from, which the panel does not say.
        return [] if found.get("tumor") else [n for _id, n in found.get("kinds") or () if n not in _UNSAID]

    def chain(name):
        out = [name]
        while out[-1] in above and above[out[-1]] not in out:
            out.append(above[out[-1]])
        return out + known(out[-1])

    of = {}
    for t in kept:
        for name in chain(likely.get(t, t)):
            # "T cells" in the table and "T cell" in the tree are one: the name met first, the labels' own before all.
            of.setdefault(next(iter(known(name)), name), []).append((t, name))
    own = {next(iter(known(b)), b): b for b in (likely.get(t, t) for t in kept)}
    parents = []
    for key, rows in of.items():
        members = list(dict.fromkeys(t for t, _n in rows))
        kinds = {likely.get(t, t) for t in members}
        if len(kinds) < 2 or len(members) == len(kept) or any(p["members"] == members for p in parents):
            continue
        name = own.get(key) or next((n for _t, n in rows if n in above.values()), key)
        parents.append({"name": name, "members": members})
    parents.sort(key=lambda p: (len(p["members"]), p["name"]))
    return {"likely": likely, "parents": parents, "untyped": [str(t) for t in types if str(t) in bare]}


def kind_shares(path, column, source):
    """Each group's share of each cell type of `source` (groups x cell types, natural order), from SCIMAP Pro's
    `pl.barplot(method="percent")`. Kept per file and columns while the file is unchanged."""
    from plexora.plugins.scimap.server.results import natural, scimappro_data

    stamp = _stamp(path) if isinstance(path, (str, Path)) else None
    key = (stamp, "kinds", column, source)
    with _LOCK:
        if stamp is not None and key in _MEANS:
            return _MEANS[key]
    if stamp is not None:
        table = scimappro_data("barplot", path, xAxis=column, yAxis=source, method="percent")
    else:
        from plexora.plugins.scimap.server.adapter import scimappro

        out = scimappro().pl.barplot(path, xAxis=column, yAxis=source, method="percent", returnData=True,
                                     show=False, verbose=False)
        table = out[0] if isinstance(out, tuple) else out
    table.index = [str(i) for i in table.index]
    table.columns = [str(c) for c in table.columns]
    shares = table.reindex(index=natural(list(table.index)), columns=natural(list(table.columns))).fillna(0.0)
    if stamp is not None:
        with _LOCK:
            if len(_MEANS) > 8:
                _MEANS.clear()
            _MEANS[key] = shares
    return shares


def kinds_payload(path, column, source, *, shown=None, tree_from="default", counts=None, pick=None) -> dict:
    """`payload` for groups compared by their cell-type make-up: the shares stand for the means, the default
    features are each group's leading cell type against the rest (never one under PREVALENCE of it), and the
    tree is built from their profiles as a clustering's from its markers."""
    shares = kind_shares(path, column, source)
    from plexora.plugins.scimap.server import topmarkers

    floor = (shares >= topmarkers.PREVALENCE).astype(float)
    pick = pick_of(pick, shares.shape[1])
    defaults = [str(k) for k in shares.columns] if pick == "all" else default_markers(shares, floor, logged=False)
    picked = [k for k in (shown or []) if k in set(shares.columns)]
    shown = picked or list(defaults)
    from_shown = tree_from == "shown" and bool(picked)
    built = tree(shares, shown if from_shown else defaults)
    every = list(shares.columns)
    groups = list(shares.index)
    return {
        "column": column, "clusters": groups,
        "cells": [int((counts or {}).get(g, 0)) for g in groups],
        "markers": every, "shown": shown, "default": defaults, "all": len(every),
        "means": np.round(shares.to_numpy(float), 4).tolist(),
        "z": np.round(zscores(shares), 3).tolist(),
        "logged": False, "tree_from": "shown" if from_shown else "default", "tree": built,
        "compare": "kinds", "control": "related_kinds", "words": words("kinds"),
        "pick": pick, "picks": len(every) <= ALL_MOST,
    }


def counts_of(path, column) -> dict:
    """Cells per cluster, from the one obs column (no matrix read)."""
    from plexora.plugins.scimap.server.results import obs_column

    values, counts = np.unique(obs_column(path, column).astype(str), return_counts=True)
    return {str(v): int(c) for v, c in zip(values, counts)}
