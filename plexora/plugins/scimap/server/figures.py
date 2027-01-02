"""A step's figures, drawn by SCIMAP Pro itself.

Every plot on the page is one of `scimappro.pl`'s: the same function, the same
ordering, colours and statistics a script gets. For the page it is asked for
`interactive=True` (a plotly figure, sent as JSON and drawn by plotly.js); for a
download the same call without it goes through matplotlib, so a PNG, PDF or SVG
for a paper is the publication figure SCIMAP Pro makes, not a screenshot.

Figures are built on the runner thread, never beside a run: SCIMAP Pro's numba
pool is not re-entrant (runner.py). They are cached per run and display.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import tempfile
from pathlib import Path

from plexora.plugins.scimap.server import comparefigs, foldfigs, outcomefigs, registry, resultpairs, views

#: Bump when what a figure looks like changes, so cached figures redraw.
FIGURE_VERSION = 193  # 193: no plot of a result set against chance inside images grays what fails a cut on that p, and a Cox fit with samples held alike calls its p corrected; 190: Association with samples held alike draws the adjusted effect and its interval; 189: a plot says a p as its step's line does, Mixed model says each image within its patient; 188: Compare groups' Samples as a box plot when asked; 138: Compare groups names yes and no with their column, Leave one out marks what changes direction; 134: the gates on Two markers and Histograms, one marker at a time; 133: a polarization plot says the pair it drew (chosen), and its heatmap reads a cell type any marker was tested in; 132: the group names beside Still followed are never cut off, and a polarization result with no tested pair says so; 131: Only cells near each other leaves the squares, and a distance matrix has the colors of Distance against chance; 130: where two cell types meet is the page's own tissue map (places.bin); Within distance takes bins of your own; 124: lengths in µm where the pixel size is known, or in pixels (Distances in); the map of where two types meet lies on the cells with a scale bar; 123: the map of where two types meet has axes and a value per square; 122: a percent axis keeps the decimals its ticks need; 121: Cell-cell interaction and Boundaries draw the share of the tissue or the edge, against chance and on the tissue; 120: Within distance leads to Compare groups; 119: Spatial distance has Within distance; 118: long image names are drawn as the parts that tell them apart, a matrix of a few pairs fills its width; 117: Normalize draws Counts per cell and Genes, PCA & neighbors How many (countfigs); 116: Batch correction By cell type and By batch (batchfigs); 113: Mixed model's Images joins the images of a patient, its differences in percent; Fold change of one sample is bars; 109: Cells per mm² as bars, a marker by image (samplefigs), bars in an order; 107: one region against another (pl.roiContrast); 106: small multiples with long names stand further apart, a patch column reads "In no patch"; Cell aggregates' patches: Samples, Against chance, By image, Patch sizes, Other settings; 104: Find markers: Across samples, In and outside; 103: Spatially variable genes over many images: Ranking, Cell type or not, By image, and the map's Cell types; 101: Proximity score's zone against chance: Samples, Against chance, By radius; 99: Distance gradients drawn from its own tables (gradientfigs): Heatmap, Against distance over patients or groups, Samples, Cells by distance, By image; 98: Hotspots of several: Shared hotspots, Samples and By image, every one's hotspots on one map; 97: Boundaries around one region: At the edge, By distance (µm), By image, the places from inside out; 96: a share's difference is read in percent (hotspots, edges, the shared zone); 95: Compare groups' samples of a spatial pair count the ones with a value ("13 of 33 patients"); polarization By cell type's key clear of the bar's two-line title; 94: Compare groups' By group of distances is red where closer, as the step's own views; Spatial distance split by a column shows every group, one row keeps a color bar that reads; a pair of long names on an axis keeps both of them; Spatial distance over many images: By image shows the pairs furthest from chance, the images group by group, and Against chance grays the pairs that fail the test across them; 93: Spatial distance over many images: By image shows the pairs furthest from chance, the images group by group, and Against chance grays the pairs that fail the test across them; 92: the names over grouped columns are whole, and a color bar's long title takes two lines beside a few rows; By distance of a polarization pair marks where toward turns to away; 91: Neighborhood detection has By image (the share of each image per neighborhood, group by group), and What each holds in number order; 90: a polarization pair in Compare groups names its cells ("PD-1 toward PD-L1 in CD8 T cell"), its axis says which way; 89: Cell polarization over many images: By image has the images as columns, group by group, and titles say gray where squares are gray; 86: "gray"; a By group of many rows names its groups over the squares; Leave one out says when the rows shown all keep their direction; 85: Cell-cell interaction over many images and types: By image shows the pairs furthest from chance with the images group by group; Across radii shows the leading pairs by name, in µm, with the step's own radius marked; "neighbors"; 83: the Separation plot in outcomefigs: counted from chance both ways, which outcome each side is higher in, its adjusted p, the strongest first; 82: Survival's plots in outcomefigs: ratios per SD with their adjusted p, curves by sample group, censored ticks, how many are still followed; 81: Compare groups' volcano dots as large as its forest's when they are few; 80: a test across samples says what it counted once ("patient"); 79: Compare groups gains Pairs of groups and Leave one out, three groups their pairs' brackets, Association's Samples drawn as Compare's with its adjusted p, survival bands without corner dots; 78: Compare groups and Mixed model write each adjusted p on the plot (brackets, a column, in the squares); 77: Compare groups with three or more groups opens on By group, its forest rows name their group; 76: Compare groups and Mixed model in larger dots, medians, directions on the axis (comparefigs); 75: a heatmap of more than 40 rows grows with them; 74: a square heatmap sits against its row names, its colour bar beside it (smSquare), a long bar title on two lines; 73: the grey with no gap; 72: the grey a touch wider than its square (no colour fringe); 71: the grey and its key one legend group (the eye beside the key lifts it); 70: the averaged polarization heatmap names its test across images with Significant only off too (its p on the hover); 69: the grey drawn over the colour, out of the hover (a greyed square still gives its score and p); 68: Cell polarization's heatmaps grey the squares Significant only leaves out (one image: its own test; averaged: the step's test across images), empty where never tested; 67: Cell polarization's map offers only the pairs the step tested (towards_ok, groups_ok); 66: a heatmap the page sorts has its customdata and text in the sorted order (plotly reads them by place: the hover named another square's numbers); 65: the hatch lines placed by category name (the page sorts the rows); 64: SCIMAP Pro hatches a marked heatmap square across (lines, not one symbol); 63: the polarization heatmap averaged over images hatches a square fewer images tested, "images tested: 1 of 4" on hover (SCIMAP Pro pl.spatialPolarization); 62: Cell polarization views open on a pair tested in the most images; 61: the untested cell types leave the plot for the step's notes; 60: that note first; 59: the same, read from the rows written (c.polar_tested); 58: Cell polarization's heatmaps name the cell types never tested (no column); 57: Cell polarization tests every marker pair (sp.spatialPolarization 2026-12-14): marker x toward matrix, groups, regions, images, the contact views gone; 56: Cell polarization Stage 5 -- At the contact, Each other, Around the cell (polarviews.py), the heatmap toward where they touch; 55: an interaction pair map opens on the pair the step found most enriched (views: interaction); 54: a distance pair map opens with Nearest links on; 53: a pair map opens with Density on and each cell a dot (views: interaction, distance); 52: the page drops SCIMAP Pro's mark, a bar chart as tall as its legend; every category labelled (up to 80), long labels cut, a cluster matrix names its rows only, a square heatmap's key above it; 51: a violin of several markers draws every marker, one row each (SCIMAP Pro's menu showed one); 50: an Image overlay beside a step's tissue map (views._overlay); 49: the network's legend aligned under its title; 48: the network keeps its height on the page (meta.smFixedHeight); 47: the interaction network as tall as its node count needs (not SCIMAP Pro's page height); 46: distance -- a pair under 20 cells of its target kind in an image left out of the matrix (hatched when no image is left), the distribution and against chance (SCIMAP Pro minCells); 45: Similarity compares images or kinds, by composition or marker profile (titles, hover, notes); 44: "In your result" re-read (heatmap tip names the layer read, compare groups, self pairs, SVG no clear pattern); 43: result-text audit -- titles say a colour column in words ("colored by clusters", "by image") and a label with its column ("Hotspots of cluster 4"), "In your result" re-read; 42:distance on a log scale -- the matrix's colour bar and hover in real units, the gradient profile's log axis; 41: a clusters axis says each cluster's suggested name, muted (tl.nameClusters), the download too; 40: an axis or legend titled by a column key says it in words ("Clusters"), view titles too; 39: interaction -- a notice over the plot when Significant only leaves no pair; 38: interaction -- Significant only, each cell's adjusted p and n on hover; 37: Statistics -- compare, association and survival say "one value per sample", their axes left as drawn; 36: the steps slider, never the size one; 35: a figure's slider steps kept as `states`, drawn as the page's own control; 34: "In your result" cached with each view, what it shows (WP19); 33: one colour per category from the notebook map, readable palettes, heatmap group squares (WP35); 32: composition grouped by the condition, "P01 · reactive" (WP33); 31-30: neighborhoods against the tissue, SVG map on its top gene (WP32); 29-28: distance against chance, viridis + unit, region bars (WP31); 27: interaction half matrix, natural rows with (n=), median wording (WP25)

#: `pl.rankFeatures`' styles that draw one group's markers whole: not a panel of bars per group.
ONE_GROUP = ("samples", "share")

FORMATS = {"png": "image/png", "pdf": "application/pdf", "svg": "image/svg+xml"}

FONT = '"Source Sans 3", "Source Sans Pro", -apple-system, system-ui, sans-serif'
INK = "#344054"
MUTED = "#6b7689"
#: A suggested name beside a cluster id on an axis: lighter than the id, so it reads as a note on it.
NAME_INK = "#98a2b3"
RULE = "#eef0f4"
EDGE = "#e4e7ee"

#: Most values one violin or box sends to the page. plotly draws the shape
#: from the values themselves, so a distance distribution over every cell is
#: megabytes; a fixed sample of each draws the same shape.
SPREAD_POINTS = 2500


#: What a view is: its result, its kind and its cells. Another of these is another view, never an extra argument.
_THE_VIEW = frozenset({"kind", "label", "imageId", "layer", "xCoordinate", "yCoordinate", "phenotype", "domains"})


def extra_of(tool_id, view, text) -> dict:
    """A panel's own arguments (`opts["extra"]`, `name = value` lines) for its plotting function, checked against
    what the function takes; ValueError with the reason."""
    from plexora.plugins.scimap.server import advanced

    if not str(text or "").strip():
        return {}
    if not view.fn or view.fn in views.SCATTER_FNS or view.kind in ("lines", "polar", "rows", "table", "related"):
        raise ValueError(f"The page draws {view.name} itself: it takes no other arguments. Its settings and the "
                         "colors can be changed.")
    found = advanced.check(tool_id, f"pl.{view.fn}", text)
    if not found["ok"]:
        raise ValueError(found["errors"][0]["message"])
    if found["notes"]:
        # Handed on to a plotting library that says nothing when it does not know it: it would look done.
        takes = [a["name"] for a in arguments(f"pl.{view.fn}")]
        raise ValueError(f"{found['notes'][0]['name']} is not an argument of pl.{view.fn}. It takes: {', '.join(takes)}.")
    held = [name for name in found["params"] if name in _THE_VIEW]
    if held:
        raise ValueError(f"{held[0]} is what this plot is of: open another plot instead.")
    return found["params"]


def arguments(key) -> list:
    """What a plotting function takes that a panel can be given: `[{name, what, default}]`."""
    from plexora.plugins.scimap.server import advanced, catalog, functionstep

    record = (catalog.load().get("functions") or {}).get(key) or {}
    return [{"name": p["name"], "what": functionstep._sentence(p.get("description")),  # noqa: SLF001
             **({"default": p["default"]} if p.get("default") not in (None, "None") else {})}
            for p in record.get("params") or [] if str(p.get("name") or "").isidentifier()
            and p["name"] not in advanced.NOTEBOOK and p["name"] not in _THE_VIEW and not p.get("plumbing")
            and p["name"] not in ("data", "adata") and p.get("group") not in ("output", "performance")]


def _advanced(eff, spec, tool_id=None, view=None, opts=None):
    """The step's Advanced lines for this plotting function, as written, then the panel's own."""
    extra = (eff.get("advanced") or {}).get(f"pl.{spec['fn']}") or {}
    spec["kwargs"].update(extra)
    if (opts or {}).get("extra") and view is not None:
        spec["kwargs"].update(extra_of(tool_id, view, opts["extra"]))
    return spec


def plan(tool_id, eff, work, display=None, cell=None) -> list[dict]:
    """The figures a step draws through SCIMAP Pro: `[{name, title, fn, kwargs,
    view, opts}]`, one per panel the step shows (its kept views, else the
    tool's defaults). `name` is the panel's id. A view the page draws itself
    (a table) has no figure; the UMAP's embedding is drawn by the page but
    downloads as SCIMAP Pro's `pl.umap`.
    """
    c = views.context(tool_id, eff, work, display)
    full = bool(work.get("columns"))
    out = []
    for panel in views.panels_of(cell or {"tool": tool_id}, c if full else None):
        # This step's own variant of a view first (Cell composition split by an ROI column).
        view = views.find(tool_id, panel["view"], c) or views.find(tool_id, panel["view"])
        if view is None or (not view.fn and view.kind not in ("lines", "polar")):
            continue
        spec = views.spec(tool_id, view, c, panel["opts"])
        spec.update(name=panel["id"], view=view.id, opts=panel["opts"])
        try:
            out.append(_advanced(eff, spec, tool_id, view, panel["opts"]))
        except ValueError:  # an argument another SCIMAP Pro took: the plot is drawn without it
            out.append(_advanced(eff, spec))
    return out


def key(run_id, display=None) -> str:
    digest = hashlib.sha1(json.dumps(display or {}, sort_keys=True).encode()).hexdigest()[:10]
    return f"fig:{run_id}:{FIGURE_VERSION}:{digest}"


def _given(key, value) -> bool:
    """Whether an argument is passed on: not one left unset. `pVal=None` is said, not unset: no cut, where leaving
    it out is SCIMAP Pro's 0.05 (Significant only off still greyed the squares)."""
    return (value is not None or key == "pVal") and not key.startswith("_")


def _call(spec, data, **switches):
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    fn = getattr(sm.pl, spec["fn"])
    from plexora.plugins.scimap.server.views import register_cmaps

    register_cmaps()
    kw = {k: v for k, v in spec["kwargs"].items() if _given(k, v)}
    if spec["kwargs"].get("_log"):
        data = _logged(sm, data, kw.get("layer"))
        kw["layer"] = LOG_LAYER
    if spec["kwargs"].get("_gate"):
        data = _gated(sm, data, kw.get("layer"))
        kw["layer"] = GATE_LAYER
    if spec["kwargs"].get("_within"):
        # A map of one kind of cell: the others are left out of the file.
        column, value = spec["kwargs"]["_within"]
        data = _kept(sm, data, column, [value])
    if spec["kwargs"].get("_only"):
        data = _kept(sm, data, *spec["kwargs"]["_only"])
    if spec["kwargs"].get("_table"):
        # A Similarity of kinds, or by marker profile: the columns of SCIMAP Pro's own table, correlated.
        data = similarity_table(spec["kwargs"]["_table"], data)
        kw["layer"] = None  # the table's own values (`.X`), never a layer it does not have
    if spec["fn"] == "densityPlot2D" and not kw.get("gates") and not switches.get("interactive"):
        kw.update(hline=None, vline=None)  # the download has no line either: `gate_lines`
    return fn(data, show=False, verbose=False, **kw, **switches)


def _kept(sm, data, column, values):
    """The cells of these groups, as data of their own."""
    held = sm.io.init(str(data), streamData=False, verbose=False) if isinstance(data, (str, Path)) else data
    return held[held.obs[column].astype(str).isin([str(v) for v in values]).to_numpy()].copy()


def gate_lines(raw, note, spec) -> str:
    """The lines of a marker's distribution are its gates. Without gates SCIMAP Pro draws one to drag from (the
    middle of the values), which nobody set: taken off, with its words. The note, saying what the lines are."""
    note = re.sub(r"; drag (the|a) line to move (the|its) gate", "", note)
    lines = (raw.get("layout") or {}).get("shapes") or []
    if not spec["kwargs"].get("gates"):
        if raw.get("layout"):
            raw["layout"]["shapes"] = []
        return note
    several = len(lines) > (2 if spec["fn"] == "densityPlot2D" else 1)
    return note + ("; red line: the gate" + (" (the middle one of the images)" if several else "") if lines else "")


def similarity_table(table, data):
    """What a Similarity panel correlates when it is not images by composition, as a small AnnData whose
    columns `pl.correlation(by="marker")` correlates across its rows (owner, 2026-12-06). Made in memory by
    SCIMAP Pro; nothing is written back.

    - `of="shares"`: each kind's share in each sample, `pl.barplot(method="percent")` (the Stacked share's
      numbers). Rows: the samples; columns: the kinds.
    - `of="means"`: each group's mean of each marker as a z-score per marker, `pl.heatmap` on the layer the
      heatmap reads. Rows: the markers; columns: the groups (kinds or samples)."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import install

    if table.get("of") == "shares":
        frame = _call({"fn": "barplot", "kwargs": {"xAxis": table["rows"], "yAxis": table["columns"],
                                                   "method": "percent", "subsetXAxis": table.get("subset")}},
                      data, returnData=True)
    else:
        frame = _call({"fn": "heatmap", "kwargs": {"groupBy": table["columns"],
                                                   "standardScale": install.heatmap_scale("marker"),
                                                   "subsetMarkers": table.get("markers") or None,
                                                   "subsetGroups": table.get("subset"),
                                                   "layer": table.get("layer"), "_log": table.get("log") or None}},
                      data, returnData=True)
        frame = frame.T
    if frame is None or not len(frame):
        raise ValueError("Nothing to compare: the table is empty.")
    values = np.nan_to_num(np.asarray(frame, dtype="float32"))
    return ad.AnnData(X=values, obs=pd.DataFrame(index=[str(i) for i in frame.index]),
                      var=pd.DataFrame(index=[str(c) for c in frame.columns]))


#: The layer a gated dot plot reads, made in memory: the gated values (gate at
#: 0.5, `pp.rescale`) moved so the gate is just below zero. SCIMAP Pro's dot
#: plot counts values above zero, so its size is the share of cells at or above
#: the gate (owner D3). Nothing is written back.
GATE_LAYER = "plexora_view_above_gate"
_GATED = {}


def _gated(sm, data, layer):
    import os

    import numpy as np

    def shift(adata):
        values = adata.layers[layer]
        values = values.toarray() if hasattr(values, "toarray") else np.asarray(values)
        # rescale maps x >= gate onto [0.5, 1]: 0.5 itself is at the gate. A
        # cell below the gate is 0 (SCIMAP Pro detects a value by != 0), one at
        # or above it is how far above the gate it is.
        above = values.astype("float32") - np.nextafter(np.float32(0.5), np.float32(0))
        adata.layers[GATE_LAYER] = np.maximum(above, np.float32(0))

    if not isinstance(data, (str, Path)):
        shift(data)
        return data
    path = str(data)
    key = (path, os.stat(path).st_mtime_ns, layer)
    with _LOGGED_LOCK:
        if _GATED.get("key") == key:
            return _GATED["adata"]
        adata = sm.io.init(path, streamData=False, verbose=False)
        shift(adata)
        _GATED.clear()
        _GATED.update(key=key, adata=adata)
        return adata


_TOP = {}


def top_markers(spec, data) -> list:
    """The top `n` features of each group, for a heatmap or dot plot of more
    features than it can show (owner D4): SCIMAP Pro's group means of every
    feature (`pl.dotplot(returnData=True)`), each group's top `n` by the one
    picker (`topmarkers.pick`: effect and prevalence floor), in group order,
    each feature once. The page and the download pick the same list."""
    import os


    r = spec.get("resolved") or {}
    top = r.get("top") or {}
    n = int(top.get("n") or 5)
    kw = spec["kwargs"]
    group = r.get("group")
    stamp = None
    if isinstance(data, (str, Path)):
        try:
            stamp = (str(data), os.stat(data).st_mtime_ns)
        except OSError:
            stamp = None
    key = (stamp, group, r.get("layer"), bool(r.get("log")), n, bool(kw.get("_gate")),
           tuple(kw.get("subset") or ()))
    if stamp is not None and key in _TOP:
        return list(_TOP[key])
    probe = {"fn": "dotplot", "kwargs": {"markers": list(r.get("markers") or ()), "groupBy": group,
                                         "layer": r.get("layer"), "log": bool(r.get("log")),
                                         "imageId": kw.get("imageId"), "subset": kw.get("subset"),
                                         "_gate": kw.get("_gate"),
                                         **({"layer": "gated", "log": False} if kw.get("_gate") else {})}}
    frame = _call(probe, data, returnData=True)
    # The one picker (WP30, INTERPRETATION-02): a positive effect and a prevalence floor, never a stain or a
    # control probe; Name groups' chips read the same rule.
    from plexora.plugins.scimap.server import topmarkers

    gated = bool(kw.get("_gate"))
    logged = not gated and (bool(r.get("log")) or r.get("layer") == "log" or "log1p" in str(r.get("reads") or ""))
    tops = topmarkers.pick(frame, n=n, order=[str(g) for g in (r.get("order") or [])], logged=logged)
    picked = []
    for g, found in tops.items():
        added = 0
        for marker in found:
            if added >= n:
                break
            if marker not in picked:
                picked.append(str(marker))
                added += 1
    if stamp is not None:
        if len(_TOP) > 16:
            _TOP.clear()
        _TOP[key] = tuple(picked)
    return picked


def prepare(spec, data) -> dict:
    """The view spec made concrete for this file: the top features of each
    group put in place of every feature (D4). Shared by the page's figure and
    the download, so both draw the same features in the same order."""
    r = spec.get("resolved") or {}
    if spec.get("fn") == "rankFeatures" and spec["kwargs"].get("sortBy") == "auroc" \
            and not _ranking_has(data, spec["kwargs"].get("label"), "auroc"):
        # A ranking SCIMAP Pro made without AUROC: its score, said on the axis.
        return {**spec, "kwargs": {**spec["kwargs"], "sortBy": "score"}}
    if r.get("pick"):
        return _picked_spread(spec, data)
    if not r.get("top"):
        return spec
    picked = top_markers(spec, data)
    if not picked or len(picked) >= int(r["top"].get("of") or 0):
        # The tops of every group are every feature: the plot shows them all and says nothing of a top.
        return {**spec, "resolved": {**r, "top": None}}
    kwargs = dict(spec["kwargs"])
    kwargs["subsetMarkers" if spec["fn"] == "heatmap" else "markers"] = picked
    return {**spec, "kwargs": kwargs, "resolved": {**r, "markers": picked,
                                                   "top": {**r["top"], "shown": len(picked)}}}


def _ordered_bars(spec, path, c) -> dict:
    """A bar chart whose samples stand by a kind of cell, or by how many cells they hold (Order by)."""
    kw = spec["kwargs"]
    if not kw.get("_sort"):
        return spec
    from plexora.plugins.scimap.server import samplefigs

    names = samplefigs.bar_order(path, c, kw["xAxis"], kw["_sort"], kw.get("subsetYAxis"), kw.get("method"))
    shown = set(kw.get("orderXAxis") or names or ())
    names = [n for n in names or () if n in shown]
    if not names:
        return spec
    # The kind they stand by goes on the axis, where the order shows.
    kinds = kw.get("orderYAxis") or []
    kinds = [k for k in kinds if k == kw["_sort"]] + [k for k in kinds if k != kw["_sort"]]
    return {**spec, "kwargs": {**kw, "orderXAxis": names, "orderYAxis": kinds or None}}


def density_table(path, work, c) -> dict:
    """`{columns, rows}`: cells per mm² of tissue of each kind in each image, and the image's tissue area, from
    SCIMAP Pro's `tl.cellDensity` (BIOLOGIST-10). Images labelled and ordered by the condition (BIOLOGIST-R5-11)."""
    from plexora.plugins.scimap.server import results

    body = results.composition(path, c.source, work, by=c.by, name_by=c.name_by, density=c.density)
    found = body.get("density") or {}
    labels = body.get("image_labels") or {}
    order = {img: i for i, img in enumerate(body.get("images") or [])}
    images = sorted(found.get("images") or [], key=lambda i: order.get(i, len(order)))
    index = {img: i for i, img in enumerate(found.get("images") or [])}
    kinds = results.natural(found.get("kinds") or [])
    at = {k: i for i, k in enumerate(found.get("kinds") or [])}
    rows = [[labels.get(img, img), found["area_mm2"][index[img]], *[found["per_mm2"][index[img]][at[k]] for k in kinds]] for img in images]
    columns = [{"key": "image", "label": "Image"}, {"key": "area", "label": "Tissue mm²", "num": True},
               *[{"key": k, "label": f"{k} /mm²", "num": True} for k in kinds]]
    return {"columns": columns, "rows": rows}


def gate_table(spec, data, c) -> dict:
    """`{columns, rows}`: the share of each group's cells at or above each gate, one row per image and group
    (WP30, BIOLOGIST-09). The numbers are SCIMAP Pro's gated dot plot fractions, one image at a time."""
    from plexora.plugins.scimap.server.results import natural

    kw = dict(spec["kwargs"])
    markers = [str(m) for m in kw.get("markers") or ()]
    images = [str(i) for i in (kw.get("subset") or c.images or [])]
    rows = []
    for image in natural(images) if images else [None]:
        probe = {"fn": "dotplot", "kwargs": {**kw, "subset": [image] if image is not None else None}}
        frame = _call(probe, data, returnData=True)
        if frame is None or not len(frame):
            continue
        shares = frame.pivot_table(index="group", columns="marker", values="fraction", aggfunc="first")
        shares.index = [str(i) for i in shares.index]
        shares.columns = [str(m) for m in shares.columns]
        for group in natural(list(shares.index)):
            rows.append([image or "", group, *[None if m not in shares.columns or shares.at[group, m] != shares.at[group, m]
                                               else round(100.0 * float(shares.at[group, m]), 1) for m in markers]])
    columns = [{"key": "image", "label": "Image"}, {"key": "group", "label": _column_words(c.group) if c.group else "Group"},
               *[{"key": m, "label": f"% {m}+", "num": True} for m in markers]]
    return {"columns": columns, "rows": rows}


def _ranking_has(data, label, column) -> bool:
    """Whether the ranking SCIMAP Pro wrote under `uns[label]` has `column`."""
    try:
        if not isinstance(data, (str, Path)):
            frame = data.uns.get(label)
            return frame is not None and column in getattr(frame, "columns", frame)
        from plexora.plugins.scimap.server import results

        with results._open(data) as f:  # noqa: SLF001
            if label not in f["uns"]:
                return False
            node = f["uns"][label]
            names = list(node.keys()) if hasattr(node, "keys") else []
            return column in names or column in list(node.attrs.get("column-order", []))
    except Exception:  # noqa: BLE001 -- unknown: the score, which every ranking has
        return False


def _rank_bars(data, spec) -> None:
    """A Top markers panel shows only bars that set the group apart (INTERPRETATION-R5-13): never a nuclear
    stain or a control probe still analysed, never a bar at or below no difference (AUROC 0.5, a score or
    fold change of 0). Every per-bar array of a trace is filtered alike."""
    import numpy as np

    hide = {str(m) for m in ((spec.get("resolved") or {}).get("hide") or ())}
    by = (spec.get("kwargs") or {}).get("sortBy") or "score"
    floor = 0.5 if by == "auroc" else 0.0
    for trace in data:
        if trace.get("type") != "bar":
            continue
        names = [str(v) for v in (_decode(trace.get("y")) if trace.get("y") is not None else [])]
        values = np.asarray(_decode(trace.get("x")), dtype="float64").ravel() if trace.get("x") is not None else None
        if values is None or len(values) != len(names):
            continue
        keep = [i for i, (name, v) in enumerate(zip(names, values)) if name not in hide and np.isfinite(v) and v > floor]
        if len(keep) == len(names):
            continue
        n = len(names)

        def cut(value):
            if isinstance(value, (list, dict)):
                arr = _decode(value)
                if len(arr) == n:
                    return [arr[i].tolist() if hasattr(arr[i], "tolist") else arr[i] for i in keep]
            return value

        for key in ("x", "y", "customdata", "text", "hovertext"):
            if key in trace:
                trace[key] = cut(trace[key])
        marker = trace.get("marker")
        if isinstance(marker, dict) and "color" in marker:
            marker["color"] = cut(marker["color"])


def _short(name, most=18) -> str:
    name = str(name)
    return name if len(name) <= most else name[:most - 1] + "\u2026"


def _picked_spread(spec, data) -> dict:
    """A violin opened with no markers chosen: the markers that set the groups apart most (each group's
    highest standardised mean, group by group, as the heatmap's top of each group), never the first of
    the panel by position (PR-3). The title names them."""
    r = spec["resolved"]
    try:
        picked = top_markers({**spec, "resolved": {**r, "top": {"n": 1}}}, data)[:int(r["pick"])]
    except Exception:  # noqa: BLE001 -- the panel's first markers still draw
        return spec
    if not picked:
        return spec
    kwargs = {**spec["kwargs"], "keys": picked}
    return {**spec, "kwargs": kwargs, "title": "Spread of " + ", ".join(picked)
            + (" by " + str(spec.get("title") or "").rpartition(" by ")[2] if " by " in str(spec.get("title") or "") else " by group"),
            "resolved": {**r, "markers": picked, "pick": None, "picked": True}}


#: The layer a logged view reads, made in memory by SCIMAP Pro's `pp.log1p`.
LOG_LAYER = "plexora_view_log"
_LOGGED = {}
_LOGGED_LOCK = __import__("threading").Lock()


def _logged(sm, data, layer):
    """The working file in memory with `pp.log1p` of `layer` added as
    LOG_LAYER: what a plot with no `log` of its own draws when the page asks
    for logged values. SCIMAP Pro computes it; nothing is written back. The
    last one is kept, keyed by the file's stamp, so switching views is quick."""
    import os

    if not isinstance(data, (str, Path)):
        _log1p(sm, data, layer)
        return data
    path = str(data)
    key = (path, os.stat(path).st_mtime_ns, layer)
    with _LOGGED_LOCK:
        if _LOGGED.get("key") == key:
            return _LOGGED["adata"]
        adata = sm.io.init(path, streamData=False, verbose=False)
        _log1p(sm, adata, layer)
        _LOGGED.clear()
        _LOGGED.update(key=key, adata=adata)
        return adata


def _log1p(sm, adata, layer):
    """log1p of `layer` into LOG_LAYER, by whichever SCIMAP Pro call this
    release has: `pp.transform(method="log1p")` (0.1.29 on) or `pp.log1p`."""
    kw = dict(layer=_source_layer(layer), targetLayer=LOG_LAYER, verbose=False, progress=False)
    if hasattr(sm.pp, "transform"):
        sm.pp.transform(adata, method="log1p", **kw)
    else:
        sm.pp.log1p(adata, **kw)


def _source_layer(layer):
    """`pp.log1p`'s name for a view's matrix: `None` is X."""
    return None if layer in (None, "X") else layer


def _first_line(exc) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0][:300]


