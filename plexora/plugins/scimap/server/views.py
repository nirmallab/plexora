"""The views of a step's result: every way the page can draw what one run stored.

A step stores its result once (a column, a table in `uns`); a view is one
`scimappro.pl` call that reads it. Changing the view, or narrowing it to some
images or kinds, calls a different function or the same one with different
arguments -- never the analysis again. So nothing here touches the working
file: the settings are kept on the cell as `views` (display only, they never
mark a result outdated), and each drawn view is cached by run and settings.

One vocabulary of controls serves every tool, so a control means the same thing
on every plot and the sidebar lays them out in one order: View, Data,
Statistic, Order, Style, Export (`SECTIONS`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Callable

from plexora.plugins.scimap.server import outcomefigs, resultpairs, samplefigs, tissueshare

SECTIONS = ("data", "statistic", "order", "style")

#: Most panels one step shows side by side.
MAX_PANELS = 3

#: Points a plotly scatter would send to the page. Tissue maps, UMAPs and PCA
#: are drawn by the page's WebGL scatter from every cell instead (C5); this
#: stays as the cap of the interactive fallback only.
TISSUE_POINTS = 40_000

#: Above this many features a heatmap or dot plot shows the top few of each
#: group, says so on the plot, and offers "Show all" (owner D4).
MANY_FEATURES = 40
TOP_EACH = 5


#: A Python step's columns (pystep.py), as its plots choose among them: any, those of groups, those of numbers.
MADE = ("made_column", "made_group", "made_number")


@dataclass(frozen=True)
class View:
    id: str
    name: str
    hint: str
    icon: str
    #: `scimappro.pl` function, or None for a view the page draws itself.
    fn: str | None
    kw: Callable | None = None
    title: Callable | str = ""
    controls: tuple = ()
    #: The one or two controls that sit in the plot's own bar.
    quick: tuple = ()
    #: Controls the plot itself draws (a pair map's From → To, its layer switches and Linear | Log): set there
    #: only, never repeated in the sidebar (owner, 2026-12-11: no control in two places). What any other plot is of
    #: joins them (`plot_keys`).
    on_plot: tuple = ()
    defaults: dict = field(default_factory=dict)
    #: plot | image (matplotlib only, sent as a picture) | compute (needs a
    #: computation the step did not make) | table | embedding (page-drawn) |
    #: lines (a stored SCIMAP Pro table no `pl` function draws, drawn as lines by figures.py).
    kind: str = "plot"
    #: What a click on a mark means: the role of each axis (see `_roles`).
    axes: dict = field(default_factory=dict)
    #: Extra drill-down entries: `{label, view, set: {opt: axis}}`.
    actions: tuple = ()
    #: Offered only when this holds for the step.
    when: Callable | None = None
    #: A few words on what Compute costs, for compute views.
    cost: str = ""
    #: An Image overlay's own part of the page's scatter spec (`overlay_spec`): `(c, o) -> dict`, merged over
    #: the descriptor every overlay carries. Set by `_overlay`.
    overlay: Callable | None = None


#: SCIMAP Pro's scatter plots: drawn on the page by the one WebGL scatter
#: (scimapEmbed.js) from every cell, downloaded through these functions with
#: the same coordinates, colour, image and point size (C5, A9b).
SCATTER_FNS = ("spatialScatterPlot", "umap", "pca")

#: The colour maps a number colour (a marker, a score) can be drawn with on
#: those scatters: the page's name (static/scimapColormaps.js, the same stops)
#: and the matplotlib name SCIMAP Pro's `cmap` takes for the download. Viridis,
#: the first, is SCIMAP Pro's own default and the page's. A category keeps its
#: own colours: SCIMAP Pro reads `cmap` for numbers only.
CMAPS = {"viridis": "viridis", "magma": "magma", "inferno": "inferno", "plasma": "plasma",
         "cividis": "cividis", "turbo": "turbo", "greys": "Greys", "nearness": "plexora_nearness"}

#: Near to far, for every distance on the tissue (owner, 2026-12-16): red near, blue far, through purple rather than RdBu's
#: white, so a cell at a middle distance stays visible on the light tissue map. Even OKLab steps at one
#: lightness. The page's `nearness` (static/scimapColormaps.js) has the same stops.
NEARNESS_STOPS = ("#b2182b", "#ab233b", "#a42a49", "#9d3055", "#963461", "#90376c", "#893977", "#823a82",
                  "#7b3a8c", "#744190", "#6d4894", "#654d98", "#5c539c", "#5258a0", "#465da4", "#3762a8", "#2166ac")


#: The same on a dark image, where NEARNESS_STOPS sank into the tissue: the red and the blue lighter, still at one
#: lightness. The page's `ScimapColormaps.lit` has the same stops.
NEARNESS_LIT = ("#ff5a5f", "#f66086", "#eb65a6", "#e068c2", "#d56bdb", "#c96ef0", "#bd71ff", "#b174ff", "#a477ff",
                "#987cff", "#8b81ff", "#7f86ff", "#728cff", "#6692ff", "#5c97ff", "#539cff", "#4ea1ff")


def register_cmaps() -> None:
    """Give matplotlib the maps that are Plexora's own (`plexora_nearness`), once, so SCIMAP Pro's `cmap` reads
    them by name in a download as the page draws them."""
    import matplotlib
    from matplotlib.colors import LinearSegmentedColormap

    if "plexora_nearness" not in matplotlib.colormaps:
        # N = 16 * 16 + 1: sampled at i / 16, as the page's stops are read, it gives each stop exactly.
        matplotlib.colormaps.register(LinearSegmentedColormap.from_list("plexora_nearness", list(NEARNESS_STOPS),
                                                                        N=257))


def chosen_cmap(o) -> str | None:
    """The colour map chosen on a scatter (the page's name), or None for the default."""
    name = str(o.get("cmap") or "").lower()
    return name if name in CMAPS else None


@dataclass
class Ctx:
    """What a view needs to know about one step and the working file."""

    tool: str
    label: str | None
    source: str | None
    image: str
    images: list
    markers: list
    columns: dict
    layer: str | None
    log: bool | None
    x: str
    y: str
    layers: list = field(default_factory=list)
    color: str | None = None
    group: str | None = None
    splits: list = field(default_factory=list)
    #: A Python step: each column its script left, `{holds, groups}`, and whether it drew a figure.
    made: dict = field(default_factory=dict)
    drew: bool = False
    #: The kind of data (`lexicon` mode: imaging, st-cell, st-spot, st-bin).
    mode: str | None = None
    #: The coordinates' unit as printed: "µm" or "px".
    unit: str = "px"
    #: Cell types from gates: the run's own call, whose table says what each type is a kind of (related.families).
    call: dict = field(default_factory=dict)
    #: Micrometres per pixel, when the coordinates are pixels of one known size (a distance's Near within is set in
    #: µm then); None otherwise.
    um_per_px: float | None = None
    #: This view's lengths are said in pixels, though their size is known (its Distances in).
    in_px: bool = False
    #: Spatial distance: its Count within, in µm where the pixel size is known (`near_unit`); None without one.
    own_reach: float | None = None
    #: What each matrix holds, from the reader record: `{layer: counts|log|intensity}`.
    matrix: dict = field(default_factory=dict)
    x_logged: bool = False
    #: `{column: {category: colour}}`, and the columns whose colours are carried
    #: over from the column they were named from (PRINCIPLES-11).
    colors: dict = field(default_factory=dict)
    # Clustering's suggested names per column (notebooks._column_names): {column: {cluster: name}}.
    names: dict = field(default_factory=dict)
    inherited: frozenset = frozenset()
    #: The features no view offers or ranks: nuclear stains, control probes still analysed (WP29, WP30).
    hidden: list = field(default_factory=list)
    #: A Spatial distance run with label shuffles: its matrix against chance can be drawn (WP31).
    shuffled: bool = False
    #: A Neighborhood detection run that scored each neighborhood against the tissue (WP32).
    enriched: bool = False
    #: The step's own top feature (Spatially variable genes), which its tissue map opens on (WP32).
    top: str | None = None
    #: The pair a step's pair map opens on: interaction's most enriched (results.interaction_top), distance's closest
    #: against chance (results.distance_top).
    top_pair: tuple | None = None
    #: Cell-cell interaction: every pair, most together first (`results.interaction_ranked`), and the sample
    #: columns its images can stand by.
    ranked: tuple = ()
    image_groups: list = field(default_factory=list)
    #: The one of them its plots stand the images by when none is chosen: a column a step of the notebook compares by
    #: (`tools.images_stood_by`), else none, and each image stands on its own.
    images_by: str = ""
    #: Distance gradients: the kinds of cell the trends were read in (`all` first), whether the steps of distance are
    #: the same in every image, the values read, how far it measured, and what one tested value belongs to.
    within: list = field(default_factory=list)
    stepped: bool = False
    read_layer: str | None = None
    far: float | None = None
    top_within: str | None = None
    #: Cell polarization: whether it tested (else an older step that measured only), whether its neighbors were the
    #: cells that touch (`graphMethod="contact"`), what the markers were tested toward (markers or cell types), the
    #: cell types results were split by, the ROI column, and the feature the top marker points toward most.
    tested: bool = False
    contact: bool = False
    towards: list = field(default_factory=list)
    polar_groups: list = field(default_factory=list)
    #: Cell polarization: `{marker: {cells: [toward, ...]}}`, the pairs the step tested (results._polar_pairs).
    polar_pairs: dict = field(default_factory=dict)
    #: Cell polarization tested, and no pair had cells enough: its plots of pairs have nothing to draw.
    polar_none: bool = False
    polar_roi: str | None = None
    #: The images a polarization result holds: the tissue pieces when the step ran per piece.
    polar_images: list = field(default_factory=list)
    top_toward: str | None = None
    #: The confirmed condition column the images are grouped by, and the sample column naming each image
    #: ("P01"), stored with a Cell composition or a described Compare run (BIOLOGIST-R5-11, WP33).
    by: str | None = None
    name_by: str | None = None
    #: Compare groups added with too few samples: shares side by side, no test (owner D14).
    described: bool = False
    #: A Statistics step: what it compared (composition, expression, measure, result) and the features it tested,
    #: so the views name them and a long list opens on the volcano.
    what: str | None = None
    features: list = field(default_factory=list)
    #: The markers chosen in the step's own settings (Marker expression): what its plots open on.
    asked: list = field(default_factory=list)
    #: The data file, for `opening`.
    path_of: str | None = None
    #: Boundaries around one region: the region, the places a cell type is scored at, and the types scored there
    #: (`results.edge_types`).
    edge_of: str | None = None
    edge_types: list = field(default_factory=list)
    #: The sample column counting the patients a step tested across.
    replicate: str | None = None
    #: Spatially variable genes: whether its views over many images can be drawn, and the ranking with every cell as
    #: it is that a run within the cell types keeps beside it.
    cohort: bool = False
    against: str | None = None
    #: Find markers on counts: the share of a group's cells that carry a gene can be drawn against the others'.
    carried: bool = False
    #: Batch correction: `{metrics: {before, after}, labels}` when SCIMAP Pro kept its measures per batch and per cell
    #: type (batchfigs); None on 0.1.47 and before.
    mixed: dict | None = None
    #: Its images are the pieces of tissue some of them hold (pieces.spatial_key), not the images.
    pieces: bool = False
    #: Cell composition's scale for cells per mm² (`{microns, bin}`), when every image has one (BIOLOGIST-10).
    density: dict | None = None
    #: Cell composition of a Cell types step's named states (`<label>_state`): the label column they refine,
    #: so the states are drawn within each type per image (BIOLOGIST-09).
    state_of: str | None = None
    #: Distance gradients: the structure distances are measured from (one value of the reference column).
    #: Fold change: the reference it divides by.
    reference: str | None = None
    #: Fold change by a sample column: its values in words when they say nothing alone ("Recurred = yes").
    fold_words: dict | None = None
    #: Compare groups, Association and Survival: what one counted value belongs to, in a word ("patient").
    counted: str = "sample"
    #: Mixed model: the column naming the patient each image is nested in.
    nested: str | None = None
    #: Mixed model and Fold change: the working file, read when a plot needs what each dot or square is of.
    path: str | None = None
    #: Cell composition split by another column than the image (its values stand where the images stand), and
    #: what one value is called ("ROI"). None: per image, as before.
    per: str | None = None
    per_noun: str = "group"
    #: Cell composition split by ROIs, neighborhoods or aggregates: the `sp.roiEnrichment` table it ran.
    enrichment: str | None = None
    #: What that table sets each value against: `{reference, measure, regions, kinds, top}` -- another value of the
    #: split (None: the whole image), share or density, the values and cell types it holds, and each value's
    #: strongest type.
    contrast: dict | None = None
    #: Marker expression comparing two values of its Group by column (`sp.roiPseudobulkDE`):
    #: `{label, target, reference, unit}`.
    compared: dict | None = None
    #: Cell-cell interaction's test across images (`tl.summarizeSamples`, run after it on 3 images or more):
    #: `{key, n, unit, min_p, can_reach}`, the uns key `pl.spatialCooccurrence(significance=)` reads.
    significance: dict | None = None
    #: Cell-cell interaction's areas and Boundaries' stretches: the pairs (or types at a place) some image could be read
    #: for, the furthest above chance first, and their share above chance tested across the images.
    area_pairs: list = field(default_factory=list)
    areas_test: dict | None = None
    area_images: list = field(default_factory=list)
    area_image: str | None = None
    #: The column the step told its images apart by: the image column, or the pieces of tissue in them.
    step_image: str | None = None
    #: Hotspots of several at once: the chosen in one name ("CD8 T cell + Macrophage"), and whether the step compared
    #: each pair's hotspots with chance.
    together: str | None = None
    overlap: bool = False
    #: Proximity score: whether all of its types together could be compared with chance, that at several radii, and that comparison's own test across images
    #: (the uns key `pl.spatialProximityScore(kind="radii", significance=)` reads).
    whole: bool = False
    #: How many replicates hold enough of each type for the whole set.
    zone_n: int | None = None
    at_radii: bool = False
    own_radius: float | None = None
    radii_test: str | None = None
    #: Cell aggregates: the step's purity, and how many cell types formed a patch.
    own_purity: float | None = None
    formed: int = 0
    #: Batch correction: the representations before and after (`{before, after}`, obsm keys) and the batch column.
    reps: dict | None = None
    #: Compare groups and Mixed model on a spatial result: `{tool, chance}` (`resultpairs.describe`), the group the
    #: difference is read in, and the pairs as SCIMAP Pro names them.
    pairs: dict | None = None
    pair_keys: list = field(default_factory=list)
    #: Compare groups and Mixed model: the group the differences are read in, when there are two.
    versus: str | None = None
    #: The group they are read against; whether three or more groups went into one test; and whether the By group
    #: heatmap can be shown (three or more groups, not adjusted for a column, a SCIMAP Pro that draws it).
    baseline: str | None = None
    one_test: bool = False
    #: The adjusted p of each test, for the comparison's plots (`results.compare_tests`); None: none may be read.
    tests: dict | None = None
    #: Compares labels drawn by hand: described, so its plots show no p.
    hand: bool = False
    by_group: bool = False
    #: No feature had a value in enough samples of each group: only the samples, and the table, have something to show.
    untested: bool = False
    #: A comparison of three or more groups tested every pair of them, and this SCIMAP Pro draws them.
    pairwise: bool = False
    #: Leaving out one sample at a time: where it is kept and what it did (`results.left_out`).
    left_out: dict | None = None
    #: Survival: its columns, step and tests in words (`_read_survival`).
    outcome: dict | None = None
    #: An image is linked to these cells (a Plexora project the notebook holds): an Image overlay can be shown.
    linked: bool = False
    #: Cell-cell interaction: the neighbors the step scored, `{radius}` or `{knn}` (its own call's).
    graph: dict | None = None
    #: Normalize: whether the counts each cell held are stored, what they were scaled to, and the layer they are in.
    depth: bool = False
    total: float | None = None
    counts_from: str | None = None

    @property
    def length_unit(self) -> str:
        """The unit a view says a length in: µm where the size of a pixel is known, unless it is asked for pixels."""
        return "µm" if self.unit == "µm" or (self.um_per_px and not self.in_px) else self.unit

    @property
    def length_scale(self) -> float:
        """What a stored length is multiplied by to be in `length_unit`."""
        return float(self.um_per_px) if self.unit != "µm" and self.length_unit == "µm" else 1.0

    @property
    def imaging(self) -> bool:
        return not str(self.mode or "").startswith("st-")

    @property
    def many_features(self) -> bool:
        """More features than a heatmap or dot plot can show one by one (D4)."""
        return len(self.markers) > MANY_FEATURES

    @property
    def opening(self) -> list:
        """The features a plot of the values opens on with none chosen: the markers in panel order; of hundreds of
        genes, those with the most counts (the first of the alphabet is mostly zeros)."""
        if len(self.asked) > 1:
            return self.asked
        if self.imaging or not self.many_features or not self.path_of:
            return self.markers
        from plexora.plugins.scimap.server import countfigs

        try:
            return countfigs.top_genes(self.path_of, self.markers, n=MANY_FEATURES) or self.markers[:MANY_FEATURES]
        except OSError:
            return self.markers[:MANY_FEATURES]

    @property
    def many(self) -> bool:
        return len(self.images) > 1

    def left(self, control) -> list:
        """The columns a Python step's script left that `control` (one of `MADE`) chooses among."""
        numbers = {"made_number": True, "made_group": False}.get(control)
        return [k for k, v in self.made.items() if numbers is None or (v["holds"] == "number") is numbers]

    def categories(self, column) -> list:
        return list((self.columns.get(column) or {}).get("categories") or [])

    @property
    def groups(self) -> list:
        return self.categories(self.group)

    @property
    def kinds(self) -> list:
        return self.categories(self.source)

    @property
    def colorable(self) -> list:
        """The columns a map of cells can be colored by: every category but the image's."""
        return [name for name in self.columns if name != self.image]


def _view_markers(work) -> list:
    """The features a view offers and its top-N picker ranks: never a nuclear stain (imaging, whole names:
    DNAAF1 is a gene), never a control probe still analysed as a gene (INTERPRETATION-R5-03)."""
    from plexora.plugins.scimap.server import tools

    controls = set(tools.controls_in_matrix(work))
    return [m for m in work.get("markers") or [] if not tools.is_stain(m, work) and str(m) not in controls]


def _svg_top(work, label):
    """The step's most patterned feature, as its headline names it (INTERPRETATION-R5-15)."""
    from plexora.plugins.scimap.server import results

    try:
        return results.svg_top(work.get("path"), label, work)
    except Exception:  # noqa: BLE001 -- a map with no top gene falls back to the first one
        return None


#: `(path, mtime, key) -> test`: a step's views ask for their context many times per page.
_ACROSS = {}


#: The tools with a plot that stands its images group by group ("Group images by").
BY_IMAGE_GROUPS = ("distance", "interaction", "polarization", "neighborhoods", "boundary", "hotspots", "gradients",
                   "proximity", "svg", "aggregates", "normalize",
                   "composition", "expression")


def _markers_top(work, label):
    """Find markers' first group with a marker, and that marker: what a view of one group or one gene opens on."""
    from plexora.plugins.scimap.server import results

    try:
        return results.markers_top((work or {}).get("path"), label, work)
    except Exception:  # noqa: BLE001 -- the view opens on the first group and feature instead
        return None


def _none_pass(path, key) -> bool:
    """True when the test across images left no pair under `P_CUT`: its matrix greyed out says nothing."""
    from plexora.plugins.scimap.server import results

    try:
        adjusted = [float(p) for p in results._uns_frame(path, key)["pval_adj"]]  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- another test's shape: the plot opens as before
        return False
    known = [p for p in adjusted if p == p]
    return bool(known) and min(known) >= P_CUT


def across_test(eff, work, of=None) -> dict | None:
    """Cell-cell interaction's test across images, as SCIMAP Pro recorded it: the `tl.summarizeSamples` call
    the step ran after `sp.spatialCooccurrence` (3 images or more, each replicate counted once). Its uns key is
    what `pl.spatialCooccurrence(significance=)` reads. None when the step made no such test. `of`: the values another
    of its tests read, such as the share of the tissue where two types meet."""
    import os

    step = next((s for s in (eff or {}).get("after") or () if s.get("key") == "tl.summarizeSamples"
                 and (of is None or (s.get("kwargs") or {}).get("values") == of)), None)
    path = (work or {}).get("path")
    if not step or not step.get("label") or not path:
        return None
    key = str(step["label"])
    try:
        stamp = (str(path), os.stat(path).st_mtime_ns, key)
    except OSError:
        return None
    if stamp in _ACROSS:
        return _ACROSS[stamp]
    from plexora.plugins.scimap.server import lexicon, results

    try:
        params = results._uns_dict(path, f"{key}_params")
    except Exception:  # noqa: BLE001 -- a file that cannot be read has no test to show
        params = {}
    out = None
    if params:
        column = str(params.get("unitOfReplication") or params.get("replicateBy") or "")
        image = (work or {}).get("image_column") or "imageid"
        unit = (lexicon.words((work or {}).get("data_mode")).get("sample") or "image") \
            if not column or column == image else column
        try:
            min_p = float(params.get("minP"))
        except (TypeError, ValueError):
            min_p = None
        out = {"key": key, "n": int(params.get("nReplicates") or 0), "unit": unit,
               "min_p": min_p if min_p is not None and min_p == min_p else None,
               "can_reach": bool(params.get("canReachAlpha")), "none_pass": _none_pass(path, key)}
    if len(_ACROSS) > 64:
        _ACROSS.clear()
    _ACROSS[stamp] = out
    return out


def context(tool_id, eff, work, display=None) -> Ctx:
    label = eff.get("label")
    source = (eff.get("inputs") or {}).get("source")
    image = work.get("image_column") or "imageid"
    columns = {c["name"]: c for c in work.get("columns") or [] if c.get("kind") == "category"}
    raw = work.get("raw", True)
    c = Ctx(tool=tool_id, label=label, source=source, image=image,
            images=[str(i) for i in work.get("images") or []],
            markers=_view_markers(work),
            columns=columns,
            layer="raw" if raw else "X",
            log=False if raw is False and work.get("x_logged") else None,
            # A step that ran on the per-image µm columns (WP29) is drawn and computed on them too.
            x=(eff.get("kwargs") or {}).get("xCoordinate") or work.get("x_column") or "X_centroid",
            y=(eff.get("kwargs") or {}).get("yCoordinate") or work.get("y_column") or "Y_centroid",
            layers=[str(v) for v in (work.get("layers") or (["raw", "X"] if raw else ["X"])) if v not in (None, "None", "")],
            color=(display or {}).get("color"),
            linked=bool((display or {}).get("linked")),
            path_of=str(work["path"]) if work.get("path") else None,
            mode=work.get("data_mode"), unit=unit_of(work), um_per_px=_um_per_px(work),
            matrix=dict(work.get("matrix") or {}), x_logged=bool(work.get("x_logged")),
            colors={name: dict(info.get("colors") or {}) for name, info in columns.items()},
            names={name: dict(info["names"]) for name, info in columns.items() if info.get("names")},
            inherited=frozenset(name for name, info in columns.items() if info.get("colors_from")))
    shown = set(c.markers)
    c.hidden = [str(m) for m in work.get("markers") or [] if m not in shown]
    c.call = dict(eff.get("kwargs") or {}) if tool_id == "celltypes" else {}
    c.shuffled = bool((eff.get("kwargs") or {}).get("nPerms")) if tool_id == "distance" else False
    if tool_id == "distance" and (eff.get("kwargs") or {}).get("within"):
        # The step's Count within, in the unit the view's own distance is set in.
        c.own_reach = float(eff["kwargs"]["within"]) * (c.um_per_px if c.unit != "µm" and c.um_per_px else 1.0)
    if c.shuffled and label and work.get("path"):
        try:
            from plexora.plugins.scimap.server import results

            c.top_pair = results.distance_top(work.get("path"), label)
            c.ranked = results.distance_ranked(work.get("path"), label)
        except Exception:  # noqa: BLE001 -- the pair map falls back to every cell
            c.top_pair, c.ranked = None, ()
        c.significance = across_test(eff, work) if _distance_has("significance") else None
    c.enriched = tool_id == "neighborhoods" and any(
        step.get("key") == "sp.domainEnrichment" for step in eff.get("after") or ())
    if tool_id == "normalize":
        from plexora.plugins.scimap.server import countfigs

        steps = {s.get("key"): s.get("kwargs") or {} for s in eff.get("before") or ()}
        c.depth = "pp.qcMetrics" in steps
        c.total = float((steps.get("pp.normalizeTotal") or {}).get("targetSum") or 10000)
        c.counts_from = (eff.get("inputs") or {}).get("layer")
        if c.depth and work.get("path"):
            # The genes with the most counts open the Genes view, not the first of the alphabet.
            try:
                c.features = countfigs.top_genes(work["path"], c.markers)
            except OSError:
                c.features = []
    if tool_id == "svg":
        from plexora.plugins.scimap.server import install

        c.top = _svg_top(work, label)
        c.cohort = install.variable_across()
        c.significance = across_test(eff, work) if c.cohort else None
        given = eff.get("inputs") or {}
        c.pieces = (eff.get("kwargs") or {}).get("imageId") not in (None, image)
        c.replicate = given.get("replicate") if given.get("replicate") in columns else None
        c.against = given.get("against") if c.cohort else None
    if tool_id == "markers":
        from plexora.plugins.scimap.server import install, tools

        c.top_pair = _markers_top(work, label)
        c.top = c.top_pair[1] if c.top_pair else None
        c.cohort = bool((eff.get("kwargs") or {}).get("imageId")) and install.markers_across()
        c.significance = across_test(eff, work) if c.cohort else None
        # A count is carried or not; an intensity is above zero in every cell.
        c.carried = tools._rna(work) and install.markers_across()  # noqa: SLF001
        given = (eff.get("inputs") or {}).get("replicate")
        c.replicate = given if given in columns else None
    if tool_id == "interaction":
        c.significance = across_test(eff, work)
        k = eff.get("kwargs") or {}
        c.pieces = k.get("imageId") not in (None, image)
        method = k.get("graphMethod", k.get("method"))
        if method == "knn" and k.get("knn"):
            c.graph = {"knn": int(k["knn"])}
        elif k.get("radius"):
            c.graph = {"radius": float(k["radius"])}
        if label and work.get("path"):
            try:
                from plexora.plugins.scimap.server import results

                c.top_pair = results.interaction_top(work.get("path"), label)
                c.ranked = results.interaction_ranked(work.get("path"), label)
            except Exception:  # noqa: BLE001 -- the pair map falls back to every cell type
                c.top_pair, c.ranked = None, ()
    if tool_id in tissueshare.STEPS and label and work.get("path"):
        looked = tissueshare.order(work["path"], label, tool_id)
        c.area_pairs, c.area_images, c.area_image = looked["pairs"], looked["images"], looked["best"]
        if c.area_pairs:
            c.path, c.step_image = str(work["path"]), str((eff.get("kwargs") or {}).get("imageId") or image)
            c.areas_test = across_test(eff, work, f"{label}{tissueshare.STEPS[tool_id]['part']}")
    c.group = label if FAMILY.get(tool_id) in ("groups", "neighborhoods", "nbh_labels") else source
    if tool_id == "umap":
        c.group = c.color
    if tool_id == "svg":  # the cell types a gene's map is set beside
        named = (eff.get("inputs") or {}).get("labels") or (display or {}).get("labels")
        c.group = named if named in columns else None
    inputs, shown = eff.get("inputs") or {}, eff.get("display") or {}
    if tool_id in ("composition", "compare"):
        c.by = inputs.get("by") if inputs.get("by") in columns else None
        c.name_by = inputs.get("name_by") if inputs.get("name_by") in columns else None
    c.described = tool_id == "compare" and bool(shown.get("described"))
    if tool_id in STAT_FAMILIES and not c.described:
        c.what, c.features = _stat_features(tool_id, eff, c)
        c.counted = _counted(eff)
        if tool_id in ("association", "survival") and label and work.get("path"):
            _read_outcome(c, eff, work)
    if tool_id == "compare" and not c.described:
        _read_compared(c, eff, work)
    if tool_id == "hotspots":
        # What a Hotspots run mapped, each written as `<label>_<name>` (hot, cold or none): its map's choices.
        c.features = [str(n) for n in shown.get("names") or []]
        c.what = "expression" if shown.get("what") == "marker" else None
        c.together = str(shown["together"]) if shown.get("together") else None
        c.overlap = bool(shown.get("overlap"))
        c.significance = across_test(eff, work) if c.overlap else None
        if label and work.get("path") and len(c.features) > 1:
            # The map opens on the one the headline names first, not on the first in the list.
            try:
                from plexora.plugins.scimap.server import results

                c.top = results.hotspots_top(work.get("path"), label)
            except Exception:  # noqa: BLE001 -- the map falls back to the first mapped
                c.top = None
    if tool_id == "proximity":
        kwargs = eff.get("kwargs") or {}
        c.features = [str(n) for n in kwargs.get("proximity") or []]
        c.significance = across_test(eff, work) if shown.get("overlap") else None
        if label and work.get("path"):
            from plexora.plugins.scimap.server import results

            held = results.zone_held(work["path"], label, (c.significance or {}).get("key"))
            c.ranked, c.zone_n = tuple(held["images"]), held["n"]
            if shown.get("overlap"):
                # No image with enough of each type: nothing to draw against chance, and the shares open instead.
                c.overlap, c.whole = held["any"], held["whole"]
        c.significance = c.significance if c.overlap else None
        c.at_radii = bool(kwargs.get("radii"))
        c.own_radius = float(kwargs["radius"]) if kwargs.get("radius") else None
        c.radii_test = f"{label}_radii_across" if c.significance else None
    if tool_id == "aggregates" and shown.get("chance") and label and work.get("path"):
        # Its cell types, furthest above chance first: what the views draw, and open on.
        from plexora.plugins.scimap.server import results

        held = results.patches_held(work["path"], label)
        c.features, c.ranked, c.formed = held["scored"], tuple(held["types"]), held["formed"]
        c.top = next(iter(held["scored"]), None)
        c.overlap = bool(held["scored"])
        c.significance = across_test(eff, work) if c.overlap else None
        k = eff.get("kwargs") or {}
        c.own_radius, c.own_purity = float(k.get("radius") or 0) or None, k.get("purity")
        c.at_radii = bool(k.get("purities"))
        c.radii_test = f"{label}_settings_across" if c.significance else None
    if tool_id == "gradients":
        # The markers it measured (the profile's choices, opened on the one the headline names), the structure,
        # and the cell labels the By cell type view groups by.
        c.features = [str(n) for n in shown.get("names") or []]
        c.what = "expression"
        c.reference = shown.get("reference") or (eff.get("kwargs") or {}).get("referenceValue")
        c.group = inputs.get("labels") if inputs.get("labels") in columns else None
        k = eff.get("kwargs") or {}
        c.stepped = k.get("binBy") == "distance"
        c.read_layer = None if k.get("layer") in (None, "X") else str(k["layer"])
        c.far = k.get("maxDistance")
        if label and work.get("path"):
            try:
                from plexora.plugins.scimap.server import gradientfigs, results

                c.within = [gradientfigs.said_cells(g) for g in gradientfigs.kinds(work["path"], label)]
                c.top, c.top_within = results.gradients_top(work["path"], label)
            except Exception:  # noqa: BLE001 -- the profile falls back to the first marker
                c.top = None
            c.significance = across_test(eff, work)
    if tool_id == "polarization":
        # The markers it measured (the marker every view picks among), what they were tested toward, the cell types
        # and ROIs results were split by, and the pair with the largest effect, which the views open on.
        k = eff.get("kwargs") or {}
        c.features = [str(m) for m in shown.get("markers") or k.get("markers") or []]
        c.tested = eff.get("key") == "sp.spatialPolarization"
        c.contact = c.tested and k.get("graphMethod") == "contact"
        if c.tested and label and work.get("path"):
            try:
                from plexora.plugins.scimap.server import results

                got = results.polarization_axes(work.get("path"), label)
            except Exception:  # noqa: BLE001 -- the views fall back to the markers alone
                got = None
            if got:
                c.features = got["markers"] or c.features
                c.towards, c.polar_groups, c.polar_roi = got["towards"], got["groups"], got["roi"]
                c.polar_images = got.get("images") or []
                c.polar_pairs = got.get("pairs") or {}
                c.polar_none = bool(got.get("none"))
                if got["top"]:
                    c.top, c.top_toward = got["top"]
            from plexora.plugins.scimap.server import install

            # The test across images the step ran after it (3 images or more), as Cell-cell interaction's:
            # the averaged heatmaps' Significant only, where the installed SCIMAP Pro can grey by it.
            if install.has_param("pl.spatialPolarization", "significance"):
                c.significance = across_test(eff, work)
        if not c.top and c.features:
            c.top = c.features[0]
        if not c.top_toward and c.towards:
            c.top_toward = next((t for t in c.towards if t != c.top), c.towards[0])
    if tool_id == "boundary":
        # The cell labels each interface's make-up is split by (and coloured as the notebook keeps them).
        c.group = inputs.get("labels") if inputs.get("labels") in columns else None
        focus = (eff.get("kwargs") or {}).get("focus")
        if focus and c.group and label and work.get("path"):
            from plexora.plugins.scimap.server import results

            try:
                c.edge_types = results.edge_types(work["path"], label)
            except Exception:  # noqa: BLE001 -- no table yet: the views of every interface
                c.edge_types = []
        if focus:
            c.edge_of = str(focus)
            c.significance = across_test(eff, work)
            c.replicate = inputs.get("replicate") if inputs.get("replicate") in columns else None
    if tool_id == "batch":
        # The components before and after the correction, each colored by the batch (or by a column chosen).
        c.reps = {"before": shown.get("uncorrected"), "after": shown.get("rep")}
        c.group = inputs.get("by") or image
        c.mixed = {"metrics": shown.get("metrics") or {}, "labels": shown.get("labels")} if shown.get("groups") else None
    if tool_id == "mixed_model":
        # What it modelled (each label's share, or a spatial result's pairs), the patient column, and the feature
        # the images view opens on (the lowest p, as the headline leads).
        k = eff.get("kwargs") or {}
        c.what = "result" if inputs.get("result") else "composition"
        c.features = c.categories(k.get("values")) if c.what == "composition" else []
        c.nested = k.get("nestedIn")
        c.path = work.get("path")
        c.by = k.get("groupBy") if k.get("groupBy") in columns else None
        _read_compared(c, eff, work)
    if tool_id == "function":
        # Any SCIMAP Pro function (functionstep.py): what ran, every column on the cells, and the labels a number
        # it wrote is split by.
        c.function = eff.get("key")
        c.on_cells = {col["name"]: col.get("kind") for col in work.get("columns") or []}
        c.group = c.group or (eff.get("display") or {}).get("group")
    if tool_id == "python":
        # The columns its script left, each with what it holds, and whether it drew (pystep.py).
        there = {col["name"] for col in work.get("columns") or []}  # `columns` holds the groups alone
        c.made = {k: v for k, v in (eff.get("made") or {}).items() if k in there}
        c.drew = bool(eff.get("drew"))
    if tool_id == "fold_change":
        ref = [str(v) for v in (eff.get("kwargs") or {}).get("fromGroup") or ()]
        c.path = work.get("path")
        c.by = (eff.get("kwargs") or {}).get("imageId")
        if c.by and c.by != ((work or {}).get("image_column") or "imageid"):
            from plexora.plugins.scimap.server import headlines

            held = next((col.get("categories") or () for col in work.get("columns") or [] if col["name"] == c.by), ())
            c.fold_words = headlines.fold_words(c.by, held, ref)
            ref = [c.fold_words.get(v, v) for v in ref]
        c.reference = (", ".join(ref[:2]) + (f" and {len(ref) - 2} more" if len(ref) > 2 else "")) if ref else None
    c.density =shown.get("density") if tool_id == "composition" else None
    if c.density:
        from plexora.plugins.scimap.server import install

        # No "Cells per mm²" view on a SCIMAP Pro without tl.cellDensity.
        c.density = c.density if install.supports("cell_density") else None
    if tool_id == "composition" and source and str(source).endswith("_state") and str(source)[:-6] in columns:
        c.state_of = str(source)[:-6]
    if tool_id == "composition" and inputs.get("split") in columns:
        c.per = inputs["split"]
        c.per_noun = str(shown.get("split_noun") or "group")
        c.enrichment = label if eff.get("key") == "sp.roiEnrichment" else None
        if c.enrichment and work.get("path"):
            from plexora.plugins.scimap.server import results

            k = eff.get("kwargs") or {}
            c.significance = across_test(eff, work)
            c.replicate = inputs.get("replicate") if inputs.get("replicate") in columns else None
            held = results.region_contrast(work["path"], label, (c.significance or {}).get("key"))
            if held:
                c.contrast = {**held, "reference": k.get("reference"), "measure": k.get("measure") or "share"}
                c.features = held["kinds"]
    if tool_id == "expression" and eff.get("key") == "sp.roiPseudobulkDE" and label:
        k = eff.get("kwargs") or {}
        c.compared = {"label": label, "target": k.get("target"), "reference": k.get("reference"),
                      "unit": k.get("replicateBy") or image}
        c.replicate = k.get("replicateBy") if k.get("replicateBy") in columns else None
        if work.get("path"):
            from plexora.plugins.scimap.server import results

            held = results.expression_contrast(work["path"], label, k.get("cellType"))
            c.features, c.within, c.top, c.top_within = held["markers"], held["within"], held["top"], held["top_within"]
    if tool_id == "expression":
        chosen = {str(m) for m in (eff.get("kwargs") or {}).get("markers") or (display or {}).get("markers") or ()}
        c.asked = [m for m in c.markers if m in chosen]
    if tool_id == "expression" and not c.compared and not c.within:
        c.within = [WITHIN_ALL, *c.groups]
    own = {label, source, image}
    if tool_id in BY_IMAGE_GROUPS:
        # The sample table's columns, one value per image (tools.image_groups).
        c.image_groups = [name for name in (display or {}).get("image_groups") or () if name in columns
                          and name not in own and 1 < len(c.categories(name)) <= IMAGE_GROUPS_MAX]
        if tool_id == "interaction":
            from plexora.plugins.scimap.server import install

            if not install.has_param("pl.spatialCooccurrence", "groupBy"):
                c.image_groups = []  # a SCIMAP Pro that draws the images in name order only
        c.images_by = by if (by := (display or {}).get("images_by")) in c.image_groups else ""
    if shown.get("splits") is not None:
        # The sample table's own columns, stored with the run, the confirmed condition first: never a QC
        # column or a column the sample table does not hold (PRINCIPLES-08, BEGINNER-R5-06).
        c.splits = [name for name in shown["splits"] if name in columns and name not in own]
    else:
        # A run made before WP33: a few values, more than one, not a step's own output, not a quality flag.
        n_images = max(2, len(c.images))
        c.splits = [name for name, info in columns.items()
                    if name not in own and 1 < int(info.get("n") or 0) <= n_images and not _FLAG.search(name)]
    if c.by and c.by not in c.splits:
        c.splits = [c.by] + c.splits
    return c


#: The Statistics steps whose views read what they compared.
STAT_FAMILIES = frozenset({"compare", "association", "survival"})
#: More features than this and Compare groups opens on the volcano: a forest of every marker is unreadable.
MANY_TESTS = 25


def _counted(eff) -> str:
    """What each value of a test across samples belongs to, in a word: "patient" when Count each is the patient
    column; "sample" for the image column, and for a column whose name is no word."""
    from plexora.plugins.scimap.server import headlines

    word = headlines._replicate_word((eff.get("kwargs") or {}).get("replicateBy"), "sample")[0]  # noqa: SLF001
    return "sample" if word.startswith("value of ") else word


def _read_compared(c, eff, work) -> None:
    """What a comparison's views open on and say: its features in the headline's order (the Feature picker), the
    first of them, the one group its differences are read in when there are two, and a spatial result's pairs with
    their names in words."""
    from plexora.plugins.scimap.server import headlines, results

    shown, k = eff.get("display") or {}, eff.get("kwargs") or {}
    ref, order = str(k.get("reference") or ""), []
    if work.get("path") and c.label:
        # Labels drawn by hand are described, never tested: no p on their plots, as in their table.
        c.hand = bool(work.get("_hand"))
        c.tests = None if c.hand else results.compare_tests(work["path"], c.label)
        c.untested = c.tool == "compare" and bool(c.tests) and not any(
            p is not None for by in c.tests["rows"].values() for p in by.values())
        try:
            if c.tool == "mixed_model":
                order = results.mixed_order(work["path"], c.label)
            else:
                order, baseline, c.one_test = results.compare_order(
                    work["path"], c.label, by_p=headlines.ranked_by(
                        ((eff.get("display") or {}).get("result") or {}) or {"tool": None}) if c.what == "result" else False)
                ref = ref or str(baseline or "")
        except Exception:  # noqa: BLE001 -- the names in their own order, SCIMAP Pro's own pick
            order = []
    c.top = order[0] if order else None
    c.paired_in = shown.get("within") if c.tool == "compare" and "::" in str(k.get("replicateBy") or "") else None
    if c.paired_in:
        c.path, c.counted = work.get("path"), headlines._replicate_word(c.paired_in, "image")[0].removeprefix("value of ")  # noqa: SLF001
    groups = [str(g) for g in shown.get("groups") or {}]
    others = [g for g in groups if g != ref]
    if ref in groups:
        said = headlines.group_words({"groupBy": k.get("groupBy"), "groups": groups})
        c.baseline = said.get(ref, ref)
        c.versus = said.get(others[0], others[0]) if len(others) == 1 else None
        if c.tool == "compare" and len(others) > 1 and not k.get("strataBy"):
            from plexora.plugins.scimap.server import install

            c.by_group = install.has_kind("pl.compareGroups", "groups")
    if c.tool == "compare" and work.get("path") and c.label:
        from plexora.plugins.scimap.server import install

        c.pairwise = bool(k.get("pairwise")) and install.has_kind("pl.compareGroups", "pairs") \
            and bool(results.compare_pairs(work["path"], c.label))
        named = shown.get("leave_one_out")
        done = results.left_out(work["path"], named) if named else None
        if done:
            word = headlines._replicate_word(done["unit"], headlines._words(work).get("sample") or "image")[0]  # noqa: SLF001
            c.left_out = {**done, "label": named, "unit": word.removeprefix("value of ")}
    if c.what == "result":
        c.pairs = {**(shown.get("result") or {}), "group": c.versus}
        c.pair_keys = order
        c.features = [resultpairs.name(key, c.pairs) for key in order]
    elif order:
        c.features = order


def _read_outcome(c, eff, work) -> None:
    """What an Association or Survival step's views open on: its features in the headline's order (the Feature
    picker), the first of them, and a spatial result's pairs with their names in words."""
    from plexora.plugins.scimap.server import headlines, results

    try:
        order = results.stat_order(work["path"], c.label)
    except Exception:  # noqa: BLE001 -- the names in their own order, the first of them shown
        order = []
    c.top = order[0] if order else None
    if c.what == "result":
        c.pairs = {**((eff.get("display") or {}).get("result") or {}), "group": None}
        c.pair_keys = order
        c.features = [resultpairs.name(key, c.pairs) for key in order]
    elif order:
        c.features = order
    if c.tool == "association":
        c.hand = bool(work.get("_hand"))
        c.tests = None if c.hand else results.outcome_tests(work["path"], c.label)
        c.outcome = outcomefigs.separation(c, list((eff.get("display") or {}).get("groups") or {}), headlines._PAIR_MORE.get(  # noqa: SLF001
            (c.pairs or {}).get("tool"), "higher"))
    if c.tool == "survival":
        _read_survival(c, eff, work)


def _read_survival(c, eff, work) -> None:
    """The words and the p of a Survival step's plots (`outcomefigs`): the time and event columns, what a hazard
    ratio is per and adjusted for, and each test's p, the curves' from their own run."""
    from plexora.plugins.scimap.server import results

    inputs, k = eff.get("inputs") or {}, eff.get("kwargs") or {}
    c.hand = bool(work.get("_hand"))
    curves = str((eff.get("display") or {}).get("curves") or f"{c.label}_km")
    c.outcome = {"time": inputs.get("time") or k.get("time"), "event": inputs.get("event") or k.get("event"),
                 "per": outcomefigs.per_words(k, c.what), "adjusted": (eff.get("display") or {}).get("adjust") or [], "curves": curves,
                 "tests": results.survival_tests(work["path"], c.label),
                 "curve_tests": results.survival_tests(work["path"], curves)}
    if c.what == "group":
        c.group = inputs.get("group")


_WHAT = {"proportion": "composition", "expression": "expression", "score": "measure", "result": "result"}


def _stat_features(tool_id, eff, c) -> tuple:
    """`(what, features)` of a Statistics run: what it compared, and the names its result rows carry (each label
    of a composition, each marker, the measure). A spatial result's pairs are not known before it is read."""
    k = eff.get("kwargs") or {}
    inputs = eff.get("inputs") or {}
    if tool_id == "compare":
        what = _WHAT.get(str(k.get("what") or "proportion"), "composition")
        values = k.get("values")
    else:
        what = str((eff.get("display") or {}).get("what") or ("measure" if inputs.get("measure") else "composition"))
        values = k.get("features") if tool_id == "association" else k.get("feature")
    if what == "group":
        return what, [str(values)]
    if what == "composition":
        return what, c.categories(values) if isinstance(values, str) else []
    if what in ("expression", "measure"):
        return what, [str(v) for v in values] if isinstance(values, list) else ([str(values)] if values else [])
    return what, []


#: Columns a quality step writes (Check quality's `spatialOutlier_*`): never a grouping.
_FLAG = re.compile(r"^spatialOutlier|_qc(_|$)|outlier|_flag", re.I)


def unit_of(work) -> str:
    """The coordinates' unit as a view prints it: the data facts' unit, else the working record's."""
    work = work or {}
    unit = work.get("coordinate_unit") or work.get("coordinates")
    converted = bool((work.get("spatial_scale") or {}).get("convert"))  # per-image µm (WP29)
    return "µm" if unit == "um" or converted else "px"


def _um_per_px(work) -> float | None:
    """Micrometres per pixel when the coordinates are pixels of one known size, read with the data or set on its images
    since (`embedding.scale_of`), else None."""
    from plexora.plugins.scimap.server import embedding

    v = embedding.scale_of(work)["microns_per_unit"]
    return v if v and v > 0 and v == v else None


#: A distance pair's density counts the From cells whose nearest To is this close (owner, 2026-12-22), in µm; in
#: pixels when their size is not known.
NEAR_DEFAULT = 20.0


def shown_in(c, o):
    """`c` as one view reads it: its lengths in µm where the size of a pixel is known, or in pixels when the view's
    Distances in says so (`Ctx.length_unit`, `Ctx.length_scale`). What a setting is typed in (Near within, Within)
    does not change with it."""
    if (o or {}).get("length_unit") != "px" or c.in_px:
        return c
    import copy

    out = copy.copy(c)
    out.in_px = True
    return out


def _microns(c) -> float | None:
    """`micronsPerUnit` of a SCIMAP Pro plot, for the view's unit: None keeps the stored one."""
    return c.length_scale if c.length_scale != 1.0 else None


#: The views whose axis, color or title is a length, by the tool; every tissue map has a scale bar, and Spatial
#: distance and Compare groups are asked in `shows_length`.
LENGTH_VIEWS = {("interaction", "radii"), ("interaction", "areas_map"), ("boundary", "areas_map"), ("boundary", "depth"),
                ("aggregates", "settings"), ("proximity", "byradius"), ("polarization", "profile"), ("gradients", "profile"),
                ("gradients", "mix"), ("gradients", "bytype")}


def shows_length(view, c) -> bool:
    """Whether a view shows a distance or a position that can be read in µm or in pixels: Distances in is on it."""
    if c.unit != "px" or not c.um_per_px:
        return False
    if view.fn == "spatialScatterPlot":
        return True
    if view.id == "areas_map":
        from plexora.plugins.scimap.server import install

        return install.has_param(f"pl.{view.fn}", "micronsPerUnit")
    if view.fn == "spatialDistance":
        # A ratio against chance has no unit, but its By image shows the distance too.
        return view.id != "chance" and _distance_has("micronsPerUnit")
    if view.fn in ("compareGroups", "volcano", "leaveOneOut"):
        return bool(c.pairs) and c.pairs.get("tool") == "distance" and not c.pairs.get("chance") \
            and not resultpairs.value(c.pairs)
    return (FAMILY.get(c.tool, c.tool), view.id) in LENGTH_VIEWS


def near_unit(c) -> str:
    """The unit a distance's Near within is set in: µm when the distances can be read in µm, else the pixels'."""
    return "µm" if c.unit == "µm" or c.um_per_px else c.unit


# -- the one reading every panel shares (proposal A8) ---------------------------


def _needs_log(c: Ctx, layer) -> bool:
    """Whether a layer's values still need log1p before a mean is read: what the
    reader recorded first, then the layer's own name, then the working record."""
    kind = c.matrix.get(layer)
    if kind == "log" or layer == "log":
        return False
    if layer in ("scaled", "gated"):
        return False  # centred or rescaled: log1p of these is meaningless
    if kind in ("counts", "intensity") or layer in ("raw", "normalized"):
        return True
    if layer == "X":
        return not c.x_logged
    return False


def default_reading(c: Ctx) -> tuple:
    """`(layer, log)` every expression view of a step reads unless one is chosen:
    a logged layer when the file has one, else the main matrix when it is
    logged, else the raw values logged on the fly (PRINCIPLES-13)."""
    if "log" in c.layers:
        return "log", False
    if "X" in c.layers and not _needs_log(c, "X"):
        return "X", False
    if "raw" in c.layers:
        return "raw", True
    return "X", _needs_log(c, "X")


def reads_text(c: Ctx, layer, log) -> str:
    """The values a plot reads, in words, printed beside it."""
    from plexora.plugins.scimap.server import lexicon

    values = lexicon.words(c.mode)["values"]
    named = {"raw": f"raw {values}", "X": "the main matrix", "log": "the log layer (log1p values)",
             "normalized": "the normalized layer", "scaled": "the scaled layer",
             "gated": "values rescaled to the gates"}.get(layer, f"the {layer} layer")
    if log:
        return f"log1p of {named}"
    if layer == "X" and not _needs_log(c, "X"):
        return "the main matrix (log1p values)"
    return named


def resolve(c: Ctx, o) -> dict:
    """One view spec for the markers, layer, group order, colours and labels a
    step's panels read, so a heatmap, a dot plot, a violin and their downloads
    agree (proposal A8; PRINCIPLES-12/13, D4).

    `markers` is the list drawn; with more than `MANY_FEATURES` and none chosen,
    `top` asks for the top `n` of each group instead (figures picks them from
    SCIMAP Pro's group means, the same for the page and the download)."""
    from plexora.plugins.scimap.server.results import natural

    layer, log = default_reading(c)
    chosen_layer = o.get("layer")
    if chosen_layer in c.layers and chosen_layer != layer:
        layer, log = chosen_layer, _needs_log(c, chosen_layer)
    if o.get("log") is not None:
        log = bool(o.get("log"))
    picked = [m for m in (_clean(o, "markers") or ([] if o.get("all") else c.asked)) if m in c.markers]
    markers = picked or list(c.markers)
    top = None
    if not picked and not o.get("all") and c.many_features and c.group:
        top = {"n": max(1, int(o.get("top") or TOP_EACH)), "of": len(c.markers)}
    return {
        "markers": markers, "layer": layer, "log": bool(log), "top": top,
        "group": c.group, "order": natural(c.groups),
        "colors": _custom_colors(c, c.group),
        "reads": reads_text(c, layer, log),
        "unit": c.unit, "imaging": c.imaging,
    }


def _custom_colors(c: Ctx, column) -> dict | None:
    """A label column's colours as the notebook keeps them (WP35,
    INTERPRETATION-R5-06; carried over from the column it was named from,
    PRINCIPLES-11), passed to every `pl.*` call that colours by it: a category
    is one colour in every step and download, whichever categories a figure
    shows. None for a column that is not a label column."""
    return dict(c.colors[column]) if isinstance(column, str) and c.colors.get(column) else None


# -- controls ---------------------------------------------------------------


def _seg(*pairs):
    return [{"value": v, "label": t} for v, t in pairs]


def controls(c: Ctx) -> dict:
    """Every control, resolved for this step: its label, section, type and
    choices. A view lists the ones it uses."""
    group_noun = {"groups": "groups", "markers": "groups", "neighborhoods": "neighborhoods", "nbh_labels": "neighborhoods",
                  "embedding": "groups"}.get(FAMILY.get(c.tool), "kinds")
    return {
        "images": {"label": "Images", "section": "data", "type": "multi", "choices": c.images, "noun": "images"},
        "image": {"label": "Image", "section": "data", "type": "one", "choices": c.images},
        # A Python step (pystep.py): which of the columns its script left.
        **{k: {"label": "Column", "section": "data", "type": "one", "choices": c.left(k)} for k in MADE},
        "groups": {"label": group_noun.capitalize() if group_noun != "kinds" else "Cell kinds",
                   "section": "data", "type": "multi", "choices": c.groups, "noun": group_noun},
        "from": {"label": "From", "section": "data", "type": "multi", "choices": c.kinds, "noun": "kinds"},
        "to": {"label": "To", "section": "data", "type": "multi", "choices": c.kinds, "noun": "kinds"},
        "target": {"label": "Distance to", "section": "data", "type": "one", "choices": c.kinds},
        # A pair on the tissue (Cell-cell interaction, Spatial distance): one type on each side, or every type.
        "pair_from": {"label": "From", "section": "data", "type": "one", "choices": [ALL_KINDS] + c.kinds,
                      "labels": {ALL_KINDS: "Every cell type"},
                      "note": "The cells measured from." if c.tool == "distance" else "The cells looked at."},
        "pair_to": {"label": "To", "section": "data", "type": "one", "choices": [ALL_KINDS] + c.kinds,
                    "labels": {ALL_KINDS: "Every cell type"},
                    "note": "The type measured to. Every cell type: each cell colored by the type nearest to it."
                    if c.tool == "distance" else "Their neighbors."},
        # Where two types meet, or a type gathers along an edge: one of them, the furthest above chance first.
        "area_pair": {"label": "Cell type" if c.tool == "boundary" else "Pair", "section": "data",
                      # Two types: A and B each open their own list (scimapViews.sidePicker), not one of every pair.
                      "type": "one" if c.tool == "boundary" else "pair", "separator": resultpairs.SEPARATOR,
                      "choices": c.area_pairs, "labels": {k: _area_said(c, k) for k in c.area_pairs}},
        "area_squares": {"label": "Squares", "section": "style", "type": "toggle",
                         "note": "Each square by how often its cells are neighbors, against chance."
                         if c.tool == "interaction" else "Each stretch of the edge by how many of the type stand there, "
                         "against chance."},
        "area_only": {"label": "Only cells near each other" if c.tool == "interaction" else "Only where they gather",
                      "section": "style", "type": "toggle",
                      "note": "Every other cell in gray." if c.tool == "interaction"
                      else "The rest of the tissue in gray."},
        "markers": {"label": "{Features}", "section": "data", "type": "multi", "choices": c.markers, "noun": "{features}"},
        # Spatially variable genes: which genes stand in a view, and a map of one beside the cell types.
        "gene_count": {"label": "{Features} shown", "section": "data", "type": "range", "min": 5, "max": 60, "step": 5,
                       "unit": ""},
        "gene_rank": {"label": "First", "section": "order", "type": "segment",
                      **({"choices": _seg(("typical", "Highest AUROC"), ("varied", "Varies most")),
                          "note": "Varies most: the {features} that mark the group in some {sample}s and not in "
                                  "others."} if c.tool == "markers" else
                         {"choices": _seg(("typical", "Most patterned"), ("varied", "Varies most")),
                          "note": "Varies most: the {features} patterned in some {sample}s and not in others."})},
        # Find markers' views of one group.
        "marker_group": {"label": "Group", "section": "data", "type": "one", "choices": c.groups,
                         "labels": {g: f"{g} · {n}" for g, n in (c.names.get(c.group) or {}).items()
                                    if g in c.groups}},
        "only_genes": {"label": "{Features}", "section": "data", "type": "multi", "choices": c.markers,
                       "noun": "{features}", "defaulted": True},
        "gene_color": {"label": "Color", "section": "data", "type": "segment",
                       **({"choices": _seg(("types", "Groups"), ("gene", "{Feature}"))} if c.tool == "markers" else
                          {"choices": _seg(("gene", "{Feature}"), ("types", "Cell types")),
                           "note": "The same shapes in both: the {feature} may only follow its cell type."})},
        # Boundaries around one region: where, and which cell types.
        "edge_place": {"label": "Where", "section": "data", "type": "segment",
                       "choices": _seg(("inside", "Inside"), ("inner edge", "Inner"), ("outer edge", "Outer")),
                       "note": "Inside: against the whole image. Inner edge: against all of the inside. Outer edge: "
                               "against everything outside."},
        "edge_types": {"label": "Cell types", "section": "data", "type": "multi", "choices": c.edge_types,
                       "noun": "cell types", "defaulted": True},
        "edge_color": {"label": "Color", "section": "style", "type": "segment",
                       "choices": _seg(("place", "Place"), ("types", "Cell types"))},
        # Related clusters (`RELATED`): the markers its matrix shows, none chosen meaning the default set, and what
        # the tree is built from.
        "related_markers": {"label": "{Features}", "section": "data", "type": "multi", "choices": c.markers,
                            "noun": "{features}", "defaulted": True,
                            "note": "Default: every {feature} (Show: All), or each cluster's top {feature} against the "
                                    "rest, then the second {features} they share (Show: Differing)."},
        # Related clusters' and neighborhoods' Show (owner, 2026-12-22): on the plot, beside Cut the tree into.
        "related_pick": {"label": "Show", "section": "data", "type": "segment",
                         "choices": _seg(("all", "All"), ("differing", "Differing")),
                         "note": "All: every one. Differing: those that set the groups apart."},
        # Related neighborhoods (`RELATED_NEIGHBORHOODS`, owner 2026-12-16): compared by cell-type make-up or by
        # marker means; the cell types its matrix shows when by make-up.
        "compare_by": {"label": "Compare by", "section": "data", "type": "segment",
                       "choices": _seg(("kinds", "Cell types"), ("markers", "{Features}")),
                       "note": "Cell types: each neighborhood's share of each cell type, what neighborhoods are "
                               "found from. {Features}: each neighborhood's mean of each {feature}."},
        "related_kinds": {"label": "Cell types", "section": "data", "type": "multi", "choices": c.kinds,
                          "noun": "cell types", "defaulted": True,
                          "note": "Compare by Cell types only. Default: every cell type (Show: All), or each "
                                  "neighborhood's leading cell type against the rest, then the second ones they "
                                  "share (Show: Differing)."},
        "tree_from": {"label": "Tree from", "section": "data", "type": "segment",
                      "choices": _seg(("default", "Default"), ("shown", "Shown"))
                      if c.tool == "neighborhoods" else
                      _seg(("default", "Default markers"), ("shown", "Markers shown")),
                      "note": "Default: the neighborhoods do not move while you choose what to look at. Shown: the "
                              "tree is rebuilt from the columns shown." if c.tool == "neighborhoods" else
                              "Default markers: the groups do not move while you add markers to look at. Markers "
                              "shown: the tree is rebuilt from them, so adding one can move clusters apart."},
        "markerA": {"label": "{Feature}", "section": "data", "type": "one", "choices": c.markers},
        "markerB": {"label": "Against", "section": "data", "type": "one", "choices": c.markers},
        "split": {"label": "Split by", "section": "data", "type": "one",
                  "choices": [""] + ([c.image] if c.many else []) + c.splits, "labels": {"": "Nothing"}},
        "groupby": {"label": "Group by", "section": "data", "type": "one", "choices": c.splits},
        # Cell-cell interaction over many images and types: the images by a sample column, and how many pairs.
        "image_group": {"label": "Group {sample}s by", "section": "data", "type": "one",
                        "choices": [""] + c.image_groups, "labels": {"": "Nothing"}},
        "depth_order": {"label": "{Sample}s in order of", "section": "order", "type": "segment",
                        "choices": _seg(("name", "Name"), ("counts", "Counts"))},
        "pair_count": {"label": "Show at most", "section": "data", "type": "range", "min": 2, "max": 60, "step": 1,
                       "unit": "", "note": "By image: the ones with the most hot cells. Shared hotspots and Samples: "
                                           "the ones furthest above chance."} if c.tool == "hotspots" else {
                       "label": "Show at most", "section": "data", "type": "range", "min": 2, "max": 60, "step": 1,
                       "unit": "", "note": "All of them together, then the pairs furthest above chance."
                       } if c.tool == "proximity" else {
                       "label": "Show at most", "section": "data", "type": "range", "min": 2, "max": 60, "step": 1,
                       "unit": "", "note": "Samples: the cell types furthest above chance. Elsewhere: those with the "
                                           "most cells in patches."} if c.tool == "aggregates" else {
                       "label": "Show at most", "section": "data", "type": "range", "min": 2, "max": 60, "step": 1,
                       "unit": "", "note": "Those furthest from no difference."
                       } if c.tool in ("composition", "expression") else {
                       "label": "Pairs", "section": "data", "type": "range", "min": 2, "max": 60, "step": 1,
                       "unit": "", "note": (f"Of {len(c.ranked)} pairs, those furthest from chance: half "
                                            f"{'closer, half farther' if c.tool == 'distance' else 'together, half apart'}"
                                            ". From and To narrow them; the same type in both shows it beside itself.")
                       if c.ranked or c.tool != "distance" else
                       "Half the closest, half the farthest. From and To narrow them."},
        # Spatial distance's By image: each image's ratio to chance, or its distance.
        "measured": {"label": "Show", "section": "statistic", "type": "segment",
                     "choices": _seg(("chance", "Against chance"), ("distance", "As measured")),
                     "note": "As measured, a type is close where there are many of it."},
        # Similarity: what is compared, by what, and the sample column images are pooled by (owner, 2026-12-06).
        "compare": {"label": "Compare", "section": "data", "type": "segment",
                    "choices": _seg(("samples", "{Sample}s"), ("kinds", kinds_said(c)))},
        "basis": {"label": "By", "section": "data", "type": "segment",
                  "choices": _seg(("shares", "Composition"), ("markers", "{Features}")),
                  "note": "Composition: the share of each kind. {Features}: each group's mean, as a z-score per "
                          "{feature}, from the layer the heatmap reads."},
        "sample": {"label": "Per", "section": "data", "type": "one", "choices": [c.image] + sample_columns(c),
                   "labels": {c.image: "{Sample}", **{name: _said(name)[:1].upper() + _said(name)[1:]
                                                       for name in sample_columns(c)}},
                   "note": "Each value's cells pooled."},
        # What the images stand by, highest first: a kind of cell (Cell composition) or a marker (Marker expression).
        "sort_by": {"label": "Order by", "section": "data", "type": "one",
                    "choices": ["", *c.markers] if c.tool == "expression" else ["", samplefigs.TOTAL, *c.kinds],
                    "labels": {"": "Name", samplefigs.TOTAL: "Number of cells"},
                    "note": "The highest first, inside each group."},
        "layer": {"label": "Layer", "section": "data", "type": "one", "choices": c.layers,
                  "labels": {"raw": "Raw intensities", "X": "Main matrix (X)"},
                  "note": "Which expression values the plot reads."},
        # The gated dot plot reads the gated values whatever Layer says: its field says so (BIOLOGIST-R5-05).
        "gate_layer": {"label": "Layer", "section": "data", "type": "one", "choices": [GATED],
                       "labels": {GATED: "gated (0.5 = gate)"},
                       "note": "Each marker rescaled so its gate is 0.5: a dot's size is the share of cells at or "
                               "above the gate."},
        "log": {"label": "Log", "section": "statistic", "type": "toggle",
                "note": "log1p of each cell's value before the means are taken. Leave off for a matrix already logged."},
        "length_unit": {"label": "Distances in", "section": "style", "type": "segment",
                        "choices": _seg(("um", "µm"), ("px", "Pixels"))},
        "averaged": {"label": "Average", "section": "statistic", "type": "segment",
                     "choices": _seg(("sample", "Images"), ("cell", "Cells")),
                     "note": "Images: a median per image, then the mean of those. Cells: every cell pooled."},
        # A distance's Linear / Log: on the plot's own bar as well as under Display (quick).
        "scale": {"label": "Scale", "section": "statistic", "type": "segment",
                  "choices": _seg(("linear", "Linear"), ("log", "Log")),
                  "note": "Log spreads out the short distances. Ticks stay in real units."},
        # Spatial distance: a pair is read in an image only with this many cells of the kind measured to.
        "target_cells": {"label": "Fewest cells to measure to", "section": "statistic", "type": "range",
                         "min": 0, "max": 100, "step": 1, "unit": "",
                         "note": "A pair is read in an image only when it has at least this many cells of the "
                                 "kind measured to. Fewer, and the distance says how sparse that kind is, not how "
                                 "close. 0 reads every pair."},
        "standard": {"label": "Color scale", "section": "statistic", "type": "segment",
                     "choices": _seg(("column", "{Feature}"), ("row", "Group"), ("none", "None")),
                     "note": "Each {feature}, or each group, as z-scores; or the means as they are."},
        "dotscale": {"label": "Color scale", "section": "statistic", "type": "segment",
                     "choices": _seg(("marker", "{Feature}"), ("group", "Group"))},
        "bars": {"label": "Values", "section": "statistic", "type": "segment",
                 "choices": _seg(("percent", "Share"), ("absolute", "Count")),
                 "note": "With some left out, the others still add to 100%."},
        "prevalence": {"label": "Cell counts", "section": "statistic", "type": "toggle",
                       "note": "Writes the number of cells beside each row, so a small group stands out."},
        "order": {"label": "Order", "section": "order", "type": "segment",
                  "choices": _seg(("name", "By name"), ("cluster", "Clustered"))},
        "horizontal": {"label": "Orientation", "section": "style", "type": "segment",
                       "choices": _seg(("v", "Vertical"), ("h", "Horizontal"))},
        "points": {"label": "Point size", "section": "style", "type": "range",
                   "min": 0.4, "max": 4, "step": 0.1, "unit": "×"},
        # Hotspots: the page's smooth surface of the per-cell score SCIMAP Pro wrote (`<label>_<name>_z`).
        "heat": {"label": "Heat surface", "section": "style", "type": "toggle",
                 "note": "A smooth surface of the hotspot score under the cells: red where it is high, blue where "
                         "low. Drawn on the page only; the download is the map alone."},
        # A page-drawn scatter's colour map, for a number colour; the page shows it as swatches.
        "cmap": {"label": "Color map", "section": "style", "type": "cmap", "choices": list(CMAPS)},
        "top": {"label": "Top per group", "section": "data", "type": "range", "min": 3, "max": 15, "step": 1,
                "unit": "", "note": "How many of each group's highest {features} the plot shows."},
        "all": {"label": "Show all {features}", "section": "data", "type": "toggle",
                "note": f"Every one of the {len(c.markers)} {{features}}, in place of the top of each group."},
        # A Statistics step: what it tested (each label, marker or measure); a composition of cell types reads
        # "Cell type" as before.
        # Cell composition's split: the value set against the reference, or against its whole image.
        "region": {"label": c.per_noun[:1].upper() + c.per_noun[1:], "section": "data", "type": "one",
                   "choices": (c.contrast or {}).get("regions") or []},
        "feature": {"label": "{Feature}" if c.compared else _one_said(c) if c.what in (None, "composition") else
                    {"expression": "{Feature}", "measure": "Measure",
                     "result": resultpairs.noun(c.pairs, many=False)}.get(c.what, "Feature"),
                    "section": "data", "type": "one",
                    "choices": ([*HOT_MAPS] if c.together else []) + (c.features or c.kinds),
                    **({"labels": HOT_MAPS} if c.together else {})},
        # Cell aggregates By image: what a square holds.
        "patch_value": {"label": "Show", "section": "statistic", "type": "segment",
                        "choices": _seg(("share", "In a patch"), ("beyond", "Above chance"), ("patches", "Patches"))},
        # Batch correction By cell type: did it mix, and is it still its own.
        "kept_apart": {"label": "Show", "section": "statistic", "type": "segment",
                       "choices": _seg(("own", "Kept apart"), ("mixing", "Mixing")),
                       "note": "Kept apart: how many of a cell's nearest neighbors are of its own type. Mixing: how "
                               "close they come to being from every {sample}."},
        "side": {"label": "Show", "section": "statistic", "type": "segment",
                 "choices": _seg(("hot", "Hot"), ("cold", "Cold"))},
        "group": {"label": "Group", "section": "data", "type": "one", "choices": [""] + c.groups,
                  "labels": {"": "Every group"}},
        "color": {"label": "Color by", "section": "data", "type": "one", "choices": c.colorable},
        # Find markers' page-drawn view (scimapMarkers.js): how the ranking shows, and what it leaves out.
        "display": {"label": "Show as", "section": "style", "type": "segment",
                    "choices": _seg(("dots", "Dots"), ("bars", "Bars"), ("heat", "Heatmap"))},
        "floor": {"label": "Minimum AUROC", "section": "data", "type": "range", "min": 0.5, "max": 0.95,
                  "step": 0.05, "unit": "",
                  "note": "A marker at or under it is never one of a group's top; 0.5 is no difference."},
        "sort": {"label": "Order markers", "section": "order", "type": "segment",
                 "choices": _seg(("group", "By group"), ("best", "Strongest"), ("name", "A-Z"))},
        "values": {"label": "Value labels", "section": "style", "type": "toggle"},
        "summary": {"label": "Each group", "section": "style", "type": "segment",
                    "choices": _seg(("median", "Median"), ("box", "Box plot"))},
        "density": {"label": "Density", "section": "style", "type": "segment",
                    "choices": _seg(("compact", "Compact"), ("comfortable", "Comfortable"))},
        "rank": {"label": "Rank by", "section": "order", "type": "segment",
                 # Short labels: the segments share the sidebar's width equally ("Fold change" was cut).
                 "choices": _seg(("auroc", "AUROC"), ("score", "Score"), ("logFC", "Log FC"))},
        # Cell-cell interaction's test across images: only the pairs below the cut, the rest grey or left out.
        "significant": {"label": "Significant only", "section": "statistic", "type": "toggle",
                        "note": _significant_note(c), "disabled": _significant_off(c)},
        # An Image overlay (scimapTissue.js): how the cells sit on the image, and what is shown.
        "mask": {"label": "Cells as", "section": "style", "type": "segment",
                 "choices": _seg(("centroids", "Dots"), ("outlines", "Outlines"), ("filled", "Filled")),
                 "note": "Outlines and fills come from the segmentation mask, drawn once the cells are large "
                         "enough on screen to read; until then each cell is a dot."},
        "show": {"label": "Show", "section": "style", "type": "segment",
                 "choices": _seg(("both", "Both"), ("image", "Image"), ("overlay", "Cells"))},
        "edges": {"label": "Neighbor links", "section": "style", "type": "toggle",
                  "note": "A line between each pair of the chosen kinds within the radius the step scored, "
                          "drawn when zoomed in."},
        "links": {"label": "Neighbor links" if c.tool == "interaction" else "Nearest links", "section": "style",
                  "type": "toggle",
                  "note": "A line for each neighbor pair the step counted, drawn once the lines can be told apart."
                  if c.tool == "interaction" else
                  "A line from each cell to the nearest cell of the kind measured to, drawn when zoomed in."},
        "pair_density": {"label": "Density", "section": "style", "type": "toggle",
                         "note": "Neighbor pairs per area under the cells. A count: it follows how crowded the "
                                 "tissue is, not the score against chance." if c.tool == "interaction" else
                                 "Cells near the type measured to, per area under the cells. A count: it follows "
                                 "how crowded the tissue is."},
        # A distance's density: the From cells whose nearest To is at most this far (owner, 2026-12-22).
        "near": {"label": "Near within", "section": "style", "type": "range", "min": 5, "max": 100, "step": 5,
                 "unit": near_unit(c), "requires": "pair_density",
                 "note": "A cell counts as near when the nearest cell of the type measured to is this close."},
        # Spatial distance's Within distance: how far counts, in which bins, and what the bars say. `band_edges` sets three
        # settings in one place (scimapBins.js): `reach` and `bin_count`, or `band_edges`, the person's own.
        "band_edges": {"label": "Bins", "section": "statistic", "type": "bins", "unit": near_unit(c),
                 "own": _distance_has("bands"), "most": OWN_BINS,
                 "note": "A bar each: equal steps, or edges of your own."},
        "reach": {"label": "Within", "section": "statistic", "type": "range", "min": 1, "max": 200, "step": 1,
                  "unit": " " + near_unit(c), "note": "The farthest distance counted."},
        "bin_count": {"label": "Bins", "section": "statistic", "type": "range", "min": 1, "max": 40, "step": 1,
                      "unit": " bins", "note": "Equal steps of distance, a bar each."},
        "band_value": {"label": "Show", "section": "statistic", "type": "segment",
                       "choices": _seg(("share", "% of cells"), ("count", "Cells")),
                       "note": "% of cells: a share per image, then the mean of those. Cells: every image added up."
                       if c.many else "The share of the cells measured from, or their number."},
        # Distance gradients: the cells a trend is read in, and what its tissue map colors.
        "within": {"label": "In cells", "section": "data", "type": "one", "choices": c.within or [WITHIN_ALL]},
        "tint": {"label": "Show", "section": "data", "type": "segment",
                 "choices": _seg(("distance", "Distance"), ("marker", "Marker")),
                 "note": "Distance: red near the structure, blue far. Marker: the values the trend was read from."},
        "one_marker": {"label": "{Feature}", "section": "data", "type": "one", "choices": c.markers},
        # Cell polarization: the pair shown (a marker, what it points toward, the cells it is read in), the number a
        # heatmap shows, and on its tissue map what is drawn and how each arrow is colored.
        "polar_marker": {"label": "Marker", "section": "data", "type": "one", "choices": c.features or c.markers},
        "polar_toward": {"label": "Toward", "section": "data", "type": "one", "choices": c.towards},
        "polar_group": {"label": "Cells", "section": "data", "type": "one",
                        "choices": [POLAR_ALL] + list(c.polar_groups), "labels": {POLAR_ALL: "All cells"}},
        # One image's heatmap: the images the result was tested in, which are the tissue pieces when the step ran
        # per piece (the notebook's images otherwise).
        "polar_image": {"label": "Image", "section": "data", "type": "one",
                        "choices": list(c.polar_images) or list(c.images)},
        "polar_value": {"label": "Show", "section": "statistic", "type": "segment",
                        "choices": _seg(("effect", "Mean score"), ("excess", "Share toward"),
                                        *((("interface", "At the contact"),) if c.contact else ())),
                        "note": "Mean score: how far the cells point toward, in polarization strength (the tested "
                                "number). Share toward: the share of cells within 45° toward minus the share within "
                                "45° away, comparable across markers and images."
                                + (" At the contact: how much brighter the marker is on the border a cell shares "
                                   "with the carriers than on the rest of its outline (log2)." if c.contact else "")},
        "polar_layers": {"label": "Show", "section": "style", "type": "segment",
                         "choices": _seg(("vectors", "Vectors"), ("heat", "Heatmap"), ("both", "Both")),
                         "note": "Vectors: an arrow per cell where the marker is gathered, or the mean of the cells "
                                 "of a square when zoomed out. Heatmap: each cell colored."},
        "polar_color": {"label": "Color", "section": "style", "type": "segment",
                        "choices": _seg(("toward", "Toward"), ("strength", "Strength"))
                        if c.tested else _seg(("strength", "Strength"),),
                        "note": "Toward: how directly each scored cell points at its neighbors that carry the "
                                "Toward choice, red toward, blue away, after the cleaning the test does (the "
                                "number the test averages). Strength: how strongly the marker is gathered to one "
                                "side."},
        "polar_contacts": {"label": "Contacts", "section": "style", "type": "toggle",
                           "note": "Each cell's border with the carriers, colored by the marker on that side "
                                   "against the rest of its outline: red brighter, blue dimmer. The arrows turn "
                                   "white so the borders read."},
        "pval": {"label": "Adjusted p below", "section": "statistic", "type": "range",
                 "min": 0.001, "max": P_MAX, "step": 0.001, "unit": "", "prefix": "p < ", "requires": "significant"},
        # Cell polarization's heatmaps of one image a square: that image's own test, always there.
        "polar_significant": {"label": "Significant only", "section": "statistic", "type": "toggle",
                              "note": "Greys the squares whose adjusted p in the image is at or above the cut: the "
                                      "image's own test, over spatial blocks of cells. Their score and p stay on "
                                      "the hover. Empty squares were not tested."},
        "polar_pval": {"label": "Adjusted p below", "section": "statistic", "type": "range",
                       "min": 0.001, "max": P_MAX, "step": 0.001, "unit": "", "prefix": "p < ",
                       "requires": "polar_significant"},
    }


#: The largest cut the Significant only slider offers.
P_MAX = 0.2


def _significant_note(c: Ctx) -> str:
    """What Significant only keeps, the test and its n, and when the n cannot reach 0.05."""
    sig = c.significance
    if not sig:
        return ""
    from plexora.plugins.scimap.server.headlines import plural

    n, unit = int(sig.get("n") or 0), str(sig.get("unit") or "image")
    out = (f"Keeps the {'trends' if c.tool == 'gradients' else 'pairs'} whose adjusted p across the {n} {plural(n, unit)} is below the cut; "
           f"each {unit} counted once (signed-rank).")
    if not sig.get("can_reach") and sig.get("min_p") is not None:
        out += f" With {n} {plural(n, unit)} the smallest possible p is {sig['min_p']:.3g}."
    return out


def _cut_offered(c: Ctx) -> bool:
    """Whether Significant only is offered: the step tested across images, and not against chance inside each image,
    where that p picks out nothing (`headlines.seen_against`)."""
    return bool(c.significance) and not _significant_off(c) == _no_cut()


def _no_cut() -> str:
    from plexora.plugins.scimap.server.headlines import NO_CUT

    return NO_CUT


def _significant_off(c: Ctx) -> str | None:
    """Why Significant only cannot be turned on: no cut the slider offers is reachable with this many
    replicates (3 images: the smallest p is 0.25). None while some cut is."""
    from plexora.plugins.scimap.server.headlines import INSIDE_STEPS, NO_CUT, plural

    sig = c.significance or {}
    if sig and c.tool in INSIDE_STEPS:
        return NO_CUT    # set against chance inside each image: that p picks out nothing (`headlines.seen_against`)
    floor = sig.get("min_p")
    if floor is None or floor <= P_MAX:
        return None

    n, unit = int(sig.get("n") or 0), str(sig.get("unit") or "image")
    return f"With {n} {plural(n, unit)} the smallest possible p is {floor:.3g}: no pair can pass a cut."


# -- the views of each kind of step -------------------------------------------


def _clean(o, key):
    value = o.get(key)
    if value in (None, "", []):
        return None
    return value


def _cluster(o, default):
    return (o.get("order") or default) == "cluster"


def _one(c, o, key="image"):
    value = _clean(o, key)
    if value in c.images:
        return value
    # A piece of one image ("LSP1_s2"), clicked where a step read each on its own: the image that holds it.
    whole = re.sub(r"_s\d+$", "", str(value or ""))
    return whole if whole in c.images else c.images[0] if c.images else None


def _chosen_color(c, o, default):
    """The colour a map was given on the plot (a label column or a marker), else its own."""
    chosen = _clean(o, "color")
    return chosen if chosen in c.colorable or chosen in c.markers else default


def _label_said(c, value):
    """A label of the step's source in a title: "cluster 4", never a bare "4" (`headlines.feature_name`)."""
    if value in (None, ""):
        return value
    from plexora.plugins.scimap.server import headlines

    return headlines.feature_name(value, getattr(c, "source", None))


def _color_said(c, name):
    """A colour column as a title says it: "colored by clusters", "colored by image", never its key
    ("leiden_r0p6_harmony_imageid", "imageid"); a marker or a column a person named stays as it is."""
    if not name:
        return name
    if str(name) == str(getattr(c, "image", None) or "imageid"):
        return "image"
    from plexora.plugins.scimap.server import headlines

    return headlines.column_title(name)


def gene_layer(c) -> str | None:
    """The layer a map reads a gene from when none is chosen: the normalized, logged one, while X still holds counts.
    A gene's raw count in a cell is mostly how much was read of that cell."""
    return "log" if "log" in c.layers and _needs_log(c, "X") else None


def gene_layer_of(work) -> str | None:
    """`gene_layer` of a working file's record, for a map with no view behind it."""
    from types import SimpleNamespace

    return gene_layer(SimpleNamespace(layers=work.get("layers") or [], matrix=work.get("matrix") or {},
                                      x_logged=bool(work.get("x_logged"))))


def _gene(c, color) -> dict:
    """`{"layer": ...}` of a map's call colored by a gene (`gene_layer`); {} for a column or for X."""
    layer = gene_layer(c) if color in c.markers else None
    return {"layer": layer} if layer else {}


def _scatter(c, o, color, scale=None):
    """A tissue map's call: one image, every cell (the export draws them all;
    the page's scatter reads the same spec), coloured as chosen on the plot.
    `scale="log"` colours a number by log1p (`_scale`: the page's scatter and the
    download's colour bar; SCIMAP Pro's call is unchanged)."""
    image = _one(c, o)
    color = _chosen_color(c, o, color)
    out = dict(colorBy=[color], subset=[image] if image else None,
               xCoordinate=c.x, yCoordinate=c.y, imageId=c.image, customColors=_custom_colors(c, color), **_gene(c, color))
    if scale == "log":
        out["_scale"] = "log"
    shown = [g for g in _clean(o, "groups") or [] if g in c.groups] if color in (c.group, c.source) else []
    if shown and len(shown) < len(c.groups):
        out["_only"] = [color, shown]    # these kinds of cells alone, the others off as the legend turns them off
    return out


def _heatmap(c, o):
    standard = o.get("standard") or "column"
    r = resolve(c, o)
    # SCIMAP Pro's heatmap has no `log`: figures._call draws it on a log1p
    # copy of the layer, made in memory (`_log`).
    from plexora.plugins.scimap.server import install

    # The choice is stored as "column" (Marker) or "row" (Group); which
    # `standardScale` gives that depends on the SCIMAP Pro release.
    axis = {"column": "marker", "row": "group"}.get(standard)
    clustered = _cluster(o, "name")
    # The groups in natural order (0, 1, 2, ..., 10) in the call itself, so the
    # download and a rerun of the call draw the page's order (PR-1, PR-4).
    order = [g for g in r["order"] if g in set(_clean(o, "groups") or r["order"])] if not clustered else None
    return dict(groupBy=c.group, standardScale=install.heatmap_scale(axis),
                subsetGroups=_clean(o, "groups"), subsetMarkers=r["markers"],
                showPrevalence=bool(o.get("prevalence")) or None,
                clusterRows=clustered, clusterColumns=clustered,
                orderRow=(order or None) if install.has_param("pl.heatmap", "orderRow") else None,
                layer=None if r["layer"] == "X" else r["layer"], _log=True if r["log"] else None,
                _top=r["top"])


#: The in-memory layer a gated dot plot reads: the gated values with the gate
#: moved to zero, so SCIMAP Pro's "above zero" is "above the gate" (D3).
GATED = "gated"


def _gated_dots(c) -> bool:
    """On imaging the dot plot is the gated one: the share of cells above the gate."""
    return c.imaging and GATED in c.layers


def _dotplot(c, o):
    r = resolve(c, o)
    out = dict(markers=r["markers"], groupBy=c.group, imageId=c.image,
               layer=r["layer"], log=r["log"], subset=_clean(o, "images"),
               standardScale=o.get("dotscale") or "marker", _top=r["top"])
    if _gated_dots(c):
        out.update(layer=GATED, log=False, _gate=True)
    return out


def _dotplot_title(c, o):
    if _gated_dots(c):
        return "% of cells above the gate, and how far above it"
    return "Expression and the share of " + ("cells" if c.mode != "st-spot" else "spots") + " expressing"


def _violin(c, o):
    o = dict(o)
    if o.get("log") is None and o.get("scale"):
        o["log"] = o.get("scale") == "log"  # kept settings from before the Log switch
    r = resolve(c, o)
    keys = (_clean(o, "markers") or c.asked or c.markers[:3])[:6]
    return dict(keys=keys, groupBy=c.group, layer=r["layer"], imageId=c.image,
                log=r["log"], subset=_clean(o, "images"), customColors=_custom_colors(c, c.group))


def _matrix_kw(c, o, **extra):
    """The layer and log of a view that reads the matrix without a `log` of its own."""
    r = resolve(c, o)
    return dict(layer=None if r["layer"] == "X" else r["layer"], _log=True if r["log"] else None, **extra)


def _gates_kw(c, o) -> dict:
    """The gates a distribution draws: `uns["gates"]`, which are log1p values, on a logged reading only."""
    r = resolve(c, o)
    logged = r["log"] or r["layer"] == "log" or (r["layer"] == "X" and not _needs_log(c, "X"))
    return {"gates": True} if _gated_dots(c) and logged else {}


def _order(c, column, chosen=None):
    """A bar chart's categories in natural order (0, 1, 2, ..., 10), in the call itself, so the page, the
    download and a rerun of the call agree (PR-4). Only the chosen ones when some are."""
    from plexora.plugins.scimap.server import regions
    from plexora.plugins.scimap.server.results import natural

    values = c.images if column == c.image else c.categories(column)
    picked = [v for v in natural(values) if not chosen or v in set(chosen)]
    # The cells in no ROI come after the ROIs, never before them.
    picked.sort(key=lambda v: (str(v) == regions.OUTSIDE) + 2 * (str(v) == regions.NO_REGIONS))
    return picked or None


def _sizes(c, o):
    return dict(xAxis=c.group, yAxis=c.image, method=o.get("bars") or "absolute",
                subsetXAxis=_clean(o, "groups"), subsetYAxis=_clean(o, "images"),
                orderXAxis=_order(c, c.group, _clean(o, "groups")),
                horizontal=o.get("horizontal") == "h" or None, color=_custom_colors(c, c.image))


def _one_bar(c, o) -> int | None:
    """How many images a Sizes bar would stack, when that is too many to tell apart (`figures._one_bar_a_group`)."""
    from plexora.plugins.scimap.server import figures

    images = len(_clean(o, "images") or c.images)
    return images if (o.get("bars") or "absolute") == "absolute" and images > figures.IMAGES_STACKED else None


def _noun(c):
    """What the step's groups are, in a word: "cell type", "cluster", "neighborhood", else "group"."""
    if FAMILY.get(c.tool) in ("neighborhoods", "nbh_labels"):
        return "neighborhood"
    return {"cluster": "cluster", "celltypes": "cell type", "name_groups": "cell type"}.get(c.tool, "group")


def _bars_title(o, share, count):
    return share if (o.get("bars") or "percent") == "percent" else count


#: Every expression view's layer and log, from the one reading (`default_reading`).
READING = {"layer": lambda c: default_reading(c)[0], "log": lambda c: default_reading(c)[1]}

def _said(column) -> str:
    """A column in a title as text says it ("clusters", "named clusters"), never its key; a name a person chose
    as it is (`headlines.column_title`)."""
    from plexora.plugins.scimap.server import headlines

    return headlines.column_title(column)


def _said_first(column) -> str:
    """`_said` at the start of a title: "Clusters on each interface"; a name a person chose as written."""
    from plexora.plugins.scimap.server import headlines

    said = _said(column)
    return said[:1].upper() + said[1:] if headlines._name_base(column) else said  # noqa: SLF001


def _heatmap_title(c, o):
    """The heatmap's title says what its colour is, as its colour bar does (INTERPRETATION-08)."""
    standard = {"column": "marker", "row": "group"}.get(o.get("standard") or "column")
    group = _said(c.group) if c.group else "group"
    return f"z-score of the group mean, by {group}" if standard else f"Mean expression by {group}"


#: Neighborhoods against the tissue (WP32, BIOLOGIST-13): SCIMAP Pro's pl.domainEnrichment.
#: The colour bar names the ratio (log2 share in domain / share in tissue); the title stays short enough to fit.
ENRICHMENT_TITLE = "Each neighborhood against the tissue (log2 ratio)"

#: A group clicked on a plot, shown on the image: the step's Image overlay with that group in its colour and every
#: other cell faint (offered only where the step has an Image overlay, `catalogue`).
SHOW_ON_IMAGE = {"label": "Show {y} on the image", "view": "overlay", "set": {"group": "y"}}

HEATMAP = View("heatmap", "Heatmap", "Mean of each {feature} in each group", "grid", "heatmap", _heatmap,
               _heatmap_title,
               controls=("groups", "markers", "top", "all", "layer", "log", "standard", "prevalence", "order"),
               defaults={"order": "name", "top": TOP_EACH, **READING},
               axes={"x": "marker", "y": "group"},
               actions=({"label": "{x} as violins across groups", "view": "violin", "set": {"markers": "x"}},
                        SHOW_ON_IMAGE))
DOTPLOT = View("dotplot", "Dot plot", "Mean and the share of cells expressing", "dots", "dotplot", _dotplot,
               _dotplot_title,
               controls=("markers", "top", "all", "images", "layer", "log", "dotscale", "points"),
               defaults={"points": 1.0, "top": TOP_EACH, **READING},
               axes={"x": "marker", "y": "group"},
               actions=({"label": "{x} as violins across groups", "view": "violin", "set": {"markers": "x"}},
                        SHOW_ON_IMAGE),
               # On imaging every cell has an intensity above zero, so the size
               # says nothing: the dot plot there is the gated one (D3).
               when=lambda c: not c.imaging or _gated_dots(c))
#: Beside the gated dot plot: the same shares per image, as numbers (WP30, BIOLOGIST-09). Each cell's
#: share is SCIMAP Pro's dot plot fraction of one image (`figures.gate_table`).
ABOVE_GATE = View("above_gate", "Above the gate", "% of each group above each gate, per image", "table",
                  "dotplot", _dotplot, lambda c, o: f"% of each {_noun(c)} above each gate, per image",
                  controls=("markers", "images"), kind="rows", when=lambda c: _gated_dots(c))
VIOLIN = View("violin", "Violin", "The spread of a {feature} in each group", "violin", "violin", _violin,
              lambda c, o: "Spread of " + ", ".join(_violin(c, o)["keys"]) + f" by {_noun(c)}",
              controls=("markers", "images", "layer", "log"), quick=("markers",), axes={"x": "group"},
              # No markers by default: figures.prepare puts the step's own top
              # markers in place of the first three of the panel (PR-3).
              defaults=dict(READING))

#: How many markers a violin opens on, picked from the step's group means.
VIOLIN_TOP = 3


def _shown_said(c, o, column):
    """What a map of the cells colors by, or the few groups it was asked to show."""
    shown = (_scatter(c, o, column).get("_only") or [None, ()])[1]
    return ", ".join(str(_label_said(c, g)) for g in shown) if 0 < len(shown) < 4 else None


def _tissue(name="Tissue map", hint="Where each group is"):
    return View("tissue", name, hint, "map", "spatialScatterPlot",
                lambda c, o: _scatter(c, o, c.group),
                lambda c, o: f"{_shown_said(c, o, c.group)} in " + (_one(c, o) or "the tissue") if _shown_said(c, o, c.group) else "Cells in " + (_one(c, o) or "the tissue")
                + (f", colored by {_color_said(c, _chosen_color(c, o, c.group))}" if _chosen_color(c, o, c.group)
                   else ""),
                controls=("color", "groups", "image", "points"), quick=("groups", "image"), defaults={"points": 1.0},
                kind="embedding", when=lambda c: bool(c.group) and bool(c.images))


def _colored(c, o):
    """The column a UMAP's tissue map is colored by: the one chosen (a column or a marker, as on the plot), else
    the step's."""
    chosen = _clean(o, "color")
    return chosen if chosen in c.colorable or chosen in c.markers else c.group


#: A UMAP's tissue map, with its own Color by: the step's color is where it
#: starts, not the only column it can show.
UMAP_TISSUE = View("tissue", "Tissue map", "The same colors, in the tissue", "map", "spatialScatterPlot",
                   lambda c, o: _scatter(c, o, _colored(c, o)),
                   lambda c, o: "Cells in " + (_one(c, o) or "the tissue")
                   + (f", colored by {_color_said(c, _colored(c, o))}" if _colored(c, o) else ""),
                   controls=("color", "image", "points"), quick=("color", "image"),
                   defaults={"points": 1.0, "color": lambda c: c.group or (c.colorable[0] if c.colorable else None)},
                   kind="embedding", when=lambda c: bool(c.colorable) and bool(c.images))


SIZES = View("sizes", "Sizes", "How many cells each group holds, by image", "columns", "barplot", _sizes,
             lambda c, o: _bars_title(o | {"bars": o.get("bars") or "absolute"},
                                      f"Share of cells per {_noun(c)}", f"Cells per {_noun(c)}")
             + (", by image" if c.many and not _one_bar(c, o) else ""),
             controls=("groups", "images", "bars", "horizontal"), defaults={"bars": "absolute"},
             axes={"x": "group", "series": "image"})


def _composition(method):
    def kw(c, o):
        # Per: an image, or a sample column that holds several (a patient), their cells added up.
        per = _per(c, o)
        images = _clean(o, "images") if per == c.image else None
        return dict(xAxis=per, yAxis=c.source, method=method, subsetXAxis=images, subsetYAxis=_clean(o, "groups"),
                    orderXAxis=_order(c, per, images), orderYAxis=_order(c, c.source, _clean(o, "groups")),
                    horizontal=o.get("horizontal") == "h" or None, color=_custom_colors(c, c.source),
                    _sort=_sorted_by(c, o), _axis=_axis_word(c, per))
    return kw


def _axis_word(c, per) -> str:
    """The axis under a bar per sample: "Image", or the sample column's own name ("Patient")."""
    return "Image" if per == c.image else _said(per)[:1].upper() + _said(per)[1:]


def _per(c, o) -> str:
    """What one bar is: an image, or a value of the sample column chosen in Per."""
    named = _clean(o, "sample")
    return named if named in sample_columns(c) else c.image


def _sorted_by(c, o) -> str | None:
    named = _clean(o, "sort_by")
    return named if named in (c.markers if c.tool == "expression" else [samplefigs.TOTAL, *c.kinds]) else None


def _per_said(c, o) -> str:
    """", per image" or ", per patient", and what the bars stand by."""
    per, by = _per(c, o), _sorted_by(c, o)
    out = "" if not c.many else f" per {'image' if per == c.image else _said(per)}"
    return out + ("" if not by else ", most cells first" if by == samplefigs.TOTAL else f", most {_label_said(c, by)} first")


def _share_title(c, o) -> str:
    """Shares are of the kinds shown: with some left out, the title says of what."""
    chosen = [k for k in (_clean(o, "groups") or []) if k in c.kinds]
    of = f"Share among the {len(chosen)} cell types shown" if chosen and len(chosen) < len(c.kinds) else "Share of cells"
    return of + ("," if of != "Share of cells" and c.many else "") + _per_said(c, o)


def _density_bars(c, o):
    """Cells per mm² (samplefigs.density): SCIMAP Pro's `tl.cellDensity`, drawn by the page."""
    per = _per(c, o)
    return dict(draw="density", per=per, by=image_group(c, o), sort=_sorted_by(c, o),
                images=_clean(o, "images") if per == c.image else None,
                order=_order(c, c.source, _clean(o, "groups")) or [], colors=_custom_colors(c, c.source) or {})


def _density_table(c, o):
    return dict(phenotype=c.source, imageId=c.image, xCoordinate=c.x, yCoordinate=c.y,
                micronsPerUnit=(c.density or {}).get("microns"), binSize=float((c.density or {}).get("bin") or 50.0))


def _density_table_title(c, o) -> str:
    return (f"Cells per mm² of tissue (area: the {float((c.density or {}).get('bin') or 50):g} µm squares holding a cell)")


def _density_title(c, o) -> str:
    kinds = [k for k in (_clean(o, "groups") or []) if k in c.kinds]
    by = image_group(c, o)
    return (f"{_said_first(_label_said(c, kinds[0]))} per mm² of tissue" if len(kinds) == 1 else "Cells per mm² of tissue") \
        + _per_said(c, o).replace(" per ", ", per ", 1) + (f", by {by}" if by else "")


def _by_sample(c, o):
    """Marker expression's By image (samplefigs.by_image): each marker's mean in each image, inside one kind of cell."""
    r = resolve(c, {**o, "all": True, "markers": _asked_markers(c, o)})
    within = o.get("within")
    return dict(draw="by_image", within=within if within in c.groups else None, markers=r["markers"], layer=r["layer"],
                most=MANY_FEATURES if c.many_features and not _asked_markers(c, o) else None,
                log=r["log"], reads=r["reads"], by=image_group(c, o), sort=_sorted_by(c, o))


#: Cell types times markers the Type by image plot averages at once in each image: every marker is read in one pass.
TYPES_READ = 60_000


def _asked_markers(c, o) -> list:
    """The markers named for this plot, else those the step was asked about."""
    return _clean(o, "markers") or list(c.asked)


def _by_type(c, o):
    """Marker expression's Type by image (samplefigs.by_type): one marker's mean in every kind of cell, in each image."""
    named = o.get("one_marker")
    r = resolve(c, {k: v for k, v in o.items() if k != "markers"})
    return dict(draw="by_type", markers=[named if named in c.markers else (c.asked or c.markers)[0]], layer=r["layer"],
                log=r["log"], reads=r["reads"], by=image_group(c, o))


def _by_type_title(c, o) -> str:
    by = image_group(c, o)
    return f"{_by_type(c, o)['markers'][0]} in every cell type, per image" + (f", by {by}" if by else "")


def _by_sample_title(c, o) -> str:
    within, by, sort = o.get("within"), image_group(c, o), _sorted_by(c, o)
    what = f"The {MANY_FEATURES} {{features}} that differ most between images, in " \
        if c.many_features and not _asked_markers(c, o) else "Mean of each {feature} in "
    return (what + (_label_said(c, within) if within in c.groups else "every cell") + ", per image"
            + (f", by {by}" if by else "") + (f", highest {sort} first" if sort else ""))


#: More bars than this cannot be read or named: a split's images are pooled, until some are chosen.
SPLIT_BARS = 60


def _split_apart(c, o) -> bool:
    """Whether a split keeps each image's bars apart: several images, and few enough bars to read."""
    values = len(c.categories(c.per if o.get("_of") != "source" else c.source))
    return c.many and (bool(_clean(o, "images")) or values * len(c.images) <= SPLIT_BARS)


def _split_bars(method):
    """Cell composition split by another column: a bar per value of it (an ROI, a neighborhood, a condition),
    each image's bars kept apart and labelled "Tumour · i0" when there are several (`_split_apart`)."""
    def kw(c, o):
        from plexora.plugins.scimap.server import install

        apart = _split_apart(c, o)
        out = dict(xAxis=c.per, yAxis=c.source, method=method, groupBy=c.image if apart else None,
                   subsetGroupBy=_clean(o, "images") if apart else None, subsetYAxis=_clean(o, "groups"),
                   orderXAxis=_order(c, c.per), orderYAxis=_order(c, c.source, _clean(o, "groups")),
                   horizontal=o.get("horizontal") == "h" or None, color=_custom_colors(c, c.source))
        if apart and install.has_param("pl.barplot", "tickFormat"):
            out["tickFormat"] = "{x} · {group}"
        return out
    return kw


def _split_where(c, o):
    """Where each kind is across the values of the split column, image by image when there are a few."""
    from plexora.plugins.scimap.server import install

    apart = _split_apart(c, {**o, "_of": "source"})
    out = dict(xAxis=c.source, yAxis=c.per, method="percent", groupBy=c.image if apart else None,
               subsetGroupBy=_clean(o, "images") if apart else None, subsetXAxis=_clean(o, "groups"),
               orderXAxis=_order(c, c.source, _clean(o, "groups")), orderYAxis=_order(c, c.per),
               horizontal=o.get("horizontal") == "h" or None, color=_custom_colors(c, c.per))
    if apart and install.has_param("pl.barplot", "tickFormat"):
        out["tickFormat"] = "{x} · {group}"
    return out


def _apart(c, o=None) -> str:
    return "" if not c.many else ", image by image" if _split_apart(c, o or {}) else ", images pooled"


def _contrast_drawn(kind):
    """Whether SCIMAP Pro draws `kind` of what this step compared (`pl.roiContrast`)."""
    from plexora.plugins.scimap.server import install

    def when(c):
        if not install.has_kind("pl.roiContrast", kind):
            return False
        if c.compared:
            return bool(c.features) and (kind == "heatmap" or c.many)
        # No region held enough cells in enough images: nothing was tested, so nothing across them is drawn.
        if not c.contrast or not c.contrast.get("regions"):
            return False
        if kind == "pairs":
            return bool(c.contrast["reference"]) and c.many
        return bool(c.significance) and (kind == "samples" or len(c.contrast["regions"]) > 1
                                         and install.has_function("pl.roiContrast"))
    return when


def _region(c, o) -> str:
    """The value of the split a view shows: the one picked, else the one that differs most."""
    held = (c.contrast or {}).get("regions") or [""]
    pick = _clean(o, "region")
    return pick if pick in held else held[0]


def _region_kind(c, o) -> str | None:
    """The cell type the patients view opens on: the one picked, else the region's strongest."""
    pick = _clean(o, "feature")
    return pick if pick in c.features else ((c.contrast or {}).get("top") or {}).get(_region(c, o)) \
        or (c.features[0] if c.features else None)


def _set_against(c) -> str:
    return str((c.contrast or {}).get("reference") or "the whole image")


def _region_title(c, o) -> str:
    what = "Cells per mm²" if (c.contrast or {}).get("measure") == "density" else "Cell types"
    return f"{what} in {_region(c, o)}, against {_set_against(c)}"


def _contrast_pairs(c, o):
    """One cell type (Cell composition) or marker (Marker expression), a point per patient."""
    by = image_group(c, o)
    out = dict(kind="pairs", groupBy=by, replicateBy=c.replicate, palette=_custom_colors(c, by) if by else None)
    if not c.compared:
        return {**out, "label": c.enrichment, "roi": _region(c, o), "feature": _region_kind(c, o)}
    marker = _compared_marker(c, o)
    kind = _compared_within(c, o)
    return {**out, "label": c.compared["label"], "feature": f"{kind}{resultpairs.SEPARATOR}{marker}" if kind else marker}


def _compared_marker(c, o) -> str | None:
    pick = _clean(o, "feature")
    return pick if pick in c.features else c.top


def _compared_within(c, o) -> str | None:
    pick = _clean(o, "within")
    return pick if pick in c.within else c.top_within


def _pairs_title(c, o) -> str:
    who = (c.significance or {}).get("unit") if not c.compared else (c.replicate or "image")
    each = f", in each {who or 'image'}"
    if c.compared:
        kind = _compared_within(c, o)
        said = f"{_compared_marker(c, o)}{f' in {kind}' if kind else ''}"
        return f"{said}: {c.compared['target']} against {c.compared['reference']}"
    return f"{_region_kind(c, o)}: {_region(c, o)} against {_set_against(c)}{each}"


#: The most rows and markers the comparisons of two regions open with.
CONTRAST_ROWS, CONTRAST_MARKERS = 25, 40


# -- Similarity: what is compared, and by what (owner, 2026-12-06) ---------------

#: Compare: the images (or another sample column's values), or the kinds of cells.
COMPARE = ("samples", "kinds")
#: By: their composition (the share of each kind), or their marker profile (each group's mean of each marker).
BASIS = ("shares", "markers")
#: Below this many samples a correlation across them is unstable, and the view says so.
FEW_SAMPLES = 4


def sample_columns(c) -> list:
    """The sample-table columns a Similarity can pool the images by (patient, donor, stage): 3 values or more,
    fewer than the images. Each value's cells are pooled."""
    out = []
    for name in [*c.splits, c.name_by]:
        n = len(c.categories(name)) if name else 0
        if name and name != c.image and name not in out and 3 <= n < len(c.images):
            out.append(name)
    return out


def similar(c, o) -> tuple:
    """`(compare, basis, sample column)` of a Similarity panel, each kept to what this step offers."""
    compare = o.get("compare") if o.get("compare") in COMPARE else "samples"
    basis = o.get("basis") if o.get("basis") in BASIS else "shares"
    sample = o.get("sample") if o.get("sample") in sample_columns(c) else c.image
    return compare, basis, sample


def kinds_said(c) -> str:
    """The step's kinds at the start of a title or a choice: "Clusters", "Cell types"; a column a person named
    is cell types (a composition counts cell labels)."""
    from plexora.plugins.scimap.server import headlines

    return _said_first(c.source) if c.source and headlines._name_base(c.source) else "Cell types"  # noqa: SLF001


def samples_said(c, column) -> str:
    """The values a Similarity compares as rows, in a title: "Images", "Donors", "Stages"."""
    from plexora.plugins.scimap.server import headlines, lexicon

    if column == c.image:
        return lexicon.words(c.mode)["Sample"] + "s"
    said = headlines.plural(2, headlines.column_title(column))
    return said[:1].upper() + said[1:]


def _similarity(c, o):
    """Images by composition is SCIMAP Pro's `pl.correlation(by="group")`, as before. The other three correlate
    the columns of a small table SCIMAP Pro makes first (`figures.similarity_table`): each kind's share in each
    sample (`pl.barplot`, the Stacked share's numbers), or each group's mean of each marker as a z-score per
    marker (`pl.heatmap`, on the layer the heatmap reads), drawn by `pl.correlation(by="marker")`."""
    compare, basis, sample = similar(c, o)
    clustered = _cluster(o, "cluster")
    images = _clean(o, "images") if sample == c.image else None
    if compare == "samples" and basis == "shares":
        return dict(by="group", groupBy=sample, condition=c.source, normalize=True, layer=None,
                    subsetGroups=images, clusterRows=clustered, clusterColumns=clustered)
    if basis == "shares":
        table = {"of": "shares", "rows": sample, "columns": c.source, "subset": images}
    else:
        layer, log = default_reading(c)
        table = {"of": "means", "rows": "markers", "columns": c.source if compare == "kinds" else sample,
                 "layer": None if layer == "X" else layer, "log": bool(log), "markers": list(c.markers),
                 "subset": images if compare == "samples" else None}
    return dict(by="marker", layer=None, clusterRows=clustered, clusterColumns=clustered, _table=table)


def _similarity_title(c, o):
    from plexora.plugins.scimap.server import lexicon

    compare, basis, sample = similar(c, o)
    who = kinds_said(c) if compare == "kinds" else samples_said(c, sample)
    if basis == "markers":
        return f"{who} by {lexicon.words(c.mode)['feature']} profile"
    return f"{who} by where they occur" if compare == "kinds" else f"{who} by composition"


#: Red near and blue far, through white: a distance matrix in the colors Distance against chance draws beside it
#: (owner, 2026-12-28), on the page and in the download alike (INTERPRETATION-R5-05). The white is only the middle of
#: the distances shown. A map of the tissue keeps `nearness`, whose middle does not vanish on a light image.
#: Reversed red-blue: negative (closer than chance) draws red. See `_distance("chance")`.
CHANCE_CMAP = "RdBu"
DISTANCE_CMAP = CHANCE_CMAP
#: The fewest cells of the target kind an image needs for a pair to be read (SCIMAP Pro's `minCells` default;
#: the headline's too, `headlines.DISTANCE_MIN_CELLS`).
DISTANCE_MIN_CELLS = 20


def _each_of(kinds) -> str:
    """The From types of a title: "CD8 T cell", "Treg cell", "cell of 2", "cell of A, B", "cell"."""
    if not kinds:
        return "cell"
    name = str(kinds[0])
    if len(kinds) > 1 or not any(ch.isalpha() for ch in name):
        return f"cell of {', '.join(map(str, kinds))}"
    return name if name.lower().endswith("cell") else f"{name} cell"


def min_cells(o) -> int:
    """The view's Fewest cells to measure to, as a whole number of 0 or more."""
    try:
        return max(0, int(round(float(o.get("target_cells")))))
    except (TypeError, ValueError):
        return DISTANCE_MIN_CELLS


def _distance(kind):
    def kw(c, o):
        images = [_one(c, o)] if kind == "one" else _clean(o, "images")
        out = dict(kind="distribution" if kind == "distribution" else "heatmap", label=c.label,
                   phenotype=c.source, imageId=c.image, unit=o.get("averaged") or "sample",
                   log=(o.get("scale") or "linear") == "log", distanceFrom=_clean(o, "from"),
                   distanceTo=_clean(o, "to"), minCells=min_cells(o),
                   subsetCol=c.image if images else None, subsetValue=images)
        if kind == "distribution":
            out.update(facetBy=_clean(o, "split"), **_length_kwargs(c))
            out.pop("unit")
        elif kind == "chance":
            # INTERPRETATION-R5-07: the ratio the headline quotes, log2 observed / expected.
            # Red is closer, as on Cell-cell interaction's neighbors against chance (more neighbors = red): the
            # default RdBu_r drew closer in blue, so the two heatmaps of one notebook read opposite for the same
            # pair. The numbers stay observed / expected, so the headline's "0.28x the distance" still matches.
            out.update(value="chance", log=None, unit=None, cmap=CHANCE_CMAP)
            out["clusterRows"] = out["clusterColumns"] = _cluster(o, "name")
            if c.significance and o.get("significant") and not images and not _significant_off(c):
                # The test across the replicates; with some images left out it is not theirs.
                out.update(significance=c.significance["key"], pVal=p_cut(o))
        else:
            out["clusterRows"] = out["clusterColumns"] = _cluster(o, "name")
            # BEGINNER-R5-10: the colour bar names its unit.
            out.update(cmap=DISTANCE_CMAP, **_length_kwargs(c))
        return out
    return kw


def _length_kwargs(c) -> dict:
    """What tells `pl.spatialDistance` the unit to draw in."""
    return {"distanceUnit": c.length_unit, **({"micronsPerUnit": _microns(c)} if _microns(c) else {})}


def _distance_has(name) -> bool:
    """Whether the installed SCIMAP Pro's `pl.spatialDistance` takes `name`."""
    from plexora.plugins.scimap.server import install

    return install.has_param("pl.spatialDistance", name)


#: The most bins of their own a person can type.
OWN_BINS = 40


def own_bins(o) -> list:
    """The far edges typed for Within distance ("10, 20, 50"), ascending, in `near_unit`; [] where none are set."""
    given = (o or {}).get("band_edges")
    out = set()
    for part in given if isinstance(given, list) else re.split(r"[\s,;]+", str(given or "")):
        try:
            v = float(part)
        except ValueError:
            continue
        if 0 < v < float("inf"):
            out.add(v)
    return sorted(out)[:OWN_BINS]


def whole_bins(c) -> tuple[float, int]:
    """`(reach, bins)` Within distance opens on: whole-number bins, twelve at most, that just cover the distance the step
    counted within, "10 bins to 10 µm" for one of 9.43 µm (owner, 2026-12-28)."""
    import math

    far = c.own_reach or NEAR_DEFAULT
    size = 10.0 ** math.floor(math.log10(far / 12))
    step = next(size * k for k in (1, 2, 5, 10, 20) if far / (size * k) <= 12)
    step = max(step, 1.0) if far >= 3 else step
    bins = max(1, math.ceil(far / step - 0.02))  # 12 µm kept as 37 px reads 12.025
    return float(f"{step * bins:.6g}"), bins


def within_of(c, o) -> dict:
    """What Within distance counts: the two sides, how far, in how many bands or in which (`edges`), and the unit it
    is set in. `micron`: what one stored unit is in µm, where the distances are stored in pixels of a known size."""
    def number(key, fallback):
        try:
            v = float((o or {}).get(key))
        except (TypeError, ValueError):
            return fallback
        return v if v > 0 and v == v else fallback

    whole = whole_bins(c)
    reach = number("reach", whole[0])  # typed in `near_unit`, whatever the plot is read in
    edges = own_bins(o) if _distance_has("bands") else []
    if edges:
        reach = edges[-1]
    if c.in_px and c.um_per_px:
        reach, edges = reach / c.um_per_px, [e / c.um_per_px for e in edges]
    return {"from": pair_value(c, o, "pair_from"), "to": pair_value(c, o, "pair_to"), "reach": reach, "edges": edges,
            "bands": min(200, max(1, int(round(number("bin_count", whole[1]))))), "unit": c.length_unit, "micron": _microns(c)}


def _within_distance(c, o):
    """SCIMAP Pro's `pl.spatialDistance(kind="within")`: read from the stored distances, nothing measured again."""
    w, images = within_of(c, o), _clean(o, "images")
    return dict(kind="within", label=c.label, phenotype=c.source, imageId=c.image, distanceFrom=w["from"],
                distanceTo=w["to"], maxDistance=w["reach"], nBins=w["bands"], **({"bands": w["edges"]} if w["edges"] else {}),
                unit="cell" if o.get("band_value") == "count" else "sample", micronsPerUnit=w["micron"],
                distanceUnit=None if w["micron"] else c.unit,
                subsetCol=c.image if images else None, subsetValue=images)


def _within_title(c, o):
    def said(name, bare, numbered):  # a cluster's number alone is no name
        return bare if not name else name if any(ch.isalpha() for ch in name) else f"{numbered} {name}"

    w, images = within_of(c, o), _clean(o, "images") or []
    return (f"{said(w['from'], 'Cells', 'Cells of')} within {round(w['reach'], 1):g} {w['unit']} of the nearest "
            f"{said(w['to'], 'cell type', 'cell of')}"
            + (f" in {images[0]}" if len(images) == 1 else ""))


def _distance_value(c, o) -> str:
    return "distance" if not c.shuffled or o.get("measured") == "distance" else "chance"


def _distance_images(c, o):
    """One row per pair, one column per image, group by group: whether a pair holds from image to image. The rows are
    the pairs furthest from chance whichever number is shown, so the two can be read side by side."""
    from plexora.plugins.scimap.server import results

    value, count = _distance_value(c, o), pair_count(o, IMAGE_PAIRS)
    out = dict(kind="images", value=value, label=c.label, phenotype=c.source, imageId=c.image, minCells=min_cells(o),
               groupBy=image_group(c, o), cmap=CHANCE_CMAP if value == "chance" else DISTANCE_CMAP,
               log=(value == "distance" and (o.get("scale") or "linear") == "log") or None, **_length_kwargs(c))
    lead = results.leading_pairs(c.ranked, count, _clean(o, "from"), _clean(o, "to"), directed=True)
    if lead:
        return {**out, "pairs": _pair_keys(lead)}
    return {**out, "topPairs": count, "distanceFrom": _clean(o, "from"), "distanceTo": _clean(o, "to")}


def _distance_images_title(c, o):
    by = image_group(c, o)
    said = "Distance against chance" if _distance_value(c, o) == "chance" else f"Median distance ({c.length_unit})"
    return said + " in each image" + (f", by {by}" if by else "")


def _distance_title(c, o):
    # Average = Images draws a median per image, then the mean of those (pl.spatialDistance unit="sample"): the
    # title said "Median distance" over a mean.
    if (o.get("averaged") or "sample") == "cell":
        return f"Mean distance to the nearest cell of each kind, every cell pooled ({c.length_unit})"
    if not c.many:
        return f"Median distance to the nearest cell of each kind ({c.length_unit})"
    return f"Mean of each image's median distance to the nearest cell of each kind ({c.length_unit})"


#: The steps whose maps show one pair of cell types.
PAIR_TOOLS = ("interaction", "distance")

#: "Every cell type" on one side of a pair (`pair_from`, `pair_to`): a value of its own, so it is kept with the
#: panel (an empty value is the default).
ALL_KINDS = "*"

#: A heatmap cell to the same pair on the tissue (the hover card's button and the click menu's first entry).
HOW_MANY_NEAR = {"label": "Count {y} near {x}", "view": "nearby", "set": {"pair_from": "y", "pair_to": "x"}}
SEE_IN_TISSUE = {"label": "See in tissue", "view": "tissue", "set": {"pair_from": "y", "pair_to": "x"}, "pair": True}
#: The same from a By image heatmap of interaction, whose rows are pairs ("From-To", as SCIMAP Pro labels them) and
#: whose columns are images: the page splits the row into the two cell types and opens that image.
SEE_IN_TISSUE_ROW = {"label": "See in tissue", "view": "tissue", "set": {}, "pair": "row"}


def _distance_to(c):
    """The cell type a distance map opens measured to: the step's closest pair against chance, else the first."""
    return c.top_pair[1] if c.top_pair else c.kinds[0] if c.kinds else ALL_KINDS


def pair_value(c, o, key):
    """One side of the pair a map shows: a cell type, or None for every type."""
    value = o.get(key)
    if c.tool == "distance" and o.get("target") in c.kinds and o.get("pair_to") == _distance_to(c):
        value = o["target"] if key == "pair_to" else ALL_KINDS  # a map kept from before pairs: its Distance to
    if isinstance(value, list):
        value = value[0] if len(value) == 1 else None
    return str(value) if value not in (None, "", ALL_KINDS) and str(value) in c.kinds else None


def pair_spec(c, o) -> dict:
    """What the page draws for a pair (scimapEmbed.js `pair`): the step, the two sides, the lines and the
    density, read on the page from `cells/<id>/pair.bin` (server/pairs.py)."""
    return {"tool": c.tool, "from": pair_value(c, o, "pair_from"), "to": pair_value(c, o, "pair_to"),
            "links": bool(o.get("links")), "density": c.tool in PAIR_TOOLS and bool(o.get("pair_density")),
            "unit": c.unit, **({"near": near_of(o)} if c.tool == "distance" else {})}


def near_of(o) -> float:
    """A distance's Near within as set (`near`), else NEAR_DEFAULT; never 0 or less."""
    try:
        v = float((o or {}).get("near"))
    except (TypeError, ValueError):
        return NEAR_DEFAULT
    return v if v > 0 and v == v else NEAR_DEFAULT


def _pair_title(c, o):
    a, b = pair_value(c, o, "pair_from"), pair_value(c, o, "pair_to")
    where = " in " + (_one(c, o) or "the tissue")
    if c.tool == "interaction":
        if a and b:
            return f"{a} next to {b}" + where
        if a or b:
            return f"{a or b} and its neighbors of every type" + where
        return _said_first(c.source) + where
    if b:
        return f"Distance ({c.length_unit}) from {('each ' + a) if a else 'each cell'} to the nearest {b}" + where
    if a:
        return f"The cell type nearest each {a}" + where
    return _said_first(c.source) + where


def _distance_map(c, o):
    to = pair_value(c, o, "pair_to")
    return _scatter(c, o, f"{c.label}:{to}" if to else c.source, scale=o.get("scale") if to else None)


CHANCE_TITLE = "Distance against chance (log2 observed / expected; below 0, red, closer)"
DISTANCE_DEFAULTS = {"target_cells": DISTANCE_MIN_CELLS}


def _cooccurrence(**fixed):
    def kw(c, o):
        out = dict(kind="heatmap", label=c.label, subsetPhenotype=_clean(o, "from"),
                   subsetNeighbourPhenotype=_clean(o, "to"),
                   clusterRows=_cluster(o, "name"), clusterColumns=_cluster(o, "name"))
        out.update(fixed)
        if out["kind"] == "network":
            out["customColors"] = _custom_colors(c, c.source)
        if out["kind"] != "heatmap":
            out.pop("clusterRows")
            out.pop("clusterColumns")
        if c.significance and out.get("summarizePlot") is not False and o.get("significant") \
                and not _significant_off(c):
            # The test across images (`tl.summarizeSamples`): the pairs at or above the cut grey out, and the
            # network keeps only the pairs below it. Off, every pair is drawn on its effect, as before.
            out.update(significance=c.significance["key"], pVal=p_cut(o))
        return out
    return kw


#: The cut Significant only starts from.
P_CUT = 0.05


def p_cut(o) -> float:
    """The Significant only cut, kept within the control's range."""
    try:
        value = float(o.get("pval") or P_CUT)
    except (TypeError, ValueError):
        value = P_CUT
    return min(P_MAX, max(0.001, value)) if value == value else P_CUT


#: Significant only and its cut: offered only on a step that tested its pairs across images.
SIGNIFICANCE = ("significant", "pval")
SIGNIFICANCE_DEFAULTS = {"significant": lambda c: bool((getattr(c, "significance", None) or {}).get("can_reach")),
                         "pval": P_CUT}
#: A pair matrix: with no pair under the cut it opens in color, said over the plot (all gray shows nothing).
MATRIX_SIGNIFICANCE = {**SIGNIFICANCE_DEFAULTS, "significant": lambda c: SIGNIFICANCE_DEFAULTS["significant"](c)
                       and not c.significance.get("none_pass")}


#: The most groups By image stands its images in, and the pairs each view opens with.
IMAGE_GROUPS_MAX = 12
RADII_PAIRS, IMAGE_PAIRS = 10, 30


def pair_count(o, default) -> int:
    try:
        return max(2, min(60, int(float((o or {}).get("pair_count") or default))))
    except (TypeError, ValueError):
        return default


def _by_image(c, o):
    """The pairs furthest from chance, one column per image, the images group by group: 40 cell types are 820
    pairs, and 300 images in name order show no pattern between groups."""
    from plexora.plugins.scimap.server import install

    out = _cooccurrence(summarizePlot=False)(c, o)
    if install.has_param("pl.spatialCooccurrence", "groupBy"):
        from plexora.plugins.scimap.server import results

        count = pair_count(o, IMAGE_PAIRS)
        lead = results.leading_pairs(c.ranked, count, _clean(o, "from"), _clean(o, "to"))
        if lead:
            # Named, so an "Unknown" never leads; From and To have chosen them already.
            out.update(pairs=_pair_keys(lead), subsetPhenotype=None, subsetNeighbourPhenotype=None)
        else:
            out["topPairs"] = count
        out["groupBy"] = image_group(c, o)
    return out


def _pair_keys(pairs) -> list:
    return [f"{a}{resultpairs.SEPARATOR}{b}" for a, b in pairs]


def image_group(c, o) -> str | None:
    named = (o or {}).get("image_group")
    return named if named in c.image_groups else None


#: The pairs the Share of tissue view opens with.
AREA_ROWS = 15


def _area_said(c, key) -> str:
    return tissueshare.named(key, c.tool, c.edge_of, c.group if c.tool == "boundary" else c.source)


def _area_pick(c, o) -> str | None:
    """The pair to draw, as the step named it: A and B are chosen apart, so it may be asked for either way round."""
    pick = str((o or {}).get("area_pair") or "")
    return next((k for k in (pick, tissueshare.turned(pick)) if k in c.area_pairs), next(iter(c.area_pairs), None))


def _area_plots(kind):
    """Whether this step looked for places in the tissue, and the installed SCIMAP Pro draws `kind` of them."""
    from plexora.plugins.scimap.server import install

    return lambda c: (bool(c.area_pairs) and install.has_kind(tissueshare.STEPS[c.tool]["plot"], kind)
                      and (c.areas_test is not None if kind == "samples" else c.many if kind == "chance" else True))


def _area_opened(c, o) -> dict:
    """The map's options, on the image where the pair drawn stands out most until the person picks an image."""
    if _clean(o, "image") or not c.path or not c.area_pairs:
        return o
    best = tissueshare.best_image(c.path, c.label, c.tool, _area_pick(c, o))
    return {**o, "image": best} if best else o


def _area_image(c, o) -> str:
    """The step's own image under the one on screen: itself, or the piece of tissue in it when the step ran by piece."""
    o = _area_opened(c, o)
    image = _one(c, o)
    if image in c.area_images or not c.area_images:
        return image
    from plexora.plugins.scimap.server import places

    held = places.held_in({"path": c.path, "image_column": c.image}, c.step_image, image) if c.path else []
    return next((name for name in held if name in c.area_images), c.area_image)


def places_spec(c, o) -> dict:
    """What the page draws of the places two types meet (scimapPlaces.js), read from `cells/<id>/places.bin`."""
    key = _area_pick(c, o)
    # The two types in the order they were chosen.
    asked = o.get("area_pair") if key and tissueshare.turned(o.get("area_pair") or "") == key else key
    a, _, b = str(asked or "").partition(resultpairs.SEPARATOR)
    return {"tool": c.tool, "key": key, "a": a, "b": b if c.tool == "interaction" else None,
            "said": _area_said(c, asked) if key else "", "squares": o.get("area_squares") is not False,
            "only": bool(o.get("area_only"))}


def _areas_tested(c) -> list:
    """The pairs the test across the images holds: one too few images could be read for has none, and SCIMAP Pro
    refuses the whole plot for it."""
    from plexora.plugins.scimap.server import results

    try:
        tested = results._uns_frame(c.path, c.areas_test["key"])  # noqa: SLF001
        # A pair no image could be read for is a row with no median.
        held = {str(k) for k, v in zip(tested.index, tested["median"]) if v is not None and v == v}
    except (KeyError, OSError):
        return c.area_pairs
    return [k for k in c.area_pairs if k in held or tissueshare.turned(k) in held]


def _area_kwargs(kind):
    def kw(c, o):
        out = dict(kind=kind, label=c.label)
        if kind == "samples":
            out.update(significance=c.areas_test["key"], pVal=P_CUT)
            shown = _areas_tested(c)[:pair_count(o, AREA_ROWS)]
        else:
            shown = [_area_pick(c, o)]
        if c.tool == "interaction":
            out["pairs"] = shown
        else:
            # One side of the edge at a time, as SCIMAP Pro draws it.
            place = (o.get("edge_place") if o.get("edge_place") in ("inner edge", "outer edge") else "outer edge") \
                if kind == "samples" else shown[0].rpartition(resultpairs.SEPARATOR)[2]
            held = _areas_tested(c) if kind == "samples" else shown
            types = [k.rpartition(resultpairs.SEPARATOR)[0] for k in held if k.endswith(resultpairs.SEPARATOR + place)]
            out.update(place=place, phenotypes=types[:pair_count(o, AREA_ROWS)] or None)
        if kind == "chance":
            by = image_group(c, o)
            out.update(groupBy=by, customColors=_custom_colors(c, by) if by else None)
        if kind == "map":
            out["image"] = _area_image(c, o)
            from plexora.plugins.scimap.server import install

            # On the cell-cell map it is about the cells with the other type near, which this argument is not.
            if c.tool == "boundary" and o.get("area_only") and install.has_param(tissueshare.STEPS[c.tool]["plot"], "onlyFound"):
                out["onlyFound"] = True
            out["customColors"] = _custom_colors(c, c.group if c.tool == "boundary" else c.source)
            if install.has_param(tissueshare.STEPS[c.tool]["plot"], "micronsPerUnit"):
                out.update(distanceUnit=c.length_unit, micronsPerUnit=_microns(c))
        return out
    return kw


def _area_title(kind):
    def title(c, o):
        of = tissueshare.STEPS[c.tool]["of"]
        does = "meet" if c.tool == "interaction" else "gather"
        if kind == "samples":
            unit = (c.areas_test or {}).get("unit") or "image"
            what = "two types meet" if c.tool == "interaction" else "each type gathers"
            return f"Share of the {of} where {what}, above chance, in each {unit}"
        name = _area_said(c, _area_pick(c, o))
        if kind == "chance":
            by = image_group(c, o)
            from plexora.plugins.scimap.server import headlines

            return f"{headlines._capital(name)}: share of the {of} where they {does}, against chance" + (f", by {by}" if by else "")
        return f"Where they {does}: {name}, in {_one(c, _area_opened(c, o)) or 'the tissue'}"
    return title


def _area_views(fn, of, name) -> tuple:
    """The three views of the tissue two types share, or of the edge a type gathers along."""
    side = ("edge_place",) if fn == "boundary" else ()
    return (
        View("areas", f"Share of {of}", f"In how much of the {of}, above chance, in each patient or image", "forest", fn,
             _area_kwargs("samples"), _area_title("samples"), controls=(*side, "pair_count"), quick=side,
             defaults={"pair_count": AREA_ROWS, **({"edge_place": "outer edge"} if side else {})},
             when=_area_plots("samples")),
        View("areas_chance", f"Share of {of} by image", "One of them in each image, beside what chance gives", "scatter", fn,
             _area_kwargs("chance"), _area_title("chance"), controls=("area_pair", "image_group"),
             quick=("area_pair", "image_group"),
             defaults={"area_pair": lambda c: _area_pick(c, {}),
                       "image_group": lambda c: c.images_by}, when=_area_plots("chance")),
        # The step's one tissue map more, with the images and the legend beside it (scimapPlaces.js); its call is SCIMAP
        # Pro's own map, for Figure Builder.
        View("areas_map", name, "One of them in one image, place by place", "map", fn,
             _area_kwargs("map"), _area_title("map"),
             controls=("area_pair", "image", "area_squares", "area_only", "points"), quick=("area_pair", "image"),
             on_plot=("area_pair", "area_squares", "area_only"), kind="embedding",
             defaults={"area_pair": lambda c: _area_pick(c, {}), "area_squares": True, "area_only": False, "points": 1.0},
             when=_area_plots("map")))


def _by_image_title(c, o):
    by = image_group(c, o)
    return "Neighbors against chance, in each image" + (f", by {by}" if by else "")


def _by_image_niches(c):
    from plexora.plugins.scimap.server import install

    return c.enriched and c.many and install.has_param("pl.domainEnrichment", "groupBy")


def _niches_by_image(c, o):
    by = image_group(c, o)
    # Images alike stand together inside their group: 300 in name order show no pattern.
    return dict(domains=c.label, label=f"{c.label}_enrichment", value="images", groupBy=by,
                subsetDomains=_clean(o, "groups"), clusterColumns=len(c.images) > 2 or None)


def _niches_by_image_title(c, o):
    by = image_group(c, o)
    return "How much of each image each neighborhood holds" + (f", by {by}" if by else "")


def _radii(c, o):
    from plexora.plugins.scimap.server import results

    count = pair_count(o, RADII_PAIRS)
    out = dict(kind="scale", label="spatialColocalization")
    lead = results.leading_pairs(c.ranked, count, _clean(o, "from"), _clean(o, "to"))
    return {**out, "pairs": _pair_keys(lead)} if lead else {**out, "topPairs": count}


#: The radii Across radii scores, in µm: touching, next to, signaling range, and a niche.
RADII_UM = (10.0, 20.0, 30.0, 50.0, 100.0)
#: The same in pixels, where their size is not known.
RADII = (20.0, 50.0, 100.0, 200.0)


def radii_of(c) -> tuple:
    """`(radii in the coordinates' unit, the same as shown, the unit shown)` of Across radii. The step's own radius
    is among them, so its scores are a point on each curve."""
    known = c.unit == "µm" or c.um_per_px
    scale = 1.0 if c.unit == "µm" else (c.um_per_px or 1.0)
    shown = list(RADII_UM if known else RADII)
    own = ((c.graph or {}).get("radius") or 0) * (scale if known else 1.0)
    if own and not any(abs(own - r) <= 0.05 * r for r in shown):
        shown = sorted(shown + [round(own, 1)])
    return [round(r / scale, 3) if known else r for r in shown], shown, "µm" if known else c.unit


def _has_splits(c):
    return bool(c.splits)


def _grouped(c, o):
    """Each image's shares side by side within the groups of a sample column, labelled "P01 · reactive" by the
    column naming each image (BIOLOGIST-R5-11), in the groups' natural order."""
    from plexora.plugins.scimap.server import install

    by = _clean(o, "groupby") or (c.splits[0] if c.splits else None)
    named = c.name_by if c.name_by and by == c.by else None
    out = dict(xAxis=named or c.image, yAxis=c.source, method="percent", groupBy=by,
               _sort=None if named else _sorted_by(c, o), _axis=_axis_word(c, c.image) if not named else None,
               subsetYAxis=_clean(o, "groups"), orderYAxis=_order(c, c.source, _clean(o, "groups")),
               color=_custom_colors(c, c.source))
    if by and install.has_param("pl.barplot", "tickFormat"):
        out["tickFormat"] = "{x} · {group}"
    return out


PAIR = {"x": "to", "y": "from"}
TABLE = View("table", "Table", "The numbers, sortable", "table", None, kind="table")


def _related_kw(c, o):
    """What Related clusters reads: the clusters, the heatmap's reading, the markers shown and the tree's source
    (related.payload). Not a SCIMAP Pro plot: the page draws it. Related neighborhoods compares by cell types
    (`compare`, related.kinds_payload over `source`) unless Compare by says Markers."""
    r = resolve(c, o)
    tree_from = o.get("tree_from") if o.get("tree_from") in ("default", "shown") else "default"
    # Show: every feature (the default) or the differing ones (owner, 2026-12-22; related.pick_of).
    pick = o.get("related_pick") if o.get("related_pick") in ("all", "differing") else None
    if c.tool == "neighborhoods" and o.get("compare_by") != "markers" and c.source:
        shown = [k for k in (_clean(o, "related_kinds") or []) if k in c.kinds]
        return dict(column=c.group, compare="kinds", source=c.source, shown=shown or None, tree_from=tree_from,
                    pick=pick)
    shown = [m for m in (_clean(o, "related_markers") or []) if m in c.markers]
    return dict(column=c.group, layer=r["layer"], log=r["log"], shown=shown or None, tree_from=tree_from,
                compare="markers", pick=pick)


#: Clustering's clusters ordered by a tree of their mean expression, a small heatmap of the markers that set them
#: apart, each one's stability and cells, and under it the groups a cut of the tree proposes to merge (merged by
#: naming them in Name the clusters, never by reclustering). Drawn by the page (scimapRelated.js) from
#: `related.payload`.
RELATED = View("related", "Related clusters", "Which clusters look alike, and which to merge", "tree", None,
               _related_kw, "Related clusters", controls=("related_markers", "related_pick", "tree_from"),
               # Markers and Show sit beside Cut the tree into, on the plot (owner, 2026-12-22).
               on_plot=("related_markers", "related_pick"),
               defaults={"tree_from": "default"}, kind="related",
               when=lambda c: c.tool == "cluster" and bool(c.group) and len(c.groups) > 1 and bool(c.markers))

#: Cell types from gates' tree (owner, 2027-01-02): the same view, the cell types in place of the clusters, with the
#: "(likely)" ones and the kinds of one type joined in a click (`related.families`).
RELATED_TYPES = replace(RELATED, name="Related cell types", hint="Which cell types look alike, and which to merge",
                        title="Related cell types",
                        when=lambda c: c.tool == "celltypes" and bool(c.group) and len(c.groups) > 1 and bool(c.markers))

#: Neighborhoods' tree (owner, 2026-12-16): the same view as Related clusters, the neighborhoods compared by their
#: cell-type make-up (default) or their marker means, merged by naming them in Name the neighborhoods.
RELATED_NEIGHBORHOODS = View("related", "Related neighborhoods", "Which neighborhoods look alike, and which to merge",
                             "tree", None, _related_kw, "Related neighborhoods",
                             controls=("compare_by", "related_kinds", "related_markers", "related_pick", "tree_from"),
                             on_plot=("related_kinds", "related_markers", "related_pick"),
                             defaults={"tree_from": "default", "compare_by": "kinds"}, kind="related",
                             when=lambda c: c.tool == "neighborhoods" and bool(c.group) and len(c.groups) > 1
                             and (bool(c.source) or bool(c.markers)))

def _two(c, o) -> tuple:
    """Two markers' pair: the ones chosen, else the first two a plot opens on."""
    first = _clean(o, "markerA") or next(iter(c.opening), "")
    return first, _clean(o, "markerB") or next((m for m in c.opening if m != first), "")


#: Marker views of the values themselves, not of the groups: offered by Marker expression and by every
#: labelling step (Cell types from gates, Clustering), so the guided gates route needs no Marker expression step
#: to see them (owner 2026-12-11).
MARKER_VIEWS = (
    View("correlation", "{Feature} correlation", "Which {features} rise and fall together", "grid", "correlation",
         lambda c, o: _matrix_kw(c, o, by="marker", subsetMarkers=_clean(o, "markers") or c.opening,
                                 clusterRows=_cluster(o, "cluster"), clusterColumns=_cluster(o, "cluster")),
         lambda c, o: "Correlation between " + (f"the {len(c.opening)} genes with the most counts"
                                                if len(c.opening) < len(c.markers) and not c.asked and not _clean(o, "markers")
                                                else "{features}"),
         controls=("markers", "layer", "log", "order"),
         axes={"x": "marker", "y": "marker"},
         defaults={"order": "cluster", **READING},
         actions=({"label": "{y} against {x}", "view": "two", "set": {"markerA": "y", "markerB": "x"}},)),
    View("two", "Two {features}", "The density of one {feature} against another", "density", "densityPlot2D",
         lambda c, o: _matrix_kw(c, o, markerA=_two(c, o)[0], markerB=_two(c, o)[1],
                                 subset=_clean(o, "images"), imageId=c.image, **_gates_kw(c, o)),
         lambda c, o: "{} against {}".format(*_two(c, o)),
         controls=("markerA", "markerB", "images", "layer", "log"), quick=("markerA", "markerB"),
         defaults={"markerA": lambda c: _two(c, {})[0], "markerB": lambda c: _two(c, {})[1], **READING}, when=lambda c: len(c.markers) > 1),
    View("histograms", "Histograms", "Each {feature}'s distribution over all cells", "hist", "distPlot",
         lambda c, o: _hist(c, o), lambda c, o: _hist_title(c, o), controls=("markerA", "images", "layer", "log"),
         quick=("markerA",), defaults={"markerA": lambda c: _hist_marker(c, {}), **READING}),
)


CATALOGUE = {
    "groups": (
        HEATMAP, DOTPLOT, ABOVE_GATE, VIOLIN, _tissue(), SIZES, RELATED, RELATED_TYPES, *MARKER_VIEWS,
    ),
    "embedding": (
        # Drawn by the page from every cell (scimapEmbed.js); downloads as
        # SCIMAP Pro's pl.umap.
        View("embedding", "Embedding", "Every cell on the UMAP", "scatter", "umap",
             lambda c, o: dict(colorBy=_chosen_color(c, o, c.color), basis=c.label,
                               customColors=_custom_colors(c, _chosen_color(c, o, c.color)),
                               **_gene(c, _chosen_color(c, o, c.color))),
             lambda c, o: "UMAP" + (f" colored by {_color_said(c, _chosen_color(c, o, c.color))}"
                                    if _chosen_color(c, o, c.color) else ""),
             controls=("points",), defaults={"points": 1.0}, kind="embedding"),
        UMAP_TISSUE,
    ),
    "composition": (
        # One image: a bar per kind. The per-image views would draw one bar (PR-5).
        View("kinds", "Cells of each kind", "How many cells of each kind", "columns", "barplot",
             lambda c, o: dict(xAxis=c.source, yAxis=c.image, method="absolute",
                               subsetXAxis=_clean(o, "groups"), orderXAxis=_order(c, c.source, _clean(o, "groups")),
                               horizontal=o.get("horizontal") == "h" or None, color=_custom_colors(c, c.image)),
             "Cells of each kind", controls=("groups", "horizontal"), axes={"x": "group"},
             when=lambda c: not c.many and not c.per),
        View("stacked", "Stacked share", "Share of each kind in each image", "stacked", "barplot",
             _composition("percent"), _share_title,
             controls=("sample", "images", "groups", "sort_by", "horizontal"), quick=("sort_by",),
             defaults={"sample": lambda c: c.image, "sort_by": ""}, axes={"x": "image", "series": "group"},
             when=lambda c: not c.per),
        # Split by another column (owner, 2026-12-05): the same views with its values where the images stand.
        # One id each, so a kept panel opens on the split's own variant.
        View("stacked", "Stacked share", "Share of each kind in each value of the split", "stacked", "barplot",
             _split_bars("percent"), lambda c, o: f"Share of cells per {c.per_noun}{_apart(c, o)}",
             controls=("images", "groups", "horizontal"), axes={"series": "group"}, when=lambda c: bool(c.per)),
        View("counts", "Counts", "Cells of each kind in each image", "columns", "barplot",
             _composition("absolute"), lambda c, o: "Cells of each kind" + _per_said(c, o),
             controls=("sample", "images", "groups", "sort_by", "horizontal"), quick=("sort_by",),
             defaults={"sample": lambda c: c.image, "sort_by": ""}, axes={"x": "image", "series": "group"},
             when=lambda c: not c.per),
        View("counts", "Counts", "Cells of each kind in each value of the split", "columns", "barplot",
             _split_bars("absolute"), lambda c, o: f"Cells of each kind per {c.per_noun}{_apart(c, o)}",
             controls=("images", "groups", "horizontal"), axes={"series": "group"}, when=lambda c: bool(c.per)),
        View("where", "Where each kind is", "Which images each kind comes from", "hbars", "barplot",
             lambda c, o: dict(xAxis=c.source, yAxis=c.image, method="percent",
                               subsetXAxis=_clean(o, "groups"), subsetYAxis=_clean(o, "images"),
                               orderXAxis=_order(c, c.source, _clean(o, "groups")),
                               horizontal=o.get("horizontal") == "h" or None, color=_custom_colors(c, c.image)),
             "Where each kind of cell is", controls=("groups", "images", "horizontal"),
             axes={"x": "group", "series": "image"}, when=lambda c: c.many and not c.per),
        View("where", "Where each kind is", "Which values of the split each kind comes from", "hbars", "barplot",
             _split_where, lambda c, o: f"Where each kind of cell is, by {c.per_noun}{_apart(c, {**o, '_of': 'source'})}",
             controls=("groups", "images", "horizontal"), axes={"x": "group"}, when=lambda c: bool(c.per)),
        # Split by ROIs, neighborhoods or aggregates: SCIMAP Pro's sp.roiEnrichment, drawn as Cell types by ROI
        # draws it (pl.volcano kind="bars"; p ranks within an image and is not drawn).
        # Tested across the images: one value of the split at a time with every patient behind it, one cell type
        # patient by patient, and every value at once.
        View("contrast", "Across samples", "Each cell type there against the reference, with every patient", "forest",
             "roiContrast",
             lambda c, o: dict(kind="samples", label=c.enrichment, significance=c.significance["key"], pVal=P_CUT,
                               roi=_region(c, o), top=pair_count(o, CONTRAST_ROWS)),
             _region_title, controls=("region", "pair_count"), quick=("region",),
             defaults={"region": lambda c: _region(c, {}), "pair_count": CONTRAST_ROWS},
             when=_contrast_drawn("samples")),
        View("patients", "Sample by sample", "One cell type in both, a point per patient", "scatter", "roiContrast",
             _contrast_pairs, _pairs_title, controls=("feature", "region", "image_group"),
             quick=("feature", "region", "image_group"),
             defaults={"feature": lambda c: _region_kind(c, {}), "region": lambda c: _region(c, {}),
                       "image_group": ""},
             when=_contrast_drawn("pairs")),
        View("regions", "Every one at once", "Each cell type in each value of the split", "grid", "roiContrast",
             lambda c, o: dict(kind="heatmap", label=c.enrichment, significance=c.significance["key"], pVal=P_CUT,
                               top=pair_count(o, 60)),
             lambda c, o: f"Cell types in each {c.per_noun}, against {_set_against(c)}",
             controls=("pair_count",), defaults={"pair_count": 60}, when=_contrast_drawn("heatmap")),
        View("enrichment", "Against the whole image", "Each value's cell types against its whole image",
             "hbars", "volcano", lambda c, o: dict(label=c.enrichment, kind="bars", groupBy="roi", names="feature"),
             lambda c, o: f"Cell types in each {c.per_noun} against the whole image (log2 observed / expected)",
             # Drawn without a test across the images, or by a SCIMAP Pro without pl.roiContrast.
             when=lambda c: bool(c.enrichment) and not (c.contrast or {}).get("reference")
             and not _contrast_drawn("samples")(c)),
        View("grouped", "Grouped by a sample column", "Images side by side within each group of samples",
             "grouped", "barplot", _grouped,
             lambda c, o: _share_title(c, {**o, "sample": None}).split(", most ")[0] + ", by "
             + (_clean(o, "groupby") or (c.splits[0] if c.splits else ""))
             + (_per_said(c, {**o, "sample": None}).partition(" per image")[2]),
             controls=("groupby", "groups", "sort_by"), quick=("groupby", "sort_by"), defaults={"sort_by": ""},
             axes={"x": "image", "series": "group"},
             when=lambda c: _has_splits(c) and not c.per),
        # Owner, 2026-12-06: images, or cell types, compared by their composition or their marker profile.
        View("similarity", "Similarity", "Which images, or which kinds, are alike", "grid", "correlation",
             # No quick segments: the plot bar's 100 px segment cuts "Images | Clusters" to "Ima… | Clu…".
             _similarity, _similarity_title, controls=("compare", "basis", "sample", "images", "order"),
             defaults={"order": "cluster", "compare": "samples", "basis": "shares", "sample": lambda c: c.image},
             when=lambda c: len(c.images) > 2 and not c.per),
        # BIOLOGIST-09: a Cell types step's named states, as the share of each type's cells in each state, per image.
        View("states", "States within each type", "The share of each cell type's cells in each state, per image",
             "grouped", "barplot",
             lambda c, o: dict(xAxis=c.state_of, yAxis=c.source, groupBy=c.image if c.many else None,
                               method="percent", subsetXAxis=_clean(o, "groups"),
                               subsetGroupBy=_clean(o, "images"), color=_custom_colors(c, c.source)),
             lambda c, o: "Share of each type's cells in each state" + (", per image" if c.many else ""),
             controls=("images",), axes={"x": "group", "series": "group"}, when=lambda c: bool(c.state_of)),
        # BIOLOGIST-10: SCIMAP Pro's `tl.cellDensity`, the tissue area being the squares that hold a cell.
        View("density", "Cells per mm²", "Cells of each kind per mm² of tissue, per image", "columns", None,
             _density_bars, _density_title, controls=("sample", "image_group", "images", "groups", "sort_by"),
             quick=("image_group", "sort_by"), defaults={"sample": lambda c: c.image, "sort_by": "", "image_group": ""},
             axes={"x": "image", "series": "group"}, kind="lines", when=lambda c: bool(c.density) and c.many),
        # One image has one bar: its numbers instead.
        View("density", "Cells per mm²", "Cells of each kind per mm² of tissue", "table", "cellDensity", _density_table,
             _density_table_title, kind="rows", when=lambda c: bool(c.density) and not c.many),
        View("density_table", "Per mm² table", "Cells per mm² and the tissue area of each image, as numbers", "table", "cellDensity",
             _density_table, _density_table_title,
             kind="rows", when=lambda c: bool(c.density) and c.many),
        View("pies", "Pies", "One pie per image", "pie", "pie",
             lambda c, o: dict(phenotype=c.source, groupBy=c.image, subsetPhenotype=_clean(o, "groups"),
                               subsetGroupBy=_clean(o, "images"), colors=_custom_colors(c, c.source)),
             lambda c, o: "Share of cells" + (" per image" if c.many else ""),
             controls=("images", "groups"), kind="image", when=lambda c: not c.per),
        TABLE,
    ),
    "expression": (
        # Two values of a region-like Group by compared (owner, 2026-12-05): Expression between ROIs' test,
        # SCIMAP Pro's sp.roiPseudobulkDE, each sample counted once; its table beside it.
        View("contrast", "Two ROIs", "Each {feature}'s difference between the two, in each cell type", "grid",
             "roiContrast",
             lambda c, o: dict(kind="heatmap", label=(c.compared or {}).get("label"), pVal=P_CUT,
                               top=pair_count(o, CONTRAST_MARKERS)),
             lambda c, o: "{} against {}{}".format((c.compared or {}).get("target"), (c.compared or {}).get("reference"),
                                                   ", in each cell type" if c.within else ""),
             controls=("pair_count",), axes={"x": "within", "y": "marker"}, defaults={"pair_count": CONTRAST_MARKERS},
             when=_contrast_drawn("heatmap"),
             actions=({"label": "Patient by patient", "view": "patients", "set": {"feature": "y", "within": "x"}},)),
        View("patients", "Sample by sample", "One {feature} in both, a point per patient", "scatter", "roiContrast",
             _contrast_pairs, _pairs_title, controls=("feature", "within", "image_group"),
             quick=("feature", "within", "image_group"),
             defaults={"feature": lambda c: _compared_marker(c, {}), "within": lambda c: _compared_within(c, {}),
                       "image_group": ""},
             when=_contrast_drawn("pairs")),
        View("volcano", "Between two values", "Each {feature}'s difference between the two, against its adjusted p",
             "scatter", "volcano",
             lambda c, o: dict(label=(c.compared or {}).get("label"), kind="volcano", pValue="pval_adj", top=10),
             lambda c, o: "{} against {}: difference against adjusted p".format(
                 (c.compared or {}).get("target"), (c.compared or {}).get("reference")),
             when=lambda c: bool(c.compared)),
        replace(TABLE, hint="The test's numbers, sortable", when=lambda c: bool(c.compared)),
        HEATMAP, DOTPLOT, ABOVE_GATE, VIOLIN,
        # How brightly one kind of cell stains, sample by sample: the others pool every image (2026-12-27).
        View("by_image", "By image", "Each {feature} in one kind of cell, image by image", "grid", None, _by_sample,
             _by_sample_title, controls=("within", "image_group", "markers", "sort_by", "layer", "log"),
             quick=("within", "image_group", "sort_by"), kind="lines", axes={"x": "image", "y": "marker"},
             defaults={"within": lambda c: WITHIN_ALL, "image_group": "", "sort_by": "", **READING},
             when=lambda c: c.many and bool(c.group) and bool(c.markers)),
        # Whether the same cells carry a marker in every image: it took a script (2026-12-30).
        View("by_type", "Type by image", "One {feature} in every cell type, image by image", "grid", None, _by_type,
             _by_type_title, controls=("one_marker", "image_group", "layer", "log"), quick=("one_marker", "image_group"),
             kind="lines", axes={"x": "image", "y": "group"},
             defaults={"one_marker": lambda c: (c.asked or c.markers or [None])[0], "image_group": "", **READING},
             when=lambda c: c.many and 1 < len(c.groups) and bool(c.markers)
             and len(c.groups) * len(c.markers) <= TYPES_READ),
        *MARKER_VIEWS,
    ),
    "distance": (
        # INTERPRETATION-R5-07, BEGINNER-R5-10: with shuffles the step opens on the ratio its headline quotes;
        # the distance itself is the second view.
        View("chance", "Against chance", "Every pair against the shuffled labels", "grid", "spatialDistance",
             _distance("chance"), lambda c, o: CHANCE_TITLE,
             controls=("images", "from", "to") + SIGNIFICANCE + ("target_cells", "order"),
             quick=("images",), axes=PAIR, when=lambda c: c.shuffled,
             defaults={**DISTANCE_DEFAULTS, **MATRIX_SIGNIFICANCE},
             actions=(SEE_IN_TISSUE,
                      {"label": "This pair in each image", "view": "images", "set": {"from": "y", "to": "x"}},
                      {"label": "Distribution for this pair", "view": "distribution", "set": {"from": "y", "to": "x"}},
                      HOW_MANY_NEAR, {"label": "From {y} to every cell type", "set": {"from": "y", "to": None}})),
        View("matrix", "Matrix", "Every pair at once", "grid", "spatialDistance", _distance("matrix"),
             _distance_title, controls=("images", "from", "to", "averaged", "scale", "target_cells", "order"),
             quick=("images", "scale"), axes=PAIR, defaults=dict(DISTANCE_DEFAULTS),
             actions=(SEE_IN_TISSUE,
                      {"label": "Distribution for this pair", "view": "distribution", "set": {"from": "y", "to": "x"}},
                      HOW_MANY_NEAR, {"label": "From {y} to every cell type", "set": {"from": "y", "to": None}})),
        View("distribution", "Distribution", "The spread behind a median", "violin", "spatialDistance",
             _distance("distribution"),
             lambda c, o: f"Distance from each {_each_of(_clean(o, 'from'))}"
             + (f" to the nearest {', '.join(o['to'])}" if _clean(o, "to") else " to the nearest cell of each kind")
             + f" ({c.length_unit})",
             controls=("from", "to", "split", "images", "scale", "target_cells"), quick=("from", "to", "split", "scale"),
             axes={"x": "to"}, defaults=dict(DISTANCE_DEFAULTS)),
        # How many of one type have another within a distance, band by band, with each image's numbers under it.
        View("nearby", "Within distance", "How many cells of one type have another nearby", "hist", "spatialDistance",
             _within_distance, _within_title,
             controls=("pair_from", "pair_to", "images", "band_edges", "band_value"),
             quick=("pair_from", "pair_to", "band_edges", "band_value"), when=lambda c: _distance_has("maxDistance"),
             defaults={"pair_from": lambda c: c.top_pair[0] if c.top_pair else ALL_KINDS, "pair_to": _distance_to,
                       "reach": lambda c: whole_bins(c)[0], "bin_count": lambda c: whole_bins(c)[1],
                       "band_value": lambda c: "share" if c.many else "count"}),
        View("images", "By image", "The pairs furthest from chance, in each image", "grid", "spatialDistance",
             _distance_images, _distance_images_title,
             controls=("image_group", "pair_count", "from", "to", "measured", "scale", "target_cells"),
             quick=("image_group", "pair_count", "measured"), axes={"x": "image", "y": "pair"},
             when=lambda c: c.many and _distance_has("groupBy"),
             defaults={**DISTANCE_DEFAULTS, "image_group": lambda c: c.images_by,
                       "pair_count": IMAGE_PAIRS, "measured": "chance", "scale": "log"},
             actions=(SEE_IN_TISSUE_ROW,)),
        View("byimage", "One image", "One image's matrix at a time", "grid", "spatialDistance", _distance("one"),
             lambda c, o: f"Median distance in {_one(c, o)} ({c.length_unit})",
             controls=("image", "from", "to", "scale", "target_cells", "order"),
             quick=("image", "scale"), axes=PAIR, when=lambda c: c.many, defaults=dict(DISTANCE_DEFAULTS),
             actions=(SEE_IN_TISSUE,
                      {"label": "Distribution for this pair", "view": "distribution", "set": {"from": "y", "to": "x"}})),
        # One pair on the tissue: each From cell coloured by its stored distance to the nearest To cell, the To
        # cells in their own colour (server/pairs.py, scimapEmbed.js `pair`).
        View("tissue", "Tissue map", "One pair on the tissue: each cell by its distance to the nearest of a type",
             "map", "spatialScatterPlot", _distance_map, _pair_title,
             controls=("pair_from", "pair_to", "image", "scale", "links", "pair_density", "near", "points"),
             quick=("pair_from", "pair_to", "image", "scale"),
             on_plot=("pair_from", "pair_to", "scale", "links", "pair_density"),
             # Opened on the pair the step found closest against chance (interaction's opens on its most enriched).
             # Nearest links on (owner, 2026-12-11): drawn once they can be told apart, as interaction's are. Density
             # (near cells per area, owner 2026-12-22) opens off: its heat under the cells reads against red-near.
             defaults={"points": 1.0, "pair_from": lambda c: c.top_pair[0] if c.top_pair else ALL_KINDS,
                       "pair_to": _distance_to, "links": True, "scale": "log", "cmap": "nearness", "pair_density": False,
                       "near": NEAR_DEFAULT},
             kind="embedding", when=lambda c: bool(c.images) and bool(c.source)),
    ),
    "interaction": (
        View("matrix", "Matrix", "Every pair against chance", "grid", "spatialCooccurrence", _cooccurrence(),
             "Neighbors against chance (log2 ratio: above 0 more, below 0 fewer)",
             controls=("from", "to") + SIGNIFICANCE + ("order",), axes=PAIR, defaults=dict(MATRIX_SIGNIFICANCE),
             actions=(SEE_IN_TISSUE,
                      {"label": "This pair in each image", "view": "byimage", "set": {"from": "y", "to": "x"}},
                      {"label": "{y} with every cell type", "set": {"from": "y", "to": None}})),
        View("network", "Network", "The pairs that stand out, as a graph", "network", "spatialCooccurrence",
             _cooccurrence(kind="network"), "Pairs that are neighbors more or less than chance",
             controls=("from", "to") + SIGNIFICANCE, defaults=dict(MATRIX_SIGNIFICANCE)),
        View("byimage", "By image", "The scores of each image", "grid", "spatialCooccurrence",
             _by_image, _by_image_title,
             controls=("image_group", "pair_count", "from", "to"), quick=("image_group", "pair_count"),
             axes={"x": "to", "y": "from"}, when=lambda c: c.many,
             defaults={"image_group": lambda c: c.images_by,
                       "pair_count": IMAGE_PAIRS},
             actions=(SEE_IN_TISSUE_ROW,)),
        View("radii", "Across radii", "Whether a pair holds from touching to a whole region", "radii",
             "spatialCooccurrence", _radii, "Neighbors against chance, by radius",
             controls=("pair_count", "from", "to"), quick=("pair_count",), defaults={"pair_count": RADII_PAIRS},
             kind="compute", cost="a few seconds; about a minute for a million cells"),
        *_area_views("spatialCooccurrence", "tissue", "Where they meet"),
        # One pair on the tissue: the cells with a partner of the other type bright, those without one pale, the
        # step's own edges between them (server/pairs.py, scimapEmbed.js `pair`).
        View("tissue", "Tissue map", "One pair on the tissue: the cells with a neighbor of the other type",
             "map", "spatialScatterPlot", lambda c, o: _scatter(c, o, c.source), _pair_title,
             controls=("pair_from", "pair_to", "image", "links", "pair_density", "points"),
             quick=("pair_from", "pair_to", "image"), on_plot=("pair_from", "pair_to", "links", "pair_density"),
             # Opened on the pair the step found most enriched, so the map shows a pair (owner, 2026-12-11).
             defaults={"points": 1.0, "pair_from": lambda c: c.top_pair[0] if c.top_pair else ALL_KINDS,
                       "pair_to": lambda c: c.top_pair[1] if c.top_pair else ALL_KINDS, "links": True,
                       "pair_density": True},
             kind="embedding", when=lambda c: bool(c.images) and bool(c.source)),
    ),
    "neighborhoods": (
        # BIOLOGIST-13, COMPUTATIONAL-R5-08 (WP32): the default view is each neighborhood against the tissue,
        # so a neighborhood holding the tissue's own mix reads white, not as a niche; raw shares come second.
        View("enrichment", "Against the tissue", "Each neighborhood's cell kinds against the whole tissue",
             "grid", "domainEnrichment",
             lambda c, o: dict(domains=c.label, label=f"{c.label}_enrichment",
                               subsetDomains=_clean(o, "groups")),
             ENRICHMENT_TITLE, controls=("groups",), axes={"y": "group", "x": "kind"}, actions=(SHOW_ON_IMAGE,),
             when=lambda c: c.enriched and bool(c.source)),
        View("holds", "What each holds", "The kinds of cell in each neighborhood", "stacked", "barplot",
             lambda c, o: dict(xAxis=c.group, yAxis=c.source, method="percent",
                               subsetXAxis=_clean(o, "groups"),
                               orderXAxis=_order(c, c.group, _clean(o, "groups")),
                               horizontal=o.get("horizontal") == "h" or None,
                               color=_custom_colors(c, c.source)),
             "What each neighborhood holds", controls=("groups", "horizontal"),
             axes={"x": "group", "series": "kind"}, when=lambda c: bool(c.source)),
        _tissue("Tissue map", "Where each neighborhood is"),
        # Which images hold each neighborhood (2026-12-26): one column per image, group by group. Sizes by image
        # stacks an image per color, 43 of them over a cohort.
        View("byimage", "By image", "How much of each image each neighborhood holds", "grid", "domainEnrichment",
             _niches_by_image, _niches_by_image_title, controls=("image_group", "groups"), quick=("image_group",),
             axes={"y": "group", "x": "image"},
             actions=({"label": "Show {y} in {x}", "view": "overlay", "set": {"group": "y", "image": "x"}},),
             defaults={"image_group": lambda c: c.images_by},
             when=_by_image_niches),
        View("markers", "{Feature} heatmap", "Mean of each {feature} in each neighborhood", "grid", "heatmap", _heatmap,
             "Mean expression by neighborhood", controls=("groups", "markers", "layer", "log", "standard", "order"),
             axes={"x": "marker", "y": "group"}, defaults={"order": "cluster", "layer": "X", "log": False}),
        RELATED_NEIGHBORHOODS,
        View(SIZES.id, "Sizes by image", SIZES.hint, SIZES.icon, SIZES.fn, SIZES.kw, SIZES.title,
             controls=SIZES.controls, axes=SIZES.axes, defaults=SIZES.defaults,
             # By image shows the same over many of them, and the table under the plots their sizes.
             when=lambda c: not (_by_image_niches(c) and _one_bar(c, {}))),
        View("voronoi", "Voronoi tiles", "Each cell's tile, colored by neighborhood", "voronoi", "voronoi",
             lambda c, o: dict(colorBy=c.group, subset=[_one(c, o)], xCoordinate=c.x, yCoordinate=c.y,
                               imageId=c.image, colors=_custom_colors(c, c.group)),
             lambda c, o: f"Neighborhoods in {_one(c, o)}", controls=("image",), quick=("image",), kind="image",
             when=lambda c: bool(c.images)),
    ),
}
# -- the steps added for a first analysis -------------------------------------

def _pick_group(c, o):
    """The one group a view narrows to, or None for every group (never an
    arbitrary first one: PR-3)."""
    value = _clean(o, "group")
    return value if value in c.groups else None


def _hist_marker(c, o):
    """The one marker Histograms draws (the plot shows one at a time)."""
    return _clean(o, "markerA") or next(iter(_clean(o, "markers") or []), None) or c.top \
        or next(iter(c.opening), None)


def _hist(c, o):
    one = _hist_marker(c, o)
    return _matrix_kw(c, o, markers=[one] if one else None, subset=_clean(o, "images"), imageId=c.image,
                      **_gates_kw(c, o))


def _hist_title(c, o):
    return f"Distribution of {_hist_marker(c, o) or 'each marker'}"


#: What a Top markers panel can rank by, and its axis title.
RANKS = {"auroc": "AUROC (0.5 = no difference)", "score": "Score", "logFC": "log fold change"}

#: Top markers' settings, every display.
RANKED_CONTROLS = ("top", "floor", "all", "groups", "markers", "rank", "sort", "values", "density")


def _ranked_groups(c, o):
    """The groups a Top markers view shows: the ones chosen, else the older one-group setting, else every one."""
    chosen = [g for g in (o.get("groups") or []) if g in c.groups]
    if chosen:
        return chosen
    one = _pick_group(c, o)
    return [one] if one else None


def _ranked_kw(style):
    """SCIMAP Pro's `pl.rankFeatures` for a Top markers view, with the page's rule (scimapMarkers.js): never a
    stain or a control probe, a group's top only above the floor (AUROC 0.5) and from `topmarkers.PREVALENCE`
    of its cells. A SCIMAP Pro before `style="dots"` takes only the first four (`figures.export` says so)."""
    from plexora.plugins.scimap.server import install, topmarkers

    def kw(c, o):
        rank = o.get("rank") if o.get("rank") in RANKS else "auroc"
        out = dict(label=c.label, groups=_ranked_groups(c, o), nFeatures=int(o.get("top") or 5), sortBy=rank)
        if not install.has_param("pl.rankFeatures", "minPct"):
            return out
        floor = float(o.get("floor") or 0.5) if rank == "auroc" else 0.0
        markers = [m for m in (o.get("markers") or []) if m in c.markers]
        out.update(style=style, minValue=floor, minPct=topmarkers.PREVALENCE, exclude=list(c.hidden) or None,
                   order=o.get("sort") if o.get("sort") in ("group", "best", "name") else "group",
                   colors=_custom_colors(c, c.group), showValues=o.get("values") is not False,
                   features=markers or ([m for m in c.markers if m not in set(c.hidden)] if o.get("all") else None))
        return out
    return kw


def _ranked(view_id, name, hint, icon, style):
    return View(view_id, name, hint, icon, "rankFeatures", _ranked_kw(style),
                lambda c, o: "Top markers of each group" if not _ranked_groups(c, o)
                else "Top markers of " + ", ".join(_ranked_groups(c, o)),
                controls=RANKED_CONTROLS, kind="markers",
                # One statistic in the headline, the plot and its scale (INTERPRETATION-R5-08, UX-R5-18): AUROC, as
                # the headline ranks; a ranking SCIMAP Pro made without AUROC falls back to its score.
                defaults={"display": {"bar": "bars", "heatmap": "heat"}.get(style, style), "top": 5, "rank": "auroc",
                          "floor": 0.5, "sort": "group", "values": True, "density": "compact"})



def _marker_group(c, o):
    """The one group Patient by patient and In and outside read: the one picked, else the first with a marker."""
    pick = _clean(o, "marker_group")
    return pick if pick in c.groups else c.top_pair[0] if c.top_pair else c.groups[0] if c.groups else None


def _marker_group_said(c, o) -> str:
    from plexora.plugins.scimap.server import headlines

    group = _marker_group(c, o)
    named = (c.names.get(c.group) or {}).get(str(group))
    said = str(named or "").replace(" (likely)", ", likely")      # no brackets inside these brackets
    return headlines.feature_name(group, c.group) + (f" ({said})" if said else "")


def _markers_of(c, o, style) -> dict:
    """The markers of one group by the rule of Top markers (`_ranked_kw`)."""
    from plexora.plugins.scimap.server import topmarkers

    return {"label": c.label, "style": style, "groups": [str(_marker_group(c, o))], "nFeatures": _svg_count(o, MARKER_ROWS),
            "features": _clean(o, "only_genes"), "minValue": 0.5, "minPct": topmarkers.PREVALENCE,
            "exclude": list(c.hidden) or None}


def _markers_samples(c, o):
    return {**_markers_of(c, o, "samples"), "rankBy": "varied" if o.get("gene_rank") == "varied" else "top",
            "replicateBy": c.replicate, "significance": (c.significance or {}).get("key")}


def _markers_samples_title(c, o) -> str:
    what = "Chosen genes in" if _clean(o, "only_genes") else \
        "Markers that vary most in" if o.get("gene_rank") == "varied" else "Top markers of"
    unit = (c.significance or {}).get("unit") or "image"
    return f"{what} {_marker_group_said(c, o)}, {unit} by {unit}"


def _markers_map(c, o):
    if o.get("gene_color") == "gene":
        return {**_scatter(c, o, _svg_gene(c, o)), "layer": "log" if "log" in c.layers else c.layer}
    return _scatter(c, o, c.group)


def _markers_map_title(c, o) -> str:
    where = " in " + (_one(c, o) or "the tissue")
    return (_svg_gene(c, o) or "A marker" if o.get("gene_color") == "gene" else _said_first(c.group)) + where


#: The markers Patient by patient and In and outside open with.
MARKER_ROWS = 15
#: One marker on the tissue, from a view that names it; the way back kept.
_MARKER_TISSUE = {"label": "See {y} in tissue", "view": "tissue", "back": True,
                  "set": {"markerA": "y", "gene_color": {"value": "gene"}, "mask": {"value": "filled"}}}

CATALOGUE["markers"] = (
    # Every group at once, a small panel each (OWNER-04, PR-3): SCIMAP Pro's
    # page figure is one group per menu state, and figures.restyle lays those
    # out side by side. The Group setting narrows it to one group.
    # Drawn by the page from the step's stored ranking (`results.markers_summary`'s table: every group x every
    # feature), as bars, dots or a heatmap (scimapMarkers.js): one view card each in the sidebar, as every other
    # step's plots are chosen; a setting never reruns or redraws on the server. The download is SCIMAP Pro's own
    # figure of the same ranking and settings (`_ranked_kw`). Bars first: the view a step opens on (owner
    # 2026-12-07).
    _ranked("ranked", "Top markers", "The markers that set each group apart, a panel each", "hbars", "bar"),
    _ranked("ranked_dots", "Top markers: dots", "Every group against the markers that lead any of them",
            "dots", "dots"),
    _ranked("ranked_heat", "Top markers: heatmap", "Each marker's AUROC in each group, as colour", "grid",
            "heatmap"),
    View("samples", "Across samples", "One group's markers in every patient, each compared inside it", "hbars",
         "rankFeatures", _markers_samples, _markers_samples_title,
         controls=("marker_group", "gene_rank", "gene_count", "only_genes"), quick=("marker_group", "gene_rank"),
         axes={"y": "feature"}, when=lambda c: c.cohort, actions=(_MARKER_TISSUE,),
         defaults={"gene_count": MARKER_ROWS, "gene_rank": "typical", "marker_group": lambda c: _marker_group(c, {})}),
    View("share", "In and outside", "How many cells of the group carry each gene, and how many others do", "scatter",
         "rankFeatures", lambda c, o: _markers_of(c, o, "share"),
         lambda c, o: f"Who carries each gene: {_marker_group_said(c, o)} and the other cells",
         controls=("marker_group", "gene_count", "only_genes"), quick=("marker_group", "only_genes"),
         axes={"name": "feature"}, when=lambda c: c.carried,
         defaults={"gene_count": MARKER_ROWS, "marker_group": lambda c: _marker_group(c, {})},
         actions=({**_MARKER_TISSUE, "label": "See {name} in tissue",
                   "set": {**_MARKER_TISSUE["set"], "markerA": "name"}},)),
    View("tissue", "Tissue map", "The groups, or one marker, on the tissue", "map", "spatialScatterPlot",
         _markers_map, _markers_map_title, controls=("gene_color", "markerA", "image", "points"),
         quick=("gene_color", "markerA", "image"), kind="embedding",
         defaults={"points": 1.0, "gene_color": "types", "markerA": lambda c: c.top},
         when=lambda c: bool(c.images) and bool(c.group)),
    HEATMAP, DOTPLOT, TABLE,
)
def _compare_title(c, o) -> str:
    """The forest's title: what was compared (a composition, markers, a measure, a spatial result's pairs)."""
    if c.what == "expression":
        return "Difference in each marker's mean"
    if c.what == "measure":
        from plexora.plugins.scimap.server import headlines

        return "Difference in " + (headlines.without_place(c.features[0], {"groupBy": c.by}) if c.features else "the measure")
    # A spatial result (BIOLOGIST-08) reads no cell labels: each pair's value per sample.
    if c.what == "result":
        return resultpairs.title(c.pairs)
    from plexora.plugins.scimap.server import headlines

    return f"Difference in the share of each {headlines.one_of(c.source)}"


def _one_said(c) -> str:
    """What one of a composition's labels is, for the Feature picker: "Neighborhood", "Cluster", "Cell type"."""
    from plexora.plugins.scimap.server import headlines

    said = headlines.one_of(c.source) if c.tool in ("compare", "mixed_model") and c.source else "cell type"
    return said[:1].upper() + said[1:]


def _lead(c):
    """The feature a comparison's samples open on, as the picker lists it: the one the headline leads with."""
    return resultpairs.name(c.top, c.pairs) if c.top and c.pairs else c.top


def _feature_said(c, o):
    """The feature the samples show, as a title says it ("neighborhood 4"), or None before the result is read."""
    from plexora.plugins.scimap.server import headlines

    key = _pair_key(c, o)
    if not key:
        return None
    return resultpairs.name(key, c.pairs) if c.pairs else headlines.feature_name(key, c.source) \
        if c.what == "composition" else headlines.without_place(key, {"groupBy": c.by})


def _samples_title(c, o) -> str:
    from plexora.plugins.scimap.server import headlines

    said = _feature_said(c, o)
    if c.what in ("expression", "measure", "result"):
        return (said or {"expression": "The top marker", "measure": "The measure"}.get(
            c.what, f"The top {resultpairs.noun(c.pairs, many=False).lower()}")) \
            + f" in each {c.counted}"
    return "Share of " + (said or f"the top {headlines.one_of(c.source)}") + f" in each {c.counted}"


def _pairs_title(c, o) -> str:
    said = _feature_said(c, o) or "The top feature"
    return ("Share of " + said if c.what == "composition" else said) + ": every pair of groups"


def _left_out_title(c, o) -> str:
    """What leaving one sample out did, whole: every difference is counted, the plot shows the surest."""
    n, flips, unit = c.left_out["tests"], c.left_out["flips"], c.left_out["unit"]
    that, one = (" that pass", "the difference that passes") if c.left_out["passing"] else ("", "the difference")
    if not flips:
        return f"Without any one {unit}, " + (f"{one} keeps its direction" if n == 1 else
                                              f"all {n} differences{that} keep their direction")
    return f"Without one {unit}, " + (f"{one} changes direction" if n == 1 else
                                      f"{flips} of {n} differences{that} change direction")


def _pair_key(c, o):
    """The Feature shown, as SCIMAP Pro names it (a spatial result's pair is picked in words): the one picked,
    else the one the headline leads with."""
    pick = _clean(o, "feature")
    return (resultpairs.key(pick, c.pairs, c.pair_keys) if c.pairs else pick) if pick else c.top


def _surest_first(c) -> dict:
    """A spatial result's many pairs: the surest first, as the headline and the table read them. Hundreds of genes that
    all fail the test tie at one adjusted p: the largest difference first (`headlines.ranked_by`)."""
    if not c.pairs:
        return {}
    ps = [p for by in ((c.tests or {}).get("rows") or {}).values() for p in by.values() if p is not None]
    if c.pairs.get("tool") in resultpairs.MANY and ps and min(ps) >= P_CUT:
        return {"sortBy": "effect"}
    return {"sortBy": "pval"}


def _forest(c, o) -> dict:
    return dict(label=c.label, kind="forest", **_surest_first(c))


def _forest_title(c, o) -> str:
    """The forest's title; with three or more groups, which group a row's difference is of."""
    if not c.baseline or c.versus:
        return _compare_title(c, o)
    return _compare_title(c, o) + (f": the group furthest from {c.baseline}" if c.one_test else
                                   f": each group against {c.baseline}")


#: The most rows By group shows: more would not be read, and the table holds them all.
GROUP_ROWS = 40


CATALOGUE["compare"] = (
    # Three or more groups: every one against the baseline in one picture (a volcano and a fold are of two).
    View("groups", "By group", "Each group's difference from the baseline, one column per group", "grid",
         "compareGroups",
         lambda c, o: dict(label=c.label, kind="groups", top=GROUP_ROWS, **_surest_first(c),
                           # A distance is red where it is shorter, as on the step it was measured by.
                           **({"cmap": CHANCE_CMAP} if (c.pairs or {}).get("tool") == "distance" else {})),
         lambda c, o: f"{_compare_title(c, o)}: each group against {c.baseline}",
         when=lambda c: not c.described and c.by_group and not c.untested),
    View("forest", "Differences", "Each feature's difference between the groups, with its interval",
         "forest", "compareGroups", _forest, _forest_title,
         when=lambda c: not c.described and not c.untested),
    # Many markers: effect against significance, so a large effect at row forty is not lost (pl.volcano reads
    # tl.compareGroups' effect and adjusted p).
    View("volcano", "Volcano", "Each feature's difference against how sure the test is", "scatter", "volcano",
         lambda c, o: dict(label=c.label, kind="volcano", pValue="pval_adj", top=10),
         lambda c, o: _compare_title(c, o) + (" and its adjusted p" if c.pairs else ", against the adjusted p"),
         when=lambda c: not c.described and c.what != "measure" and not c.by_group and not c.untested),
    View("samples", "Samples", "The samples behind one feature: a dot each, with the median or a box per group", "dots", "compareGroups",
         lambda c, o: dict(label=c.label, kind="samples", feature=_pair_key(c, o)), _samples_title,
         controls=("feature", "summary"), quick=("feature",), when=lambda c: not c.described,
         defaults={"feature": _lead, "summary": "median"}),
    View("pairs", "Pairs of groups", "Which groups differ, for one feature", "forest", "compareGroups",
         lambda c, o: dict(label=c.label, kind="pairs", feature=_pair_key(c, o), sortBy="pval", top=GROUP_ROWS),
         _pairs_title, controls=("feature",), quick=("feature",),
         when=lambda c: not c.described and c.pairwise and not c.untested, defaults={"feature": _lead}),
    View("left_out", "Leave one out", "Whether one sample carries a difference", "forest", "leaveOneOut",
         lambda c, o: dict(label=c.left_out["label"], kind="effect", sortBy="pval"), _left_out_title,
         when=lambda c: not c.described and bool(c.left_out) and not c.untested),
    # Owner D14 (mock-up M2): added with fewer than 3 per group, the shares side by side per image; no test.
    View("described", "Shares by group", "Each image's shares, side by side within each group", "grouped",
         "barplot", lambda c, o: _grouped(c, {**o, "groupby": c.by}),
         lambda c, o: f"Share of cells per image, by {c.by} (not tested)", controls=("groups",),
         axes={"x": "image", "series": "group"}, when=lambda c: c.described and bool(c.by)),
    replace(TABLE, when=lambda c: not c.described),
)


def _feature_name(c, o, fallback) -> str:
    said = _feature_said(c, o)
    return fallback if not said else ("Share of " + said) if c.what == "composition" else said


def _curve_feature(c, o):
    """The feature the curves show, as SCIMAP Pro names it: the one chosen, else the one the Cox fits rank first,
    else the first."""
    return _pair_key(c, o) or (c.features[0] if c.features else None)


def _outcome_title(c, said) -> str:
    """"How well each pair's distance separates ..." for a spatial result, "each feature" otherwise."""
    noun = {"distance": "pair's distance", "interaction": "pair of neighbors", "polarization": "pair"}.get(
        (c.pairs or {}).get("tool"), "marker" if c.what == "expression" else "feature")
    return said.format(noun)


def _association_title(c) -> str:
    """The Separation plot's title; with samples held alike in some columns it draws the adjusted effect, and says so."""
    read = c.outcome or {}
    if not read.get("effects"):
        return _outcome_title(c, "How well each {} separates the outcomes (0.5 is chance)")
    from plexora.plugins.scimap.server import headlines

    said = "Ratio of each cell type's share between the outcomes" if read.get("scale") == "ratio" else \
        _outcome_title(c, "Difference of each {} between the outcomes")
    return f"{said}, adjusted for {headlines._and(read.get('adjusted') or [])}"  # noqa: SLF001


CATALOGUE["association"] = (
    # The separation per feature with its interval and the chance line at 0.5 (pl.responseAssociation), the strongest
    # first in either direction: that is what its `top` ranks by, and without it by the responding side alone.
    View("effect", "Separation", "How well each feature separates the two outcomes, with its interval", "forest",
         "responseAssociation", lambda c, o: dict(label=c.label, kind="effect", top=len(c.features) or None),
         lambda c, o: _association_title(c)),
    View("feature", "Samples", "The samples behind one feature, in the two outcomes", "dots",
         "responseAssociation", lambda c, o: dict(label=c.label, kind="feature", feature=_pair_key(c, o)),
         lambda c, o: _feature_name(c, o, "The top feature") + f" in each {c.counted}, by outcome",
         controls=("feature",), quick=("feature",), defaults={"feature": _lead}),
    TABLE,
)
def _by_group(c) -> bool:
    return c.what == "group"


def _survival_title(c, _o) -> str:
    said = _outcome_title(c, "Hazard ratio of each {}")
    read = c.outcome or {}
    adjusted = read.get("adjusted")
    return said + (read.get("per") or "") + (f", adjusted for {', '.join(adjusted)}" if adjusted else "")


CATALOGUE["survival"] = (
    # One curve per group of samples, with one log-rank test (`cl.survivalAnalysis` on a sample column).
    View("groups", "Curves", "Time without the event, one curve per group", "hist", "survivalAnalysis",
         lambda c, o: dict(label=c.label, kind="curve", feature=[c.features[0]] if c.features else None,
                           customColors=_custom_colors(c, c.group)),
         lambda c, o: f"Time without the event, by {c.features[0] if c.features else 'group'}", when=_by_group),
    # One hazard ratio per feature on a log axis (pl.survivalAnalysis kind="forest", the Cox fit).
    View("forest", "Hazard ratios", "Each feature's hazard ratio with its interval", "forest", "survivalAnalysis",
         lambda c, o: dict(label=c.label, kind="forest"),
         _survival_title, when=lambda c: not _by_group(c)),
    # Kaplan-Meier curves split at the feature's median, with the log-rank p and the number at risk.
    View("curve", "Curves", "Time without the event, above and below the median of one feature", "hist",
         "survivalAnalysis",
         lambda c, o: dict(label=f"{c.label}_km", kind="curve", feature=[_curve_feature(c, o)]
                           if _curve_feature(c, o) else None),
         lambda c, o: ("Share of " if c.what == "composition" else "")
         + (_feature_said(c, o) or _label_said(c, _curve_feature(c, o)) or "Each feature") + ": above and below its median"
         + (", not adjusted" if (c.outcome or {}).get("adjusted") else ""),
         controls=("feature",), quick=("feature",), defaults={"feature": _lead}, when=lambda c: not _by_group(c)),
    TABLE,
)
def _map(hint, title, color, *, controls=("image", "points"), quick=("image",), when=None, defaults=None):
    """A tissue map of one image, coloured by a column the step wrote (drawn by the page from every cell)."""
    return View("tissue", "Tissue map", hint, "map", "spatialScatterPlot", lambda c, o: _scatter(c, o, color(c, o)),
                lambda c, o: title(c, o) + " in " + (_one(c, o) or "the tissue"), controls=controls, quick=quick,
                defaults={"points": 1.0, **(defaults or {})}, kind="embedding",
                when=when or (lambda c: bool(c.images) and bool(c.label)))


#: What an Image overlay adds to the tissue map it is made from.
OVERLAY_CONTROLS = ("mask", "show")
OVERLAY_DEFAULTS = {"mask": "outlines", "show": "both"}


def _overlay(base: View, hint: str, *, extra: Callable | None = None, controls: tuple = (),
             defaults: dict | None = None, when: Callable | None = None) -> View:
    """The Image overlay of a step: its tissue map (`base`: the same colour, image and download) drawn over the
    image the cells came from, with the mask's outlines or fills (scimapTissue.js). Offered only where an image
    is linked. `extra(c, o)` is the step's own part of the overlay descriptor (a highlight, links, a range)."""
    base_when = base.when or (lambda c: bool(c.images))
    return View("overlay", "Image overlay", hint, "overlay", base.fn, base.kw, base.title,
                controls=tuple(dict.fromkeys(base.controls + OVERLAY_CONTROLS + controls)),
                # A step's own pick (the group it focuses) sits on the plot's bar, as every pick does.
                quick=tuple(dict.fromkeys(base.quick + controls)), on_plot=base.on_plot,
                defaults={**base.defaults, **OVERLAY_DEFAULTS, **(defaults or {})}, kind="embedding",
                when=lambda c: c.linked and bool(c.images) and base_when(c) and (when is None or when(c)),
                overlay=extra or (lambda c, o: {}))


def overlay_spec(view: View, c: Ctx, o) -> dict:
    """What the page's image layer draws for an Image overlay: the mask as dots, outlines or fills, image and
    cells or one of them, and the step's own part (`View.overlay`)."""
    mask = o.get("mask") if o.get("mask") in ("centroids", "outlines", "filled") else "outlines"
    show = o.get("show") if o.get("show") in ("both", "image", "overlay") else "both"
    focus = o.get("group") if isinstance(o.get("group"), str) and o.get("group") else None
    out = {"mask": mask, "show": show, "channels": [], "highlight": None, "edges": None, "links": None,
           "range": None, "legend": "auto", "focus": focus}
    rng = o.get("range")
    if isinstance(rng, list) and len(rng) == 2:
        try:
            out["range"] = [float(rng[0]), float(rng[1])]
        except (TypeError, ValueError):
            out["range"] = None
    out.update(view.overlay(c, o) if view.overlay else {})
    return out


#: What a Hotspots map shows besides one of the mapped, by the name SCIMAP Pro ends its column with
#: (`sp.spatialHotspots(together=)`): every one's hotspots on one map, and the places where they are hot at once.
WHERE, TOGETHER = "where", "together"
HOT_MAPS = {WHERE: "All on one map", TOGETHER: "Hot together"}


def _hot_name(c, o):
    """What a Hotspots map shows: the one chosen, else all of those looked for together, else the one the headline
    names first, else the first mapped."""
    pick = _clean(o, "feature")
    if pick in c.features or (c.together and pick in HOT_MAPS):
        return pick
    if c.together:
        return WHERE
    return c.top if c.top in c.features else (c.features[0] if c.features else None)


# Advanced. Proximity score: SCIMAP Pro's bars of the two shares per image (pl.spatialProximityScore), and the
# cells of the chosen types the zone reaches (its obs column, "for looking at, not for counting").
#: The cell types By image opens with, and the pairs By patient does.
HOT_ROWS, HOT_PAIRS = 20, 15


def _zone_plots(kind):
    """Whether this step compared its zone with chance and the installed SCIMAP Pro draws `kind` of it."""
    from plexora.plugins.scimap.server import install

    return lambda c: (c.overlap and install.has_kind("pl.spatialProximityScore", kind)
                      and (c.significance is not None if kind == "samples"
                           else c.whole and (c.many if kind == "images" else c.at_radii)))


def _zone_images(c, o):
    by = image_group(c, o)
    return dict(kind="images", label=c.label, groupBy=by, color=_custom_colors(c, by) if by else None,
                **({"imageId": c.image} if c.image and c.image != "imageid" else {}))


def _zone_tissue(c, o):
    held = f"{c.label}_zone"
    return held if held in c.columns else c.label


CATALOGUE["proximity"] = (
    View("samples", "Samples", "The zone against chance in each patient or image", "forest",
         "spatialProximityScore",
         lambda c, o: dict(kind="samples", label=c.label, significance=c.significance["key"], pVal=P_CUT,
                           top=pair_count(o, HOT_PAIRS)),
         lambda c, o: "The zone where they all meet, against chance, in each "
                      + ((c.significance or {}).get("unit") or "image"),
         controls=("pair_count",),
         defaults={"pair_count": HOT_PAIRS}, when=_zone_plots("samples")),
    View("against", "Against chance", "Each image's zone, beside the size chance gives", "scatter",
         "spatialProximityScore", _zone_images,
         lambda c, o: "The zone in each image, against chance"
                      + (f", by {image_group(c, o)}" if image_group(c, o) else ""),
         controls=("image_group",), quick=("image_group",),
         defaults={"image_group": lambda c: c.images_by}, when=_zone_plots("images")),
    View("byradius", "By radius", "Whether the answer holds at other radii", "curves", "spatialProximityScore",
         lambda c, o: dict(kind="radii", label=c.label, significance=c.radii_test, top=pair_count(o, HOT_PAIRS)),
         "The zone against chance, at each radius", controls=("pair_count",), defaults={"pair_count": 8},
         when=_zone_plots("radii")),
    View("scores", "Scores", "How much of each image lies in the zone, and how much of the chosen types",
         "columns", "spatialProximityScore", lambda c, o: dict(label=c.label, orderXAxis=list(c.ranked) or _order(c, c.image)),
         "How much of each image is in the zone, largest first", axes={"x": "image"}),
    _map("The cells whose neighborhood holds every chosen type",
         lambda c, o: "The zone where they all meet" if _zone_tissue(c, o) != c.label else "Cells the zone reaches",
         _zone_tissue),
    TABLE,
)
#: The cell types Cell aggregates' plots open with.
PATCH_ROWS = 15
#: What a square of its By image says, in the title.
PATCH_SAID = {"share": "Share of each type's cells in a patch", "beyond": "How much more is in a patch than by chance",
              "patches": "Patches"}


def _patch_plots(kind):
    """Whether this step counted its patches and the installed SCIMAP Pro draws `kind` of them."""
    from plexora.plugins.scimap.server import install

    return lambda c: (bool(c.ranked) and install.has_kind("pl.spatialAggregate", kind)
                      and {"samples": c.significance is not None, "chance": c.overlap and c.many,
                           "images": c.many, "sizes": c.formed > 0, "settings": c.overlap and c.at_radii}[kind])


def _patch_type(c, o):
    pick = _clean(o, "feature")
    return pick if pick in c.features else c.top


def _patch_against(c, o):
    by = image_group(c, o)
    return dict(kind="chance", label=c.label, names=[_patch_type(c, o)], groupBy=by,
                color=_custom_colors(c, by) if by else None,
                **({"imageId": c.image} if c.image and c.image != "imageid" else {}))


def _patch_images(c, o):
    value = o.get("patch_value") if o.get("patch_value") in PATCH_SAID else "share"
    return dict(kind="images", label=c.label, value=value, top=pair_count(o, PATCH_ROWS), groupBy=image_group(c, o),
                **({"imageId": c.image} if c.image and c.image != "imageid" else {}))


CATALOGUE["aggregates"] = (
    View("samples", "Samples", "Each type's cells in patches, against chance, in each patient or image", "forest",
         "spatialAggregate",
         lambda c, o: dict(kind="samples", label=c.label, significance=c.significance["key"], pVal=P_CUT,
                           top=pair_count(o, PATCH_ROWS)),
         lambda c, o: "How much of each type is in patches, against chance, in each "
                      + ((c.significance or {}).get("unit") or "image"),
         controls=("pair_count",), defaults={"pair_count": PATCH_ROWS}, when=_patch_plots("samples")),
    View("against", "Against chance", "One type in each image, beside what chance gives", "scatter", "spatialAggregate",
         _patch_against,
         lambda c, o: f"{_said_first(_label_said(c, _patch_type(c, o)))} in patches, in each image, against chance"
                      + (f", by {image_group(c, o)}" if image_group(c, o) else ""),
         controls=("feature", "image_group"), quick=("feature", "image_group"),
         defaults={"feature": lambda c: c.top,
                   "image_group": lambda c: c.images_by}, when=_patch_plots("chance")),
    View("byimage", "By image", "Each type in each image", "grid", "spatialAggregate", _patch_images,
         lambda c, o: PATCH_SAID.get(o.get("patch_value"), PATCH_SAID["share"]) + ", in each image"
                      + (f", by {image_group(c, o)}" if image_group(c, o) else ""),
         controls=("patch_value", "image_group", "pair_count"), quick=("patch_value", "image_group"),
         axes={"y": "feature", "x": "image"},
         defaults={"patch_value": "share", "image_group": lambda c: c.images_by,
                   "pair_count": PATCH_ROWS}, when=_patch_plots("images"), kind="squares"),
    View("patches", "Patch sizes", "How large the patches are", "dots", "spatialAggregate",
         lambda c, o: dict(kind="sizes", label=c.label, top=pair_count(o, PATCH_ROWS),
                           color=_custom_colors(c, c.source)),
         "Patches by size", controls=("pair_count",), defaults={"pair_count": PATCH_ROWS}, when=_patch_plots("sizes")),
    View("settings", "Other settings", "Whether the answer holds at other purities and radii", "curves",
         "spatialAggregate",
         lambda c, o: dict(kind="settings", label=c.label, names=[_patch_type(c, o)], significance=c.radii_test,
                           pVal=P_CUT),
         lambda c, o: f"{_said_first(_label_said(c, _patch_type(c, o)))} in patches, against chance, at other settings",
         controls=("feature",), quick=("feature",), defaults={"feature": lambda c: c.top},
         when=_patch_plots("settings")),
    _map("Each cell colored by the cell type whose patch it is in", lambda c, o: "Patches",
         lambda c, o: c.label),
    TABLE,
)
def _hot_title(c, o):
    name = _hot_name(c, o)
    if c.together and name in HOT_MAPS:
        return "Whose hotspot each cell is in" if name == WHERE else f"Where {c.together} are hot at once"
    return f"Hotspots of {_label_said(c, name) or 'each'}"


def _hot_plots(kind):
    """Whether this step holds what `pl.spatialHotspots(kind=)` draws, and the installed SCIMAP Pro draws it."""
    from plexora.plugins.scimap.server import install

    return lambda c: (install.has_kind("pl.spatialHotspots", kind)
                      and (c.many if kind == "images" else c.overlap and (kind == "samples" or len(c.features) > 3))
                      and (kind != "samples" or c.significance is not None))




def _hot_by_image(c, o):
    return dict(kind="images", label=c.label, side="cold" if o.get("side") == "cold" else "hot",
                top=pair_count(o, HOT_ROWS), groupBy=image_group(c, o))


def _hot_overlap(c, o):
    out = dict(kind="overlap", label=c.label, top=pair_count(o, HOT_ROWS), clusterRows=_cluster(o, "cluster") or None)
    if c.significance and o.get("significant") and not _significant_off(c):
        out.update(significance=c.significance["key"], pVal=p_cut(o))
    return out


def _hot_samples_title(c, o):
    unit = (c.significance or {}).get("unit") or "image"
    return f"How often hotspots meet, against chance, in each {unit}"


CATALOGUE["hotspots"] = (
    _map("Hot, cold and other cells, for one cell type or marker, or all of them on one map", _hot_title,
         lambda c, o: f"{c.label}_{_hot_name(c, o)}".replace("/", "|"), controls=("feature", "image", "points", "heat"),
         quick=("feature", "image"), when=lambda c: bool(c.images) and bool(c.features),
         defaults={"feature": lambda c: _hot_name(c, {})}),
    View("overlap", "Shared hotspots", "Whose hotspots meet more often than by chance", "grid", "spatialHotspots",
         _hot_overlap, "How often hotspots meet, against chance (log2: above 0, red, more often)",
         controls=("pair_count",) + SIGNIFICANCE + ("order",), quick=("significant",), axes=PAIR,
         defaults={**SIGNIFICANCE_DEFAULTS, "pair_count": HOT_ROWS, "order": "cluster"}, when=_hot_plots("overlap"),
         kind="squares"),
    View("samples", "Samples", "Each pair in each patient or image, against chance", "dots", "spatialHotspots",
         lambda c, o: dict(kind="samples", label=c.label, significance=c.significance["key"], pVal=P_CUT,
                           top=pair_count(o, HOT_PAIRS)), _hot_samples_title,
         controls=("pair_count",), quick=("pair_count",), defaults={"pair_count": HOT_PAIRS},
         when=_hot_plots("samples")),
    View("byimage", "By image", "How much of each image is hot", "grid", "spatialHotspots", _hot_by_image,
         lambda c, o: f"Share of each image that is {'cold' if o.get('side') == 'cold' else 'hot'}"
                      + (f", by {image_group(c, o)}" if image_group(c, o) else ""),
         controls=("image_group", "pair_count", "side"), quick=("image_group", "side"),
         axes={"y": "feature", "x": "image"},
         defaults={"image_group": lambda c: c.images_by, "pair_count": HOT_ROWS,
                   "side": "hot"}, when=_hot_plots("images")),
    TABLE,
)


def _profile_feature(c, o):
    """The marker a gradient profile shows: the one chosen, else the one the headline names, else the first."""
    pick = _clean(o, "feature")
    if pick in c.features:
        return pick
    return c.top if c.top in c.features else (c.features[0] if c.features else None)


#: How the kinds of cell list every cell.
WITHIN_ALL = resultpairs.EVERY_SAID


def _within(c, o) -> str:
    """The kind of cell a trend is shown in: the one chosen, else the one the headline names, else all cells."""
    pick = _clean(o, "within")
    return pick if pick in c.within else c.top_within if c.top_within in c.within else WITHIN_ALL


def _in_kind(c, o) -> str:
    g = _within(c, o)
    return " in all cells" if g == WITHIN_ALL else f" in {_label_said(replace_group(c), g)}"


def replace_group(c):
    """The step with its cell labels as the column a label's name is read from (its source holds the structure)."""
    return replace(c, source=c.group)


def _gradient(draw):
    """One of the page's own plots of the step (gradientfigs.DRAWN), with its settings."""
    def kw(c, o):
        sig = c.significance and bool(o.get("significant")) and not _significant_off(c)
        g = _within(c, o)
        return dict(draw=draw, label=c.label, feature=_profile_feature(c, o),
                    within=resultpairs.EVERY if g == WITHIN_ALL else g, by=image_group(c, o), log=(o.get("scale") or "linear") == "log",
                    markers=_clean(o, "markers") if draw == "trends" else None,
                    cut=p_cut(o) if draw == "trends" and sig else None)
    return kw


def _gradient_title(what):
    def title(c, o):
        by = image_group(c, o)
        by = f", by {by}" if by else ""
        shown = f"{_profile_feature(c, o)}{_in_kind(c, o)}"
        if what == "trends":
            return f"Which markers change with distance to {_from(c)}"
        if what == "against":
            return f"{shown} against distance to {_from(c)}" + by
        if what == "patients":
            return f"{shown}: the trend in each {_unit_word(c)}" + by
        if what == "mix":
            return f"Which cells are there at each distance to {_from(c)}"
        return f"{_profile_feature(c, o)}: the trend in each image" + by
    return title


def _unit_word(c) -> str:
    return str((c.significance or {}).get("unit") or "image")


def _gradient_color(c, o):
    return _profile_feature(c, o) if o.get("tint") == "marker" else f"{c.label}_distance"


def _gradient_map(c, o):
    """The tissue colored by distance or by the marker, in every cell or in one kind (the others gray)."""
    marker, g = o.get("tint") == "marker", _within(c, {"within": o.get("within") or WITHIN_ALL})
    out = _scatter(c, {**o, "color": None}, _gradient_color(c, o))
    out["colorBy"] = [_gradient_color(c, o)]
    if marker:
        out["layer"] = c.read_layer or "X"  # what the step read, whatever a map would read
    if g != WITHIN_ALL and c.group:
        out["_within"] = [c.group, g]
    out["_color_title"] = (_profile_feature(c, o) if marker else f"Distance to {c.reference or 'the structure'}") + (
        _in_kind(c, o) if g != WITHIN_ALL else "")
    out["_color_note"] = (f"{c.read_layer or 'X'} values" if marker
                          else {"px": "Pixels", "um": "Distance in µm", "µm": "Distance in µm"}.get(c.length_unit, c.length_unit or ""))
    if not marker and c.far:
        out["_color_range"] = [0.0, float(c.far)]  # the distances the step read; farther is the far end's color
    return out


def _gradient_map_title(c, o):
    what = _profile_feature(c, o) if o.get("tint") == "marker" else f"Distance to {_from(c)}"
    kind = _in_kind(c, o) if (o.get("within") or WITHIN_ALL) != WITHIN_ALL else ""
    return f"{what}{kind} in " + (_one(c, o) or "the tissue")


def _from(c) -> str:
    if not c.reference:
        return "the structure"
    from plexora.plugins.scimap.server import headlines

    return f"the nearest {headlines.feature_name(c.reference, c.source)}"


# Distance gradients: SCIMAP Pro stores the trends, the profile behind them and the test across patients, and draws
# none of them, so the page does (gradientfigs), never recomputing; how far each cell type sits is SCIMAP Pro's violin
# of the distance column it wrote.
#: A heatmap square to the same trend: against distance, patient by patient, on the tissue.
_TREND = {"feature": "y", "within": "x"}
CATALOGUE["gradients"] = (
    View("trends", "Heatmap", "Every marker in every cell type: which way it changes with distance", "grid", None,
         _gradient("trends"), _gradient_title("trends"), controls=("markers",) + SIGNIFICANCE, kind="lines",
         axes={"x": "within", "y": "marker"}, when=lambda c: bool(c.features) and bool(c.label),
         defaults=dict(SIGNIFICANCE_DEFAULTS),
         actions=({"label": "Against distance", "view": "profile", "set": _TREND},
                  {"label": "In each sample", "view": "samples", "set": _TREND},
                  {"label": "See in tissue", "view": "tissue", "set": {**_TREND, "tint": {"value": "marker"}},
                   "pair": True})),
    View("profile", "Against distance", "One marker at each distance, in one kind of cell", "scatter", None,
         _gradient("against"), _gradient_title("against"),
         controls=("feature", "within", "image_group", "scale"), quick=("feature", "within", "image_group", "scale"),
         kind="lines", when=lambda c: bool(c.features),
         defaults={"feature": lambda c: _profile_feature(c, {}), "within": lambda c: _within(c, {}),
                   "image_group": "", "scale": "linear"}),
    View("samples", "Samples", "One trend in each sample: how many agree", "bars", None,
         _gradient("patients"), _gradient_title("patients"), controls=("feature", "within", "image_group"),
         quick=("feature", "within", "image_group"), kind="lines", when=lambda c: bool(c.features) and c.many,
         defaults={"feature": lambda c: _profile_feature(c, {}), "within": lambda c: _within(c, {}),
                   "image_group": ""}),
    View("mix", "Cells by distance", "Which cells are there at each distance", "stacked", None,
         _gradient("mix"), _gradient_title("mix"), kind="lines", when=lambda c: c.stepped and len(c.within) > 1),
    View("images", "By image", "One marker in every cell type of each image", "grid", None,
         _gradient("images"), _gradient_title("images"), controls=("feature", "image_group"),
         quick=("feature", "image_group"), kind="lines", axes={"x": "image", "y": "within"},
         when=lambda c: bool(c.features) and c.many,
         defaults={"feature": lambda c: _profile_feature(c, {}),
                   "image_group": lambda c: c.images_by},
         actions=({"label": "See in tissue", "view": "tissue",
                   "set": {"image": "x", "within": "y", "tint": {"value": "marker"}}, "pair": True},)),
    View("bytype", "By cell type", "How far each cell type's cells sit from the structure", "violin", "violin",
         lambda c, o: dict(keys=[f"{c.label}_distance"], groupBy=c.group, subset=_clean(o, "images"),
                           imageId=c.image, customColors=_custom_colors(c, c.group)),
         lambda c, o: f"Distance ({c.length_unit}) to {_from(c)}, in each {_said(c.group).removesuffix("s")}", controls=("images",),
         when=lambda c: bool(c.group) and bool(c.label)),
    TABLE,
)
# Boundaries: SCIMAP Pro's region-by-region matrix and interface make-up (pl.boundary), the interface cells on
# the tissue, and the interfaces of each image.
EDGE_CMAP = "RdBu_r"


def _at_edge(c, o):
    """Every cell type at every place around one region, over all images; gray where the test across patients does
    not pass."""
    out = dict(label=c.label, kind="edge", phenotypes=_clean(o, "edge_types"), cmap=EDGE_CMAP)
    if c.significance and o.get("significant") and not _significant_off(c):
        out.update(significance=c.significance["key"], pVal=p_cut(o))
    return out


def _edge_images(c, o):
    return dict(label=c.label, kind="images", place=o.get("edge_place") or "outer edge",
                phenotypes=_clean(o, "edge_types"), groupBy=image_group(c, o), cmap=EDGE_CMAP)


def _edge_images_title(c, o):
    place = {"inside": f"Inside {c.edge_of}", "inner edge": f"Just inside {c.edge_of}"}.get(
        o.get("edge_place"), f"Just outside {c.edge_of}")
    by = image_group(c, o)
    return f"{place}, in each image" + (f", by {by}" if by else "")


def _edge_depth(c, o):
    by = image_group(c, o)
    return dict(label=c.label, kind="depth", phenotypes=_clean(o, "edge_types"), groupBy=by, replicateBy=c.replicate,
                customColors=_custom_colors(c, by or c.group))


def _around_one(c) -> bool:
    return bool(c.edge_of and c.edge_types)


_EDGE_TISSUE = {"label": "See the edge in tissue", "view": "tissue", "set": {}}
_EDGE_DEPTH = {"label": "{y} by distance from the edge", "view": "depth", "set": {"edge_types": "y"}}
_EDGE_IMAGES = {"label": "In each image", "view": "images", "set": {}}

CATALOGUE["boundary"] = (
    # Around one region (Edge of): who stands at its edge, by the test across patients, by distance, image by image.
    View("edge", "At the edge", "Each cell type inside the region, on each side of its edge, against its share there",
         "grid", "boundary", _at_edge, lambda c, o: f"Cell types at the edge of {c.edge_of}, against expected",
         controls=("edge_types",) + SIGNIFICANCE, quick=("significant",), axes={"x": "edge_place", "y": "kind"},
         when=_around_one, defaults=dict(SIGNIFICANCE_DEFAULTS), actions=(_EDGE_DEPTH, _EDGE_IMAGES)),
    View("depth", "By distance", "Each cell type's share on the way into the region", "polar_distance", "boundary",
         _edge_depth, lambda c, o: f"Cell types by distance from the edge of {c.edge_of}",
         controls=("edge_types", "image_group"), quick=("edge_types", "image_group"), when=_around_one,
         defaults={"image_group": ""}),
    View("images", "By image", "Each cell type at one place, in each image", "grid", "boundary",
         _edge_images, _edge_images_title, controls=("image_group", "edge_place", "edge_types"),
         quick=("edge_place", "image_group"), axes={"x": "image", "y": "kind"},
         when=lambda c: _around_one(c) and c.many,
         defaults={"image_group": lambda c: c.images_by, "edge_place": "outer edge"},
         actions=({"label": "See in tissue", "view": "tissue", "set": {"image": "x"}},)),
    *_area_views("boundary", "edge", "Where they gather"),
    View("meets", "Which regions meet", "Of each region's cells, the share on its edge with each other region",
         "grid", "boundary", lambda c, o: dict(label=c.label, kind="heatmap", values="shareOfRegion"),
         "Share of each region's cells on its edge with another", when=lambda c: not c.edge_of),
    View("makeup", "What sits on each edge", "The cell types on each interface", "hbars", "boundary",
         lambda c, o: dict(label=c.label, kind="composition", customColors=_custom_colors(c, c.group)),
         lambda c, o: f"{_said_first(c.group)} " + (f"around the edge of {c.edge_of}" if c.edge_of
                                                    else "on each interface"), when=lambda c: bool(c.group)),
    _map("Where the edge runs", lambda c, o: f"The edge of {c.edge_of}" if c.edge_of and o.get("edge_color") != "types"
         else _said_first(c.group) if c.edge_of else "Interface cells",
         lambda c, o: (c.group if o.get("edge_color") == "types" and c.group else f"{c.label}_zone") if c.edge_of
         else c.label, controls=("edge_color", "image", "points"), quick=("edge_color", "image"),
         defaults={"edge_color": "place"}),
    TABLE,
)


def _mixed_title(c, o) -> str:
    base = "Difference in the share of each cell type" if c.what != "result" else resultpairs.title(c.pairs)
    return base + (f", each {c.nested} its own baseline" if c.nested else "")


def _mixed_samples_title(c, o) -> str:
    name = _feature_said(c, o)
    shown = (("Share of " + name) if name else "The top cell type") if c.what != "result" else (
        name or f"The top {resultpairs.noun(c.pairs, many=False).lower()}")
    return shown + " in each image" + (f", by {c.by}" if c.by else "")


# Mixed model: SCIMAP Pro's forest and per-replicate dots of a comparison (pl.compareGroups) read its table as they
# read Compare groups': the effect with its interval and adjusted p, and each image's value in its group.
CATALOGUE["mixed_model"] = (
    # The surest first, as the headline and the table: the row it leads with is the top one.
    View("forest", "Differences", "Each feature's difference between the groups, with its interval", "forest",
         "compareGroups", lambda c, o: dict(label=c.label, kind="forest", sortBy="pval"), _mixed_title),
    View("samples", "Images", "Every image, the ones of a patient joined by a line", "dots", "compareGroups",
         lambda c, o: dict(label=c.label, kind="samples", feature=_pair_key(c, o)), _mixed_samples_title,
         controls=("feature",), quick=("feature",), defaults={"feature": _lead}),
    TABLE,
)


def _fold_title(c, o) -> str:
    return f"Each cell type's share against {c.reference or 'the reference'}"


# Fold change: SCIMAP Pro's matrix of ratios (pl.foldChange), one row per sample set against the reference.
CATALOGUE["fold_change"] = (
    View("heatmap", "Ratios", "Each sample's share of each cell type over the reference's", "grid", "foldChange",
         lambda c, o: dict(label=c.label, kind="heatmap"), _fold_title),
    TABLE,
)
CATALOGUE["quality"] = (
    View("perimage", "By image", "How many cells were flagged in each image", "columns", "barplot",
         lambda c, o: dict(xAxis=c.image, yAxis=c.label, method=o.get("bars") or "percent",
                           subsetXAxis=_clean(o, "images"), color=_custom_colors(c, c.label)),
         lambda c, o: "Flagged cells per image", controls=("images", "bars"), defaults={"bars": "percent"}),
    View("tissue", "Tissue map", "Where the flagged cells are", "map", "spatialScatterPlot",
         lambda c, o: _scatter(c, o, c.label),
         lambda c, o: "Flagged cells in " + (_one(c, o) or "the tissue"),
         controls=("color", "image", "points"), quick=("image",), defaults={"points": 1.0},
         kind="embedding", when=lambda c: bool(c.images)),
    View("histograms", "Marker histograms", "Each marker's spread: look for a clear positive peak",
         "hist", "distPlot", _hist, _hist_title,
         controls=("markerA", "images", "layer", "log"), quick=("markerA",),
         defaults={"markerA": lambda c: _hist_marker(c, {}), **READING}),
    TABLE,
)

def _depth_view(c, o):
    return dict(draw="depth", target=c.total or 10000.0, by=image_group(c, o), sort=o.get("depth_order") == "counts",
                source=c.counts_from)


def _gene_panels(c, o):
    r = resolve(c, o)
    return dict(draw="genes", markers=(_clean(o, "markers") or c.features or c.markers[:6])[:6], layer=r["layer"],
                images=_clean(o, "images"), reads=r["reads"])


CATALOGUE["normalized"] = (
    # Whether there was anything to take out, and how far the total is from it (2026-12-27).
    View("depth", "Counts per {unit}", "How many counts each {unit} held, and the total they were scaled to", "violin", None,
         _depth_view, lambda c, o: "Counts per cell before scaling" + (f", by {image_group(c, o)}" if image_group(c, o) else ""),
         controls=("image_group", "depth_order"), kind="lines",
         defaults={"image_group": lambda c: c.images_by, "depth_order": "name"},
         when=lambda c: c.depth),
    View("histograms", "Genes", "Each gene's values after scaling and the log", "hist", None, _gene_panels,
         "Genes after scaling and the log", kind="lines", controls=("markers", "images", "layer"), quick=("markers",),
         defaults={"markers": lambda c: (c.features or c.markers)[:6], "layer": "log", "log": False}),
)
CATALOGUE["graph"] = (
    View("pca", "Components", "The cells on their first two principal components",
         "scatter", "pca",
         lambda c, o: dict(useRep="X_pca", showVariance=True, components=[0, 1],
                           colorBy=_chosen_color(c, o, c.color), customColors=_custom_colors(c, _chosen_color(c, o, c.color))),
         lambda c, o: "Principal components 1 and 2" + (f", colored by {_color_said(c, _chosen_color(c, o, c.color))}"
                                                       if _chosen_color(c, o, c.color) else ""),
         controls=("color", "points"), defaults={"points": 1.0, "color": lambda c: c.color}, kind="embedding"),
    # How many components are enough, and whether one of them is how much was read of a cell (2026-12-27).
    View("variance", "How many", "What each component explains, and whether it follows the counts per {unit}", "columns", None,
         lambda c, o: dict(draw="components"), "What each component explains", kind="lines"),
)


def _batch_view(when, name, hint):
    """Batch correction's components before or after, colored by the batch: the two drawn side by side."""
    def kw(c, o):
        color = _chosen_color(c, o, c.group)
        return dict(useRep=(c.reps or {}).get(when), showVariance=False, components=[0, 1], colorBy=color,
                    customColors=_custom_colors(c, color))

    return View(when, name, hint, "scatter", "pca", kw,
                lambda c, o: f"{name}: components 1 and 2, colored by {_color_said(c, _chosen_color(c, o, c.group))}",
                controls=("color", "points"), defaults={"points": 1.0}, kind="embedding",
                when=lambda c: bool((c.reps or {}).get(when)))


def _batches_said(c, one=False) -> str:
    """The batches in words: "images" for the image column, "slides" for a `slide` column."""
    from plexora.plugins.scimap.server import headlines, lexicon

    return headlines._replicate_word(c.group if c.group != c.image else None,  # noqa: SLF001
                                     lexicon.words(c.mode)["sample"])[0 if one else 1]


# Batch correction opens on the components before and after side by side, colored alike, with SCIMAP Pro's
# measures before and after in the table under them (owner, 2026-12-07; it opened on the table, After beside it).
CATALOGUE["batch"] = (
    _batch_view("before", "Before", "The cells on their first two components before the correction"),
    _batch_view("after", "After", "The cells on their first two corrected components"),
    View("types", "By cell type", "Whether each cell type mixed, and whether it stayed apart from the others", "dots", None,
         lambda c, o: dict(draw="batch_types", measure=o.get("kept_apart")),
         lambda c, o: "Did cell types stay apart?" if o.get("kept_apart") == "own" else
         f"Did the {_batches_said(c)} mix inside each cell type?",
         controls=("kept_apart",), quick=("kept_apart",), defaults={"kept_apart": "own"}, kind="lines",
         when=lambda c: bool(c.mixed and c.mixed["labels"])),
    View("batches", "By batch", "How well each batch mixed with the others", "dots", None,
         lambda c, o: dict(draw="batch_batches", measure="mixing"),
         lambda c, o: f"Did each {_batches_said(c, one=True)} mix with the others?", kind="lines",
         when=lambda c: bool(c.mixed)),
    View("table", "Before and after", "Each measure before and after the correction, side by side", "table", None,
         kind="table"),
)
#: Batch correction's panels, in order: the two plots side by side, the measures under them.
BATCH_PANELS = ("before", "after", "table")


def _svg_gene(c, o):
    """The gene the SVG map shows: the one chosen, else the step's top gene (INTERPRETATION-R5-15), else
    the panel's first."""
    return _clean(o, "markerA") or c.top or (c.markers[0] if c.markers else None)


#: The genes a Spatially variable genes view opens with.
SVG_GENES = 20


def _svg_count(o, default=SVG_GENES) -> int:
    try:
        return max(1, min(60, int(float((o or {}).get("gene_count") or default))))
    except (TypeError, ValueError):
        return default


def _svg_which(c, o) -> dict:
    return {"label": c.label, "nFeatures": _svg_count(o), "features": _clean(o, "only_genes"),
            "rankBy": "varied" if o.get("gene_rank") == "varied" else "typical"}


def _svg_ranking(c, o):
    """One row per gene over every image, a dot per patient, colored by the test across them."""
    return {**_svg_which(c, o), "kind": "ranking", "replicateBy": c.replicate,
            "significance": (c.significance or {}).get("key")}


def _svg_images(c, o):
    return {**_svg_which(c, o), "kind": "images", "groupBy": image_group(c, o)}


def _svg_within(c, o):
    out = {**_svg_which(c, o), "kind": "within", "against": c.against, "replicateBy": c.replicate,
           "significance": (c.significance or {}).get("key")}
    out.pop("rankBy")
    return out


def _svg_lead(c, o) -> str:
    where = " within the cell types" if c.against else ""
    if _clean(o, "only_genes"):
        return f"How patterned the chosen genes are{where}"
    return f"Genes that vary most between images{where}" if o.get("gene_rank") == "varied" \
        else f"Most patterned genes{where}"


def _svg_images_title(c, o):
    by = image_group(c, o)
    each = "" if o.get("gene_rank") == "varied" else f", in each {'piece of tissue' if c.pieces else 'image'}"
    return f"{_svg_lead(c, o)}{each}" + (f", by {by}" if by else "")


def _svg_types(c, o) -> bool:
    return bool(c.group) and o.get("gene_color") == "types"


def _svg_map(c, o):
    if _svg_types(c, o):
        return _scatter(c, o, c.group)
    return {**_scatter(c, o, _svg_gene(c, o)), "layer": "log"}


def _svg_map_title(c, o):
    where = " in " + (_one(c, o) or "the tissue")
    gene = _svg_gene(c, o) or "A gene"
    if _svg_types(c, o):
        return f"{_said_first(c.group)}{where}"
    return gene + (" (the top gene)" if c.top and gene == c.top else "") + where


_SVG_TISSUE = {"label": "See {y} in tissue", "view": "tissue", "set": {"markerA": "y", "gene_color": {"value": "gene"}},
               "back": True}
_SVG_THERE = {"label": "See in tissue", "view": "tissue",
              "set": {"markerA": "y", "image": "x", "gene_color": {"value": "gene"}}, "pair": True}

CATALOGUE["svg"] = (
    View("ranking", "Ranking", "How patterned each gene is, in every patient", "hbars",
         "spatiallyVariableFeatures", _svg_ranking, _svg_lead,
         controls=("gene_count", "gene_rank", "only_genes"), quick=("gene_count",), axes={"y": "feature"},
         defaults={"gene_count": SVG_GENES, "gene_rank": "typical"}, when=lambda c: c.cohort, actions=(_SVG_TISSUE,)),
    View("within", "Cell type or not", "Each gene with every cell as it is, and within the cell types", "scatter",
         "spatiallyVariableFeatures", _svg_within, "What is left of each pattern within the cell types",
         controls=("gene_count", "only_genes"), quick=("only_genes",), axes={"name": "feature"},
         defaults={"gene_count": SVG_GENES}, when=lambda c: bool(c.against),
         actions=({**_SVG_TISSUE, "label": "See {name} in tissue",
                   "set": {"markerA": "name", "gene_color": {"value": "gene"}}},)),
    View("images", "By image", "The same genes in each image", "grid", "spatiallyVariableFeatures",
         _svg_images, _svg_images_title, controls=("image_group", "gene_count", "gene_rank", "only_genes"),
         quick=("image_group", "gene_rank"), axes={"x": "image", "y": "feature"}, when=lambda c: c.cohort and c.many,
         defaults={"image_group": lambda c: c.images_by, "gene_count": SVG_GENES,
                   "gene_rank": "typical"}, actions=(_SVG_THERE,)),
    View("tissue", "Tissue map", "Where one gene is expressed", "map", "spatialScatterPlot", _svg_map, _svg_map_title,
         controls=("markerA", "gene_color", "image", "points"), quick=("markerA", "gene_color", "image"),
         defaults={"points": 1.0, "markerA": lambda c: c.top, "gene_color": "gene"},
         kind="embedding", when=lambda c: bool(c.markers)),
    TABLE,
)

# -- Cell polarization: sp.spatialPolarization's heatmaps, the rose and the distance profile, and the vectors on
# the tissue, drawn by the page (server/polar.py, scimapEmbed.js `polar`) --------------------------------------

#: "All cells" among the cell types a polarization result was split by (SCIMAP Pro's own word for the row).
POLAR_ALL = "all"


def polar_marker(c, o, key="polar_marker"):
    """The marker a polarization view shows: the one chosen, else the one the step found most polarized."""
    pick = _clean(o, key)
    if pick in (c.features or []):
        return pick
    return c.top or (c.features[0] if c.features else None)


def polar_towards_tested(c, o) -> list | None:
    """What the marker shown, in the cells read, was tested toward (strongest first); None when the step's pairs
    are not known (a step that only measured, an older result)."""
    pairs = getattr(c, "polar_pairs", None)
    if not pairs:
        return None
    return list((pairs.get(polar_marker(c, o)) or {}).get(polar_group(c, o) or POLAR_ALL) or [])


def polar_groups_tested(c, o) -> list | None:
    """The cell types the marker shown was tested in (the step's order); None when not known."""
    pairs = getattr(c, "polar_pairs", None)
    if not pairs:
        return None
    have = pairs.get(polar_marker(c, o)) or {}
    return [g for g in c.polar_groups or [] if have.get(g)]


def polar_toward(c, o):
    """What the marker points toward in a one-pair view: the one chosen when the step tested it for this marker
    and these cells, else the tested one of the largest effect (owner 2026-12-16: only what is available)."""
    pick = _clean(o, "polar_toward")
    tested = polar_towards_tested(c, o)
    if pick in (c.towards or []) and (tested is None or not tested or pick in tested):
        return pick
    if tested:
        return c.top_toward if c.top_toward in tested else tested[0]
    return c.top_toward


def polar_group(c, o, every=False):
    """The cell type a view reads, or None for all cells: a type the marker shown was never tested in is all cells.
    `every` for a view of every marker, where one of them tested in it is enough."""
    pick = _clean(o, "polar_group")
    if pick not in (c.polar_groups or []):
        return None
    pairs = getattr(c, "polar_pairs", None)
    shown = list((pairs or {}).values()) if every else [(pairs or {}).get(polar_marker(c, o)) or {}]
    if pairs and not any(have.get(pick) for have in shown):
        return None
    return pick


def polar_drawn(v, c, o) -> dict:
    """What a polarization plot draws of the pair chosen on it, and what its pickers offer: `{control: {"value",
    "only"}}`. A choice the step never tested is drawn as one it did, and the plot says that one."""
    if not (c.tested and c.polar_pairs):
        return {}
    every = "polar_marker" not in v.controls
    groups = ([g for g in c.polar_groups or [] if any(have.get(g) for have in c.polar_pairs.values())] if every
              else polar_groups_tested(c, o))
    out = {"polar_toward": {"value": polar_toward(c, o), "only": polar_towards_tested(c, o)},
           "polar_group": {"value": polar_group(c, o, every) or POLAR_ALL, "only": [POLAR_ALL, *groups]}}
    return {k: said for k, said in out.items() if k in v.controls and said["only"]}


def polar_image(c, o):
    """The image One image shows: the one chosen among those the result holds, else the first."""
    have = list(c.polar_images) or list(c.images)
    pick = _clean(o, "polar_image")
    return pick if pick in have else (have[0] if have else None)


def polar_value(c, o):
    pick = _clean(o, "polar_value")
    return pick if pick in ("effect", "excess") or (pick == "interface" and c.contact) else "effect"


def _polar(kind, *, rows="marker", columns="toward", one_image=False, test=None):
    """`test`: what greys a heatmap's squares under Significant only: "own" where each square is one image (its
    own test), "across" where they average images (the step's test across them), None where nothing can."""
    def kw(c, o):
        from plexora.plugins.scimap.server import install

        every = kind == "heatmap" and "marker" in (rows, columns)
        out = dict(kind=kind, label=c.label, group=polar_group(c, o, every))
        if kind == "heatmap":
            out.update(rows=rows, columns=columns, value=polar_value(c, o))
            if "marker" not in (rows, columns):
                out["marker"] = polar_marker(c, o)
            if rows == "group":
                out.pop("group")
            out.update(_polar_cut(c, o, test))
        else:
            out.update(marker=polar_marker(c, o), toward=polar_toward(c, o))
        if one_image:
            out["image"] = polar_image(c, o)
        if columns == "image" and install.has_param("pl.spatialPolarization", "groupBy"):
            out["groupBy"] = image_group(c, o)
        return out
    return kw


def _polar_cut(c, o, test) -> dict:
    """The heatmap's `pVal` (and `significance`): the cut Significant only greys at, None with it off. Nothing
    for a SCIMAP Pro that still hatches instead (no `significance`), which takes no None."""
    from plexora.plugins.scimap.server import install

    if not install.has_param("pl.spatialPolarization", "significance"):
        return {}
    if test == "own" and o.get("polar_significant"):
        return {"pVal": p_cut({"pval": o.get("polar_pval")})}
    if test == "across" and c.significance:
        # The test is named whether or not the switch is on: its adjusted p is on every square's hover.
        on = o.get("significant") and not _significant_off(c)
        return {"significance": c.significance["key"], "pVal": p_cut(o) if on else None}
    return {"pVal": None}


def _polar_failed(c, o, own) -> str:
    """What the title says of the squares that do not pass, where they are marked: grey with Significant only on,
    hatched by a SCIMAP Pro that knows no grey."""
    from plexora.plugins.scimap.server import install

    if not install.has_param("pl.spatialPolarization", "significance"):
        return "hatched: adjusted p 0.05 or more" if own else ""
    pval = _polar_cut(c, o, "own" if own else "across").get("pVal")
    return "" if pval is None else f"gray: adjusted p {pval:g} or more"


def _toward_words(c):
    return "each cell type" if c.towards and c.towards[0] not in c.features else "the neighbors carrying each marker"


def _in_cells(c, o, every=False):
    group = polar_group(c, o, every)
    return f" in {group}" if group else ""


def _polar_title(what):
    """The colors are said by the key, not here: a title long enough to be cut says less."""
    def said(*parts):
        parts = [p for p in parts if p]
        return f" ({'; '.join(parts)})" if parts else ""

    def title(c, o):
        marker, toward = polar_marker(c, o), polar_toward(c, o)
        value = {"excess": "share toward", "interface": "brighter at the contact"}.get(polar_value(c, o))
        if what == "matrix":
            where = f"mean of {len(c.images)} images" if c.many else _polar_failed(c, o, True)
            return f"Each marker pointing toward {_toward_words(c)}{_in_cells(c, o, True)}{said(value, where)}"
        if what == "byimage":
            return (f"Each marker pointing toward {_toward_words(c)}{_in_cells(c, o, True)} in {polar_image(c, o)}"
                    f"{said(value, _polar_failed(c, o, True))}")
        if what == "groups":
            return f"{marker} pointing toward {_toward_words(c)}, in each cell type{said(value)}"
        if what == "regions":
            return f"{marker} pointing toward {_toward_words(c)}, in each ROI{said(value)}"
        if what == "images":
            by = image_group(c, o)
            return (f"{marker} pointing toward {_toward_words(c)}{_in_cells(c, o)}, in each image"
                    + (f", by {by}" if by else "") + said(value))
        if what == "profile":
            return f"{marker} toward {toward}{_in_cells(c, o)}: the score by distance to the nearest ({c.length_unit})"
        return f"{marker} toward {toward}{_in_cells(c, o)}: each cell's angle to its neighbors carrying it"
    return title


def polar_spec(c, o) -> dict:
    """What the page draws for polarization (scimapEmbed.js `polar`): the marker, the pair (`from`: the cell type
    read, `to`: what it points toward), the layers and the color, read on the page from `cells/<id>/polar.bin`
    (server/polar.py)."""
    color = o.get("polar_color") if o.get("polar_color") in ("toward", "strength") else None
    return {"tool": "polarization", "marker": polar_marker(c, o), "tested": c.tested,
            "from": polar_group(c, o) if c.tested else None, "groups": bool(c.tested and c.polar_groups),
            "to": polar_toward(c, o) if c.tested else None,
            # What the pickers on the map offer: only what the step tested for this marker (and these cells).
            "towards_ok": polar_towards_tested(c, o) if c.tested else None,
            "groups_ok": polar_groups_tested(c, o) if c.tested else None,
            "layers": o.get("polar_layers") if o.get("polar_layers") in ("vectors", "heat", "both") else "vectors",
            "color": color if c.tested else "strength", "unit": c.unit,
            "direction": "contact" if c.contact else "nearest", "contacts": bool(c.contact and o.get("polar_contacts")),
            "scale": _number(o.get("polar_scale"), 1.0, 0.25, 4.0),
            "opacity": _number(o.get("polar_opacity"), 0.9, 0.1, 1.0),
            "min": _number(o.get("polar_min"), 0.0, 0.0, 1.0)}


def _number(value, default, lo, hi) -> float:
    """A stored number within [lo, hi], else `default`."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v)) if v == v else default


def _polar_map_title(c, o):
    marker = polar_marker(c, o)
    where = " in " + (_one(c, o) or "the tissue")
    if not c.tested:
        return f"Where {marker} is gathered in each cell" + where
    return f"{marker}{_in_cells(c, o)} toward the neighbors carrying {polar_toward(c, o)}" + where


#: The square clicked says how far a marker points toward another: the map opens on the same color.
_TOWARD = {"polar_color": {"value": "toward"}}
#: A heatmap square to the same pair on the tissue: the marker on the rows, what it points toward on the columns.
POLAR_SEE_IN_TISSUE = {"label": "See in tissue", "view": "tissue",
                       "set": {"polar_marker": "y", "polar_toward": "x", **_TOWARD}, "pair": True}
POLAR_ANGLES = {"label": "This pair's angles", "view": "rose", "set": {"polar_marker": "y", "polar_toward": "x"}}
#: From By cell type: the cell type on the rows.
POLAR_SEE_GROUP = {"label": "See in tissue", "view": "tissue",
                   "set": {"polar_group": "y", "polar_toward": "x", **_TOWARD}, "pair": True}
#: From By ROI and By image: the pair on the columns.
POLAR_SEE_TOWARD = {"label": "See in tissue", "view": "tissue", "set": {"polar_toward": "x", **_TOWARD}, "pair": True}
#: From By image: the pair on the rows, the image on the columns.
POLAR_SEE_TOWARD_ROW = {"label": "See in tissue", "view": "tissue",
                        "set": {"polar_toward": "y", "image": "x", **_TOWARD}, "pair": True}
POLAR_EACH_IMAGE = {"label": "This marker in each image", "view": "images", "set": {"polar_marker": "y"}}
#: Up to this many images, By image and One image open with the squares an image's own test leaves out in gray.
POLAR_FEW_IMAGES = 10
POLAR_PAIR_DEFAULTS = {"polar_marker": lambda c: c.top, "polar_toward": lambda c: c.top_toward,
                       "polar_group": POLAR_ALL}

#: Significant only on a polarization heatmap of one image a square: on, at 0.05 (the image's own test is always
#: there, as the hatching it replaces was). Over many images, off: each holds a few cells of a pair, next to none
#: pass alone, and the test is the one across them.
POLAR_SIGNIFICANCE = ("polar_significant", "polar_pval")
POLAR_OWN_DEFAULTS = {"polar_significant": lambda c: len(c.images) <= POLAR_FEW_IMAGES, "polar_pval": P_CUT}

CATALOGUE["polarization"] = (
    View("matrix", "Heatmap", "Every marker toward every neighbor", "polar_matrix", "spatialPolarization",
         _polar("heatmap", test="across"), _polar_title("matrix"),
         controls=("polar_group", "polar_value") + SIGNIFICANCE,
         quick=("polar_group", "polar_value"), axes={"x": "toward", "y": "marker"}, when=lambda c: c.tested,
         defaults={"polar_group": POLAR_ALL, "polar_value": "effect", **SIGNIFICANCE_DEFAULTS},
         actions=(POLAR_SEE_IN_TISSUE, POLAR_ANGLES, POLAR_EACH_IMAGE)),
    View("groups", "By cell type", "One marker in each cell type", "polar_groups", "spatialPolarization",
         _polar("heatmap", rows="group", test="across"), _polar_title("groups"),
         controls=("polar_marker", "polar_value") + SIGNIFICANCE,
         quick=("polar_marker",), axes={"x": "toward", "y": "polar_group"},
         when=lambda c: c.tested and bool(c.polar_groups),
         defaults={"polar_marker": lambda c: c.top, "polar_value": "effect", **SIGNIFICANCE_DEFAULTS},
         actions=(POLAR_SEE_GROUP,)),
    View("regions", "By ROI", "One marker in each ROI", "polar_regions", "spatialPolarization",
         _polar("heatmap", rows="roi"), _polar_title("regions"),
         controls=("polar_marker", "polar_group", "polar_value"), quick=("polar_marker", "polar_group"),
         axes={"x": "toward", "y": "roi"}, when=lambda c: c.tested and bool(c.polar_roi),
         defaults={"polar_marker": lambda c: c.top, "polar_group": POLAR_ALL, "polar_value": "effect"},
         actions=(POLAR_SEE_TOWARD,)),
    View("images", "By image", "One marker in each image", "polar_images", "spatialPolarization",
         _polar("heatmap", rows="toward", columns="image", test="own"), _polar_title("images"),
         controls=("image_group", "polar_marker", "polar_group", "polar_value") + POLAR_SIGNIFICANCE,
         quick=("polar_marker", "polar_group", "image_group"),
         axes={"x": "image", "y": "toward"}, when=lambda c: c.tested and c.many,
         defaults={"image_group": lambda c: c.images_by,
                   "polar_marker": lambda c: c.top, "polar_group": POLAR_ALL, "polar_value": "effect",
                   **POLAR_OWN_DEFAULTS},
         actions=(POLAR_SEE_TOWARD_ROW,)),
    View("byimage", "One image", "One image's heatmap, with its p-values", "polar_one", "spatialPolarization",
         _polar("heatmap", one_image=True, test="own"), _polar_title("byimage"),
         controls=("polar_image", "polar_group", "polar_value") + POLAR_SIGNIFICANCE, quick=("polar_image", "polar_group"),
         axes={"x": "toward", "y": "marker"}, when=lambda c: c.tested and (c.many or len(c.polar_images) > 1),
         defaults={"polar_group": POLAR_ALL, "polar_value": "effect", **POLAR_OWN_DEFAULTS},
         actions=(POLAR_SEE_IN_TISSUE,)),
    View("profile", "By distance", "One pair: the score by distance to the nearest carrier", "polar_distance",
         "spatialPolarization", _polar("distance"), _polar_title("profile"),
         controls=("polar_marker", "polar_toward", "polar_group"), quick=("polar_marker", "polar_group", "polar_toward"),
         when=lambda c: c.tested, kind="plot", defaults=dict(POLAR_PAIR_DEFAULTS)),
    View("rose", "Rose", "One pair: the angle of each cell to its neighbors carrying the other", "rose",
         "spatialPolarization", _polar("rose"), _polar_title("rose"),
         controls=("polar_marker", "polar_toward", "polar_group"), quick=("polar_marker", "polar_group", "polar_toward"),
         when=lambda c: c.tested, defaults=dict(POLAR_PAIR_DEFAULTS)),
    replace(TABLE, hint="The numbers behind the step: each pair per image, or the cells measured per marker"),
    # The vectors on the tissue: an arrow per cell where the marker is gathered, colored toward its neighbors that
    # carry the pair's other feature or by strength, and each cell colored as a heatmap (server/polar.py,
    # scimapEmbed.js `polar`).
    View("tissue", "Tissue map", "The vectors on the tissue: which way each cell's marker points",
         "map", "spatialScatterPlot", lambda c, o: _scatter(c, o, c.source or c.image),
         _polar_map_title,
         controls=("polar_marker", "polar_toward", "polar_group", "image", "polar_layers", "polar_color",
                   "polar_contacts", "points"),
         quick=("polar_marker", "polar_toward", "image"),
         on_plot=("polar_marker", "polar_toward", "polar_group", "polar_layers", "polar_color", "polar_contacts"),
         defaults={"points": 1.0, **POLAR_PAIR_DEFAULTS,
                   "polar_layers": "vectors", "polar_color": lambda c: "toward" if c.tested else "strength"},
         kind="embedding", when=lambda c: bool(c.images)),
)

# BIOLOGIST-R5-12: Cell types by region opens on each region's log2 observed / expected bars, the median over
# images, grey under the count floor; p ranks within an image and is not drawn (SCIMAP Pro pl.volcano(kind="bars")).
REGION_BARS_TITLE = "Cell types in each ROI against the whole image (log2 observed / expected)"
CATALOGUE["regions"] = (
    View("bars", "Bars", "Each ROI's cell types against the whole image", "hbars", "volcano",
         lambda c, o: dict(label=c.label, kind="bars", groupBy="roi", names="feature"),
         lambda c, o: REGION_BARS_TITLE),
    TABLE,
)

# A renamed neighborhood column has no phenotype beside it: no "What each
# holds", and Sizes (its default) first.
CATALOGUE["nbh_labels"] = tuple(sorted((v for v in CATALOGUE["neighborhoods"] if v.id not in ("holds", "enrichment")),
                                       key=lambda v: v.id != "sizes"))

# -- Image overlays: each step's tissue map over the image its cells came from ---------------------------------


def _with_overlay(family, hint, **kw):
    """`family`'s Image overlay, after its tissue map (each variant of it)."""
    out = []
    for view in CATALOGUE[family]:
        out.append(view)
        if view.id == "tissue":
            out.append(_overlay(view, hint, **kw))
    CATALOGUE[family] = tuple(out)


_with_overlay("groups", "Each group's cells on the image, outlined or filled", controls=("group",))
_with_overlay("embedding", "The UMAP's colors on the image")
_with_overlay("neighborhoods", "Each neighborhood on the image", defaults={"mask": "filled"}, controls=("group",))
# A pair is read from its colours: each cell a dot, the mask's outlines one click away (owner, 2026-12-11).
_with_overlay("distance", "One pair on the image: each cell by its distance to the nearest of a type",
              defaults={"mask": "centroids"})
_with_overlay("interaction", "One pair on the image: the cells with a neighbor of the other type",
              defaults={"mask": "centroids"})
_with_overlay("proximity", "The zone where they all meet, on the image")
_with_overlay("aggregates", "Each patch on the image", defaults={"mask": "filled"})
_with_overlay("hotspots", "Hot and cold cells on the image")
_with_overlay("quality", "The flagged cells on the image: is it the staining, the segmentation or the tissue?")
_with_overlay("boundary", "Where the edge runs, on the image")
# Over the image the cells are colored by strength under their arrows (owner, 2026-12-14).
_with_overlay("polarization", "The vectors on the image: which way each cell's marker points",
              defaults={"mask": "centroids", "polar_layers": "both", "polar_color": "strength"})
_with_overlay("svg", "One gene's cells on the image")
# The groups, or one marker: over its own stain where the image has a channel of that name.
_with_overlay("markers", "The groups, or one marker, on the image",
              extra=lambda c, o: {"channels": [_svg_gene(c, o)] if _svg_gene(c, o) else [], "legend": "scale"}
              if o.get("gene_color") == "gene" else {})
_with_overlay("nbh_labels", "Each neighborhood on the image", defaults={"mask": "filled"}, controls=("group",))


def _add_overlay(family, base, hint, **kw):
    """The tissue map of a step: on its image where one is linked, else the cells alone (`offered` gives one of the two)."""
    import dataclasses

    CATALOGUE[family] = CATALOGUE[family] + (dataclasses.replace(base, hint=base.hint or hint, kind="embedding"), _overlay(base, hint, **kw))


def _marker_shown(c, o):
    """The marker an expression overlay colours by: the one chosen, else the first."""
    pick = _clean(o, "markerA")
    return pick if pick in c.markers else (c.markers[0] if c.markers else None)


def _marker_map(c, o):
    marker = _marker_shown(c, o)
    return {**_scatter(c, o, marker), "layer": o.get("layer") or c.layer}


def _marker_channel(c, o):
    """The marker's own stain shown under its values, when the image has a channel of that name."""
    marker = _marker_shown(c, o)
    return {"channels": [marker] if marker else [], "legend": "scale"}


_add_overlay("expression", View("tissue", "Tissue map", "", "map", "spatialScatterPlot", _marker_map,
                                lambda c, o: f"{_marker_shown(c, o)} in " + (_one(c, o) or "the tissue"),
                                controls=("markerA", "image", "layer", "points"), quick=("markerA", "image"),
                                defaults={"points": 1.0, "markerA": lambda c: c.markers[0] if c.markers else None,
                                          **READING},
                                when=lambda c: bool(c.markers) and not c.compared),
             "One marker's values on the cells, over its own stain", extra=_marker_channel,
             defaults={"mask": "filled"})
_add_overlay("composition", _map("", lambda c, o: _shown_said(c, o, c.source) or f"{_said_first(c.source)}", lambda c, o: c.source,
                                 controls=("groups", "image", "points"), quick=("groups", "image"),
                                 when=lambda c: bool(c.images) and bool(c.source) and not c.per),
             "Each kind of cell on the image")
_GRADIENT_TISSUE = View("tissue", "Tissue map", "Each cell's distance to the structure, or a marker's values", "map",
                        "spatialScatterPlot", _gradient_map, _gradient_map_title,
                        controls=("tint", "feature", "within", "image", "points"),
                        quick=("tint", "feature", "within", "image"), kind="embedding",
                        defaults={"points": 1.0, "tint": "distance", "within": WITHIN_ALL,
                                  "feature": lambda c: _profile_feature(c, {})},
                        when=lambda c: bool(c.images) and bool(c.label))


def _gradient_overlay(c, o):
    """A marker's values over its own stain; the distance over the nuclei."""
    if o.get("tint") == "marker":
        return {"channels": [m for m in [_profile_feature(c, o)] if m], "legend": "scale"}
    return {}


_add_overlay("gradients", _GRADIENT_TISSUE, "Each cell's distance to the structure, or a marker's values, on the image",
             extra=_gradient_overlay, defaults={"mask": "filled"})


FAMILY = {
    "cluster": "groups", "name_groups": "groups", "celltypes": "groups",
    "umap": "embedding", "composition": "composition", "expression": "expression",
    "distance": "distance", "interaction": "interaction", "neighborhoods": "neighborhoods",
    "markers": "markers", "compare": "compare", "quality": "quality",
    "normalize": "normalized", "pca": "graph", "svg": "svg", "region_enrichment": "regions",
    "association": "association", "survival": "survival",
    "proximity": "proximity", "aggregates": "aggregates", "hotspots": "hotspots",
    "gradients": "gradients", "boundary": "boundary", "mixed_model": "mixed_model", "fold_change": "fold_change",
    "polarization": "polarization",
    "batch": "batch",
}

#: What a step opens on: its primary view, one panel that answers the step's
#: question for every group, image and pair (proposal A8, PR-3, owner D2).
#: Other views are a sidebar card away; "Add a view beside" stays explicit.
DEFAULTS = {
    "groups": ("heatmap",),
    "embedding": ("embedding",),
    "composition": ("stacked",),
    "expression": ("heatmap",),
    "distance": ("chance", "matrix"),
    "interaction": ("matrix",),
    "neighborhoods": ("enrichment", "holds"),
    "nbh_labels": ("sizes",),
    "markers": ("ranked",),
    "compare": ("forest",),
    "association": ("effect",),
    "survival": ("forest",),
    "proximity": ("samples", "against", "scores"),
    "aggregates": ("samples", "tissue"),
    "hotspots": ("tissue",),
    "gradients": ("trends", "profile"),
    "boundary": ("edge", "meets"),
    "polarization": ("matrix", "tissue"),
    "mixed_model": ("forest",),
    "fold_change": ("heatmap",),
    "quality": ("perimage",),
    "normalized": ("depth", "histograms"),
    "graph": ("pca",),
    "batch": ("before",),
    "svg": ("ranking", "table"),
    "regions": ("bars",),
}


def offered(tool_id, c: Ctx | None = None) -> list[View]:
    views = list(CATALOGUE.get(FAMILY.get(tool_id), ()))
    if c is not None:
        views = [v for v in views if v.when is None or v.when(c)]
        if any(v.id == "overlay" for v in views):
            # One map of the tissue: where an image is linked the Image overlay is the Tissue map (its Image
            # toggle off draws the cells alone), so the two are never offered side by side (owner, 2026-12-09).
            views = [v for v in views if v.id != "tissue"]
    return views


def _in_place(view_id, ids) -> str:
    """The view a step shows for `view_id` among the ids it offers: a Tissue map is shown as the Image overlay
    where an image is linked."""
    return "overlay" if view_id == "tissue" and "tissue" not in ids and "overlay" in ids else view_id


#: Views retired, and the view a notebook that saved one opens instead. "More or less only" showed the
#: Matrix's signs alone (owner, 2026-12-06: keep one).
RETIRED = {("interaction", "binary"): "matrix"}


def find(tool_id, view_id, c: Ctx | None = None) -> View | None:
    view_id = RETIRED.get((tool_id, view_id), view_id)
    offer = offered(tool_id, c)
    view_id = _in_place(view_id, {v.id for v in offer})
    return next((v for v in offer if v.id == view_id), None)


#: A family's default on a one-image notebook, where its usual default has an image axis of one (PR-5).
ONE_IMAGE = {"composition": ("kinds",), "quality": ("tissue",)}


def primary(tool_id, c: Ctx | None = None) -> View | None:
    """The one view a step opens on: its family's default when this data can
    have it, else the first view it offers."""
    offer = offered(tool_id, c)
    wanted = DEFAULTS.get(FAMILY.get(tool_id), ())
    if c is not None and c.described:
        wanted = ("described",)
    elif c is not None and c.by_group:
        wanted = ("groups",) + tuple(wanted)
    elif c is not None and FAMILY.get(tool_id) == "compare" and len(c.features) > MANY_TESTS \
            and not c.pairs:
        # Many markers compared: the volcano, where a forest of every one would be unreadable.
        wanted = ("volcano",) + tuple(wanted)
    elif c is not None and FAMILY.get(tool_id) == "survival" and c.what == "group":
        wanted = ("groups",)
    elif c is not None and FAMILY.get(tool_id) == "survival" and c.what == "composition" \
            and not (c.outcome or {}).get("adjusted"):
        # The curves say what happened to the patients; the forest, one ratio per label, is a card away.
        wanted = ("curve",) + tuple(wanted)
    elif c is not None and c.compared:
        # Marker expression comparing two values opens on the comparison.
        wanted = ("contrast", "volcano") + tuple(wanted)
    elif c is not None and (c.contrast or {}).get("reference"):
        # One region against another: the answer, before the shares.
        wanted = ("contrast",) + tuple(wanted)
    elif c is not None and c.state_of:
        wanted = ("states",)
    elif c is not None and c.by and c.many and FAMILY.get(tool_id) == "composition":
        # A cohort with a condition opens on the images grouped by it (BIOLOGIST-R5-11).
        wanted = ("grouped",) + tuple(wanted)
    if c is not None and not c.many:
        wanted = ONE_IMAGE.get(FAMILY.get(tool_id), ()) + tuple(wanted)
    ids = {v.id for v in offer}
    return next((v for name in wanted for v in offer if v.id == _in_place(name, ids)), offer[0] if offer else None)


def default_panels(tool_id, c: Ctx | None = None) -> list[dict]:
    # A default panel is named after its view, so `figures/heatmap.png`
    # keeps naming the same figure.
    if FAMILY.get(tool_id) == "batch":
        return [{"id": v, "view": v, "opts": {}} for v in BATCH_PANELS if find(tool_id, v, c) is not None]
    view = primary(tool_id, c)
    out = [{"id": view.id, "view": view.id, "opts": {}}] if view else []
    # A folded call's result beside the step's own (owner, 2026-12-05): Cell composition's enrichment beside
    # the shares, Marker expression's heatmap beside its comparison.
    second = (next((v for v in (("patients",) if (c.contrast or {}).get("reference") else ("regions", "contrast"))
                    + ("enrichment",) if find(tool_id, v, c) is not None), None)
              if c is not None and c.enrichment else
              next((v for v in ("patients", "heatmap") if find(tool_id, v, c) is not None), None)
              if c is not None and c.compared else None)
    if view and second and second != view.id and find(tool_id, second, c) is not None:
        out.append({"id": second, "view": second, "opts": {}})
    return out


# -- settings kept on the cell -------------------------------------------------


_KEYS = {"panel",  # drawn as one panel of a figure of several (figurebook.py)
         "length_unit", "one_marker", "images", "image", "groups", "from", "to", "target", "markers", "markerA", "markerB", "split",
         "groupby", "averaged", "scale", "standard", "dotscale", "bars", "prevalence", "order",
         "horizontal", "points", "layer", "log", "top", "all", "feature", "rank", "group", "color", "gate_layer",
         "significant", "pval", "heat", "cmap", "compare", "basis", "sample", "target_cells", "measured",
         "display", "floor", "sort", "values", "summary", "density", *MADE,
         # Related clusters (`RELATED`): its markers and tree, and what the page keeps of its cut -- where the tree
         # is cut (0 to 100), the clusters kept apart, those added to another's group, the names typed for groups,
         # and the names a merge replaced (for its undo).
         "related_markers", "related_kinds", "related_pick", "compare_by", "tree_from", "cut", "apart", "joined", "group_names",
         "prior", "made",
         # An Image overlay's (`_overlay`).
         "mask", "show", "opacity", "range", "edges", "links", "highlight", "outlines",
         # Cell-cell interaction's By image and Across radii.
         "image_group", "pair_count",
         # Boundaries around one region.
         "edge_place", "edge_types", "edge_color",
         # The share of the tissue two types share, or of the edge a type gathers along.
         "area_pair", "area_squares", "area_only",
         # Hotspots' By image: hot or cold.
         "side",
         # Cell aggregates By image: the share in a patch, that above chance, or the patches.
         "patch_value",
         # Batch correction By cell type: mixing, or its own kind.
         "kept_apart",
         # Cell composition's split: the value shown against the reference.
         "region",
         # What the images stand by (samplefigs, countfigs).
         "sort_by", "depth_order",
         # Spatially variable genes.
         "gene_count", "gene_rank", "only_genes", "gene_color", "marker_group",
         # A pair on the tissue (`pair_spec`).
         "pair_from", "pair_to", "pair_density", "near",
         # Spatial distance's Within distance.
         "reach", "bin_count", "band_edges", "band_value",
         # Cell polarization's tissue map (`polar_spec`): the marker, what is drawn and how it is colored, and the
         # arrows' length, opacity and the weakest strength drawn, set on the plot's own panel.
         "within", "tint",
         "polar_marker", "polar_toward", "polar_group", "polar_image", "polar_value", "polar_layers", "polar_color", "polar_scale",
         "polar_opacity", "polar_min", "polar_contacts", "polar_significant", "polar_pval",
         # The colour range a person set on a pair map (`range` above, a distance's) and on its density.
         "heat_range",
         # A pair's Image overlay with its image off: the cells alone (scimapEmbed.js `imageMode`).
         "imagemode",
         # The groups a legend click hid on the page: a download leaves them out (figures.hide_groups).
         "hidden",
         # Other arguments of the plotting function, as `name = value` lines (`figures.extra_of`): what the
         # function takes and no control sets.
         "extra"}
#: The longest text `extra` holds.
EXTRA_MAX = 4000


#: The most items a stored display list keeps (hidden markers, groups shown).
LIST_MAX = 20_000

#: The display settings kept as a small map: Related clusters' `joined` (a cluster -> the cluster whose group it
#: was added to), `group_names` (a group's key -> the name typed) and `prior` (a cluster -> the name a merge
#: replaced in Name the clusters).
DICT_KEYS = frozenset({"joined", "group_names", "prior"})


def clean_opts(opts) -> dict:
    """Only known keys, only plain values, nothing large: these are display
    settings, stored with the notebook. A list keeps up to LIST_MAX items: a
    panel of thousands of markers can hide most of them."""
    out = {}
    for key, value in (opts or {}).items():
        if key not in _KEYS:
            continue
        if isinstance(value, list):
            value = [str(v)[:200] for v in value[:LIST_MAX]]
        elif isinstance(value, dict):
            # Related clusters' maps (cluster -> cluster or name): plain short strings, a few thousand at most.
            if key not in DICT_KEYS:
                continue
            value = {str(k)[:200]: str(v)[:200] for k, v in list(value.items())[:LIST_MAX]
                     if v is not None and not isinstance(v, (dict, list))}
        elif isinstance(value, bool):
            pass
        elif isinstance(value, (int, float)):
            value = float(value)
        elif value is None:
            continue
        else:
            value = str(value)[:EXTRA_MAX if key == "extra" else 200]
        out[key] = value
    return out


def clean_panels(tool_id, panels) -> list[dict]:
    known = {v.id for v in offered(tool_id)}
    out, seen = [], set()
    for panel in panels or []:
        if len(out) >= MAX_PANELS:
            break
        if not isinstance(panel, dict) or panel.get("view") not in known:
            continue
        pid = str(panel.get("id") or "")[:12] or chr(97 + len(out))
        if pid in seen:
            continue
        seen.add(pid)
        kept = {"id": pid, "view": panel["view"], "opts": clean_opts(panel.get("opts"))}
        back = panel.get("back")
        if isinstance(back, dict) and back.get("view") in known:
            # The heatmap a pair map was opened from ("See in tissue"), so Back to heatmap returns to it as it was.
            kept["back"] = {"view": back["view"], "opts": clean_opts(back.get("opts"))}
        out.append(kept)
    return out


def back_of(panel) -> dict:
    """`{"back": ...}` for a panel opened from a heatmap ("See in tissue"), else nothing: what the page is sent."""
    return {"back": panel["back"]} if panel.get("back") else {}


def panels_of(cell, c: Ctx | None = None) -> list[dict]:
    """The panels a step shows: its kept ones, else the tool's defaults."""
    kept = clean_panels(cell.get("tool"), cell.get("views"))
    ids = {v.id for v in offered(cell.get("tool"), c)}
    seen, shown = set(), []
    for p in kept:
        view = _in_place(p["view"], ids)
        if view in ids and not (view == "overlay" and view in seen):
            # A Tissue map kept beside an Image overlay is the same map once the overlay takes its place.
            seen.add(view)
            shown.append(p if view == p["view"] else {**p, "view": view})
    kept = shown
    if FAMILY.get(cell.get("tool")) == "batch" and [p["view"] for p in kept] == ["table", "after"]:
        # The former default, kept only because a setting was chosen on it (a Color by): the step's panels as
        # they open now, After keeping its settings and Before taking the same coloring.
        after = next(p for p in kept if p["view"] == "after")
        upgraded = default_panels(cell.get("tool"), c)
        for p in upgraded:
            if p["view"] in ("before", "after"):
                p["opts"] = dict(after["opts"])
        return upgraded
    return kept or default_panels(cell.get("tool"), c)


# -- what the page is sent --------------------------------------------------------


def defaults(view: View, c: Ctx) -> dict:
    """A view's defaults for this step (some depend on the matrix)."""
    return {k: (v(c) if callable(v) else v) for k, v in view.defaults.items()}


def spec(tool_id, view: View, c: Ctx, opts) -> dict:
    """`{name, title, fn, kwargs}` for one view with its settings."""
    from plexora.plugins.scimap.server import palette

    opts = dict(opts or {})
    # A violin kept from before the Log switch: its Linear / Log scale is the log.
    if view.id == "violin" and opts.get("scale") in ("linear", "log") and "log" not in opts:
        opts["log"] = opts.pop("scale") == "log"
    base = defaults(view, c)
    if "layer" in opts and "log" not in opts:
        # A layer chosen without a word on log: log1p follows what that layer holds.
        base.pop("log", None)
    o = {**base, **opts}
    c = shown_in(c, o)
    from plexora.plugins.scimap.server import lexicon as words_of

    title = words_of.fill(view.title(c, o) if callable(view.title) else (view.title or view.name), c.mode)
    kwargs = view.kw(c, o) if view.kw else {}
    if c.tool == "gradients" and view.fn in SCATTER_FNS and o.get("tint") != "marker" and not chosen_cmap(o):
        o = {**o, "cmap": "nearness"}
    if view.fn in SCATTER_FNS and chosen_cmap(o):
        # The colour map chosen on the page's scatter: SCIMAP Pro's own `cmap`, so the download draws it too.
        kwargs = {**kwargs, "cmap": CMAPS[chosen_cmap(o)]}
    out = {"name": view.id, "title": title, "fn": view.fn, "kwargs": kwargs, "kind": view.kind}
    if c.per and palette.NO_PATCH in c.categories(c.per):
        out["says"] = {palette.NO_PATCH: palette.NO_PATCH_SAID}
    by_outcome = view.fn == "responseAssociation" and view.id == "feature"
    if by_outcome or (FAMILY.get(tool_id) in ("compare", "mixed_model")
                      and view.fn in ("compareGroups", "volcano", "leaveOneOut")):
        # The words and marks of a comparison's plots, on the page and in the file (`comparefigs`).
        from plexora.plugins.scimap.server import comparefigs

        out["compare"] = comparefigs.describe(c, "left_out" if view.fn == "leaveOneOut" else
                                              "samples" if by_outcome else kwargs.get("kind"),
                                              kwargs.get("feature"))
        out["compare"]["box"] = o.get("summary") == "box"
        if kwargs.get("kind") == "pairs":
            out["compare"]["title"] = title.rsplit(":", 1)[0]
    if view.fn == "foldChange":
        from plexora.plugins.scimap.server import foldfigs

        made = foldfigs.describe(c)
        if made:
            out["fold"] = made
    if view.fn == "responseAssociation" and view.id == "effect" and c.outcome:
        out["outcome"] = c.outcome
    if view.fn == "survivalAnalysis" and c.outcome:
        out["outcome"] = outcomefigs.describe(c, "ratios" if view.id == "forest" else "curves",
                                              (kwargs.get("feature") or [None])[0])
    if c.pairs:
        of = "the first group" if view.id == "pairs" else c.pairs.get("group")
        out["pairs"] = {**c.pairs, "axis": resultpairs.axis(c.pairs, of, c.length_unit)}
    if view.id == "radii":
        out["pairs"] = {"tool": "interaction"}
        _radii_in, shown, unit = radii_of(c)
        own = (c.graph or {}).get("radius")
        shown = [r / c.um_per_px for r in shown] if c.in_px and unit != c.unit else shown
        out["radii"] = {"unit": c.length_unit if c.in_px else unit, "own": min(shown, key=lambda r: abs(r - own * (
            c.length_scale if unit != c.unit else 1.0))) if own else None}
    if view.fn == "boundary" and kwargs.get("kind") == "depth":
        # Its distances are read in µm when the pixels' size is known.
        out["edge_axis"] = {"unit": c.length_unit, "scale": c.length_scale,
                            "of": c.edge_of}
    if view.fn == "spatialAggregate" and kwargs.get("kind") == "settings":
        # Each line a radius: said in the unit people think in, with the step's own settings marked.
        out["patch_axis"] = {"unit": c.length_unit, "scale": c.length_scale,
                             "radius": c.own_radius, "purity": c.own_purity}
    if view.fn == "spatialProximityScore" and kwargs.get("kind") == "radii":
        # Its radii too, with the step's own one marked.
        out["zone_axis"] = {"unit": c.length_unit, "scale": c.length_scale,
                            "own": c.own_radius}
    if c.group and c.names.get(c.group):
        # Clustering's suggested names beside its ids, on the page's figure and the download (figures._named_ticks).
        out["names"] = dict(c.names[c.group])
    if view.fn == "boundary" and view.id == "meets" and c.names.get(c.source):
        out["names"] = dict(c.names[c.source])  # its rows and columns are the regions, not the cell types at their edges
    if view.fn == "violin" and len(kwargs.get("keys") or ()) == 1 and kwargs["keys"][0] not in c.markers:
        out["score"] = str(kwargs["keys"][0])  # a value per cell the step made: its axis says which
    axis = _length_axis(view, c)
    if axis:
        out["length_axis"] = axis
    if view.kind == "embedding" and view.fn in SCATTER_FNS:
        out["scatter"] = scatter_spec(view.fn, kwargs, c, o)
        if view.overlay is not None and view.fn == "spatialScatterPlot":
            out["scatter"]["overlay"] = overlay_spec(view, c, o)
        if c.tool in PAIR_TOOLS and view.id in ("tissue", "overlay"):
            out["scatter"]["pair"] = pair_spec(c, o)
        if c.tool == "polarization" and view.id in ("tissue", "overlay"):
            out["scatter"]["polar"] = polar_spec(c, o)
    if view.id == "areas_map":
        o = _area_opened(c, o)
        out["scatter"] = {**scatter_spec("spatialScatterPlot", _scatter(c, o, c.group if c.tool == "boundary" else c.source),
                                         c, o), "places": places_spec(c, o)}
    if "layer" in view.controls or view.fn in ("heatmap", "dotplot", "rankFeatures"):
        # The view spec the page, the download and Figure Builder draw from.
        r = resolve(c, o)
        if view.fn not in ("heatmap", "dotplot"):
            r["top"] = None  # a ranking or a spread draws what it is given
        if view.id == "violin" and not _clean(o, "markers") and not c.asked and c.group and len(c.markers) > VIOLIN_TOP:
            r["pick"] = VIOLIN_TOP
        if view.fn == "dotplot" and kwargs.get("_gate"):
            r["reads"] = reads_text(c, GATED, False)
        if view.fn == "rankFeatures":
            # Never a stain or a control probe, never a bar at or below no difference (INTERPRETATION-R5-13).
            r["hide"] = list(c.hidden)
        r["standard"] = {"column": "marker", "row": "group"}.get(o.get("standard") or "column") \
            if view.fn == "heatmap" else None
        r["clustered"] = bool(kwargs.get("clusterRows"))
        from plexora.plugins.scimap.server import lexicon

        r["words"] = lexicon.words(c.mode)
        out["resolved"] = r
    if view.id == SIZES.id and _one_bar(c, o):
        out["resolved"] = {**(out.get("resolved") or {}), "stacked_images": _one_bar(c, o)}
    return out


def _length_axis(view, c) -> dict | None:
    """The axis of a plot SCIMAP Pro draws in the unit stored, and what each number on it is multiplied by to be read
    in this view's (`figures._scale_axis`). None for one that needs nothing, or is asked for in that unit."""
    if view.id == "radii" and c.tool == "interaction":
        # Computed at round µm (`radii_of`), so it is the pixels that are worked out.
        return {"axis": "x", "scale": 1.0 / c.um_per_px} if c.in_px and c.um_per_px else None
    if c.length_scale == 1.0 or not shows_length(view, c):
        return None
    if view.fn in ("compareGroups", "volcano", "leaveOneOut"):
        return {"axis": {"samples": "y", "groups": "z"}.get(view.id, "x"), "scale": c.length_scale}
    where = {("polarization", "profile"): "x", ("gradients", "bytype"): "y"}.get((FAMILY.get(c.tool, c.tool), view.id))
    return {"axis": where, "scale": c.length_scale} if where else None


def scatter_spec(fn, kwargs, c: Ctx, o) -> dict:
    """What the page's scatter draws, read off the very call the download
    makes, so the two cannot disagree (C5, A9b): the coordinates (`spatial`
    or an `obsm` key and two of its dimensions), the colour column and the
    layer it is read from, the one image, the point size, and for positions
    y down, equal aspect and the unit."""
    from plexora.plugins.scimap.server import embedding

    def one(value):
        if isinstance(value, (list, tuple)):
            return value[0] if len(value) == 1 else None
        return value

    out = {"color": one(kwargs.get("colorBy")), "layer": kwargs.get("layer"),
           "points": float(o.get("points") or 1.0), "cmap": chosen_cmap(o)}
    if c.tool == "gradients" and out["color"] == f"{c.label}_distance":
        out["cmap"] = out["cmap"] or "nearness"  # red near, blue far, as every distance on the tissue
    if kwargs.get("_within"):
        out["color"] = embedding.only(*kwargs["_within"], out["color"])
    if kwargs.get("_color_title"):
        # What Color by and the legend call the view's own color, its unit, and its range when it isn't the data's own.
        out.update({k: kwargs["_" + k] for k in ("color_title", "color_note", "color_range") if kwargs.get("_" + k)})
    if kwargs.get("_only"):
        out["shown"] = kwargs["_only"][1]
    if kwargs.get("_scale") == "log":
        out["scale"] = "log"  # a number coloured by log1p, its legend in real units (scimapEmbed.js)
    if fn == "spatialScatterPlot":
        out.update(key=embedding.SPATIAL, dims=[0, 1], image=one(kwargs.get("subset")), y_down=True, equal=True,
                   unit=c.unit, x=kwargs.get("xCoordinate"), y=kwargs.get("yCoordinate"))
        if c.in_px:
            out["in_px"] = True  # its lengths in pixels, though their size is known
        if c.tool == "gradients" and str(out["color"] or "").endswith(f"{c.label}_distance") or \
                (c.tool == "gradients" and kwargs.get("_color_range")):
            out["color_length"] = True  # the color is a distance, so its numbers follow the unit
        if c.tool == "hotspots" and o.get("heat") and out["color"] and _hot_name(c, o) != WHERE:
            # The Gi* z score sp.spatialHotspots wrote beside each call (`<label>_<name>_z`), drawn by the page
            # as a smooth surface under the cells. No SCIMAP Pro plot draws one.
            out["heat"] = {"column": f"{out['color']}_z"}
    elif fn == "pca":
        dims = list(kwargs.get("components") or (0, 1))[:2]
        out.update(key=kwargs.get("useRep") or "X_pca", dims=[int(d) for d in dims], image=None,
                   y_down=False, equal=True, axes=[f"PC{int(d) + 1}" for d in dims])
    else:
        out.update(key=kwargs.get("basis") or "X_umap", dims=[0, 1], image=None, y_down=False, equal=True)
    return out


def _roles(c: Ctx) -> dict:
    """What each axis role of a view is: the setting a click narrows, and the
    column the tissue can be colored by."""
    return {
        "group": {"opt": "groups", "column": c.group},
        "kind": {"opt": "groups", "column": c.source},
        "from": {"opt": "from", "column": c.source},
        "to": {"opt": "to", "column": c.source},
        "image": {"opt": "images", "column": None},
        "marker": {"opt": "markers", "column": None},
        "feature": {"opt": "only_genes", "column": None},
        # Cell polarization's heatmaps: a click picks the pair (its actions), never narrows a list.
        "toward": {"opt": None, "column": None},
        "polar_group": {"opt": None, "column": c.group},
        "roi": {"opt": None, "column": c.polar_roi},
        "within": {"opt": None, "column": None},
    }


#: What a plot is of: the cell types, the marker, the group, the image. Chosen on the plot itself, never in the sidebar
#: (owner, 2026-12-28); how it is drawn and what it leaves out stay in the sidebar. In the order they are read; one is
#: on the plot of a view that has it among its `quick`, an image wherever there are several.
SUBJECTS = ("pair_from", "pair_to", "from", "to", "area_pair", "feature", "markerA", "markerB", "markers", "marker_group",
            "one_marker", "polar_marker", "polar_group", "polar_toward", "within", "region", "edge_types", "polar_image", *MADE)
IMAGE_KEYS = ("image", "images")


def plot_keys(v, names, every) -> tuple:
    """`(on_plot, subjects)` of a view: the controls set on the plot only, and those of them its bar draws from the
    catalogue (a pair map's own bar draws the rest). A two-way switch or the bins among its `quick` are on it too."""
    subjects = [k for k in SUBJECTS if k in v.quick and k in names and k not in v.on_plot]
    subjects += [k for k in IMAGE_KEYS if k in names]
    switches = [k for k in v.quick if k in names and every[k]["type"] in ("segment", "bins")]
    return list(dict.fromkeys([*v.on_plot, *subjects, *switches])), subjects


def catalogue(tool_id, c: Ctx) -> dict:
    """The views this step offers and the controls they use, for the bar, the
    sidebar and the drill-down menu."""
    from plexora.plugins.scimap.server import lexicon

    every = lexicon.fill_all(controls(c), c.mode)
    roles = _roles(c)
    views, used = [], set()
    offered_ids = {v.id for v in offered(tool_id, c)}
    for v in offered(tool_id, c):
        names = [k for k in v.controls
                 # Top per group and Show all only where there are too many to show (D4).
                 if (c.many_features or v.fn not in ("heatmap", "dotplot") or k not in ("top", "all"))
                 # Significant only where the step tested its pairs across images.
                 and (k not in SIGNIFICANCE or _cut_offered(c))
                 # Per only where a sample column can pool the images.
                 and (k != "sample" or sample_columns(c))
                 # Group images by only where there is something to group them by.
                 and (k != "image_group" or c.image_groups or c.tool != "interaction")
                 # Cell polarization: Cells only where results were split by cell type, Contacts only over the
                 # cells that touch, Toward only after the test.
                 and (k != "within" or len(c.within) > 1) and (k != "image_group" or c.image_groups)
                 and (k != "region" or len((c.contrast or {}).get("regions") or ()) > 1)
                 and (k not in MADE or len(c.left(k)) > 1)
                 and (k != "polar_group" or c.polar_groups) and (k != "polar_contacts" or c.contact)
                 and (k != "polar_toward" or c.towards)]
        if v.kind == "embedding" and v.fn in SCATTER_FNS:
            names.append("cmap")  # every page-drawn scatter: its colour map, for a number colour
        given = defaults(v, c)
        if not _cut_offered(c):
            given = {k: value for k, value in given.items() if k not in SIGNIFICANCE}
        if tool_id == "svg" and not c.group:
            names = [k for k in names if k != "gene_color"]  # no cell types to set the gene beside
            given = {k: value for k, value in given.items() if k != "gene_color"}
        if v.fn == "dotplot" and _gated_dots(c):
            names = ["gate_layer" if k == "layer" else k for k in names if k != "log"]
            given = {**given, "gate_layer": GATED}
        if shows_length(v, c):
            names.append("length_unit")
            given = {**given, "length_unit": "um"}
        used |= set(names)
        on_plot, subjects = plot_keys(v, names, every)
        hint = lexicon.fill(v.hint.replace("{coord_unit}", c.length_unit), c.mode)
        name = v.name
        if c.tool == "association" and v.id == "effect" and (getattr(c, "outcome", None) or {}).get("effects"):
            # Samples held alike in some columns: the plot draws the adjusted effect, not the separation.
            ratio = c.outcome.get("scale") == "ratio"
            name = "Share ratio" if ratio else "Difference"
            hint = f"The adjusted {'ratio of shares' if ratio else 'difference'} between the two outcomes, with its interval"
        views.append({
            "id": v.id, "name": lexicon.fill(name, c.mode), "hint": hint, "icon": v.icon, "kind": v.kind, "cost": v.cost,
            "controls": names, "quick": [k for k in v.quick if (k in names or k not in v.controls) and (k != "image_group" or k in names)],
            "defaults": given, "on_plot": on_plot, "subjects": subjects,
            # What a list with nothing chosen in it stands for, when that is not every choice.
            **({"unset": {"markers": lexicon.fill("Top {features}", c.mode)}} if v.id == "violin" else
               {"unset": {"edge_types": "Commonest cell types"}} if (tool_id, v.id) == ("boundary", "depth") else {}),
            "axes": {axis: {"role": role, **roles.get(role, {})} for axis, role in v.axes.items()},
            # Only actions that land on a view this step offers (PR-4: a drill entry always draws).
            "actions": [dict(a, view=_in_place(a["view"], offered_ids)) if a.get("view") else dict(a)
                        for a in v.actions if _in_place(a.get("view"), offered_ids) in offered_ids | {None}],
        })
    return {"views": views, "controls": {k: every[k] for k in sorted(used) if k in every},
            "sections": list(SECTIONS), "max_panels": MAX_PANELS,
            "column": c.group, "source": c.source, "colors": _custom_colors(c, c.source) or {}}