def draw(tool_id, eff, path, work, view_id, opts=None, display=None, data=None) -> dict:
    """One view with its settings: `{view, title, kind, figure | image | error}`.

    `data` stands in for the working file when a view needs something the
    step did not store (Across radii: `computed`). A view that cannot be
    drawn says why instead of failing the step: the numbers are in the
    summary either way.
    """
    c = views.context(tool_id, eff, work, display)
    view = views.find(tool_id, view_id, c)
    own = registry.added(tool_id)
    if view is not None and own is not None and own.draw is not None and (own.make is None or view.kind == "image"):
        return own.draw(eff, view)  # a picture the run made and kept (Custom plot, a Python step's figure)
    if view is None:
        has = [f"{v.id} ({v.hint or v.name})" for v in views.offered(tool_id, c) if v.id not in ("overlay", "table")]
        return {"view": view_id, "title": "", "kind": "plot",
                "error": "This step does not offer that view." + (f" It has {'; '.join(has)}." if has else "")}
    try:
        spec = _advanced(eff, views.spec(tool_id, view, c, opts), tool_id, view, opts)
    except ValueError as exc:
        return {"view": view.id, "title": view.name, "kind": view.kind, "error": str(exc)}
    c = views.shown_in(c, opts)
    entry = {"view": view.id, "title": spec["title"], "fn": view.fn, "kind": view.kind, "call": call_text(spec)}
    if tool_id == "polarization" and view.fn == "spatialPolarization":
        entry["chosen"] = views.polar_drawn(view, c, opts or {})
    if view.kind == "compute":
        # What the view computes is recorded with it, and its call text is
        # both lines: the analysis, then the plot (PRINCIPLES-19).
        made = compute_call(tool_id, eff, work)
        entry["compute"] = made
        entry["call"] = compute_text(made) + "\n" + entry["call"]
    if view.kind == "embedding":
        # Drawn by the page's scatter from every cell; this is what it draws
        # and what the download draws (C5, A9b).
        entry["scatter"] = spec.get("scatter")
        return entry
    if view.kind in ("table", "markers"):
        # Drawn by the page from the step's summary; only the download asks SCIMAP Pro (`export`).
        return entry
    if view.kind == "related":
        # Related clusters: the cluster means, default markers and tree the page draws (related.py).
        try:
            entry.update(related_entry(spec, data if data is not None else path, c))
        except Exception as exc:  # noqa: BLE001 -- one view must not cost the others
            entry["error"] = _first_line(exc)
        return entry
    if view.kind == "lines":
        try:
            from plexora.plugins.scimap.server import batchfigs, countfigs, gradientfigs, samplefigs

            what = spec["kwargs"].get("draw")
            entry.update(batchfigs.entry(spec, path, c) if what in batchfigs.DRAWN
                         else samplefigs.entry(spec, path, c) if what in samplefigs.DRAWN
                         else countfigs.entry(spec, path, c) if what in countfigs.DRAWN
                         else gradientfigs.entry(spec, path, c, eff))
        except Exception as exc:  # noqa: BLE001 -- one figure must not cost the others
            entry["error"] = _first_line(exc)
        return entry
    if view.kind == "compute" and data is None:
        return {**entry, "needs_compute": True, "cost": view.cost}
    try:
        if view.kind == "rows" and view.fn == "cellDensity":
            entry["call"] = entry["call"].replace("sm.pl.", "sm.tl.", 1)
            from plexora.plugins.scimap.server import samplefigs

            entry["table"] = density_table(path, work, c)
            entry["sampled"] = samplefigs.dense_facts(path, c)
            return entry
        if view.kind == "rows":
            entry["table"] = gate_table(spec, data if data is not None else path, c)
            return entry
        if view.kind == "image":
            entry["image"] = _picture(spec, data if data is not None else path)
        else:
            source = data if data is not None else path
            spec = prepare(_ordered_bars(spec, path, c), source)
            entry["title"] = spec["title"]
            if tool_id == "composition" and not c.per and (spec["kwargs"].get("_axis") or "Image") != "Image":
                # A bar per patient: "In your result" adds each one's images up as the bars do.
                from plexora.plugins.scimap.server import samplefigs

                entry["pooled"] = {"by": spec["kwargs"]["xAxis"], "of": samplefigs.of_images(path, c, spec["kwargs"]["xAxis"])}
            entry["call"] = call_text(spec) if view.kind != "compute" else entry["call"]
            counted = view.fn == "spatialDistance" and spec["kwargs"].get("kind") == "within"
            if counted and not spec["kwargs"].get("distanceTo"):
                return {**entry, "unavailable": "Choose the cell type to measure to."}
            if c.polar_none and view.fn == "spatialPolarization":
                return {**entry, "unavailable": "No pair had enough scored cells to test."}
            made = _call(spec, source, interactive=True, returnFig=True, **({"returnData": True} if counted else {}))
            figure = made[0] if isinstance(made, tuple) else made
            if _network_empty(spec, figure):
                spec["kwargs"]["minEffect"] = 0.0
                entry["call"] = call_text(spec)
                figure = _call(spec, source, interactive=True, returnFig=True)
                figure = _open_fewer(figure[0] if isinstance(figure, tuple) else figure)
            if counted:
                entry["table"] = within_table(made[-1], c)
                offered = within_compared(spec, c, work)
                if offered:
                    entry["offer"] = offered
            if figure is None:
                return {**entry, "unavailable": "Nothing is left to draw with these settings."}
            raw = json.loads(figure.to_json())
            note = _subtitle(raw)
            if view.fn in ("distPlot", "densityPlot2D"):
                note = gate_lines(raw, note, spec)
            if view.fn in PAIR_MATRICES and data is None:
                # Before restyle, which drops the figure's own menu (its "every pair" values are read here).
                pair_hover(raw, spec, c, path)
            similar = similar_of(c, {**views.defaults(view, c), **dict(opts or {})}) if view.id == "similarity" \
                else None
            if similar and similar["compare"] == "kinds":
                spec = {**spec, "swatches": views._custom_colors(c, c.source) or {}}  # noqa: SLF001
            fig, thinned = restyle(raw, spec, opts)
            if similar:
                similarity_hover(fig, c, similar)
                entry["similar"] = similar
            _image_axes(fig, c)
            note = _feature_words(fig, note, c)
            _drawn_interval(fig)
            if view.fn == "spatialProximityScore" and view.id == "scores":
                _shares_first(fig)
            if view.id == "kinds":
                fig.setdefault("layout", {})["showlegend"] = False  # one series: the one image
            if thinned:
                note = (note + " · " if note else "") + thinned
            if (spec.get("outcome") or {}).get("effects"):
                note = (note or "").replace("; 0.5 is chance", "")    # the adjusted effect is drawn, not the separation
            note = _pairs_note(spec, c, _spec_note(spec, note))
            note = note if spec.get("radii") else _pooling_note(view, c, spec, opts, note, entry["title"])
            note = _significance_note(spec, c, note)
            if view.fn == "volcano" and (spec["kwargs"] or {}).get("kind") == "bars":
                note = _ratio_bars(fig, note, c)
            if view.id == "samples" and getattr(c, "what", None) == "result":
                note = _measured_note(note, fig)
            entry.update(note=note, figure=fig, shows=shows(spec))
            notice = significance_notice(spec, c, path if data is None else None, view)
            if notice:
                entry["notice"] = notice
            r = spec.get("resolved") or {}
            if r.get("top"):
                entry["top"] = dict(r["top"])
            if spec["kwargs"].get("_gate") and not _sizes_vary(fig):
                # D3: a gated dot plot is drawn only when its sizes say something.
                entry.pop("figure", None)
                entry["unavailable"] = ("Every group has the same share of cells above the gate for every "
                                        "marker, so the dots would all be one size. The heatmap shows the means.")
            if view.fn == "spatialScatterPlot" and data is None:
                entry["legend"] = _map_legend(spec, work)
    except Exception as exc:  # noqa: BLE001 -- one figure must not cost the others
        entry["error"] = _first_line(exc)
    return entry


def within_compared(spec, c, work) -> dict | None:
    """Compare groups on the pair Within distance shows: `{label, tool, params}`, where the step kept this very share
    (its Count within), so the plot and the test are the same number. None for every other distance or pair."""
    from plexora.plugins.scimap.server import resultpairs

    kw, result = spec["kwargs"], f"{c.label}{resultpairs.NEAR}"
    if not c.many or not kw.get("distanceFrom") or not c.own_reach or abs(kw["maxDistance"] * (c.um_per_px if c.in_px else 1.0) - c.own_reach) > 1e-6 \
            or f"{result}_samples" not in {str(k) for k in work.get("uns") or []}:
        return None
    pair = resultpairs.name(f"{kw['distanceFrom']}{resultpairs.SEPARATOR}{kw['distanceTo']}",
                            {"tool": f"distance{resultpairs.NEAR}"})
    return {"label": "Compare between groups", "tool": "compare",
            "params": {"what": "result", "result": result, "which": [pair]}}


def within_table(frame, c) -> dict:
    """Within distance's numbers, a row per image (`pl.spatialDistance(kind="within", returnData=True)`), for the
    table under the plot. The bands are `hidden` there and written to the CSV."""
    import numpy as np

    said = frame.attrs
    unit = said.get("distanceUnit") or ""
    origin = ", ".join(said.get("distanceFrom") or []) or "Cells"
    aim = ", ".join(said.get("distanceTo") or [])
    reach = f"{round(float(said['edges'][-1]), 2):g} {unit}".strip()
    # A type measured to itself: one count, not the same one twice.
    same = said.get("distanceFrom") == said.get("distanceTo")
    held = [(c.image or "Image", None), (origin, "cells"), *([] if same else [(aim, "targets")]),
            (f"Within {reach}", "within"), (f"% within {reach}", "percent"),
            (f"Mean distance ({unit})" if unit else "Mean distance", "meanDistance")]
    known = {"cells", "targets", "measured", "within", "percent", "meanDistance"}
    bands = [str(name) for name in frame.columns if name not in known]
    columns = [{"key": key or "image", "label": "Image" if key is None else label, "num": key is not None,
                **({"digits": 2 if key == "percent" else 1} if key in ("percent", "meanDistance") else {})} for label, key in held]
    columns += [{"key": name, "label": f"{name} {unit}".strip(), "num": True, "hidden": True} for name in bands]

    def cell(value, key):
        value = float(value)
        return None if not np.isfinite(value) else round(value, 3) if key in ("percent", "meanDistance") else int(value)

    rows = [[str(image)] + [cell(row[col["key"]], col["key"]) for col in columns[1:]]
            for image, row in frame.iterrows()]
    return {"columns": columns, "rows": rows, "from": origin, "to": aim, "reach": reach, "unit": unit}


def related_entry(spec, data, c) -> dict:
    """Related clusters' numbers (related.payload) and the lines a script would write for them: SCIMAP Pro's
    group means, then the tree. `data`: the working file's path, or the computed AnnData."""
    import numpy as np

    from plexora.plugins.scimap.server import related

    kw = spec["kwargs"]
    column = kw["column"]
    layer, log = kw.get("layer"), bool(kw.get("log"))
    logged = log or layer == "log" or (layer in (None, "X") and c.x_logged)
    if isinstance(data, (str, Path)):
        counts = related.counts_of(data, column)
    else:
        values, n = np.unique(np.asarray(data.obs[column]).astype(str), return_counts=True)
        counts = {str(v): int(k) for v, k in zip(values, n)}
    if kw.get("compare") == "kinds":
        # Related neighborhoods by make-up: each neighborhood's share of each cell type (SCIMAP Pro's barplot).
        source = kw["source"]
        body = related.kinds_payload(data, column, source, shown=kw.get("shown"),
                                     tree_from=kw.get("tree_from") or "default", counts=counts, pick=kw.get("pick"))
        body["reads"] = f"each neighborhood's share of each cell type ({source})"
        call = (f"shares = sm.pl.barplot(adata, xAxis={column!r}, yAxis={source!r}, method='percent', "
                f"returnData=True)  # each neighborhood's share of each cell type\n"
                f"# the tree: z-score per cell type over {len(body['tree']['markers'])} cell types, correlation "
                f"distance, scipy average linkage")
        return {"related": body, "call": call}
    body = related.payload(data, column, list(c.markers), layer=layer, log=log, logged=logged, image=c.image,
                           shown=kw.get("shown"), tree_from=kw.get("tree_from") or "default", counts=counts,
                           pick=kw.get("pick"))
    body["words"] = related.words(c.tool if c.tool in related.WORDS else "clusters", c.mode)
    if c.tool == "celltypes":
        # Related cell types: what each is a kind of, for the one-click merges, and the plots' colours.
        body.update(related.families(body["clusters"], c.call), colors=c.colors.get(column) or {})
    body["reads"] = views.reads_text(c, layer or "X", log)
    layer_arg = "" if layer in (None, "X") else f", layer={layer!r}"
    call = (f"means = sm.pl.dotplot(adata, markers=markers, groupBy={column!r}{layer_arg}, log={log!r}, "
            f"returnData=True)  # each {body['words']['group']}'s mean of each marker\n"
            f"# the tree: z-score per marker over {len(body['tree']['markers'])} markers, correlation distance, "
            f"scipy average linkage")
    return {"related": body, "call": call}


#: Proximity score's two shares (0 to 1). SCIMAP Pro draws the cell counts they come from on the same axis,
#: where the shares lie flat (its own note), so on the page the counts open hidden, a legend click away.
PROXIMITY_SHARES = ("Of all cells", "Of the chosen types' cells", "Proximity Volume", "Proximity Density")


def _shares_first(fig) -> None:
    for trace in fig.get("data") or []:
        if trace.get("name") not in PROXIMITY_SHARES:
            trace["visible"] = "legendonly"


def shows(spec) -> dict:
    """What a drawn view holds of the step's result (WP19): the features after the top-N pick, the images it is
    narrowed to. "In your result" reads only these."""
    kw = spec.get("kwargs") or {}
    out = {}
    markers = kw.get("subsetMarkers") if spec.get("fn") == "heatmap" else kw.get("markers")
    if markers:
        out["markers"] = [str(m) for m in (markers if isinstance(markers, (list, tuple)) else [markers])]
    images = kw.get("subset")
    if kw.get("imageId") and images:
        out["images"] = [str(i) for i in (images if isinstance(images, (list, tuple)) else [images])]
    return out


def _ratio_bars(fig, note, c):
    """`pl.volcano(kind="bars")` of each ROI's cell types: every bar says its ratio (SCIMAP Pro writes "above 0" on
    it), the hover says it in words, and the note counts the images that hold the ROI, not the notebook's."""
    from plexora.plugins.scimap.server.headlines import plural, times

    most, places = 0, []
    for trace in fig.get("data") or []:
        said = trace.get("hovertemplate")
        if trace.get("type") != "bar" or not isinstance(said, str) or "reads: " not in said:
            continue
        fields = dict(re.findall(r"(\w+): ([^<]*)", said))
        rows = trace.get("customdata") or []
        values = [float(v) for v in _decode(trace.get("x"))]

        def field(i, name):
            held = fields.get(name, "")
            at = re.fullmatch(r"%\{customdata\[(\d+)\]\}", held)
            return str(rows[i][int(at.group(1))]) if at else held

        place, hover = str(trace.get("name") or "the ROI"), []
        places.append(place)
        for i, value in enumerate(values):
            floored = field(i, "floored") == "True"
            images = int(float(field(i, "rows") or 1))
            most = max(most, images)
            hover.append(f"<b>{trace['y'][i]}</b> in {place}<br>{times(value)} what the whole image holds"
                         f"<br>{field(i, 'expected')} cells expected"
                         + (f"<br>Median of {images} images" if images > 1 else "")
                         + ("<br>Too few expected to read" if floored else ""))
        trace.update(text=[times(v) for v in values], customdata=hover, hovertemplate="%{customdata}<extra></extra>")
    if not most:
        return note
    return (f"{len(places)} {plural(len(places), c.per_noun or 'ROI')} · "
            + (f"The median of the {most} images that hold it" if most > 1 else "One image holds it"
               if len(places) == 1 else "One image each"))


def _network_empty(spec, figure) -> bool:
    """Whether the interaction network came back without a link: no pair above chance, and none as little as half as
    often as chance, which is where SCIMAP Pro starts. The pairs kept apart by less are then the answer."""
    kwargs = spec.get("kwargs") or {}
    return spec.get("fn") == "spatialCooccurrence" and kwargs.get("kind") == "network" \
        and kwargs.get("minEffect") is None and not any(getattr(t, "name", None) == "pair" for t in figure.data)


def _open_fewer(figure):
    """That network opened on its pairs kept apart, without the empty step for pairs together more than chance."""
    step = next((s for slider in figure.layout.sliders or () for s in slider.steps
                 if str(s.label).startswith("Fewer")), None)
    if step is None:
        return figure
    for i, shown in zip(step.args[1], step.args[0]["visible"]):
        figure.data[i].visible = shown
    figure.layout.sliders = ()
    return figure


def _drawn_interval(fig) -> None:
    """An axis says "(95% CI)" only when an interval is drawn: three samples a group have none."""
    import numpy as np

    held = [trace["error_x"].get("array") for trace in fig.get("data") or [] if isinstance(trace.get("error_x"), dict)]
    if not held or any(np.isfinite(np.asarray(_decode(a), dtype="float64")).any() for a in held if a is not None):
        return
    for name, axis in (fig.get("layout") or {}).items():
        title = axis.get("title") if re.fullmatch(r"xaxis\d*", name) and isinstance(axis, dict) else None
        if isinstance(title, dict) and title.get("text"):
            title["text"] = re.sub(r" \((\d+% )?CI\)", "", str(title["text"]))


def _feature_words(fig, note, c):
    """SCIMAP Pro says "marker" for every feature: on counted data its axis title and note say gene. Returns the
    note."""
    from plexora.plugins.scimap.server import lexicon

    words = lexicon.words(c.mode)
    if c.pieces:
        note = _piece_words(fig, note, c)
    if words.get("feature") in (None, "marker"):
        return note
    for name, axis in (fig.get("layout") or {}).items():
        title = axis.get("title") if re.fullmatch(r"[xy]axis\d*", name) and isinstance(axis, dict) else None
        if isinstance(title, dict) and str(title.get("text") or "") in ("Marker", "Markers"):
            title["text"] = words["Features"] if title["text"] == "Markers" else words["Feature"]
    return re.sub(r"\bmarker(s?)\b", lambda m: words["features"] if m.group(1) else words["feature"], note) \
        if isinstance(note, str) else note


def _piece_words(fig, note, c):
    """A step that ran on each piece of tissue is drawn by SCIMAP Pro as so many images: 13 pieces are not 13
    images, nor 8 of them the replicates of a group. Returns the note."""
    def said(text):
        text = re.sub(r"\b(\d+) images\b", lambda m: m[0] if int(m[1]) <= len(c.images) else f"{m[1]} pieces of tissue",
                      text)
        return re.sub(r" \(n=(\d+)\)$", lambda m: f" ({m[1]} piece{'' if m[1] == '1' else 's'})", text)

    for trace in fig.get("data") or []:
        if isinstance(trace.get("name"), str):
            trace["name"] = said(trace["name"])
    for mark in (fig.get("layout") or {}).get("annotations") or []:
        if isinstance(mark.get("text"), str):
            mark["text"] = said(mark["text"])
    return said(note) if isinstance(note, str) else note


def _image_axes(fig, c) -> None:
    """An axis whose categories are the images is titled "Image" (PR-4: no "Neighbor phenotype" over
    the images of a per-image matrix)."""
    images = set(c.images)
    if c.pieces:  # Spatially variable genes scores each piece of tissue
        title = ((fig.get("layout") or {}).get("xaxis") or {}).get("title")
        if isinstance(title, dict) and str(title.get("text") or "").lower() == "image":
            title["text"] = "Piece of tissue"
    if not images:
        return
    layout, data = fig.get("layout") or {}, fig.get("data") or []
    for name, axis in list(layout.items()):
        if not re.fullmatch(r"[xy]axis\d*", name) or not isinstance(axis, dict):
            continue
        letter, ref = name[0], name[1:].replace("axis", "")
        values = [str(v) for v in axis.get("categoryarray") or []]
        if not values:
            for t in data:
                if str(t.get(f"{letter}axis") or letter) == letter + ref and isinstance(t.get(letter), list):
                    values += [str(v) for v in t[letter]]
        if not values or not set(values) <= images:
            continue
        title = axis.get("title") if isinstance(axis.get("title"), dict) else {"text": axis.get("title")}
        if "image" not in str(title.get("text") or "").lower():
            axis["title"] = {**title, "text": "Image"}
        ticks = [str(v) for v in axis.get("tickvals") or axis.get("categoryarray") or dict.fromkeys(values)]
        short = image_names(ticks)
        if short and set(ticks) <= images:
            axis.update(tickmode="array", tickvals=ticks, ticktext=[short[t] for t in ticks],
                        tickangle="auto")
    # The key of a plot colored by image: a trace keeps its whole name beside the one it shows (scimapViews.js).
    named = [t for t in data if t.get("name") is not None and str(t["name"]) in images]
    short = image_names(dict.fromkeys(str(t["name"]) for t in named))
    for t in named if short else []:
        whole = str(t["name"])
        t["meta"] = {**(t.get("meta") if isinstance(t.get("meta"), dict) else {}), "smName": whole}
        t["name"] = short[whole]


#: The longest image name drawn whole.
IMAGE_CHARS = 22


def image_names(names) -> dict:
    """`{name: short}` where image names are too long for an axis: the parts that tell them apart
    ("A100_1041_4_20250102_090000_ImageFullTif_s1" beside its likes: "1041 s1"). Empty when they are short, or their
    parts do not line up. Cut at the end instead, they all read the same."""
    names = [str(n) for n in names]
    parts = [re.split(r"[\s_]+", n) for n in names]
    if len(set(names)) < 2 or max(map(len, names)) <= IMAGE_CHARS or len({len(p) for p in parts}) != 1:
        return {}
    keep = [i for i in range(len(parts[0])) if len({p[i] for p in parts}) > 1]

    def tell(places):
        return len({tuple(p[i] for i in places) for p in parts}) == len(set(names))

    # A part another one says as well (a time of day beside a slide number) is left out, the longest first.
    for i in sorted(keep, key=lambda i: (-max(len(p[i]) for p in parts), -i)):
        if len(keep) > 1 and tell([k for k in keep if k != i]):
            keep.remove(i)
    if len(keep) == 1 and keep[0] and all(p[keep[0]].isdigit() and len(p[keep[0]]) < 4 for p in parts):
        keep.insert(0, keep[0] - 1)  # "slide 3", not "3"
    short = {n: " ".join(p[i] for i in keep) for n, p in zip(names, parts)}
    return short if max(map(len, short.values())) <= IMAGE_CHARS else {}


#: Views that draw each image on its own (a bar, a panel or a row per image).
PER_IMAGE = frozenset({"byimage", "perimage", "pies", "similarity", "stacked", "counts", "where", "sizes"})
_SAYS_HOW = re.compile(r"pooled|mean of|each image|per image|by image|one image|image by image|averaged|median over images", re.I)


def _measured_note(note, fig) -> str:
    """"13 of 33 patients": a spatial pair has a value only where enough of its cells were found, and the note
    counts the dots drawn, not everyone in the study."""
    import numpy as np

    drawn = sum(int(np.isfinite(np.asarray(_decode(t.get("y")), dtype=float)).sum())
                for t in (fig or {}).get("data") or [] if t.get("type") == "box")
    return re.sub(r"^([\d,]+)(?= )", lambda m: f"{drawn:,} of {m.group(1)}"
                  if 0 < drawn < int(m.group(1).replace(",", "")) else m.group(1), note or "")


def _pooling_note(view, c, spec, opts, note, title) -> str:
    """On a dataset, how a view summarises its images (PR-3): image by image, one image, the mean of the
    images, or every cell pooled. Said once, unless the note or title already says it."""
    if view.fn == "spatialDistance" and (spec.get("kwargs") or {}).get("kind") == "within":
        return note  # it says the share or the count, and over how many images
    if view.id == "similarity":
        return _similarity_note(c, {**views.defaults(view, c), **dict(opts or {})}, note)
    if (spec.get("compare") or {}).get("nest"):
        return comparefigs.nested_note(spec["compare"])
    if getattr(c, "paired_in", None):
        return f"Each line is one {c.counted}, its two places joined" \
            if view.id == "samples" else f"Each {c.counted} compared with itself"
    if not c.many or _SAYS_HOW.search(f"{note} {title}"):
        return note
    if getattr(c, "tool", None) in views.STAT_FAMILIES:
        # A test across samples: one value per sample, never the cells pooled.
        note = re.sub(r"\b([\d,]+) replicates\b", rf"\1 {c.counted}s", note or "")
        if c.what == "group":
            note = "The band is the 95% interval"
        # A spatial result has a value only where a sample held enough cells of the pair: not every one counted.
        # A share of hot cells or of an edge names no pair, and every patient has one.
        pairs = getattr(c, "pairs", None)
        where = (", each counted once" if c.what != "result"
                 or resultpairs.is_share(pairs) and not resultpairs.is_paired(pairs)
                 else " where it was measured" if resultpairs.value(pairs) and not resultpairs.is_paired(pairs)
                 else " where the pair was measured")
        return (note + " · " if note else "") + f"One value per {c.counted}{where}"
    if getattr(c, "tool", None) == "mixed_model":
        # Every image kept, nested in its patient: the test rests on the patients.
        from plexora.plugins.scimap.server import headlines

        one = headlines._replicate_word(getattr(c, "nested", None), "patient")[0]  # noqa: SLF001
        return (note + " · " if note else "") + f"Each image within its {'patient' if one.startswith('value of ') else one}"
    if view.fn == "foldChange":
        said = foldfigs.note(spec["fold"]) if spec.get("fold") else None
        if said:
            return said
        return (note + " · " if note else "") + "Each row set against the reference; a ratio, not a test"
    if view.fn == "volcano" and getattr(c, "compared", None):
        # Marker expression's comparison: Expression between ROIs' test, each replicate counted once.
        return (note + " · " if note else "") + f"One value per {c.compared.get('unit') or 'image'}, each counted once"
    o = {**views.defaults(view, c), **dict(opts or {})}
    chosen = [i for i in (o.get("images") or []) if i in c.images] if isinstance(o.get("images"), list) else []
    n = len(chosen) or len(c.images)
    roles = set(view.axes.values()) if isinstance(view.axes, dict) else set()
    if view.id in PER_IMAGE or "image" in roles:
        how = "image by image"
    elif "image" in view.controls:
        image = o.get("image") if o.get("image") in c.images else c.images[0]
        how = f"one image ({image}) of {len(c.images)}; pick another on the plot"
    elif n == 1:
        how = f"one image ({chosen[0]})"
    elif "averaged" in view.controls:
        how = (f"every cell of the {n} images pooled" if o.get("averaged") == "cell"
               else f"the mean of the {n} images' medians")
    elif view.id == "areas_chance":
        how = f"each dot one {'piece of tissue' if c.pieces else 'image'}; on the line, the share is what chance gives"
    elif view.id == "areas":
        return note or ""  # its note says what a dot is and what the large one is
    elif view.fn == "spatialCooccurrence":
        # The colour bar's word (INTERPRETATION-R5-11): SCIMAP Pro takes the median of
        # the stored log ratios, the mean only of the older row-scaled score.
        value = (spec.get("kwargs") or {}).get("value") or "logRatio"
        from plexora.plugins.scimap.server.results import INTERACTION_AGGREGATE

        word = INTERACTION_AGGREGATE if value == "logRatio" else "mean"
        what = "log ratios" if value == "logRatio" else "scores"
        how = (f"the {word} of the {what} of each piece of tissue" if getattr(c, "pieces", False)
               else f"the {word} of the {n} images' {what}, each image counted once")
    elif view.fn == "spatialDistance" and (spec.get("kwargs") or {}).get("value") == "chance":
        how = f"the median of the {n} images' log2 ratios, each image counted once"
    elif view.fn == "volcano":
        how = f"the median of the {n} images' log2 ratios, each image computed on its own"
    elif view.fn == "rankFeatures":
        return note or ""  # one group's markers: its note says what a dot is
    elif view.fn == "spatiallyVariableFeatures":
        note = note or ""  # its note says what a dot or a point is
        return re.sub(r"\bimage(s?)\b", lambda m: f"piece{m[1]} of tissue", note) if c.pieces else note
    elif view.fn == "boundary" and (spec.get("kwargs") or {}).get("kind") == "heatmap":
        # SCIMAP Pro averages a pair's shares over the images it has rows in, and draws an absent pair as 0.
        how = (f"each pair's share averaged over those of the {n} images where the two meet, each image computed "
               "on its own; a pair that never meets is 0")
    elif view.fn == "boundary" and (spec.get("kwargs") or {}).get("kind") == "edge":
        sig = getattr(c, "significance", None) or {}
        if (spec.get("kwargs") or {}).get("significance"):
            how = f"the median of {sig.get('n')} {sig.get('unit') or 'image'}s, each counted once"
        else:
            how = f"the median of the {n} images, each measured on its own"
    elif view.fn == "boundary" and (spec.get("kwargs") or {}).get("kind") == "depth":
        return note or ""  # its note says what was counted and what the band is
    elif view.fn == "boundary" and getattr(c, "edge_of", None):
        how = f"the cells of {n} images pooled"
    elif view.fn == "boundary":
        how = f"the interface cells of {n} images pooled"
    elif view.fn == "roiContrast":
        return note or ""  # its note says what a point is and who was counted
    elif view.fn == "spatialHotspots" and (spec.get("kwargs") or {}).get("kind") == "samples":
        return note or ""  # its note says what a dot is, what the large point is and what the test found
    elif view.fn == "spatialProximityScore" and (spec.get("kwargs") or {}).get("kind") in ("samples", "radii"):
        n, sig = getattr(c, "zone_n", None), getattr(c, "significance", None) or {}
        if n is None or n == sig.get("n"):
            return note or ""
        from plexora.plugins.scimap.server import headlines

        # Replicates without enough of a type have no dot: say how many the first row stands on.
        return (f"All together: {n} of {sig['n']} {headlines.plural(sig['n'], sig.get('unit') or 'image')} hold enough "
                "of each type")
    elif view.fn == "spatialAggregate":
        kind = (spec.get("kwargs") or {}).get("kind")
        if kind in ("samples", "settings"):
            return note or ""
        how = {"chance": "each dot one image; on the line, the share is what chance gives",
               "sizes": f"each dot one patch, the patches of {n} images; the line is the median"}.get(kind, "image by image")
        if kind == "sizes":
            return how
    elif view.fn == "spatialProximityScore" and (spec.get("kwargs") or {}).get("kind") == "images":
        how = "each dot one image; on the line, the zone is what chance gives"
    elif view.fn == "spatialHotspots":
        how = f"the median of the {n} images' log2 ratios, each image measured on its own"
    elif view.fn == "spatialPolarization" and (spec.get("kwargs") or {}).get("kind") == "heatmap":
        how = f"the mean of the {n} images' scores, each image measured on its own"
    elif view.fn == "spatialPolarization" and (spec.get("kwargs") or {}).get("kind") == "distance":
        return note or ""  # its note says the images and what the band is
    elif view.fn == "spatialPolarization" and note and " images" in note:
        how = "their cells pooled"  # Rose: its note counts the images that have the pair
    else:
        how = f"the cells of {n} images pooled"
    return (note + " · " if note else "") + how[:1].upper() + how[1:]


def similar_of(c, o) -> dict:
    """What a Similarity panel compares, for its note, hover and "In your result": `{compare, basis, sample,
    unit, n, across}`. `unit` is what one sample is ("image", "donor"); `n` how many there are; `across` what
    each correlation runs over (the kinds, the samples, or the markers) and how many."""
    from plexora.plugins.scimap.server import lexicon

    compare, basis, sample = views.similar(c, o)
    w = lexicon.words(c.mode)
    images = [i for i in (o.get("images") or []) if i in c.images] if isinstance(o.get("images"), list) else []
    if sample == c.image:
        unit, n = w["sample"], len(images) or len(c.images)
    else:
        from plexora.plugins.scimap.server import headlines

        unit, n = headlines.column_title(sample), len(c.categories(sample))
    kinds = len(c.kinds)
    if basis == "markers":
        across = {"what": w["features"], "n": len(c.markers)}
    elif compare == "kinds":
        across = {"what": unit, "n": n}
    else:
        across = {"what": "kinds", "n": kinds}
    out = {"compare": compare, "basis": basis, "sample": sample, "pooled": sample != c.image, "unit": unit, "n": n,
           "across": across}
    if basis == "markers":
        layer, log = views.default_reading(c)
        out["reads"] = views.reads_text(c, layer, log)
    return out


def _similarity_note(c, o, note) -> str:
    """How a Similarity summarises its images, and when it rests on too few to be stable."""
    from plexora.plugins.scimap.server.headlines import plural

    s = similar_of(c, o)
    unit, n = s["unit"], s["n"]
    if s["sample"] != c.image and (s["compare"] == "samples" or s["basis"] == "shares"):
        how = f"Each {unit}'s cells pooled"
    elif s["compare"] == "kinds" and s["basis"] == "markers":
        how = f"The cells of {len(c.images)} {plural(len(c.images), unit)} pooled"
    elif s["compare"] == "kinds":
        how = f"One share per {unit}, across {n} {plural(n, unit)}"
    else:
        how = f"{unit[:1].upper()}{unit[1:]} by {unit}"
    parts = [note] if note else []
    if s.get("reads"):
        parts.append("Reads " + s["reads"])
    parts.append(how)
    if s["compare"] == "kinds" and s["basis"] == "shares" and n <= views.FEW_SAMPLES:
        parts.append(f"{n} {plural(n, unit)}: too few for a stable correlation")
    return " · ".join(parts)


def similarity_hover(fig, c, s) -> None:
    """A Similarity's hover names the pair, in words, and what their correlation is of (never "row", "column",
    "value"): "cluster 3 (T cells) and cluster 5 · Correlation of their shares across images: 0.42"."""
    from plexora.plugins.scimap.server import headlines, lexicon

    names = c.names.get(c.source) or {}
    if s["compare"] == "kinds":
        def said(v):
            v = str(v)
            return headlines.feature_name(v, c.source) + (f" ({names[v]})" if names.get(v) else "")
    else:
        def said(v):
            return str(v) if s["sample"] == c.image else headlines.feature_name(v, s["sample"])
    if s["basis"] == "markers":
        what = f"Correlation of their {lexicon.words(c.mode)['feature']} profiles"
    elif s["compare"] == "kinds":
        what = f"Correlation of their shares across {headlines.plural(2, s['unit'])}"
    else:
        what = "Correlation of their compositions"
    for trace in fig.get("data") or []:
        if trace.get("type") != "heatmap" or not _strings(trace.get("x")) or not _strings(trace.get("y")):
            continue
        trace["text"] = [[f"{said(y)} and {said(x)}" for x in trace["x"]] for y in trace["y"]]
        trace["hovertemplate"] = "%{text}<br>" + what + ": %{z:.2f}<extra></extra>"
        trace.pop("customdata", None)
    axis = (fig.get("layout") or {}).get("xaxis") or {}
    if s["compare"] == "kinds" and names and axis.get("tickmode") == "array":
        # The names once, down the side: along the bottom each kind is its colour and id, so the long names do
        # not stand the labels on end and squeeze the matrix.
        colors = views._custom_colors(c, c.source) or {}  # noqa: SLF001
        axis["ticktext"] = [f"<span style='color:{colors[str(v)]}'>■</span> {v}" if colors.get(str(v)) else str(v)
                            for v in axis.get("tickvals") or ()]


def _spec_note(spec, note) -> str:
    """The plot's note with what the view spec chose: the values it reads (the
    layer, named on the plot: PRINCIPLES-13) and, for many features, that it
    shows the top of each group (D4)."""
    r = spec.get("resolved") or {}
    parts = []
    top = r.get("top")
    if top:
        noun = ((r.get("words") or {}).get("features") or "features")
        shown = top.get("shown")
        parts.append(f"Top {top['n']} of each group: {shown} of {top['of']} {noun}" if shown
                     else f"Top {top['n']} of each group, of {top['of']} {noun}")
    if r.get("reads") and spec.get("fn") != "rankFeatures":
        parts.append("Reads " + r["reads"])
    if note and (spec.get("compare") or {}).get("kind") == "samples":
        # The p stands on the plot; SCIMAP Pro's line is the first group's test alone.
        note = re.sub(r"(; p = [^·]*?, FDR = [^\s·]+)|(?<=AUC \d\.\d\d), p = [^\s·]+", "", note)
    if note:
        if spec.get("fn") in ("spatiallyVariableFeatures", "rankFeatures"):
            words = r.get("words") or {}
            note = note.replace(" features", f" {words.get('features') or 'genes'}").replace(
                "one feature", f"one {words.get('feature') or 'gene'}")
        parts.append(note.replace("ranked by auroc", "ranked by AUROC"))
    return " · ".join(parts)


#: The heatmaps of pairs of cell types a step tests across its images.
PAIR_MATRICES = ("spatialCooccurrence", "spatialDistance")
#: The views of the tissue two types share, or of the edge a type gathers along (`views._area_views`).
AREA_VIEWS = ("areas", "areas_chance", "areas_map")
#: Those plots' kinds, drawn by `pl.spatialCooccurrence` and `pl.boundary` in an order of their own.
AREA_KINDS = ("samples", "chance", "map")


def _evidence(spec):
    from plexora.plugins.scimap.server import results

    return results.distance_evidence if spec.get("fn") == "spatialDistance" else results.interaction_evidence


def _significance_note(spec, c, note) -> str:
    """Cell-cell interaction with Significant only: the cut, the test and its n, and when that n cannot reach
    the cut at all (so an all-grey matrix is read as too few images, not as chance)."""
    kw = spec.get("kwargs") or {}
    sig = getattr(c, "significance", None)
    if spec.get("fn") not in PAIR_MATRICES or not kw.get("significance") or not sig or kw.get("kind") in AREA_KINDS:
        return note
    from plexora.plugins.scimap.server.headlines import plural

    n, unit = int(sig.get("n") or 0), str(sig.get("unit") or "image")
    units = f"{n} {plural(n, unit)}"
    cut = float(kw.get("pVal") or views.P_CUT)
    note = re.sub(r"; gr[ae]y squares did not pass the cut", "", note or "")
    said = (f"Only pairs with adjusted p < {cut:g} across {units}" if kw.get("kind") == "network"
            else f"Gray: adjusted p ≥ {cut:g} across {units}")
    return (note + " · " if note else "") + said


def significance_notice(spec, c, path=None, view=None) -> str | None:
    """Said over the plot when Significant only leaves no pair: the cut is below the smallest p this many
    replicates can give, or no pair the plot draws reaches it. None while some pair passes."""
    kw = spec.get("kwargs") or {}
    sig = getattr(c, "significance", None)
    if spec.get("fn") not in PAIR_MATRICES or not sig or kw.get("kind") in AREA_KINDS:
        return None
    from plexora.plugins.scimap.server.headlines import INSIDE_STEPS, plural

    if not kw.get("significance") and getattr(c, "tool", None) in INSIDE_STEPS:
        return None    # no cut is taken on a p against chance inside images, so none is said to be missed
    n, unit = int(sig.get("n") or 0), str(sig.get("unit") or "image")
    units = f"{n} {plural(n, unit)}"
    if not kw.get("significance"):
        return f"No pair reaches p < {views.P_CUT:g} across {units}: read the colors as a lead, not a finding." \
            if sig.get("none_pass") and view is not None and "significant" in view.controls else None
    cut = float(kw.get("pVal") or views.P_CUT)
    floor = sig.get("min_p")
    if floor is not None and floor >= cut:
        return f"No pair reaches p < {cut:g}; with {units} the smallest possible p is {floor:.3g}."
    if path is None:
        return None
    try:
        evidence = _evidence(spec)(path, kw.get("label") or c.label, sig.get("key"))
    except Exception:  # noqa: BLE001 -- without the p values the plot says it alone
        return None

    def kept(value):
        if value in (None, "", []):
            return None
        return {str(v) for v in (value if isinstance(value, (list, tuple, set)) else [value])}

    rows, cols = ((kept(kw.get("distanceFrom")), kept(kw.get("distanceTo"))) if spec["fn"] == "spatialDistance"
                  else (kept(kw.get("subsetPhenotype")), kept(kw.get("subsetNeighbourPhenotype"))))
    shown = [p for (a, b), (p, _n) in evidence.items()
             if p is not None and (rows is None or a in rows) and (cols is None or b in cols)]
    if not shown or any(p < cut for p in shown):
        return None
    return f"No pair reaches p < {cut:g} across {units}."


#: SCIMAP Pro's interaction rows carry their cell count: "2 (n=3,222)".
_ROW_COUNT = re.compile(r"^(.*) \(n=[\d,]+\)$")
#: SCIMAP Pro's own p line in the matrix hover.
_P_LINE = re.compile(r"<br>p: %\{customdata\[(\d+)\][^}]*\}")


def pair_hover(fig, spec, c, path) -> None:
    """Each cell of the interaction matrix says the adjusted p it rests on and how many images: SCIMAP Pro's own
    p where its figure carries one, else the step's test across images (`tl.summarizeSamples`), else one image's
    own adjusted p; and the images (or replicates) behind it.

    On a radius graph the test stores each pair once (A-B is B-A), under the spelling first in text order
    ("10::2"), while the matrix draws its upper half in natural order (row 2, column 10); SCIMAP Pro then finds
    no p for that cell and leaves it coloured whatever the cut. Its p is read from the mirror here, and with
    Significant only the cell greys out as the others do."""
    import numpy as np

    from plexora.plugins.scimap.server import headlines, lexicon

    kw = spec.get("kwargs") or {}
    distance = spec.get("fn") == "spatialDistance"
    if kw.get("kind", "heatmap") != "heatmap" or kw.get("summarizePlot") is False \
            or (distance and (kw.get("value") != "chance" or kw.get("subsetValue"))):
        return
    sig = getattr(c, "significance", None) or {}
    try:
        evidence = _evidence(spec)(path, kw.get("label") or c.label, sig.get("key"))
    except Exception:  # noqa: BLE001 -- the hover stays SCIMAP Pro's own
        return
    data = fig.get("data") or []
    main = next((t for t in data if t.get("type") == "heatmap" and t.get("hovertemplate")
                 and t.get("customdata") is not None), None)
    if main is None or not evidence or not isinstance(main.get("x"), list) or not isinstance(main.get("y"), list):
        return
    rows = [_ROW_COUNT.sub(r"\1", str(v)) for v in main["y"]]
    cols = [str(v) for v in main["x"]]
    try:
        z = np.array(_decode(main["z"]), dtype="float64").reshape(len(rows), len(cols))
        given = np.array(_decode(main["customdata"]), dtype="float64").reshape(len(rows), len(cols), -1)
    except (TypeError, ValueError):
        return
    template = str(main["hovertemplate"])
    found = _P_LINE.search(template)
    own = int(found.group(1)) if found else None
    every = _every_pair(fig, data.index(main), z.shape)
    if every is not None and own is not None:
        # A greyed cell's hover keeps its value: SCIMAP Pro's own "every pair" state.
        gone = ~np.isfinite(given[:, :, 0]) & np.isfinite(every)
        given[:, :, 0][gone] = every[gone]
    p = np.full(z.shape, np.nan)
    n = np.zeros(z.shape, dtype=int)
    for i, a in enumerate(rows):
        for j, b in enumerate(cols):
            ev_p, ev_n = evidence.get((a, b), (None, 0))
            mine = given[i, j, own] if own is not None else np.nan
            p[i, j] = mine if np.isfinite(mine) else (ev_p if ev_p is not None else np.nan)
            n[i, j] = int(ev_n or 0)
    if kw.get("significance"):
        cut = float(kw.get("pVal") or views.P_CUT)
        late = np.isfinite(z) & np.isfinite(p) & (p >= cut)
        if late.any():
            z[late] = np.nan
            main["z"] = np.where(np.isfinite(z), z, None).tolist()
            grey = next((t for t in data if t is not main and t.get("type") == "heatmap"), None)
            if grey is not None:
                bg = np.array(_decode(grey["z"]), dtype="float64").reshape(z.shape)
                bg[late] = 1.0
                grey["z"] = np.where(np.isfinite(bg), bg, None).tolist()
    single = len(c.images) == 1
    word = str(sig.get("unit") or lexicon.words(c.mode).get("sample") or "image")
    many = headlines.plural(2, word)
    if sig:
        model = headlines.INSIDE_STEPS.get(getattr(c, "tool", None))
        p_label = f"{headlines.chance_p(model, adjusted=True).capitalize() if model else 'Adjusted p'}, across {many}"
        n_label = f"{many.capitalize()} tested"
    elif single and distance:
        return  # its shuffles give no p to read
    elif single:
        p_label, n_label = "Adjusted p, this image", many.capitalize()
    else:
        p_label, n_label = None, f"{many.capitalize()} with this pair"
    if own is not None:
        template = _P_LINE.sub("", template)
    width = given.shape[2]
    cells = []
    for i in range(len(rows)):
        line = []
        for j in range(len(cols)):
            values = [None if not np.isfinite(v) else float(v) for v in given[i, j]]
            if own is not None:
                values[own] = None
            line.append(values + [headlines.p_text(p[i, j]) if np.isfinite(p[i, j]) else "not tested",
                                  str(n[i, j]) if n[i, j] else "–"])
        cells.append(line)
    extra = (f"{p_label}: %{{customdata[{width}]}}<br>" if p_label else "") + \
        f"{n_label}: %{{customdata[{width + 1}]}}<br>"
    template = template.replace("<extra></extra>", extra + "<extra></extra>") if "<extra>" in template \
        else template + "<br>" + extra
    main["customdata"] = cells
    main["hovertemplate"] = template
    grey = next((t for t in data if t is not main and t.get("type") == "heatmap"), None)
    if grey is not None and kw.get("significance"):
        # The greyed pairs keep their hover: the p that put them there.
        grey.pop("hoverinfo", None)
        grey.update(customdata=cells, hovertemplate=template, hoverongaps=False)


def _every_pair(fig, index, shape):
    """The matrix with no cut, from SCIMAP Pro's own menu of cuts (its "every pair" state), or None."""
    import numpy as np

    for menu in (fig.get("layout") or {}).get("updatemenus") or []:
        for button in (menu or {}).get("buttons") or []:
            args = button.get("args") or []
            if str(button.get("label") or "").strip() != "every pair" or not args or not isinstance(args[0], dict):
                continue
            targets = args[1] if len(args) > 1 and isinstance(args[1], list) else None
            values = args[0].get("z")
            if values is None or (targets is not None and index not in targets):
                continue
            if isinstance(values, list) and len(values) == 1 and targets:
                values = values[0]
            try:
                return np.array(_decode(values), dtype="float64").reshape(shape)
            except (TypeError, ValueError):
                return None
    return None


def _sizes_vary(fig) -> bool:
    """Whether a dot plot's data dots differ in size (legend dots and the size key aside)."""
    import numpy as np

    sizes = []
    for trace in fig.get("data") or []:
        if trace.get("x") == [None] or trace.get("visible") is False or trace.get("meta") == SIZE_KEY:
            continue
        given = (trace.get("marker") or {}).get("size")
        if isinstance(given, (list, dict)):
            arr = np.asarray(_decode(given), dtype="float64").ravel()
            sizes.extend(arr[np.isfinite(arr)].tolist())
    return bool(sizes) and (max(sizes) - min(sizes)) > 1e-6


def _map_legend(spec, work):
    """A tissue map colored by a label column carries the UMAP's legend
    (embedding.legend): the page draws it in place of plotly's."""
    from plexora.plugins.scimap.server import embedding

    kw = spec["kwargs"]
    color = kw.get("colorBy")
    column = color[0] if isinstance(color, (list, tuple)) and len(color) == 1 else color
    image = (kw.get("subset") or [None])[0]
    if not isinstance(column, str):
        return None
    try:
        return embedding.legend(work, column, image)
    except Exception:  # noqa: BLE001 -- the figure stands without it: plotly's legend shows
        return None


def call_text(spec) -> str:
    """The view as the line a script would write: `sm.pl.<fn>(adata, ...)`."""
    if not spec.get("fn"):
        return ""
    args = ", ".join(f"{k}={v!r}" for k, v in spec["kwargs"].items() if _given(k, v))
    table = spec["kwargs"].get("_table")
    if table:
        # A Similarity of kinds, or by marker profile: SCIMAP Pro's table first, then its columns correlated.
        args = ", ".join(f"{k}={v!r}" for k, v in spec["kwargs"].items()
                         if (v is not None or k == "layer") and not k.startswith("_"))
        return table_text(table) + "\n" + f"sm.pl.correlation(ad.AnnData(table), {args})  # its columns, across its rows"
    line = f"sm.pl.{spec['fn']}(adata{', ' + args if args else ''})"
    if spec["kwargs"].get("cmap") == "plexora_nearness":
        # Plexora's own near-to-far map is registered in this process only: a script makes it itself.
        from plexora.plugins.scimap.server.views import NEARNESS_STOPS

        line = ("from matplotlib.colors import LinearSegmentedColormap\n"
                f"near_far = LinearSegmentedColormap.from_list('near_far', {list(NEARNESS_STOPS)!r})  # red near, blue far\n"
                + line.replace("cmap='plexora_nearness'", "cmap=near_far"))
    if spec["kwargs"].get("_log"):
        line += "  # on log1p of the layer's values, made in memory"
    if spec["kwargs"].get("_scale") == "log":
        line += "  # colours on a log scale (log1p)"
    return line


def table_text(table) -> str:
    """The line that makes a Similarity's table (`similarity_table`), as a script would write it."""
    if table.get("of") == "shares":
        subset = f", subsetXAxis={table['subset']!r}" if table.get("subset") else ""
        return (f"table = sm.pl.barplot(adata, xAxis={table['rows']!r}, yAxis={table['columns']!r}, "
                f"method='percent'{subset}, returnData=True)  # each kind's share in each sample")
    from plexora.plugins.scimap.server import install

    layer = table.get("layer")
    subset = f", subsetGroups={table['subset']!r}" if table.get("subset") else ""
    markers = f", subsetMarkers={list(table['markers'])!r}" if table.get("markers") else ""
    return (f"table = sm.pl.heatmap(adata, groupBy={table['columns']!r}, "
            f"standardScale={install.heatmap_scale('marker')!r}, layer={layer!r}{markers}{subset}, "
            "returnData=True).T"
            f"  # each group's mean, a z-score per marker" + (", on log1p of the layer" if table.get("log") else ""))


def _picture(spec, data) -> str:
    """A view SCIMAP Pro draws only with matplotlib, as a PNG data URL."""
    import base64

    with tempfile.TemporaryDirectory(prefix="scimap-pic-") as folder:
        _call(spec, data, outputDir=folder, fileName="view.png", dpi=120)
        files = sorted(Path(folder).rglob("*.png"))
        if not files:
            raise RuntimeError("SCIMAP Pro wrote no picture.")
        return "data:image/png;base64," + base64.b64encode(files[0].read_bytes()).decode()


_computed: dict = {}

def compute_call(tool_id, eff, work) -> dict:
    """The analysis a compute view runs, as a recorded call: the step's own
    permutations and seed, the radii in the data's unit (PRINCIPLES-19). Over
    several images the curves show no p, so the exact mean of all shuffles
    stands in for them: the same curve in seconds, however many images."""
    from plexora.plugins.scimap.server import install

    c = views.context(tool_id, eff, work)
    radii, shown, unit = views.radii_of(c)
    k = eff.get("kwargs") or {}
    perms = next((k[n] for n in ("nPerms", "permutation") if k.get(n) is not None), 1000)
    seed = k.get("randomState")
    if c.many:
        perms = 0 if install.exact_chance() else min(int(perms), 200)
    return {"key": "sp.spatialColocalization",
            "kwargs": {"phenotype": c.source, "radii": radii, "nPerms": int(perms),
                       "randomState": 0 if seed is None else int(seed),
                       "xCoordinate": c.x, "yCoordinate": c.y, "imageId": c.image,
                       "label": "spatialColocalization"},
            "unit": views.unit_of(work), "shown": {"radii": shown, "unit": unit}}


def compute_text(call) -> str:
    args = ", ".join(f"{k}={v!r}" for k, v in call["kwargs"].items())
    shown = call.get("shown") or {}
    said = f" ({', '.join(f'{r:g}' for r in shown['radii'])} {shown['unit']})" \
        if shown.get("unit") not in (None, call["unit"]) else ""
    return f"sm.{call['key']}(adata, {args})  # radii in {call['unit']}{said}"


def computed(run_id, tool_id, eff, path, work):
    """What a compute view reads, made in memory from the working file and kept
    for the last few runs: nothing is written back, so the step's result is
    exactly what its run stored. Today that is Across radii
    (`sp.spatialColocalization`)."""
    if held(run_id, work) is not None:
        return held(run_id, work)
    import anndata as ad

    from plexora.plugins.scimap.server.adapter import scimappro

    c = views.context(tool_id, eff, work)
    backed = ad.read_h5ad(path, backed="r")
    try:
        obs = backed.obs[[c.image, c.source, c.x, c.y]].copy()
    finally:
        backed.file.close()
    adata = ad.AnnData(obs=obs)
    call = compute_call(tool_id, eff, work)
    kwargs = {**call["kwargs"], "radii": tuple(call["kwargs"]["radii"])}
    made = getattr(scimappro().sp, call["key"].split(".", 1)[1])(adata, **kwargs, verbose=False)
    adata = made if made is not None and hasattr(made, "uns") else adata
    table = adata.uns.get(call["kwargs"]["label"])
    if table is not None and "radius" in table:
        # Read in the unit people think in: 30 µm, not 92.3 px.
        said = dict(zip(sorted(call["kwargs"]["radii"]), call["shown"]["radii"]))
        adata.uns[call["kwargs"]["label"]] = table.assign(
            radius=[said.get(float(r), float(r)) for r in table["radius"]])
    while len(_computed) >= 3:
        _computed.pop(next(iter(_computed)))
    _computed[_held_key(run_id, work)] = adata
    return adata


def _held_key(run_id, work) -> tuple:
    # Its radii are round µm: a pixel size set since asks for others.
    return run_id, views._um_per_px(work)  # noqa: SLF001


def held(run_id, work):
    """What `computed` made for this run already, or None."""
    return _computed.get(_held_key(run_id, work))


def build(tool_id, eff, path, work, display=None, cell=None) -> list[dict]:
    """Every panel of a step, drawn: `[{name, view, opts, title, figure...}]`."""
    c = views.context(tool_id, eff, work, display)
    out = []
    for panel in views.panels_of(cell or {"tool": tool_id}, c):
        entry = draw(tool_id, eff, path, work, panel["view"], panel["opts"], display)
        out.append({"name": panel["id"], "opts": panel["opts"], **entry, **views.back_of(panel)})
    return out


def export(tool_id, eff, path, work, name, fmt, display=None, cell=None, view=None, opts=None,
           data=None) -> tuple[bytes, str]:
    """One figure through matplotlib, as `fmt` bytes and a file name.

    `view` and `opts` name the view as the page shows it now; without them the
    panel `name` of the step's kept views."""
    if fmt not in FORMATS:
        raise ValueError(f"Unknown format {fmt!r}.")
    own = registry.added(tool_id)
    if own is not None and own.export is not None and (own.make is None or "picture" in (view, name)):
        return own.export(eff, fmt)
    c = views.context(tool_id, eff, work, display)
    if view:
        found = views.find(tool_id, view, c)
        if found is None or (not found.fn and found.kind not in ("lines", "polar")):
            raise KeyError(view)
        if found.id in ("ranked_dots", "ranked_heat"):
            from plexora.plugins.scimap.server import install

            if not install.has_param("pl.rankFeatures", "minPct"):
                # The page draws it; only a SCIMAP Pro with pl.rankFeatures(style="dots") can write the file.
                raise ValueError("This SCIMAP Pro draws Top markers as bars only. Download the Top markers view, "
                                 "or update SCIMAP Pro for dots and the heatmap.")
        spec = _advanced(eff, views.spec(tool_id, found, c, opts), tool_id, found, opts)
    else:
        spec = next((s for s in plan(tool_id, eff, work, display, cell) if s["name"] == name), None)
        if spec is None:
            raise KeyError(name)
    if spec.get("kind") == "rows":
        raise ValueError("This view is a table of numbers: copy it from the page.")
    c = views.shown_in(c, opts if opts is not None else spec.get("opts"))
    stem = f"{eff.get('label') or tool_id}_{spec['name']}"
    source = data if data is not None else path
    if spec.get("kind") == "lines":
        from plexora.plugins.scimap.server import batchfigs, countfigs, gradientfigs, samplefigs

        hidden = (opts or {}).get("hidden")
        if spec["kwargs"].get("draw") in batchfigs.DRAWN:
            return batchfigs.export(spec, path, c, fmt, hidden), f"{stem}.{fmt}"
        for page in (samplefigs, countfigs):
            if spec["kwargs"].get("draw") in page.DRAWN:
                return page.export(spec, path, c, fmt, hidden), f"{stem}.{fmt}"
        return gradientfigs.export(spec, path, c, eff, fmt, hidden), f"{stem}.{fmt}"
    spec = ungreyed(spec, (opts or {}).get("hidden"))
    # The same view spec as the page: the same features, in the same order (A8).
    spec = prepare(_ordered_bars(spec, path, c), source)
    # Sized from what it shows (A9b, OWNER-01): its item count, its point size.
    where = source if isinstance(source, (str, Path)) else None
    spec = {**spec, "kwargs": {**spec["kwargs"], **export_layout(spec, work, opts, path=where)},
            "x_logged": bool((work or {}).get("x_logged"))}
    with tempfile.TemporaryDirectory(prefix="scimap-fig-") as folder:
        # Its features come with a forest or a By group: its own row names are cut, and the file has room for them.
        rows = (spec.get("compare") or {}).get("kind") in ("forest", "groups", "pairs", "left_out")
        made = _call(spec, source, outputDir=folder, fileName=f"{stem}.{fmt}", dpi=300, returnFig=True,
                     **({"returnData": True} if rows else {}))
        if rows and isinstance(made, tuple) and len(made) > 2:
            spec = {**spec, "compare": {**spec["compare"], "rows": [str(r) for r in made[2].index]}}
        files = sorted(Path(folder).rglob(f"*.{fmt}"))
        if not files:
            raise RuntimeError("SCIMAP Pro wrote no figure.")
        figure = made[0] if isinstance(made, tuple) else None
        hidden = [str(v) for v in (opts or {}).get("hidden") or []]
        changed = bool(hidden) and figure is not None and hide_groups(figure, hidden)
        changed = figure is not None and download_words(figure, spec) or changed
        if figure is not None and (opts or {}).get("panel"):
            changed = _says_image(figure, spec) or changed    # last: its title is in the page's words by now
        if figure is not None and changed:
            # The page's words on the download (INTERPRETATION-R5-17), and the groups hidden there left out,
            # written again over SCIMAP Pro's file.
            _rewrite(figure, files[0])
        return files[0].read_bytes(), files[0].name


def _says_image(figure, spec) -> bool:
    """A map as one panel of a figure says which image it is: two of them side by side both read "Cell types"."""
    image = str((spec.get("scatter") or {}).get("image") or "")
    titled = [a for a in figure.axes if a.get_title()]
    if spec.get("fn") != "spatialScatterPlot" or not image or len(titled) != 1 or image in titled[0].get_title():
        return False
    said = f"{titled[0].get_title()}, {image}"
    titled[0].set_title(said if len(said) <= 34 else image[:34])
    return True


#: How SCIMAP Pro's key names a significance cut's grey ("not significant (adj. p ≥ 0.05)", "... across the 4
#: images ..."): the page hides it with the eye beside the key.
GREYED_KEY = "not significant"


def ungreyed(spec, hidden) -> dict:
    """A polarization heatmap whose grey the page lifted (the eye beside its key): the download drawn without
    the cut, as the page shows it. Its legend group is hidden there, which `hidden` names."""
    if spec.get("fn") not in ("spatialPolarization", "boundary", "roiContrast") or not any(str(v).startswith(GREYED_KEY) for v in hidden or ()):
        return spec
    from plexora.plugins.scimap.server import install

    if spec["fn"] == "roiContrast":
        return {**spec, "kwargs": {**spec["kwargs"], "pVal": 1.1}}
    if spec["fn"] == "boundary":
        # The same median across patients, with no cut.
        return {**spec, "kwargs": {**spec["kwargs"], "pVal": 1.1}} if spec["kwargs"].get("significance") else spec
    if not install.has_param("pl.spatialPolarization", "significance"):
        return spec
    return {**spec, "kwargs": {**spec["kwargs"], "pVal": None}}


def hide_groups(figure, hidden) -> bool:
    """Leave out of a matplotlib figure the groups hidden on the page: their
    points, bars and lines, and their legend entries. The rest is drawn as it
    was (a stacked share keeps its height: as on the page, a hidden group is
    not drawn, not taken out of the totals). Returns whether anything changed."""
    wanted = {str(v) for v in hidden}
    wanted |= {held for held, said in NO_ROI_WORDS.items() if said in wanted}
    changed = False

    def off(artist):
        nonlocal changed
        if artist.get_visible():
            artist.set_visible(False)
            changed = True

    for ax in figure.axes:
        for artist in list(ax.collections) + list(ax.lines):
            if str(artist.get_label()) in wanted:
                off(artist)
        for container in ax.containers:
            if str(container.get_label()) in wanted:
                for artist in container:
                    off(artist)
    legends = [(ax, ax.get_legend()) for ax in figure.axes] + [(figure, leg) for leg in list(figure.legends)]
    for owner, leg in legends:
        if leg is None:
            continue
        texts = [t.get_text() for t in leg.get_texts()]
        if not any(t in wanted for t in texts):
            continue
        keep = [(h, t) for h, t in zip(leg.legend_handles, texts) if t not in wanted]
        title = leg.get_title().get_text()
        size = leg.get_texts()[0].get_fontsize() if leg.get_texts() else None
        # The anchor in the owner's own coordinates: in pixels it would stay behind when the export refits the
        # figure, and the legend would land off the page.
        frame = owner.transAxes if owner is not figure else figure.transFigure
        box = leg.get_bbox_to_anchor().transformed(frame.inverted())
        made = dict(loc=leg._loc, bbox_to_anchor=(box.x0, box.y0, box.width, box.height),  # noqa: SLF001
                    bbox_transform=frame, ncols=leg._ncols, frameon=leg.get_frame_on(),  # noqa: SLF001
                    title=title or None, fontsize=size,
                    title_fontsize=leg.get_title().get_fontsize() if title else None,
                    handlelength=leg.handlelength, handletextpad=leg.handletextpad,
                    labelspacing=leg.labelspacing, borderaxespad=leg.borderaxespad,
                    columnspacing=leg.columnspacing, borderpad=leg.borderpad)
        if owner is figure:
            leg.remove()
            if keep:
                figure.legend([h for h, _ in keep], [t for _, t in keep], **made)
        else:
            leg.remove()
            if keep:
                owner.legend([h for h, _ in keep], [t for _, t in keep], **made)
        changed = True
    return changed


def _rewrite(figure, path) -> None:
    """Write a figure again after the page's words went on it, through SCIMAP Pro's own export: fitted to its
    designed size (the longer words checked for clipping), saved at that box. A raw `bbox_inches="tight"`
    re-measured each file, so panels of one series came out at different widths. A SCIMAP Pro without the
    export pass falls back to the tight box."""
    try:
        from scimappro.pl._export import exportFigure
        from scimappro.pl._layout import fitFigure
    except ImportError:
        figure.savefig(path, dpi=300, bbox_inches="tight")
        return
    try:
        cleared = fitFigure(figure)
    except Exception:  # noqa: BLE001 -- a fit that cannot run leaves the tight box to clear the words
        cleared = False
    exportFigure(figure, path, dpi=300, tightFallback=not cleared and _overflows(figure))


def _overflows(figure) -> bool:
    """Whether any text or axis reaches past the figure's edge (the case the fixed box would clip)."""
    try:
        renderer = figure.canvas.get_renderer()
        box = figure.bbox
        for artist in figure.get_children():
            extent = artist.get_window_extent(renderer) if hasattr(artist, "get_window_extent") else None
            if extent is not None and extent.width > 0 and (
                    extent.x0 < box.x0 - 1 or extent.y0 < box.y0 - 1 or extent.x1 > box.x1 + 1 or extent.y1 > box.y1 + 1):
                return True
        for ax in figure.axes:
            extent = ax.get_tightbbox(renderer)
            if extent is not None and (extent.x0 < box.x0 - 1 or extent.y0 < box.y0 - 1
                                       or extent.x1 > box.x1 + 1 or extent.y1 > box.y1 + 1):
                return True
    except Exception:  # noqa: BLE001 -- unmeasurable: keep the safe box
        return True
    return False


def _log_axis(ax, which) -> None:
    """A matplotlib axis on a log scale, ticked at round values in real units (5, 10, 20, 50), never 10^1."""
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

    (ax.set_xscale if which == "x" else ax.set_yscale)("log")
    lo, hi = ax.get_xlim() if which == "x" else ax.get_ylim()
    axis = ax.xaxis if which == "x" else ax.yaxis
    ticks = log_ticks(lo, hi)
    if ticks:
        axis.set_major_locator(FixedLocator(ticks))
        axis.set_minor_locator(NullLocator())
        axis.set_major_formatter(FuncFormatter(lambda v, _pos: tick_text(v)))


def _log_distances(figure, spec) -> bool:
    """A log distance download in real units. SCIMAP Pro's static matrix holds log1p distances, ticked in those
    logs ("log distance"): its colour bar is ticked at round distances. Its static distribution ignores `log`:
    the distance axis is put on a log scale here, as the page draws it. A tissue map coloured by log1p
    (`_scale`) has its cells' colours on a log1p scale, the colour bar ticked in real units."""
    import numpy as np

    kw = spec.get("kwargs") or {}
    changed = False
    if spec.get("fn") == "spatialDistance" and kw.get("log") and kw.get("kind") == "heatmap":
        for axis in figure.axes:
            for which in ("x", "y"):
                label = axis.get_xlabel() if which == "x" else axis.get_ylabel()
                # "log distance (px)", or since SCIMAP Pro 0.1.35's wording "log median distance, mean over images (px)".
                if not (label.startswith("log ") and "distance" in label):
                    continue
                lo, hi = axis.get_xlim() if which == "x" else axis.get_ylim()
                ticks = log_ticks(np.expm1(min(lo, hi)), np.expm1(max(lo, hi)))
                (axis.set_xticks if which == "x" else axis.set_yticks)(
                    [float(np.log1p(t)) for t in ticks], [tick_text(t) for t in ticks])
                (axis.set_xlabel if which == "x" else axis.set_ylabel)(label[4:] + ", log scale")
                changed = True
    elif spec.get("fn") == "spatialDistance" and kw.get("log") and kw.get("kind") == "distribution":
        for axis in figure.axes:
            if "distance" in axis.get_ylabel().lower() and axis.get_yscale() != "log":
                axis.set_yscale("log")
                if axis.get_ylim()[0] <= 0:
                    axis.autoscale(axis="y")
                _log_axis(axis, "y")
                changed = True
    elif spec.get("fn") == "spatialScatterPlot" and kw.get("_scale") == "log":
        from matplotlib.colors import FuncNorm

        for axis in figure.axes:
            for artist in axis.collections:
                values = artist.get_array()
                if values is None or getattr(artist, "colorbar", None) is None:
                    continue
                vals = np.asarray(values, dtype=float)
                vals = vals[np.isfinite(vals)]
                if not vals.size:
                    continue
                lo, hi = max(0.0, float(artist.norm.vmin)), float(artist.norm.vmax)
                fwd = lambda x: np.log1p(np.clip(x, 0, None))  # noqa: E731
                artist.set_norm(FuncNorm((fwd, np.expm1), vmin=lo, vmax=hi))
                bar = artist.colorbar
                bar.update_normal(artist)
                ticks = log_ticks(lo, hi)
                if ticks:
                    bar.set_ticks(ticks, labels=[tick_text(t) for t in ticks])
                    bar.minorticks_off()
                said = bar.ax.get_ylabel() or bar.ax.get_xlabel()
                bar.set_label((said + ", log scale") if said else "log scale")
                changed = True
    return changed


def _pair_words(figure, axes, spec) -> bool:
    """A spatial result's pairs on the download in the page's words: ticks and titles."""
    from matplotlib.text import Text

    pairs = spec["pairs"]
    try:
        figure.canvas.draw()  # tick labels hold their text once drawn
    except Exception:  # noqa: BLE001 -- labels set as text already read as they are
        pass
    for axis in axes:
        for ticks, labels, put in ((axis.get_yticks(), axis.get_yticklabels(), axis.set_yticks),
                                   (axis.get_xticks(), axis.get_xticklabels(), axis.set_xticks)):
            text = [t.get_text() for t in labels]
            if any(resultpairs.SEPARATOR in t for t in text) and len(ticks) == len(text):
                put(ticks, [resultpairs.name(t, pairs) for t in text])
    for artist in figure.findobj(Text):
        if resultpairs.SEPARATOR in artist.get_text():
            artist.set_text(resultpairs.name(artist.get_text(), pairs))
    return True


def download_words(figure, spec) -> bool:
    """The download in the page's words (INTERPRETATION-R5-17, INTERPRETATION-08): a heatmap's title, colour
    bar and axes; a stacked share's axis in percent, as the page draws it; a violin's group axis named.
    SCIMAP Pro's static figure is relabelled, its numbers untouched. True when anything changed."""
    from matplotlib.ticker import PercentFormatter

    fn = spec.get("fn")
    changed = _log_distances(figure, spec)

    def relabel(axis, which, old, new):
        nonlocal changed
        get, put = (axis.get_xlabel, axis.set_xlabel) if which == "x" else (axis.get_ylabel, axis.set_ylabel)
        if get() in old and get() != new:
            put(new)
            changed = True

    axes = list(figure.axes)
    if spec.get("says"):
        changed = _said_download(figure, axes, spec["says"]) or changed
    if spec.get("pairs"):
        changed = _pair_words(figure, axes, spec) or changed
    if fn == "spatialCooccurrence":
        changed = _interaction_download(figure, spec) or changed
    if spec.get("edge_axis"):
        changed = _edge_axis_download(figure, spec) or changed
    if spec.get("zone_axis"):
        changed = _zone_axis_download(figure, spec) or changed
    if spec.get("patch_axis"):
        changed = _patch_axis_download(figure, spec) or changed
    if spec.get("compare"):
        changed = comparefigs.download(figure, spec) or changed
    if spec.get("length_axis"):
        changed = _scale_axis_download(figure, spec) or changed
    if spec.get("fold"):
        changed = foldfigs.download(figure, spec) or changed
    if spec.get("outcome"):
        changed = outcomefigs.download(figure, spec) or changed
    names = spec.get("names") or {}
    if names:
        # Clustering's suggested names beside each cluster id, on its axis and in its legend (no colour in a file).
        try:
            figure.canvas.draw()  # tick labels hold their text once drawn
        except Exception:  # noqa: BLE001 -- labels set as text already read as they are
            pass
        for axis in axes:
            for which in ("x", "y"):
                labels = axis.get_xticklabels() if which == "x" else axis.get_yticklabels()
                said = [named_label(t.get_text(), names) for t in labels]
                # Only an axis whose every label is a cluster: never a colour bar's numbers that happen to be ids.
                shown = [(s, t) for s, t in zip(said, labels) if t.get_text().strip()]
                if shown and all(s for s, _t in shown):
                    ticks = axis.get_xticks() if which == "x" else axis.get_yticks()
                    text = [s or t.get_text() for s, t in zip(said, labels)]
                    longest = max(len(t.get_text()) for t in labels)
                    (axis.set_xticks if which == "x" else axis.set_yticks)(ticks, text)
                    # The plot keeps its size: the figure grows by what the longer labels take.
                    grown = max(len(x) for x in text) - longest
                    w, hgt = figure.get_size_inches()
                    size = labels[0].get_fontsize() if labels else 9
                    more = max(0, grown) * size * 0.55 / 72
                    figure.set_size_inches((w + more, hgt) if which == "y" else (w, hgt + more), forward=False)
                    if which == "x":
                        _fit_ticks(figure, axis, ticks, text)
                    changed = True
            legend = axis.get_legend()
            for t in legend.get_texts() if legend is not None else ():
                said = named_label(t.get_text(), names)
                if said:
                    t.set_text(said)
                    changed = True
        for legend in getattr(figure, "legends", []) or []:
            for t in legend.get_texts():
                said = named_label(t.get_text(), names)
                if said:
                    t.set_text(said)
                    changed = True
    if fn == "heatmap":
        said = heatmap_labels(spec)
        for axis in axes:
            for which in ("x", "y"):
                # SCIMAP Pro's colour-bar label, before and after its 0.1.35 wording.
                relabel(axis, which, {"Mean expression in group", "z-score of the mean, per marker across groups"},
                        said["bar"])
                relabel(axis, which, {"Categories"}, said["group"])
                relabel(axis, which, {"Markers"}, said["features"])
        main = max(axes, key=lambda a: a.get_position().width * a.get_position().height, default=None)
        if main is not None and spec.get("title"):
            main.set_title(str(spec["title"]), fontsize=9, loc="left")
            changed = True
    elif fn == "correlation" and "similarity" in (spec.get("view"), spec.get("name")) and spec.get("title"):
        # A Similarity's download says what it compares ("Cell types by where they occur"), as the page does.
        main = max(axes, key=lambda a: a.get_position().width * a.get_position().height, default=None)
        if main is not None:
            main.set_title(str(spec["title"]), fontsize=9, loc="left")
            if names:
                # Named kinds along the bottom too: slanted, so the longer labels do not run into each other.
                for label in main.get_xticklabels():
                    label.set_rotation(45)
                    label.set_horizontalalignment("right")
                    label.set_rotation_mode("anchor")
            changed = True
    elif fn == "barplot":
        kw = spec.get("kwargs") or {}
        for axis in axes:
            if kw.get("_axis"):
                for which in ("x", "y"):
                    relabel(axis, which, {kw.get("xAxis")}, kw["_axis"])
            for which in ("x", "y"):
                label = axis.get_xlabel() if which == "x" else axis.get_ylabel()
                relabel(axis, which, {"Count"}, "Cells")
                if label in ("Share of bar", "Share of category"):
                    (axis.xaxis if which == "x" else axis.yaxis).set_major_formatter(
                        PercentFormatter(xmax=1.0, decimals=0, symbol=""))
                    relabel(axis, which, {label}, ({"Share of bar": SHARE_SAID if kw.get("_axis") else "Share of its cells"}.get(label, label)) + " (%)")
    elif fn == "violin":
        # The page's words: the values read (log1p when the layer holds them, as the page says), the group column
        # in words under the bottom panel only, the panels one above another as on the page.
        kw = spec.get("kwargs") or {}
        group = kw.get("groupBy")
        logged = bool(kw.get("log")) or kw.get("layer") in ("log", LOG_LAYER) or \
            (kw.get("layer") in (None, "X") and bool(spec.get("x_logged")))
        unit = _score_words(spec["score"]) if spec.get("score") else "log1p value" if logged else "value"
        drawn = [a for a in axes if a.get_ylabel() in ("value", "log1p value", spec.get("score"))]
        for axis in axes:
            if spec.get("score") and axis.get_title() == spec["score"] != unit:
                axis.set_title(unit)
                changed = True
        bottom = max(drawn, key=lambda a: -a.get_position().y0) if drawn else None
        for axis in drawn:
            if axis.get_ylabel() != unit:
                axis.set_ylabel(unit)
                changed = True
            said = str(_column_words(str(group))) if group and axis is bottom else ""
            if axis.get_xlabel() != said:
                axis.set_xlabel(said)
                changed = True
    for axis in axes:
        # Whatever is still titled by a step's column key ("leiden_r0p6") says it in the page's words.
        for get, put in ((axis.get_xlabel, axis.set_xlabel), (axis.get_ylabel, axis.set_ylabel),
                         (axis.get_title, axis.set_title)):
            if get() and _column_words(get()) != get():
                put(_column_words(get()))
                changed = True
    return changed


# -- the download's size, from the view spec (A9b) --------------------------

#: Inches per item of a dot plot's grid in a download: never below Scimap
#: Pro's floor pitch, so a dot is a dot (OWNER-01: 541 genes in 7.2 inches
#: were 0.65 pt specks), never above its largest.
EXPORT_PITCH = (0.16, 0.35)
#: Inches the dot plot's grid gets across, before the pitch is clamped.
EXPORT_GRID_IN = 6.0
#: A tissue map's download width; its height follows the image's shape.
MAP_WIDTH_IN = 6.0
#: And as one panel of a figure of several.
PANEL_IN = 3.4
MAP_HEIGHT_IN = (2.5, 9.0)


def _layout_module():
    try:
        from scimappro.pl import _layout

        return _layout
    except Exception:  # noqa: BLE001 -- a release without it: SCIMAP Pro's own sizes
        return None


def _violin_groups(kw, path) -> int:
    """How many groups a violin draws: the group column's values in the images it shows, read from the
    file (one obs column). Without the file, the colours the call carries, else 8."""
    import numpy as np

    from plexora.plugins.scimap.server import results

    group = kw.get("groupBy")
    if not group:
        return 1
    try:
        values = results.obs_column(path, group)
        images = kw.get("subset")
        if images:
            shown = results.obs_column(path, kw.get("imageId") or "imageid").astype(str)
            values = values[np.isin(shown, [str(i) for i in images])]
        kept = [v for v in values if v is not None and v == v and str(v) not in ("", "nan")]
        return max(1, len(set(map(str, kept))))
    except Exception:  # noqa: BLE001 -- a size only
        return len(kw.get("customColors") or {}) or 8


def export_layout(spec, work, opts=None, path=None) -> dict:
    """The size arguments a download passes, from what the page shows: a dot
    plot's pitch from its item count and its dot size from the page's point
    size; a scatter's every cell, its shape (equal aspect for positions) and
    its marker size times the page's point size. Arguments the step's
    Advanced lines set are left as they are."""
    kw = spec.get("kwargs") or {}
    points = float((opts or {}).get("points") or (spec.get("scatter") or {}).get("points") or 1.0)
    out = {}
    fn = spec.get("fn")
    if fn == "dotplot" and kw.get("figsize") is None and kw.get("pitch") is None:
        items = len(kw.get("markers") or (work.get("markers") or []))
        groups = len(((spec.get("resolved") or {}).get("order")) or []) or 1
        lo, hi = EXPORT_PITCH
        pitch = min(hi, max(lo, EXPORT_GRID_IN / max(1, items, groups)))
        from plexora.plugins.scimap.server import install

        # An older SCIMAP Pro's dot plot takes no pitch: its own size, and the dot size still follows the pitch.
        if install.has_param("pl.dotplot", "pitch"):
            out["pitch"] = round(pitch, 4)
        if kw.get("maxDotSize") is None:
            out["maxDotSize"] = round(max(1.0, (0.8 * pitch * 72.0) ** 2) * points * points, 3)
    elif fn == "violin" and len(kw.get("keys") or []) > 1 and kw.get("ncols") is None and kw.get("figsize") is None:
        # One marker above another, as the page draws them: a grid left an empty slot and halved the group axis.
        from plexora.plugins.scimap.server import install

        if install.has_param("pl.violin", "ncols"):
            out["ncols"] = 1
            # As wide as the groups need (the page's own proportions), a short panel per marker.
            groups = _violin_groups(kw, path or work.get("path"))
            out["figsize"] = (round(min(9.0, max(5.0, 0.4 * groups + 1.4)), 2),
                              round(2.3 * len(kw["keys"]) + 1.0, 2))
    elif fn in views.SCATTER_FNS:
        if fn == "spatialScatterPlot":
            out["maxPoints"] = None  # every cell, as the page draws them
            if kw.get("figsize") is None:
                out["figsize"] = _map_figsize({**work, "path": path or work.get("path")},
                                              (spec.get("scatter") or {}).get("image"))
                if out["figsize"] and (opts or {}).get("panel"):
                    # A panel of a figure (figurebook.py): drawn at the size it is printed, so its key can be read.
                    out["figsize"] = tuple(round(v * PANEL_IN / MAP_WIDTH_IN, 2) for v in out["figsize"])
        else:
            out["maxPoints"] = None
        if kw.get("s") is None and abs(points - 1.0) > 1e-6:
            layout = _layout_module()
            n = int(work.get("n_cells") or 1)
            figsize = out.get("figsize") or kw.get("figsize") or (5.0, 5.0)
            if layout is not None:
                base = layout.markerSize(n, layout.panelArea(figsize, 1, 1))
            else:
                base = min(4.0, max(0.5, (0.4 * figsize[0] * figsize[1] / max(1, n)) ** 0.5 * 72.0)) ** 2
            out["s"] = round(base * points * points, 4)
    return out


def _fit_ticks(figure, axis, ticks, text) -> None:
    """Category ticks made longer (a cluster's suggested name beside its id) turned as SCIMAP Pro turns them: its own
    rule (`categoricalAxis`: upright, 45 or 90 degrees, by the room each label has), never left to overlap."""
    try:
        from scimappro.pl._layout import categoricalAxis
    except Exception:  # noqa: BLE001 -- an older SCIMAP Pro: the labels as set
        return
    inches = axis.get_position().width * figure.get_size_inches()[0]
    size = (axis.get_xticklabels() or [None])[0]
    try:
        categoricalAxis(axis, text, "x", inches=inches, positions=list(ticks), verbose=False,
                        **({"fontPt": size.get_fontsize()} if size is not None else {}))
    except Exception:  # noqa: BLE001 -- the labels as set
        return


def _map_figsize(work, image=None):
    """A tissue map's download size: `MAP_WIDTH_IN` wide, as tall as the
    image's own shape asks (y down, equal aspect), within `MAP_HEIGHT_IN`."""
    from plexora.plugins.scimap.server import embedding

    if not work.get("path"):
        return None
    try:
        _xy, (x0, x1, y0, y1) = embedding.positions(work, image)
    except Exception:  # noqa: BLE001 -- no positions to read: SCIMAP Pro's own size
        return None
    wide = max(1e-9, x1 - x0)
    lo, hi = MAP_HEIGHT_IN
    return (MAP_WIDTH_IN, round(min(hi, max(lo, MAP_WIDTH_IN * (y1 - y0) / wide)), 2))


# -- the page's look -------------------------------------------------------


def _subtitle(fig) -> str:
    title = (fig.get("layout") or {}).get("title") or {}
    sub = title.get("subtitle") or {}
    return _plain_sub(_american(str(sub.get("text") or "")))


def _plain_sub(text) -> str:
    """A subtitle without what the plot shows: SCIMAP Pro counts the bars and the legend ("10 bars, 17 categories,
    4,050 cells; hiding a category renormalizes the rest"), and gives a matrix its size ("10 x 10, Pearson")."""
    text = re.sub(r"^[\d,]+ bars?, [\d,]+ categor(?:y|ies), ", "", text)
    text = re.sub(r"; hiding (?:a category|one) renormali[sz]es the rest", "", text)
    # "10 rows (neighborhoods_r12um_n10) x 12 columns (celltypes); against every cell pooled": the axes say which.
    text = re.sub(r"^\d+ rows? \([^)]*\)(?: x \d+ columns? \([^)]*\)[;,]? ?| in )", "", text)
    text = re.sub(r"^\d+ x \d+, Pearson\b", "Pearson correlation", text)
    text = re.sub(r"^[\d,]+ features? with an effect and a p-value", "", text)
    text = re.sub(r"\brois\b", "ROIs", text)
    return text[:1].upper() + text[1:]


def _column_words(text):
    """An axis or legend title that is a step's column key, in words ("Clusters", "Neighborhoods"): SCIMAP Pro
    titles an axis by the column it was given. Any other title as it is."""
    from plexora.plugins.scimap.server import headlines

    if not isinstance(text, str) or not text or " " in text or not headlines._name_base(text):  # noqa: SLF001
        return text
    said = headlines.column_title(text)
    return said[:1].upper() + said[1:]


def _score_words(text):
    """A per-cell score's column in words: "markerScore" is "Marker score"."""
    said = str(_column_words(text))
    if re.fullmatch(r"[a-z]+(?:[A-Z][a-z]+)+", said):
        said = re.sub(r"[A-Z]", lambda m: " " + m.group().lower(), said)
        said = said[:1].upper() + said[1:]
    return said


#: The most categories an axis labels one by one.
TILT_MOST = 28  # names on one axis that still read tilted
TICKS_ALL = 80
#: The longest plain tick label drawn whole.
TICK_CHARS = 28


def _short_tick(text):
    text = str(text)
    if "<" in text or len(text) <= TICK_CHARS:
        return text
    if text.count(" to ") == 1:
        # A pair ("CD8 T cell to Macrophage"): cut at the end, every row of one type would read the same.
        # Each name keeps its end too: numbered or subset names ("T cell CD8 PD-1+") differ there.
        side = TICK_CHARS - 6
        return " to ".join(v if len(v) <= side else v[:side - 10].rstrip() + "…" + v[-9:].lstrip()
                           for v in text.split(" to "))
    return text[:TICK_CHARS - 1].rstrip() + "…"


#: What a bar per sample adds up to 100% of.
SHARE_SAID = "Share of cells"


def _sample_axes(data, layout, spec) -> None:
    """A bar per sample: the axis in a word ("Image", never "imageid"), the first and last names whole, and no
    names at all past `TICKS_ALL` bars (each is on the hover; the axis says how many there are)."""
    word = (spec.get("kwargs") or {}).get("_axis")
    if not word:
        for name in [k for k in layout if k.startswith(("xaxis", "yaxis"))]:
            title = layout[name].get("title")
            layout[name]["ticklabeloverflow"] = "allow"  # the 100 on top, as below
            if isinstance(title, dict) and str(title.get("text") or "").startswith("Share of bar"):
                layout[name]["title"] = {**title, "text": title["text"].replace("Share of bar", "Share of its cells")}
            elif isinstance(title, dict) and title.get("text") == "Count":
                layout[name]["title"] = {**title, "text": "Cells"}
        return
    column = str((spec.get("kwargs") or {}).get("xAxis"))
    bars = max((len(t.get("hovertext") or ()) for t in data if t.get("type") == "bar"), default=0)
    for name in [k for k in layout if k.startswith(("xaxis", "yaxis"))]:
        axis = layout[name]
        title = axis.get("title") if isinstance(axis.get("title"), dict) else {}
        if title.get("text") in (column, _column_words(column)):
            axis["title"] = {**title, "text": word}
            if bars > TICKS_ALL:
                axis["title"]["text"] = f"{word} ({bars:,})"
                axis["showticklabels"] = False
        elif str(title.get("text") or "").startswith("Share of bar"):
            axis["title"] = {**title, "text": title["text"].replace("Share of bar", SHARE_SAID)}
        elif title.get("text") == "Count":
            axis["title"] = {**title, "text": "Cells"}
        # Plotly drops a label that would pass the plot's edge: the first name, and the 100 on top.
        axis["ticklabeloverflow"] = "allow"
    layout["margin"] = {**layout["margin"], "t": max(12, float(layout["margin"].get("t") or 0))}


#: The most images a group's bar is split into.
IMAGES_STACKED = 12
#: The one color of bars that need no legend.
ONE_BAR = "#6E8FB5"


def _one_bar_a_group(data, spec) -> None:
    """Sizes over many images: one bar a group, its cells added up. Twenty images stacked in twenty colors said
    nothing (2026-12-29); how a group is spread over them is Composition's question."""
    held = (spec.get("resolved") or {}).get("stacked_images")
    if not held or held <= IMAGES_STACKED:
        return
    bars = [t for t in data if t.get("type") == "bar"]
    flat = bool(bars) and bars[0].get("orientation") == "h"
    names, counts = ("y", "x") if flat else ("x", "y")
    if not bars or not all(isinstance(t.get(names), (list, tuple)) and isinstance(t.get(counts), (list, tuple)) for t in bars):
        return
    total = {}
    for trace in bars:
        for name, n in zip(trace[names], trace[counts]):
            total[name] = total.get(name, 0) + (n or 0)
    data[:] = [t for t in data if t.get("type") != "bar"]
    data.append({"type": "bar", "orientation": "h" if flat else "v", names: list(total), counts: list(total.values()),
                 "marker": {"color": ONE_BAR}, "showlegend": False,
                 "hovertemplate": ("%{y}: %{x:,} cells" if flat else "%{x}: %{y:,} cells") + "<extra></extra>"})


#: The most bars that stand side by side in half the step's width with their names readable.
HALF_BARS = 9


def _none_passes(data):
    """A heatmap a significance cut grayed out whole showed nothing at all: the gray starts lifted, and its key says
    that none passes. The eye beside the key puts it back."""
    grey = [t for t in data if t.get("legendgroup") == "greyed"]
    drawn = [t for t in data if t.get("type") == "heatmap" and t.get("legendgroup") != "greyed"]
    over = [t for t in grey if t.get("type") == "heatmap"]
    if len(drawn) != 1 or len(over) != 1:
        return

    def held(trace):
        z = _decode(trace.get("z"))
        return {(i, j) for i, row in enumerate(z if z is not None else []) for j, v in enumerate(row)
                if v is not None and v == v}

    if not held(drawn[0]) or held(drawn[0]) - held(over[0]):
        return
    for trace in grey:
        trace["visible"] = "legendonly"
        name = str(trace.get("name") or "")
        if name.startswith(GREYED_KEY):
            trace["name"] = GREYED_KEY + ": none" + name[len(GREYED_KEY):].replace("≥", "<").replace("&#8805;", "<")


#: What the cells in no ROI are called on a plot; the data column keeps SCIMAP Pro's own values.
NO_ROI_WORDS = {"Outside": "Outside ROIs", "No regions": "No ROIs"}


def _no_roi_words(data, layout):
    names = {str(t.get("name")) for t in data}
    ticks = {str(v) for k, ax in layout.items() if k[1:5] == "axis" and isinstance(ax, dict) for v in ax.get("ticktext") or ()}
    if not any(str(n).split(" · ")[0] == "No regions" for n in names | ticks):
        return

    def said(v):
        # "No regions · CRC_08": a bar per ROI and image.
        head, dot, rest = str(v).partition(" · ")
        return NO_ROI_WORDS[head] + dot + rest if head in NO_ROI_WORDS else v
    for trace in data:
        if trace.get("name") in NO_ROI_WORDS:
            trace["name"] = NO_ROI_WORDS[trace["name"]]
    for key, ax in layout.items():
        if key[1:5] == "axis" and isinstance(ax, dict) and ax.get("ticktext"):
            ax["ticktext"] = [said(v) for v in ax["ticktext"]]


def _axis(axis, categorical):
    axis = dict(axis or {})
    if not categorical and axis.get("tickmode") == "array" and axis.get("tickangle") in (0, None) \
            and any(re.search(r"[A-Za-z]{2}", str(t)) for t in axis.get("ticktext") or ()):
        # Names on a numeric axis (stacked bars stand at 0, 1, 2) collide as a category axis' do.
        axis["tickangle"], axis["autotickangles"] = "auto", [0, -45, -90]
    if not categorical and axis.get("tickmode") == "array" and axis.get("ticktext"):
        # plotly hides a tilted name that starts left of a numeric axis: the first bar stood without its own.
        axis.setdefault("ticklabeloverflow", "allow")
    if categorical:
        axis["type"] = "category"
        # Upright labels collide in a half-width panel; plotly tilts them
        # only when they do not fit.
        if axis.get("tickangle") in (0, None):
            axis["tickangle"] = "auto"
            # Tilted one way on every plot, up to the right: plotly's own 30 degrees leaned the names the other way.
            axis["autotickangles"] = [0, -45, -90]
        # Every category labelled: plotly drops every other label of a short panel's rows ("0, 2, 4") unless
        # the ticks are listed. Past TICKS_ALL the labels would only overprint, and plotly's thinning stays.
        order = axis.get("categoryarray")
        if axis.get("tickmode") != "array" and isinstance(order, (list, tuple)) and 0 < len(order) <= TICKS_ALL:
            axis.update(tickmode="array", tickvals=list(order), ticktext=[str(v) for v in order])
        # A long plain label is cut on the axis (the hover keeps it whole): with `automargin` one 60-character
        # name took the plot's width.
        if axis.get("tickmode") == "array" and axis.get("ticktext"):
            axis["ticktext"] = [_short_tick(t) for t in axis["ticktext"]]
    # Tilted names of many images ran into each other: past TILT_MOST they stand upright.
    if axis.get("tickmode") == "array" and len(axis.get("ticktext") or ()) > TILT_MOST \
            and axis.get("tickangle") in ("auto", -45, 45) and any(len(str(t)) > 2 for t in axis["ticktext"]):
        axis["tickangle"] = -90
        axis.pop("autotickangles", None)
    given = axis.get("title")
    title = dict(given) if isinstance(given, dict) else ({"text": given} if given else {})
    if title.get("text"):
        title["text"] = _column_words(title["text"])
        title["font"] = {"size": 11, "color": MUTED, "family": FONT}
        title["standoff"] = 8
    axis["title"] = title
    axis["tickfont"] = {**(axis.get("tickfont") or {}), "size": 11, "color": INK, "family": FONT}
    axis["automargin"] = True
    axis.setdefault("linecolor", EDGE)
    axis["gridcolor"] = RULE
    axis["zerolinecolor"] = EDGE
    return axis


def _categories(values) -> list:
    """The distinct values of a plain axis array (a typed array has none)."""
    if not isinstance(values, (list, tuple)):
        return []
    seen = []
    for v in values:
        if v not in seen:
            seen.append(v)
    return seen


def _blank_empty_bins(trace):
    """A 2-D density's empty bins drawn as the paper, not as the colour scale's
    darkest colour, so the cells that are there stand out."""
    import numpy as np

    z = _decode(trace.get("z"))
    try:
        arr = np.asarray(z, dtype="float64")
    except (TypeError, ValueError):
        return
    if arr.ndim != 2 or not arr.size:
        return
    trace["z"] = [[None if not np.isfinite(v) or v <= 0 else float(v) for v in row] for row in arr]


def _rows(trace) -> int:
    """How many rows a heatmap trace draws: its y labels, else its z."""
    n = len(_categories(trace.get("y")))
    if n:
        return n
    z = trace.get("z")
    if isinstance(z, list):
        return len(z)
    if isinstance(z, dict) and z.get("shape"):
        return int(str(z["shape"]).split(",")[0])
    return 0


def _length(values) -> int:
    """How many values an array holds, plain or plotly's base64 typed array."""
    if isinstance(values, dict) and "bdata" in values:
        import base64

        import numpy as np

        shape = values.get("shape")
        if shape:
            return int(np.prod([int(v) for v in str(shape).split(",")]))
        return len(base64.b64decode(values["bdata"])) // np.dtype(values.get("dtype", "f8")).itemsize
    return len(values or [])


def _strings(values):
    return isinstance(values, list) and values and all(isinstance(v, str) for v in values)


def _states(sliders):
    """The first slider that is not a size slider, as `{label, active, steps: [{label, method, args}]}`, or None."""
    if not isinstance(sliders, list) or not sliders:
        return None
    # Not a size slider (node size, point size): the page sizes its plots itself.
    keep = [sl for sl in sliders if isinstance(sl, dict)
            and "size" not in str((sl.get("currentvalue") or {}).get("prefix") or "").lower()]
    if not keep:
        return None
    first = keep[0]
    steps = [{"label": str(st.get("label") or ""), "method": st.get("method") or "restyle", "args": st.get("args") or []}
             for st in first.get("steps") or [] if isinstance(st, dict) and st.get("method") in ("restyle", "update", "relayout")]
    if len(steps) < 2:
        return None
    prefix = str((first.get("currentvalue") or {}).get("prefix") or "").strip().rstrip(":").strip()
    active = first.get("active")
    return {"label": (prefix[:1].upper() + prefix[1:]) if prefix else "Show", "active": int(active) if isinstance(active, int) and 0 <= active < len(steps) else 0,
            "steps": steps}


def _american(value):
    """SCIMAP Pro's British spelling in a figure's words as the rest of the page spells it. Never a list: those are
    the data's own names."""
    if isinstance(value, dict):
        return {k: _american(v) for k, v in value.items()}
    if not isinstance(value, str):
        return value
    value = re.sub(r"(?<=eighbo)u(?=r)", "", value).replace("normalis", "normaliz")
    return re.sub(r"(?<=\b[Gg]r)e(?=y(ed)?\b)", "a", value)


def _niche_words(data, layout, spec) -> None:
    """Neighborhood detection's two matrices in the page's words: SCIMAP Pro's hover names the columns by key and
    gives the log ratio, never how many times. Group names over the images get their room."""
    import numpy as np

    def times(ratio):
        return f"{ratio:,.0f}" if ratio >= 10 else f"{ratio:.1f}" if ratio >= 1 else f"{ratio:.2f}"

    images = (spec.get("kwargs") or {}).get("value") == "images"
    for trace in data:
        if trace.get("type") != "heatmap" or not _strings(trace.get("x")) or not _strings(trace.get("y")):
            continue
        bar = trace.get("colorbar")
        if isinstance(bar, dict) and isinstance(bar.get("title"), dict):
            bar["title"] = {**bar["title"], "text": str(bar["title"].get("text") or "").replace(" in domain", " in neighborhood")}
        try:
            given = np.array(_decode(trace.get("customdata")), dtype="float64").reshape(
                len(trace["y"]), len(trace["x"]), -1)
        except (TypeError, ValueError):
            continue
        lines = []
        for row in given:
            line = []
            for v in row:
                said = []
                if images:
                    said.append(f"{v[0]:.1f}% of the image's cells")
                else:
                    if len(v) > 2 and np.isfinite(v[2]):
                        said.append(f"{100 * v[2]:.1f}% of the neighborhood's cells")
                    if np.isfinite(v[0]):
                        said.append(f"{times(2 ** v[0])}x its share of the tissue")
                if len(v) > 1 and np.isfinite(v[1]):
                    said.append(f"{int(v[1]):,} cells")
                line.append(["<br>".join(said)])
            lines.append(line)
        trace["customdata"] = lines
        trace["hovertemplate"] = "<b>%{y}</b> · %{x}<br>%{customdata[0]}<extra></extra>"
    if any(note.get("name") == "column group" for note in layout.get("annotations") or []):
        layout["margin"] = {**(layout.get("margin") or {}), "t": 30}


def _radius_title(spec) -> str:
    return f"Radius ({(spec.get('radii') or {}).get('unit') or 'px'})"


CHANCE_AXIS = "log2 neighbors vs chance"


def _interaction_words(data, layout, spec) -> None:
    """Cell-cell interaction's plots in the page's words; Across radii's axes, and a mark at the radius the step's
    own scores are read at."""
    for trace in data:
        for name in ("hovertemplate", "colorbar", "name"):
            if name in trace:
                trace[name] = _american(trace[name])
    for name in [k for k in layout if k.startswith(("xaxis", "yaxis", "coloraxis"))]:
        layout[name] = _american(layout[name])
    if any(note.get("name") == "column group" for note in layout.get("annotations") or []):
        # Room over the squares for each group's name, and the grey's key on a line above them: beside the plot its
        # long words took a third of the width.
        layout["margin"] = {**(layout.get("margin") or {}), "t": 46}
        layout["legend"] = {**(layout.get("legend") or {}), "orientation": "h", "x": 0, "xanchor": "left",
                            "yref": "container", "y": 1, "yanchor": "top"}
    if not spec.get("radii"):
        return
    for name, said in (("xaxis", _radius_title(spec)), ("yaxis", CHANCE_AXIS)):
        layout[name] = {**(layout.get(name) or {}), "title": {"text": said}}
    own = spec["radii"].get("own")
    if own:
        layout["shapes"] = [*(layout.get("shapes") or []),
                            {"type": "line", "xref": "x", "yref": "paper", "x0": own, "x1": own, "y0": 0, "y1": 1,
                             "layer": "below", "line": {"color": MUTED, "width": 1, "dash": "dot"}}]
        layout["annotations"] = [*(layout.get("annotations") or []),
                                 {"x": own, "xref": "x", "y": 1, "yref": "paper", "yanchor": "bottom",
                                  "text": "this step", "showarrow": False,
                                  "font": {"family": FONT, "size": 10, "color": MUTED}}]
        layout["margin"] = {**(layout.get("margin") or {}), "t": 20}


_NUMBER = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?(?:e[+-]?\d+)?")


def _scale_axis(data, layout, said) -> None:
    """The numbers on one axis of SCIMAP Pro's figure, stored in pixels, in the unit the view is read in
    (`views._length_axis`): the marks, their intervals and the hover's own difference. `z` is a heatmap's color."""
    import numpy as np

    axis, scale = said["axis"], float(said["scale"])

    def times(values):
        held = np.asarray(_decode(values), dtype=object)
        if held.dtype == object:
            held = np.array([np.nan if v is None else v for v in held.ravel()], dtype=float).reshape(held.shape)
        return np.where(np.isfinite(held), held * scale, None).tolist()

    for trace in data:
        if axis == "z":
            if trace.get("type") == "heatmap" and trace.get("colorbar"):
                trace["z"] = [times(row) for row in np.asarray(_decode(trace["z"]), dtype=object).tolist()]
                for end in ("zmin", "zmax"):
                    if trace.get(end) is not None:
                        trace[end] = trace[end] * scale
                bar = trace["colorbar"]
                if bar.get("tickvals") is not None:
                    bar["tickvals"] = times(bar["tickvals"])
                    bar.pop("ticktext", None)
            continue
        if trace.get(axis) is not None and list(_decode(trace[axis])) != [None]:
            try:
                trace[axis] = times(trace[axis])
            except (TypeError, ValueError):
                continue  # names, not lengths
        error = trace.get(f"error_{axis}")
        if isinstance(error, dict):
            trace[f"error_{axis}"] = {**error, **{k: times(error[k]) for k in ("array", "arrayminus")
                                                  if error.get(k) is not None}}
        _scale_hover(trace, scale)
    for name in [k for k in layout if k.startswith(f"{axis}axis")]:
        held = layout[name]
        if held.get("range"):
            shift = np.log10(scale)
            held["range"] = [None if v is None else v + shift if held.get("type") == "log" else v * scale
                             for v in held["range"]]
        if held.get("tickvals") is not None:
            held["tickvals"] = times(held["tickvals"])
            held.pop("ticktext", None)
    for shape in layout.get("shapes") or []:
        if str(shape.get(f"{axis}ref") or axis).startswith(axis):
            shape.update({k: shape[k] * scale for k in (f"{axis}0", f"{axis}1") if isinstance(shape.get(k), (int, float))})


def _scale_hover(trace, scale) -> None:
    """The difference and its interval a comparison's hover writes from its own columns."""
    template, rows = str(trace.get("hovertemplate") or ""), trace.get("customdata")
    if not isinstance(rows, list):
        return
    for name in ("Effect", "95% CI"):
        found = re.search(re.escape(name) + r": %\{customdata\[(\d+)\]", template)
        for row in rows if found else ():
            at = int(found.group(1))
            if isinstance(row, list) and at < len(row) and row[at] is not None:
                row[at] = row[at] * scale if isinstance(row[at], (int, float)) else _NUMBER.sub(
                    lambda m: f"{float(m.group(0).replace(',', '')) * scale:.3g}", str(row[at]))


def _scale_axis_download(figure, spec) -> bool:
    """The same on the file: the axis keeps its marks and is ticked at round numbers of the unit read."""
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    axis, scale = spec["length_axis"]["axis"], float(spec["length_axis"]["scale"])
    bars = [ax for ax in figure.axes if ax.get_label() == "<colorbar>"]
    for ax in bars if axis == "z" else [ax for ax in figure.axes if ax not in bars and ax.axison]:
        for which in ("x", "y") if axis == "z" else (axis,):
            held = ax.xaxis if which == "x" else ax.yaxis
            if axis == "z" and not len(held.get_ticklocs()):
                continue
            low, high = ax.get_xlim() if which == "x" else ax.get_ylim()
            low, high = min(low, high), max(low, high)
            ticks = [t / scale for t in MaxNLocator(5).tick_values(low * scale, high * scale)]
            held.set_ticks([t for t in ticks if low <= t <= high])
            held.set_major_formatter(FuncFormatter(lambda v, _i: f"{v * scale:.6g}"))
    return True


def _edge_axis(data, layout, spec) -> None:
    """By distance of a region's edge: the distances in the unit people think in, and room over the plot for the
    names of its two sides."""
    axis = spec["edge_axis"]
    for trace in data:
        x = _decode(trace.get("x"))
        if x is not None and axis["scale"] != 1.0:
            trace["x"] = [None if v is None else round(float(v) * axis["scale"], 2) for v in x]
    layout["xaxis"] = {**(layout.get("xaxis") or {}), "title": {"text": _edge_axis_title(axis)}}
    layout["margin"] = {**(layout.get("margin") or {}), "t": 24}


def _zone_axis(data, layout, spec) -> None:
    """By radius of a Proximity score: the radii in the unit people think in, the whole set's line thick, a mark at the
    step's own radius."""
    axis = spec["zone_axis"]
    lines = [t for t in data if "lines" in str(t.get("mode")) and t.get("fill") != "toself"]
    for trace in data:
        x = _decode(trace.get("x"))
        if x is not None and axis["scale"] != 1.0:
            trace["x"] = [None if v is None else round(float(v) * axis["scale"], 1) for v in x]
    for i, trace in enumerate(lines):
        trace["line"] = {**(trace.get("line") or {}), "width": 2 if i else 3.5}
        trace["marker"] = {**(trace.get("marker") or {}), "size": 7 if i else 9}
    layout["xaxis"] = {**(layout.get("xaxis") or {}), "title": {"text": f"Radius ({axis['unit']})"},
                       "tickvals": _decode(lines[0].get("x")) if lines else None}
    if axis.get("own"):
        at = axis["own"] * axis["scale"]
        layout["shapes"] = [*(layout.get("shapes") or []),
                            {"type": "line", "xref": "x", "yref": "paper", "x0": at, "x1": at, "y0": 0, "y1": 1,
                             "layer": "below", "line": {"color": MUTED, "width": 1, "dash": "dot"}}]
        layout["annotations"] = [*(layout.get("annotations") or []),
                                 {"x": at, "xref": "x", "y": 1, "yref": "paper", "yanchor": "bottom",
                                  "text": "this step", "showarrow": False,
                                  "font": {"family": FONT, "size": 10, "color": MUTED}}]
        layout["margin"] = {**(layout.get("margin") or {}), "t": 24}


def _zone_axis_download(figure, spec) -> bool:
    """The same on the file."""
    axis = spec["zone_axis"]
    for ax in figure.axes:
        if ax.get_xlabel() == "radius":
            at = sorted({float(v) for line in ax.get_lines() for v in line.get_xdata() if v > 1})
            ax.set_xticks(at, [f"{v * axis['scale']:.3g}" for v in at])
            ax.set_xlabel(f"Radius ({axis['unit']})")
            if axis.get("own"):
                ax.axvline(axis["own"], color="0.55", linewidth=0.6, linestyle=":", zorder=0)
    return True


_RADIUS = re.compile(r"radius ([\d.]+)")


def _patch_radius(axis, text) -> str:
    """"radius 40" in the unit people think in: "13 µm"."""
    return _RADIUS.sub(lambda m: f"{float(m.group(1)) * axis['scale']:.3g} {axis['unit']}", str(text))


def _said(value, says):
    """`value` of a figure with each stored value written as the page says it ("non-significant · CRC_01" is
    "In no patch · CRC_01")."""
    if isinstance(value, dict):
        return {k: _said(v, says) for k, v in value.items()}
    if isinstance(value, list):
        return [_said(v, says) for v in value]
    if isinstance(value, str):
        for stored, said in says.items():
            if stored in value:
                value = value.replace(stored, said)
    return value


def _said_download(figure, axes, says) -> bool:
    """`_said` for the file: its tick labels, titles and legends."""
    try:
        figure.canvas.draw()  # tick labels hold their text once drawn
    except Exception:  # noqa: BLE001 -- labels set as text already read as they are
        pass
    changed = False
    for axis in axes:
        for which in ("x", "y"):
            labels = [t.get_text() for t in getattr(axis, f"get_{which}ticklabels")()]
            if _said(labels, says) != labels:
                getattr(axis, f"set_{which}ticks")(getattr(axis, f"get_{which}ticks")(), _said(labels, says))
                changed = True
        texts = [axis.title, *(axis.get_legend().get_texts() if axis.get_legend() else ())]
        for t in [*texts, *(x for legend in figure.legends for x in legend.get_texts())]:
            if _said(t.get_text(), says) != t.get_text():
                t.set_text(_said(t.get_text(), says))
                changed = True
    return changed


def _patch_axis(data, layout, spec) -> None:
    """Other settings of Cell aggregates: a line per radius, the step's own thick, a mark at its purity."""
    axis = spec["patch_axis"]
    own = f"radius {axis['radius']:g}" if axis.get("radius") else None
    for trace in data:
        name = str(trace.get("name") or "")
        if "lines" in str(trace.get("mode")) and name.startswith("radius"):
            trace["line"] = {**(trace.get("line") or {}), "width": 3.5 if name == own else 2}
            trace["marker"] = {**(trace.get("marker") or {}), "size": 9 if name == own else 7}
        for key in ("name", "legendgroup", "hovertemplate"):
            if isinstance(trace.get(key), str):
                trace[key] = _patch_radius(axis, trace[key])
    at = sorted({float(v) for t in data for v in (_decode(t.get("x")) if t.get("x") is not None else ()) if v and v > 1})
    layout["xaxis"] = {**(layout.get("xaxis") or {}), "title": {"text": "Purity (%)"}, "tickvals": at or None}
    layout["yaxis"] = {**(layout.get("yaxis") or {}), "title": {"text": "Points more in a patch than by chance"}}
    layout["legend"] = {**(layout.get("legend") or {}), "title": {"text": "Radius"}}
    if axis.get("purity"):
        layout["shapes"] = [*(layout.get("shapes") or []),
                            {"type": "line", "xref": "x", "yref": "paper", "x0": axis["purity"], "x1": axis["purity"],
                             "y0": 0, "y1": 1, "layer": "below", "line": {"color": MUTED, "width": 1, "dash": "dot"}}]
        layout["annotations"] = [*(layout.get("annotations") or []),
                                 {"x": axis["purity"], "xref": "x", "y": 1, "yref": "paper", "yanchor": "bottom",
                                  "text": "this step", "showarrow": False,
                                  "font": {"family": FONT, "size": 10, "color": MUTED}}]
        layout["margin"] = {**(layout.get("margin") or {}), "t": 24}


def _patch_axis_download(figure, spec) -> bool:
    """The same on the file."""
    axis = spec["patch_axis"]
    for ax in figure.axes:
        if ax.get_xlabel() == "purity (%)" and axis.get("purity"):
            ax.axvline(axis["purity"], color="0.55", linewidth=0.6, linestyle=":", zorder=0)
        for legend in (ax.get_legend(), *figure.legends):
            for text in legend.get_texts() if legend else ():
                text.set_text(_patch_radius(axis, text.get_text()))
    return True


def _edge_axis_title(axis) -> str:
    return f"Distance from the edge of {axis['of']} ({axis['unit']})"


def _edge_axis_download(figure, spec) -> bool:
    """The same on the file: its ticks at round numbers of that unit."""
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    axis = spec["edge_axis"]
    for ax in figure.axes:
        if not ax.get_xlabel().startswith("Distance from the edge"):
            continue
        low, high = ax.get_xlim()
        ticks = MaxNLocator(6).tick_values(low * axis["scale"], high * axis["scale"]) / axis["scale"]
        ax.set_xticks([t for t in ticks if low <= t <= high])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _i: f"{v * axis['scale']:g}"))
        ax.set_xlabel(_edge_axis_title(axis))
    return True


def _interaction_download(figure, spec) -> bool:
    """The same words on the file."""
    from matplotlib.text import Text

    changed = False
    for artist in figure.findobj(Text):
        if _american(artist.get_text()) != artist.get_text():
            artist.set_text(_american(artist.get_text()))
            changed = True
    if spec.get("radii") and figure.axes:
        axis = figure.axes[0]
        axis.set_xlabel(_radius_title(spec))
        axis.set_ylabel(CHANCE_AXIS)
        if spec["radii"].get("own"):
            axis.axvline(spec["radii"]["own"], color="0.55", linewidth=0.6, linestyle=":", zorder=0)
        changed = True
    return changed


def _pairs_note(spec, c, note) -> str:
    """How many of the step's pairs a view shows, and how Across radii reads its images."""
    if spec.get("fn") == "domainEnrichment":
        # The neighborhoods that hold one mix: two named, the rest counted (40 neighborhoods can hold ten such pairs).
        said, alike = [], []
        for part in (note or "").split("; "):
            (alike if part.endswith("hold nearly the same mix") else said).append(part)
        more = [f"{len(alike) - 2} more alike"] if len(alike) > 2 else []
        return "; ".join(said + alike[:2] + more)
    if spec.get("fn") not in PAIR_MATRICES or not c.ranked or (spec.get("kwargs") or {}).get("kind") in AREA_KINDS:
        return note
    shown = re.match(r"(\d+) pairs?\b", note or "")
    if shown and int(shown.group(1)) < len(c.ranked):
        note = f"{shown.group(1)} of {len(c.ranked)} pairs" + note[shown.end():]
    if spec.get("radii"):
        note = note.split(";")[0] + "; 0 is chance"
        if c.many:
            note += f" · The mean of the {len(c.images)} images' log ratios"
    return note


def _spread_ticks(bar) -> None:
    """The last two labels of a color bar kept apart: "1,000" was printed over the "1,076" the bar ends at."""
    at, said = bar.get("tickvals"), bar.get("ticktext")
    if not isinstance(at, (list, tuple)) or not isinstance(said, (list, tuple)) or len(at) != len(said) or len(at) < 3:
        return
    try:
        span = float(at[-1]) - float(at[0])
        close = span > 0 and float(at[-1]) - float(at[-2]) < 0.06 * span
    except (TypeError, ValueError):
        return
    if close:
        bar.update(tickvals=[*at[:-2], at[-1]], ticktext=[*said[:-2], said[-1]])


def restyle(fig: dict, spec: dict, opts=None) -> tuple[dict, str]:
    """SCIMAP Pro's figure in the page's type and colours, sized by the page.

    The figure's own title moves out (the page prints it above the plot), its
    in-figure controls go (the page has its own), and category axes are
    declared as such: plotly reads "0", "1", "2" as numbers otherwise, which
    put a heatmap's cluster rows at numeric positions. Returns the figure and
    a note when a spread was drawn from a sample of its values (`_thin`).
    """
    layout = dict(fig.get("layout") or {})
    data = fig.get("data") or []
    if spec.get("length_axis"):
        _scale_axis(data, layout, spec["length_axis"])
    if spec.get("pairs"):
        data, layout = resultpairs.reword(data, spec["pairs"]), resultpairs.reword(layout, spec["pairs"])
    for trace in data:
        if trace.get("fill") == "toself" and not trace.get("mode") and trace.get("type") == "scatter":
            trace["mode"] = "lines"  # a survival band: plotly marks the corners of a short line otherwise
    thinned = _thin(data)
    layout.pop("template", None)
    layout.pop("title", None)
    # A figure's own slider (the network's "which pairs" steps) becomes the page's control, drawn above the
    # plot by scimapFigures.js: its steps travel as `states`; plotly's slider itself never shows.
    states = _states(layout.get("sliders"))
    layout.pop("sliders", None)
    if layout.pop("updatemenus", None):
        # The menu's own caption ("<b>view</b>") goes with the menu: it stood alone over the plot's corner.
        layout["annotations"] = [a for a in layout.get("annotations") or []
                                 if not (str(a.get("text", "")).startswith("<b>") and float(a.get("y") or 0) > 1)]
    height = float(layout.pop("height", 420) or 420)
    top = float((layout.get("margin") or {}).get("t") or 0)
    # Tight margins: every axis sets `automargin`, and plotly pushes the
    # margin out for a legend or a colour bar itself, so nothing is held
    # empty for labels a plot does not have.
    layout["margin"] = {"t": 6, "r": 6, "b": 6, "l": 6, "pad": 2}
    layout.pop("width", None)
    layout["autosize"] = True
    layout["height"] = int(max(240, min(620, height - top + 6)))
    if spec.get("fn") == "spatialCooccurrence" and (spec.get("kwargs") or {}).get("kind") == "network":
        # SCIMAP Pro sizes the network for a page (about 600 px, whatever it holds). Its nodes sit on a unit
        # circle drawn at one scale on both axes, so the height is all the drawing uses: as tall as its node
        # count needs, never a canvas of empty space around eight nodes.
        # A node is a marker trace of its own name; the "pair" traces are the edges' hover points.
        nodes = sum(1 for t in data if t.get("type") == "scatter" and "markers" in str(t.get("mode") or "")
                    and t.get("name") != "pair")
        layout["height"] = int(max(320, min(layout["height"], 200 + 30 * nodes)))
        # Not a tissue map: the page keeps this height rather than growing the plot to its width
        # (scimapFigures.fitAspect; at a full step's width that made a 1,300 px canvas round a small graph).
        layout["meta"] = {**(layout.get("meta") if isinstance(layout.get("meta"), dict) else {}), "smFixedHeight": True}
        # Its legend under the title and the Edges chip, not 6 px out from them.
        layout["margin"] = {**layout["margin"], "l": 12}
    ranked = spec.get("fn") == "rankFeatures" and (spec.get("kwargs") or {}).get("style") not in ONE_GROUP
    if ranked:
        _rank_bars(data, spec)
    elif spec.get("fn") == "rankFeatures":
        one = ((spec.get("resolved") or {}).get("words") or {}).get("feature") or "feature"
        for trace in data:
            if trace.get("name") == "every other feature":
                trace["name"] = f"every other {one}"
    # Cell types by region's bars (pl.volcano kind="bars", one menu state per region) are laid out the same way
    # (BIOLOGIST-R5-12): every region at once.
    region_bars = spec.get("fn") == "volcano" and (spec.get("kwargs") or {}).get("kind") == "bars"
    multiples = (ranked or region_bars) \
        and len([t for t in data if t.get("type") == "bar"]) > 1
    if multiples:
        _small_multiples(data, layout, spec)
        if region_bars:
            # One panel an ROI, each with its own names: the row's width, and the axis says the number only.
            layout["meta"] = {**(layout.get("meta") if isinstance(layout.get("meta"), dict) else {}), "smWide": True}
            for name in [k for k in layout if k.startswith("xaxis")]:
                title = layout[name].get("title")
                text = str(title.get("text") if isinstance(title, dict) else title or "")
                layout[name] = {**layout[name], "title": {"text": text.partition(" (")[0]}}
    elif ranked:
        for name in [k for k in layout if k.startswith("xaxis")]:
            layout[name] = {**layout[name], "title": {"text": _rank_title(spec)}}

    kinds = {t.get("type") for t in data}
    cat_x = any(_strings(t.get("x")) for t in data if t.get("type") in ("heatmap", "bar")) \
        or any(isinstance(t.get("x0"), str) for t in data if t.get("type") == "violin")
    cat_y = any(_strings(t.get("y")) for t in data if t.get("type") in ("heatmap",))
    for name in [k for k in layout if k.startswith("xaxis")]:
        layout[name] = _axis(layout[name], cat_x)
    for name in [k for k in layout if k.startswith("yaxis")]:
        layout[name] = _axis(layout[name], cat_y)

    if spec.get("fn") == "barplot":
        _sample_axes(data, layout, spec)
        _one_bar_a_group(data, spec)
    if spec.get("fn") in PAIR_MATRICES:
        _interaction_words(data, layout, spec)
    elif spec.get("fn") == "domainEnrichment":
        _niche_words(data, layout, spec)
    if spec.get("edge_axis"):
        _edge_axis(data, layout, spec)
    if spec.get("zone_axis"):
        _zone_axis(data, layout, spec)
    if spec.get("patch_axis"):
        _patch_axis(data, layout, spec)
    _none_passes(data)
    _no_roi_words(data, layout)
    if any(t.get("type") == "bar" and t.get("orientation") != "h" for t in data) and "xaxis2" not in layout:
        across = {str(v) for t in data for v in (_decode(t.get("x")) if t.get("x") is not None else ())}
        if len(across) > HALF_BARS:
            layout["meta"] = {**(layout.get("meta") if isinstance(layout.get("meta"), dict) else {}), "smWide": True}
    layout["font"] = {"family": FONT, "size": 11, "color": INK}
    layout["paper_bgcolor"] = "#ffffff"
    layout["plot_bgcolor"] = "#ffffff"
    layout["hoverlabel"] = {"bgcolor": "#ffffff", "bordercolor": EDGE,
                            "font": {"family": FONT, "size": 12, "color": INK}}
    legend = dict(layout.get("legend") or {})
    legend["font"] = {"family": FONT, "size": 11, "color": INK}
    legend["bgcolor"] = "rgba(0,0,0,0)"
    if legend.get("title"):
        given = legend["title"] if isinstance(legend["title"], dict) else {"text": legend["title"]}
        legend["title"] = {**given, "text": _column_words(given.get("text")),
                           "font": {"family": FONT, "size": 11, "color": MUTED}}
    if "heatmap" in kinds and float(legend.get("x") or 0) > 1:
        # A heatmap's key ("not measured", "p >= 0.05") goes above it: placed out to the right, past the colour
        # bar, its long words pushed the margin until the cells drew in a quarter of the plot.
        legend.update(orientation="h", x=0, xanchor="left", y=1.0, yanchor="bottom")
    layout["legend"] = legend
    # SCIMAP Pro's "made with scimap" mark sits at a fixed spot under the plot, where tilted category labels
    # (an image name per bar) ran into it. The page says Powered by SCIMAP Pro once; downloads keep the mark.
    layout["annotations"] = [note for note in layout.get("annotations") or []
                             if "made with scimap" not in str(note.get("text", "")).lower()]
    if "bar" in kinds and not multiples:
        # Short, but never shorter than its legend: 15 kinds in 380 px scrolled the legend and hid the first.
        keyed = sum(1 for t in data if t.get("name") and t.get("showlegend", True) is not False)
        layout["height"] = max(min(layout["height"], 380), min(620, 21 * keyed + 150))  # + tilted labels under it
    # A heatmap is as tall as its rows need, not a fixed box around them.
    if "heatmap" in kinds and kinds <= {"heatmap", "scatter", "scattergl"} and (cat_x or cat_y):
        rows = max((_rows(t) for t in data if t.get("type") == "heatmap"), default=0)
        if rows:
            # Past about 40 rows it grows with them: 50 cluster names in 620 px touched each other.
            layout["height"] = int(max(170, min(620, rows * 30 + 96), min(2400, rows * 14 + 96)))
            columns = max(_length(t.get("x")) for t in data if t.get("type") == "heatmap")
            if rows <= FEW_PAIRS and columns <= FEW_PAIRS and spec.get("fn") in PAIR_MATRICES:
                # A few types: square cells were a stamp in the corner of an empty card. They take the width.
                layout["height"] = max(layout["height"], 260)
                for name in ("xaxis", "yaxis"):
                    layout[name] = {k: v for k, v in (layout.get(name) or {}).items()
                                    if k not in ("scaleanchor", "scaleratio", "constrain", "constraintoward")}
            if rows <= FLAT_ROWS and rows < columns and spec.get("fn") in (*PAIR_MATRICES, "heatmap"):
                layout["height"] += _flat_bar(data, layout)
    if any(note.get("name") == "column group" for note in layout["annotations"]):
        # Room for each group's name over its columns: the tight margin cut the words in half.
        keyed = legend.get("yanchor") == "bottom" and legend.get("yref") != "container" and any(
            t.get("showlegend") for t in data)
        layout["margin"] = {**layout["margin"], "t": max(46 if keyed else 24, float(layout["margin"].get("t") or 0))}
        if keyed:  # the gray's key on a line above the names, not on them
            layout["legend"] = {**legend, "yref": "container", "y": 1, "yanchor": "top"}
    if "heatmap" in kinds and (layout.get("yaxis") or {}).get("scaleanchor") == "x":
        # A square matrix (cell-cell interaction's pairs, a similarity) keeps square cells in a row wider than
        # it needs: plotly stretched the x range across the width, leaving a band of nothing between the row
        # names and the cells. The cells sit against their names instead, and the page puts the colour bar
        # beside them (scimapFigures.hugMatrix).
        layout["xaxis"] = {**(layout.get("xaxis") or {}), "constrain": "domain", "constraintoward": "left"}
        layout["meta"] = {**(layout.get("meta") if isinstance(layout.get("meta"), dict) else {}), "smSquare": True}
    if "scattergl" in kinds or "scatter" in kinds:
        layout["dragmode"] = layout.get("dragmode") or "pan"
        for name in [k for k in layout if k.startswith(("xaxis", "yaxis"))]:
            layout[name].update({"showgrid": False, "zeroline": False})
        # SCIMAP Pro's own size control is gone, so the points are sized for
        # how many there are: small enough that a dense embedding shows its
        # structure, not a blot.
        # A dot plot's sizes are its data (the share expressing) and stay;
        # the page scales every size by the point-size setting itself, so a
        # change of it never redraws (scimapViews.applyPoints).
        points = sum(_length(t.get("x")) for t in data if t.get("type") in ("scattergl", "scatter"))
        size = max(1.5, min(6.0, 800.0 / max(1.0, points) ** 0.5))
        for trace in data:
            marker = trace.get("marker") or {}
            given = marker.get("size")
            if isinstance(given, (list, dict)):
                continue
            # A dot plot's sizes, its size legend's dots included, are data
            # (INTERPRETATION-03): a legend-only trace has x [None].
            # A ranking's median stands out from its images by its size.
            if spec.get("fn") in ("dotplot", "spatiallyVariableFeatures", "rankFeatures") or trace.get("x") == [None]:
                continue
            if trace.get("type") in ("scattergl", "scatter") and trace.get("mode", "markers") == "markers":
                trace["marker"] = {**marker, "size": round(size, 2)}
    for trace in data:
        bar = trace.get("colorbar")
        if isinstance(bar, dict):
            bar.update({"thickness": 10, "outlinewidth": 0, "len": bar["len"] if bar.get("orientation") == "h" else 0.86,
                        "tickfont": {"family": FONT, "size": 10, "color": MUTED}})
            _spread_ticks(bar)
            if isinstance(bar.get("title"), dict):
                bar["title"] = {**bar["title"], "font": {"family": FONT, "size": 11, "color": MUTED}}
                text = str(bar["title"].get("text") or "")
                square = isinstance(layout.get("meta"), dict) and layout["meta"].get("smSquare")
                if square and bar.get("orientation") != "h" and len(text) > 28 and " (" in text and "<br>" not in text:
                    # A few rows' matrix is short: SCIMAP Pro's long colour-bar title ran off its top.
                    bar["title"]["text"] = text.replace(" (", "<br>(", 1)
                elif bar.get("orientation") != "h" and " (" in text and len(text) * 5.6 > layout["height"] - 86 and "<br>" not in text \
                        and ", " not in text:
                    bar["title"]["text"] = text.replace(" (", "<br>(", 1)
                elif bar.get("orientation") != "h" and len(text) * 5.6 > layout["height"] - 86 and ", " in text and "<br>" not in text:
                    # Longer than its bar beside a few rows (Cell polarization, By cell type): on two lines.
                    bar["title"]["text"] = "<br>".join(text.rsplit(", ", 1))
                    if float((layout.get("legend") or {}).get("x") or 0) > 1:
                        # The key stood clear of one line of it, and touched the second.
                        layout["legend"]["x"] = float(layout["legend"]["x"]) + 0.035
        # Gaps only between the cells of a small table of categories, where a
        # cell is large enough to read as one (OWNER-06): with many columns
        # the gaps would cover the data. On a 2-D density they draw a grid
        # over the data, and they make plotly draw every bin as its own
        # rectangle instead of one image.
        if trace.get("type") == "heatmap" and (cat_x or cat_y):
            if _gapped(trace):
                # A significance cut's grey over the colour: a touch wider than the square under it, so the
                # colour's anti-aliased edge does not show around it.
                gap = 0 if trace.get("legendgroup") == "greyed" else 1
                trace["xgap"] = gap
                trace["ygap"] = gap
            else:
                trace.pop("xgap", None)
                trace.pop("ygap", None)
        elif trace.get("type") == "heatmap":
            layout["height"] = min(layout["height"], 460)
            if spec.get("fn") not in ("spatialCooccurrence", "boundary"):  # their map's 0 is a state: too few cells
                trace.pop("xgap", None)
                trace.pop("ygap", None)
                _blank_empty_bins(trace)
            for name in [k for k in layout if k.startswith(("xaxis", "yaxis"))]:
                layout[name].update({"showgrid": False, "zeroline": False})
    if not multiples:
        _natural_axes(data, layout, spec)
    if spec.get("says"):
        data[:], says = _said(data, spec["says"]), _said(layout, spec["says"])
        layout.update(says)
    if spec.get("fn") in ("spatialHotspots", "spatialProximityScore", "spatialAggregate", "roiContrast",
                          "spatialCooccurrence", "boundary") and (spec.get("kwargs") or {}).get("kind") == "samples":
        # Each of them but a contrast of ROIs is set against chance inside each image (`headlines.seen_against`).
        _hot_samples(data, layout, inside=spec.get("fn") != "roiContrast")
    if spec.get("fn") == "spatialAggregate" and (spec.get("kwargs") or {}).get("kind") == "sizes":
        _patch_sizes(data, layout)
    if spec.get("fn") == "violin":
        _violin_rows(data, layout, spec)
        length = re.match(r"Distance \([^)]*\)", str(spec.get("title") or ""))
        for name in [k for k in layout if length and k.startswith("yaxis")]:  # a distance, not a stain's "value"
            layout[name] = {**layout[name], "title": {"text": length.group(0)}}
    if spec.get("fn") == "heatmap":
        _heatmap_words(data, layout, spec)
    if spec.get("fn") == "dotplot":
        _size_key(data, layout, spec)
    if spec.get("fn") == "violin" and (spec.get("kwargs") or {}).get("log"):
        # log1p values on a log axis would be logged twice and lose every zero
        # (PRINCIPLES-03): the page draws them on a linear axis, as the download does.
        for name in [k for k in layout if k.startswith("yaxis")]:
            if layout[name].get("type") == "log":
                layout[name]["type"] = "linear"
    if spec.get("fn") == "spatialDistance" and (spec.get("kwargs") or {}).get("log") \
            and (spec.get("kwargs") or {}).get("kind") in ("heatmap", "images"):
        _log_distance_bar(data)
    if spec.get("fn") == "spatialDistance" and (spec.get("kwargs") or {}).get("log") \
            and (spec.get("kwargs") or {}).get("kind") == "distribution":
        _log_distance_axis(data, layout)
    if spec.get("fn") == "spatialPolarization" and (spec.get("kwargs") or {}).get("kind") == "distance":
        # Above the line toward, below it away.
        layout["shapes"] = [*(layout.get("shapes") or []),
                            {"type": "line", "xref": "paper", "yref": "y", "x0": 0, "x1": 1, "y0": 0, "y1": 0,
                             "layer": "below", "line": {"color": MUTED, "width": 1, "dash": "dot"}}]
    if spec.get("fn") == "spatialDistance" and (spec.get("kwargs") or {}).get("kind") == "distribution" \
            and not (spec.get("kwargs") or {}).get("facetBy"):
        layout["showlegend"] = False  # the axis names each type already
    if spec.get("swatches"):
        # A Similarity of kinds: each kind led by its notebook colour, as on the heatmap (WP35).
        _group_swatches(data, layout, spec["swatches"])
    _named_ticks(data, layout, spec.get("names"))
    if spec.get("compare"):
        comparefigs.restyle(data, layout, spec)
    if spec.get("outcome"):
        outcomefigs.restyle(data, layout, spec)
    if spec.get("fold"):
        foldfigs.restyle(data, layout, spec)
    out = {"data": data, "layout": layout}
    if states:
        out["states"] = states
    return out, thinned


def log_ticks(lo, hi) -> list:
    """Round distances between `lo` and `hi` for a log scale's ticks: 1, 2, 5 times a power of ten; over a
    wide span 1, 3 or only the powers of ten (at most eight ticks); over a narrow one finer (1, 1.5, 2, 3, 5,
    7) when it holds fewer than three, and the two ends when even that is short."""
    import math

    lo, hi = max(0.0, float(lo)), float(hi)
    if not (hi > lo) or not math.isfinite(hi):
        return [round(hi, 3)] if math.isfinite(hi) else []
    # From 0 (a log1p scale's own start), the ticks are 0 and then whole units.
    zero = lo == 0 or (lo < 0.5 and hi >= 2)
    first = 0 if zero and hi >= 2 else math.floor(math.log10(max(lo, hi / 100)))
    last = math.ceil(math.log10(max(hi, 1e-3)))

    def within(steps):
        return ([0.0] if zero and lo == 0 else []) + [t for k in range(first, last + 1) for m in steps
                                                       if lo <= (t := float(f"{m * 10 ** k:.6g}")) <= hi]

    ticks = within((1, 2, 5))
    if len(ticks) > 8:
        ticks = within((1, 3))
        return ticks if len(ticks) <= 8 else within((1,))
    if len(ticks) >= 3:
        return ticks
    finer = within((1, 1.5, 2, 3, 5, 7))
    if len(finer) >= 2:
        return finer
    return sorted({float(f"{lo:.2g}"), float(f"{hi:.2g}")})


def tick_text(value) -> str:
    """A tick in real units, as a person writes it: 5, 50, 1,000, 0.5."""
    return f"{value:,.0f}" if value >= 1 or value == 0 else f"{value:.2g}"


def _log_distance_bar(data) -> None:
    """SCIMAP Pro's log distance matrix holds log1p of each distance, ticked in those logs ("log distance"):
    its colour bar is ticked here at round distances instead, and the hover's value is the distance itself.
    The colours are untouched."""
    import numpy as np

    for trace in data:
        if trace.get("type") != "heatmap":
            continue
        z = np.asarray(_decode(trace.get("z")) if trace.get("z") is not None else [], dtype=float)
        finite = z[np.isfinite(z)] if z.size else z
        lo = trace.get("zmin") if trace.get("zmin") is not None else (float(finite.min()) if finite.size else None)
        hi = trace.get("zmax") if trace.get("zmax") is not None else (float(finite.max()) if finite.size else None)
        if lo is None or hi is None:
            continue
        ticks = log_ticks(np.expm1(lo), np.expm1(hi))
        bar = trace.setdefault("colorbar", {})
        bar.update(tickmode="array", tickvals=[float(np.log1p(t)) for t in ticks], ticktext=[tick_text(t) for t in ticks])
        # The page's CSV of this matrix writes distances, not their log1p (scimapViews.plotted reads this).
        trace["meta"] = {**(trace.get("meta") if isinstance(trace.get("meta"), dict) else {}), "smLog1p": True}
        title = bar.get("title")
        text = title.get("text") if isinstance(title, dict) else title
        if isinstance(text, str) and text.startswith("log "):
            said = text[4:] + ", log scale"
            bar["title"] = {**title, "text": said} if isinstance(title, dict) else {"text": said}
        custom = trace.get("customdata")
        if custom is not None and "customdata[0]" in str(trace.get("hovertemplate") or ""):
            arr = np.asarray(_decode(custom), dtype=float)
            if isinstance(custom, dict) and "bdata" in custom and not custom.get("shape") and z.ndim == 2:
                arr = arr.reshape(z.shape[0], z.shape[1], -1)
            if arr.ndim == 3 and arr.shape[-1] >= 1:
                arr = arr.copy()
                arr[..., 0] = np.expm1(arr[..., 0])
                packed = arr.astype(np.dtype(custom.get("dtype", "f8"))) if isinstance(custom, dict) else arr
                trace["customdata"] = _encode(packed, custom) if isinstance(custom, dict) else arr.tolist()


def _log_distance_axis(data, layout) -> None:
    """SCIMAP Pro's log distance spread is on plotly's log axis, which labels the ticks between powers of ten
    with a bare digit ("2", "5" for 20 and 50): ticked here at round distances, written out in full."""
    import numpy as np

    values = []
    for trace in data:
        if trace.get("type") in ("violin", "box") and trace.get("y") is not None:
            y = np.asarray(_decode(trace["y"]), dtype=float).ravel()
            y = y[np.isfinite(y) & (y > 0)]
            if y.size:
                values.append((float(y.min()), float(y.max())))
    if not values:
        return
    ticks = log_ticks(min(v[0] for v in values), max(v[1] for v in values))
    for name in [k for k in layout if k.startswith("yaxis")]:
        if layout[name].get("type") == "log" and ticks:
            layout[name].update(tickmode="array", tickvals=ticks, ticktext=[tick_text(t) for t in ticks])


#: A heatmap draws gaps between its cells only up to this many rows and columns.
GAP_CELLS = 30


#: A pair matrix of this many rows or fewer has no room beside it for an upright colour bar.
FLAT_ROWS = 5
#: A pair matrix of at most this many rows and columns is not held to square cells.
FEW_PAIRS = 8


def _flat_bar(data, layout) -> int:
    """One From type against every other is one row: its colour bar was a stub with its title cut off. It lies
    over the row's right end instead, the key at the left. The pixels that takes."""
    bars = [t["colorbar"] for t in data if t.get("type") == "heatmap" and isinstance(t.get("colorbar"), dict)
            and t.get("showscale", True) is not False]
    heads = 20 if any(note.get("name") == "column group" for note in layout.get("annotations") or []) else 0  # px
    for bar in bars:
        title = bar.get("title")
        text = str((title.get("text") if isinstance(title, dict) else title) or "").replace("<br>", " ")
        # Held to the figure's top, with the room made for it below: plotly's own margin counted its padding
        # twice, which left a band of nothing and put the axis title on a short matrix's squares.
        bar.update(orientation="h", x=1, xanchor="right", yref="container", yanchor="top", lenmode="pixels",
                   y=1 - 18 / max(100.0, float(layout["height"]) + 40 + heads),  # its title stands over it
                   len=max(260, min(400, 6 * len(text))), ypad=0, xpad=0, title={"text": ""})
        # The title is a note of its own over the bar: plotly set the bar's own title on its colors (2026-12-29).
        layout.setdefault("annotations", []).append(
            {"name": "bar title", "text": text, "xref": "paper", "x": 1, "xanchor": "right", "yref": "paper", "y": 1,
             "yanchor": "bottom", "yshift": 40 + heads, "showarrow": False,
             "font": {"family": FONT, "size": 11, "color": MUTED}})
    if bars:
        layout["legend"] = {**(layout.get("legend") or {}), "orientation": "h", "x": 0, "xanchor": "left",
                            "yref": "container", "y": 1, "yanchor": "top"}
        layout["margin"] = {**(layout.get("margin") or {}), "t": 56 + heads}
    return 40 + heads if bars else 0


def _gapped(trace) -> bool:
    cols = len(_categories(trace.get("x"))) or _cols(trace)
    return _rows(trace) <= GAP_CELLS and cols <= GAP_CELLS


def _cols(trace) -> int:
    z = trace.get("z")
    if isinstance(z, list) and z and isinstance(z[0], list):
        return len(z[0])
    if isinstance(z, dict) and z.get("shape"):
        parts = str(z["shape"]).split(",")
        return int(parts[1]) if len(parts) > 1 else 0
    return 0


def _natural_key(value):
    from plexora.plugins.scimap.server.results import natural

    return natural([value])[0]


#: A heatmap's per-square arrays plotly reads by the square's place on the axes, not by the trace's own order.
_BY_PLACE = ("customdata", "text", "hovertext")


def _hover_in_axis_order(trace, axis, ordered) -> None:
    """A heatmap whose rows (or columns) an axis' `categoryarray` re-sorts: plotly moves `z` with its category,
    but reads `customdata` and `text` by the square's place on the axis, so each hovered square named another's
    cells, p and images (Cell polarization, 2026-12-16: Ly6G toward ly6g-cells said GL7 toward dendritic cells'
    "2 of 4"). Those arrays are put in the axis' order; `z`, `x` and `y` stay as they are."""
    import numpy as np

    given = [str(v) for v in trace.get(axis) or []] if isinstance(trace.get(axis), list) else []
    if len(given) != len(set(given)) or sorted(given) != sorted(ordered) or given == list(ordered):
        return
    place = {v: i for i, v in enumerate(given)}
    order = [place[v] for v in ordered]
    dim = 0 if axis == "y" else 1
    for key in _BY_PLACE:
        values = trace.get(key)
        if values is None or isinstance(values, str):
            continue
        decoded = _decode(values)
        if isinstance(decoded, np.ndarray):
            if decoded.ndim < 2 or decoded.shape[dim] != len(order):
                continue
            moved = np.ascontiguousarray(np.take(decoded, order, axis=dim))
            trace[key] = {**values, "bdata": base64.b64encode(moved.tobytes()).decode("ascii")}
            continue
        rows = list(decoded)
        if dim == 0 and len(rows) == len(order):
            trace[key] = [rows[i] for i in order]
        elif dim == 1 and rows and all(isinstance(r, list) and len(r) == len(order) for r in rows):
            trace[key] = [[r[i] for i in order] for r in rows]


#: A pair's row in Hotspots' Samples, and how far its dots spread in it.
HOT_ROW, HOT_SPREAD = 46, 0.22


def _hot_samples(data, layout, inside=False) -> None:
    """Hotspots' Samples: each patient a small dot, spread within its row so none hides another, the median large with
    its interval, and the adjusted p at the right as Compare groups writes it. `inside`: the rows are set against
    chance inside each image, so no p stands beside them, and the hover names it for what it is against."""
    from plexora.plugins.scimap.server import comparefigs, headlines

    middle = next((t for t in data if t.get("error_x")), None)
    if middle is None:
        return
    rows = [str(v) for v in _decode(middle.get("y"))]
    place = {name: i for i, name in enumerate(rows)}
    for trace in data:
        at = [place.get(str(v), 0) for v in _decode(trace.get("y"))]
        if trace is middle:
            trace["marker"] = {**(trace.get("marker") or {}), "size": 13, "line": {"width": 1.5, "color": "#fff"}}
            trace["error_x"] = {**trace["error_x"], "color": comparefigs.INTERVAL, "thickness": 2.2, "width": 5}
            trace["y"] = at
            trace["text"] = rows
        else:
            trace["marker"] = {**(trace.get("marker") or {}), "size": 7}
            seen = {}
            spread = []
            for v in at:
                k = seen[v] = seen.get(v, 0) + 1
                spread.append(v + HOT_SPREAD * (2 * ((k * 0.618034) % 1) - 1))
            names = [rows[v] for v in at]
            trace["y"], trace["customdata"] = spread, names
        trace["hovertemplate"] = str(trace.get("hovertemplate") or "").replace(
            "%{y}", "%{text}" if trace is middle else "%{customdata}")
    layout["yaxis"] = {**(layout.get("yaxis") or {}), "type": "linear", "tickmode": "array",
                       "tickvals": list(range(len(rows))), "ticktext": [comparefigs.short(r, 40) for r in rows],
                       "range": [len(rows) - 0.5, -0.5], "autorange": False}
    layout["height"] = 86 + HOT_ROW * len(rows)
    found = re.search(r"adjusted p: %\{customdata\[(\d+)\]\}", str(middle.get("hovertemplate")))
    held = middle.get("customdata")
    if inside:
        middle["hovertemplate"] = str(middle.get("hovertemplate") or "").replace(
            "adjusted p:", headlines.chance_p(None, adjusted=True) + ":")
    elif found and isinstance(held, list):
        def number(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
        comparefigs._p_column(layout, [(i, number(row[int(found.group(1))])) for i, row in enumerate(held)])  # noqa: SLF001


def _patch_sizes(data, layout) -> None:
    """Patch sizes of Cell aggregates: a row per cell type as Samples has, a dot per patch spread within it, a line at
    the median, on a log axis read in tens."""
    import statistics

    rows, most = [], 1.0
    for i, trace in enumerate(data):
        sizes = [float(v) for v in _decode(trace.get("y"))]
        rows.append(str(trace.get("name")))
        most = max(most, *sizes)
        names, color = trace.get("text"), (trace.get("marker") or {}).get("color")
        trace.clear()
        trace.update(type="scatter", mode="markers", name=rows[-1], x=sizes, text=names, showlegend=False,
                     y=[i + 1.4 * HOT_SPREAD * (2 * ((k * 0.618034) % 1) - 1) for k in range(1, len(sizes) + 1)],
                     marker={"color": color, "size": 6, "opacity": 0.65},
                     hovertemplate="%{text}<br>%{x:,} cells<extra></extra>")
        middle = statistics.median(sizes)
        layout["shapes"] = [*(layout.get("shapes") or []),
                            {"type": "line", "x0": middle, "x1": middle, "y0": i - 0.36, "y1": i + 0.36,
                             "line": {"color": INK, "width": 2.5}}]
    ticks = [10 ** k for k in range(7) if 10 ** k <= 3 * most]
    layout["xaxis"] = {**(layout.get("yaxis") or {}), "type": "log", "tickvals": ticks, "ticktext": [f"{t:,}" for t in ticks]}
    layout["yaxis"] = {"type": "linear", "tickvals": list(range(len(rows))), "ticktext": rows, "automargin": True,
                       "range": [len(rows) - 0.5, -0.5], "autorange": False, "showgrid": False, "zeroline": False,
                       "tickfont": (layout.get("xaxis") or {}).get("tickfont") or {"size": 11}}
    layout["showlegend"] = False
    layout["height"] = 86 + HOT_ROW * len(rows)


def _natural_axes(data, layout, spec):
    """One order for the groups on every categorical axis and legend
    (PRINCIPLES-12, INTERPRETATION-06): natural (0, 1, 2, ..., 10), first at the
    top or left, as the tissue map's legend and the dot plot list them. A
    clustered heatmap keeps its tree's order; a ranking keeps its rank; the
    features keep the view spec's order (the top of each group, group by group)."""
    from plexora.plugins.scimap.server.results import natural

    fn = spec.get("fn")
    kw = spec.get("kwargs") or {}
    if spec.get("own"):
        return  # drawn by the page in the order it is read (gradientfigs)
    if fn in ("rankFeatures", "compareGroups", "spatialScatterPlot", "umap", "pca", "densityPlot2D", "distPlot",
              "responseAssociation", "survivalAnalysis", "spatialHotspots", "roiContrast") or spec.get("radii") \
            or (fn in ("spatialProximityScore", "spatialAggregate") and kw.get("kind")) \
            or (fn in ("spatialCooccurrence", "boundary") and kw.get("kind") in AREA_KINDS):
        return  # Across radii's key lists the curves as they end, top first
    r = spec.get("resolved") or {}
    features = [str(m) for m in (r.get("markers") or ())]
    heat = [t for t in data if t.get("type") == "heatmap"]
    if heat:
        for axis, clustered in (("y", kw.get("clusterRows")), ("x", kw.get("clusterColumns"))):
            if clustered:
                continue
            values = [str(v) for v in _categories(heat[0].get(axis))]
            if not _strings(values):
                continue
            if fn in PAIR_MATRICES and (kw.get("pairs") or kw.get("topPairs")) and (axis == "y" or kw.get("groupBy")):
                ordered = values  # the pairs most together first, the images group by group: SCIMAP Pro's order
            elif fn == "spatiallyVariableFeatures" and (axis == "y" or kw.get("groupBy")):
                ordered = values  # the most patterned first, the images group by group
            elif fn == "boundary" and axis == "x" and (kw.get("kind") == "edge" or kw.get("groupBy")):
                ordered = values  # from inside out, or the images group by group
            elif features and set(values) <= set(features):
                ordered = [m for m in features if m in set(values)]
            else:
                ordered = natural(values)
            name = axis + "axis"
            ax = layout.setdefault(name, {})
            ax.update({"categoryorder": "array", "categoryarray": ordered})
            if axis == "y":
                ax["autorange"] = "reversed"  # the first group at the top
            for t in heat:
                _hover_in_axis_order(t, axis, ordered)
        return
    for axis in ("x", "y"):
        values = []
        for t in data:
            if t.get("type") not in ("violin", "box", "bar"):
                continue
            given = _categories(t.get(axis))
            # A violin with no x of its own stands at its name on the category axis.
            across = "y" if t.get("orientation") == "h" else "x"
            if not given and t.get(axis) is None and axis == across and t.get("type") in ("violin", "box") \
                    and isinstance(t.get("name"), str):
                # Split into groups side by side, it stands at `x0` and its name is the group.
                given = [t["x0"] if isinstance(t.get("x0"), str) else t["name"]]
            for v in given:
                if isinstance(v, str) and v not in values:
                    values.append(v)
        if len(values) < 2:
            continue
        name = axis + "axis"
        ax = layout.setdefault(name, {})
        if ax.get("tickmode") == "array" and set(ax.get("categoryarray") or ()) == set(values):
            ax.update(tickvals=natural(values), ticktext=[_short_tick(v) for v in natural(values)])
        elif ax.get("tickmode") == "array":
            continue  # positions set by the figure itself
        # A category axis: plotly reads "3", "4", ... "Alpha" as numbers by
        # majority and drops the names (or stacks them) otherwise.
        ax.update({"type": "category", "categoryorder": "array", "categoryarray": natural(values)})
    # The legend lists the series in the same order.
    named = [t for t in data if isinstance(t.get("name"), str) and t.get("showlegend", True) is not False]
    if len(named) > 1 and fn != "dotplot":
        order = natural([t["name"] for t in named])
        # Bars in an order of their own (Order by): the key as they are stacked.
        if fn == "barplot" and kw.get("_sort") and kw.get("orderYAxis"):
            order.sort(key=lambda name: kw["orderYAxis"].index(name) if name in kw["orderYAxis"] else len(order))
        elif fn == "barplot" and layout.get("barmode") in ("stack", "relative"):
            stacked = list(dict.fromkeys(t["name"] for t in named))
            if stacked == sorted(stacked):
                # As text ("1, 10, 11, 2"): stacked in the order a person counts, the rest of the data in place.
                into = iter(sorted(named, key=lambda t: order.index(t["name"])))
                at = {id(t) for t in named}
                data[:] = [next(into) if id(t) in at else t for t in data]
            else:
                order = stacked  # the key reads as the bars are stacked
        for rank, name in enumerate(order):
            for t in named:
                if t["name"] == name:
                    t["legendrank"] = 1000 + rank


def heatmap_labels(spec) -> dict:
    """A heatmap's words, one set for the page and the download (INTERPRETATION-08, INTERPRETATION-R5-17):
    the colour bar (a z-score of the group mean, per marker or per group, or the mean itself), the value in
    the hover, the group column by name and the features' word."""
    r = spec.get("resolved") or {}
    words = r.get("words") or {}
    feature = words.get("feature") or "marker"
    standard = r.get("standard")
    if standard == "marker":
        bar, value = f"z-score of the group mean (each {feature})", "z-score"
    elif standard == "group":
        bar, value = "z-score of the group mean (each group)", "z-score"
    else:
        bar = "Mean " + ("log1p " if r.get("log") or "log1p" in str(r.get("reads") or "") else "") \
            + (words.get("values") or "value")
        value = "mean"
    return {"bar": bar, "value": value, "group": r.get("group") or "Group", "feature": feature,
            "features": words.get("Features") or "Markers"}


def _heatmap_words(data, layout, spec):
    """A heatmap's colour bar, axes and hover in words that say what the colour
    is (INTERPRETATION-08): `heatmap_labels`."""
    said = heatmap_labels(spec)
    bar, value, group, feature = said["bar"], said["value"], said["group"], said["feature"]
    for trace in data:
        if trace.get("type") != "heatmap":
            continue
        cb = trace.get("colorbar")
        if isinstance(cb, dict):
            title = cb.get("title")
            # The break `_flat_bar` ends a title over its bar with is kept.
            end = "<br>" if isinstance(title, dict) and str(title.get("text") or "").endswith("<br>") else ""
            cb["title"] = {**(title if isinstance(title, dict) else {}), "text": bar + end}
        hover = trace.get("hovertemplate")
        if isinstance(hover, str):
            trace["hovertemplate"] = (hover.replace("Categories:", f"{_column_words(group)}:")
                                      .replace("Markers:", f"{feature.capitalize()}:")
                                      .replace("value:", f"{value}:"))
    for name, text in (("yaxis", _column_words(group)), ("xaxis", said["features"])):
        ax = layout.get(name)
        if isinstance(ax, dict):
            ax["title"] = {**(ax.get("title") if isinstance(ax.get("title"), dict) else {}), "text": text}
    _group_swatches(data, layout, ((spec.get("resolved") or {}).get("colors")) or {})


def _group_swatches(data, layout, colors):
    """Each group's label on a heatmap led by a square in the group's colour,
    the one every plot of the notebook gives it (WP35, INTERPRETATION-R5-06)."""
    if not colors:
        return
    for trace in data:
        if trace.get("type") != "heatmap":
            continue
        for key in ("y", "x"):
            values = [str(v) for v in trace.get(key)] if _strings(trace.get(key)) else []
            if values and all(v in colors for v in values):
                axis = layout.setdefault("yaxis" if key == "y" else "xaxis", {})
                axis.update(tickmode="array", tickvals=values,
                            ticktext=[f"<span style='color:{colors[v]}'>■</span> {v}" for v in values])
                return


def _named_ticks(data, layout, names):
    """An axis of a clusters column labels each cluster with its suggested name, muted (tl.nameClusters):
    "0 (T cell (likely))". Only an axis every value of which is a cluster of that column; the values stay the
    ids, so ordering, colours and clicks are untouched. Legends keep the ids (the page's legend says the names)."""
    if not names:
        return
    from plexora.plugins.scimap.server.results import natural

    # Each panel of small multiples has its own order, so its own names; a panel that hides its labels keeps none.
    more = [key[0] + key[5:] for key in layout if re.fullmatch(r"yaxis\d+", key)
            and isinstance(layout[key], dict) and layout[key].get("showticklabels") is not False]
    for letter in ("x", "y", *more):
        values = []
        for trace in data:
            if str(trace.get(letter[0] + "axis") or letter[0]) != letter or not _strings(trace.get(letter[0])):
                continue
            for v in _categories(trace.get(letter[0])):
                if str(v) not in values:
                    values.append(str(v))
        if not values or not all(_cluster_key(v, names) for v in values):
            continue
        if letter == "x" and _named_both(data, names):
            # A matrix of clusters against clusters names its rows only: the same names down the columns,
            # tilted, took the plot's width (Spatial distance's 15 x 15 drew as a stamp in a corner).
            continue
        axis = layout.setdefault(letter[0] + "axis" + letter[1:], {})
        if axis.get("tickmode") == "array" and axis.get("ticktext"):
            ticks = [str(v) for v in axis.get("tickvals") or ()]
            text = [str(t) for t in axis["ticktext"]]
        else:
            ticks = [str(v) for v in (axis.get("categoryarray") or natural(values))]
            text = list(ticks)
        axis.update(tickmode="array", tickvals=ticks,
                    ticktext=[_named_tick(v, t, names) for v, t in zip(ticks, text)])


def _named_both(data, names) -> bool:
    """Whether both axes of the drawing are clusters of the named column."""
    def every(letter):
        values = [str(v) for t in data if str(t.get(letter + "axis") or letter) == letter and _strings(t.get(letter))
                  for v in _categories(t.get(letter))]
        return bool(values) and all(_cluster_key(v, names) for v in values)
    return every("x") and every("y")


def _named_tick(value, text, names):
    key = _cluster_key(value, names)
    if not key or names.get(key) in (None, "", "Unknown"):  # no suggestion: the id alone
        return text
    if key != str(value):
        # "0 (n=4,308)" -> "0 (Immune) n=4,308": the name beside the id, the count after it.
        rest = str(text)[len(key):].strip().strip("()")
        return f"{key} <span style='color:{NAME_INK}'>({names[key]}) {rest}</span>"
    return f"{text} <span style='color:{NAME_INK}'>({names[key]})</span>"


def _cluster_key(value, names):
    """The cluster id a tick stands for: the value itself, or the id before " (n=..." (Cell-cell interaction's
    rows, "0 (n=4,308)"). None when it is not a named cluster."""
    value = str(value)
    if value in names:
        return value
    head = value.split(" (n=", 1)[0]
    return head if head != value and head in names else None


def named_label(text, names):
    """A download's label of a cluster id with its suggested name, or None when it is not one."""
    key = str(text or "").strip()
    return f"{key} ({names[key]})" if names and names.get(key) not in (None, "", "Unknown") else None


def _small_multiples(data, layout, spec):
    """SCIMAP Pro's ranking, one menu state per group, laid out as one small
    panel per group in a grid (OWNER-04): every group's top markers at once,
    in natural group order, each panel titled with its group."""
    import math

    from plexora.plugins.scimap.server.results import natural

    bars = [t for t in data if t.get("type") == "bar"]
    effect = spec.get("fn") != "rankFeatures"  # a signed effect (region bars): 0 drawn, SCIMAP Pro's axis title
    given = ((layout.get("xaxis") or {}).get("title") or {})
    given = given.get("text") if isinstance(given, dict) else given
    order = natural([str(t.get("name")) for t in bars])
    bars.sort(key=lambda t: order.index(str(t.get("name"))))
    data[:] = bars + [t for t in data if t.get("type") != "bar"]
    n = len(bars)
    # Long names (cell types) need room left of every panel in a half-width plot: two columns, set further apart.
    names = spec.get("names") or {}
    longest = max((min(26, len(re.sub(r"<[^>]*>", "", _named_tick(v, str(v), names))))
                   if names else min(18, len(str(v)))
                   for t in bars for v in (_decode(t.get("y")) if t.get("y") is not None else ())), default=0)
    cols = min(2 if longest > 9 else 3, n)
    rows = math.ceil(n / cols)
    per = max(_length(t.get("y")) for t in bars) or 5
    # Each row: its bars, its x ticks below and the next panel's title above.
    row_px = per * 17 + 70
    height = rows * row_px + 24
    # A signed effect's panels have the whole row (smWide): a name takes half the share of it.
    gap_x, gap_y = max(0.16, longest * (0.0095 if effect else 0.017)) if longest > 9 else 0.16, 50.0 / height
    width = (1 - gap_x * (cols - 1)) / cols
    tall = (1 - gap_y * (rows - 1)) / rows
    colors = ((spec.get("resolved") or {}).get("colors")) or {}
    by = (spec.get("kwargs") or {}).get("sortBy") or "score"
    title = (str(given or "") if effect else _rank_title(spec))
    notes = []
    for key in [k for k in layout if k.startswith(("xaxis", "yaxis"))]:
        layout.pop(key)
    for i, trace in enumerate(bars):
        row, col = divmod(i, cols)
        x0 = col * (width + gap_x)
        y1 = 1 - row * (tall + gap_y)
        suffix = "" if i == 0 else str(i + 1)
        # The feature is the tick label already: no second copy written on the bar.
        trace.update(xaxis="x" + suffix, yaxis="y" + suffix, visible=True, showlegend=False,
                     textposition="none")
        if colors.get(str(trace.get("name"))):
            trace["marker"] = {**(trace.get("marker") or {}), "color": colors[str(trace.get("name"))]}
        layout["xaxis" + suffix] = {"domain": [x0, x0 + width], "anchor": "y" + suffix, "showgrid": True,
                                    "zeroline": effect, "zerolinecolor": INK, "nticks": 5 if effect else 3}
        if by == "auroc":
            # AUROC from no difference (0.5) to complete separation (1): every panel on one scale.
            layout["xaxis" + suffix]["range"] = [0.5, 1.0]
        if row == rows - 1 or i + cols >= n:
            # The statistic, named under the bottom panel of each column (UX-R5-18).
            layout["xaxis" + suffix]["title"] = {"text": title, "standoff": 2,
                                                 "font": {"family": FONT, "size": 10, "color": MUTED}}
        names = [str(v) for v in (_decode(trace.get("y")) if trace.get("y") is not None else [])]
        layout["yaxis" + suffix] = {"domain": [max(0.0, y1 - tall), y1], "anchor": "x" + suffix,
                                    "autorange": "reversed", "type": "category",
                                    # Long names end in an ellipsis, the full name on hover (UX-R5-18).
                                    **({"tickmode": "array", "tickvals": names,
                                        "ticktext": [_short(v) for v in names]}
                                       if any(len(v) > 18 for v in names) else {})}
        notes.append({"text": f"<b>{trace.get('name')}</b>", "xref": "paper", "yref": "paper",
                      "x": x0, "y": y1, "xanchor": "left", "yanchor": "bottom", "yshift": 2,
                      "showarrow": False, "font": {"family": FONT, "size": 11, "color": INK}})
    layout["annotations"] = notes
    layout["showlegend"] = False
    layout["margin"] = {**(layout.get("margin") or {}), "t": 22}
    layout["height"] = int(min(2400, height))


def _violin_rows(data, layout, spec) -> None:
    """A violin of several markers: SCIMAP Pro draws one marker at a time behind its own menu, which the
    page drops, so only the first marker ever showed under a title naming three. Every marker is drawn,
    one row each, on the same group axis and one legend (a legend click hides a group in every row)."""
    keys = [str(k) for k in ((spec.get("kwargs") or {}).get("keys") or [])]
    title = (layout.get("yaxis") or {}).get("title")
    if isinstance(title, dict) and title.get("text") == "value" and len(keys) == 1:
        layout["yaxis"]["title"] = title = {**title, "text": _score_words(keys[0])}
    if isinstance(title, dict) and "log1p" in str((spec.get("resolved") or {}).get("reads") or "") \
            and str(title.get("text") or "").endswith("value") and "log1p" not in str(title["text"]):
        # The log layer read as it stands: SCIMAP Pro says "value", the line above the plot says log1p.
        layout["yaxis"]["title"] = {**title, "text": str(title["text"])[:-5] + "log1p value"}
    spread = [t for t in data if t.get("type") in ("violin", "box")]
    if len(keys) < 2 or not spread or len(spread) % len(keys):
        return
    per = len(spread) // len(keys)
    given = ((layout.get("yaxis") or {}).get("title") or {})
    given = given.get("text") if isinstance(given, dict) else given
    unit = str(given or "").split(" \u00b7 ", 1)[-1] or "value"
    base_x, base_y = dict(layout.get("xaxis") or {}), dict(layout.get("yaxis") or {})
    n = len(keys)
    row_px = 220
    height = n * row_px + 40
    gap = 36.0 / height
    tall = (1 - gap * (n - 1)) / n
    for i, key in enumerate(keys):
        suffix = "" if i == 0 else str(i + 1)
        y1 = 1 - i * (tall + gap)
        for trace in spread[i * per:(i + 1) * per]:
            trace.update(xaxis="x" + suffix, yaxis="y" + suffix, visible=True, showlegend=i == 0)
        x = {**base_x, "anchor": "y" + suffix, "domain": [0.0, 1.0]}
        if i:
            x["matches"] = "x"
        if i < n - 1:
            x["showticklabels"] = False
            x.pop("title", None)
        layout["xaxis" + suffix] = x
        title = {**(base_y.get("title") if isinstance(base_y.get("title"), dict) else {}),
                 "text": f"{key} \u00b7 {unit}"}
        layout["yaxis" + suffix] = {**base_y, "anchor": "x" + suffix, "domain": [max(0.0, y1 - tall), y1],
                                    "title": title}
    layout["height"] = int(min(2400, height))
    meta = layout.get("meta") if isinstance(layout.get("meta"), dict) else {}
    layout["meta"] = {**meta, "smFixedHeight": True}


#: The dot plot's size key: a trace of its own, on axes of its own beside the grid.
SIZE_KEY = "size-key"
#: The share of the page's width the size key and the colour bar take, right of the grid.
KEY_WIDTH = 0.13


def _size_key(data, layout, spec) -> None:
    """A dot plot's size legend drawn with the plot's own sizes (BIOLOGIST-R5-05, INTERPRETATION-03): plotly
    bounds a legend symbol to 16 px, so SCIMAP Pro's 25% / 50% / 100% legend dots (12, 16.6, 23 px) read
    about one size while the plotted dots went from 3 to 23 px. The legend-only traces become one trace of
    real dots on axes of their own, right of the grid, under the colour bar; the page's point-size setting
    scales them with the data dots (scimapViews.applyPoints). The x labels are tilted 45 degrees. A gated
    dot plot's key says "above the gate"."""
    gated = bool((spec.get("kwargs") or {}).get("_gate"))
    legend = [t for t in data if t.get("x") == [None] and isinstance((t.get("marker") or {}).get("size"), (int, float))]
    if legend:
        for t in legend:
            data.remove(t)
        sizes = [float(t["marker"]["size"]) for t in legend]
        labels = [str(t.get("name") or "").split(" ")[0] for t in legend]
        word = "above the gate" if gated else " ".join(str(legend[0].get("name") or "").split(" ")[1:]) or "expressing"
        data.append({"type": "scatter", "mode": "markers+text", "meta": SIZE_KEY, "x": [0.0] * len(sizes),
                     "y": list(range(len(sizes))), "text": labels, "textposition": "middle right",
                     "textfont": {"family": FONT, "size": 10, "color": MUTED}, "cliponaxis": False,
                     "marker": {"size": sizes, "color": "#8a8a8a", "line": {"width": 0}},
                     "xaxis": "x99", "yaxis": "y99", "hoverinfo": "skip", "showlegend": False})
        left = 1.0 - KEY_WIDTH
        layout["xaxis99"] = {"domain": [left + 0.01, 1.0], "range": [-0.6, 3.0], "visible": False,
                             "fixedrange": True, "anchor": "y99"}
        layout["yaxis99"] = {"domain": [0.0, 0.4], "range": [len(sizes) - 0.4, -0.9], "visible": False,
                             "fixedrange": True, "anchor": "x99"}
        layout["annotations"] = [*(layout.get("annotations") or []),
                                 {"text": word, "xref": "paper", "yref": "paper", "x": left + 0.01, "y": 0.42,
                                  "xanchor": "left", "yanchor": "bottom", "showarrow": False,
                                  "font": {"family": FONT, "size": 10, "color": MUTED}}]
        for name in [k for k in layout if re.fullmatch(r"xaxis\d*", k) and k != "xaxis99"]:
            layout[name] = {**layout[name], "domain": [0.0, left - 0.03]}
        for trace in data:
            bar = (trace.get("marker") or {}).get("colorbar")
            if isinstance(bar, dict):
                bar.update({"x": left + 0.01, "xanchor": "left", "y": 1.0, "yanchor": "top", "len": 0.5})
        layout["showlegend"] = False
    for name in [k for k in layout if re.fullmatch(r"xaxis\d*", k) and k != "xaxis99"]:
        layout[name] = {**layout[name], "tickangle": -45}


def _rank_title(spec) -> str:
    from plexora.plugins.scimap.server import views

    return views.RANKS.get((spec.get("kwargs") or {}).get("sortBy") or "score", "Score")


def _decode(values):
    """A plotly array as numpy: a plain list, or the base64 typed array plotly 6
    writes (`{dtype, bdata, shape}`)."""
    import base64

    import numpy as np

    if isinstance(values, dict) and "bdata" in values:
        arr = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values.get("dtype", "f8")))
        if values.get("shape"):
            arr = arr.reshape([int(v) for v in str(values["shape"]).split(",")])
        return arr
    return values


def _encode(arr, like):
    import base64

    if isinstance(like, dict) and "bdata" in like:
        out = {"dtype": like.get("dtype", "f8"), "bdata": base64.b64encode(arr.tobytes()).decode()}
        if arr.ndim > 1:
            out["shape"] = ",".join(str(v) for v in arr.shape)
        return out
    return [like[i] for i in arr] if isinstance(arr, list) else arr


def _thin(data) -> str:
    """A violin or box with more than `SPREAD_POINTS` values keeps a fixed
    random sample of them (the same every time): the shape plotly draws from
    them is the same and the figure is a fraction of the size. Returns a note
    naming how many were drawn, or ""."""
    import numpy as np

    largest, kept = 0, 0
    for trace in data:
        if trace.get("type") not in ("violin", "box"):
            continue
        axis = "y" if _length(trace.get("y")) >= _length(trace.get("x")) else "x"
        total = _length(trace.get(axis))
        if total <= SPREAD_POINTS:
            continue
        pick = np.sort(np.random.default_rng(0).choice(total, SPREAD_POINTS, replace=False))
        for name in ("x", "y", "text", "hovertext", "customdata", "ids", "selectedpoints"):
            values = trace.get(name)
            if values is None or isinstance(values, str) or _length(values) != total:
                continue
            arr = _decode(values)
            if isinstance(arr, list):
                trace[name] = [arr[i] for i in pick]
            else:
                trace[name] = _encode(np.ascontiguousarray(arr[pick]), values)
        largest, kept = max(largest, total), SPREAD_POINTS
        trace["points"] = False
    if not kept:
        return ""
    return f"each spread drawn from {kept:,} of up to {largest:,} cells; the download uses every cell"
