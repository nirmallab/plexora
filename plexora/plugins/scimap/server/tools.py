"""The notebook's tools: what each one asks, which SCIMAP Pro call it makes,
and what it needs before it can run.

One definition per tool serves the sidebar (availability and the reason a tool
is off), the step's form (its fields), the run (the exact SCIMAP Pro call) and
the export (the same call, written out). Nothing else in the plugin knows a
SCIMAP Pro argument name.

The arguments a tool passes are the ones that make a run reproducible and
fast, said explicitly rather than left to defaults that may change:

* every random step gets a stored seed (`randomState`), except UMAP: none by
  default (D10); the step then says that the layout changes each run;
* Clustering partitions a neighbor graph only when this notebook's PCA &
  neighbors step built it on the same data; otherwise it builds its own over
  the markers it reads (QA-R5-03);
* `fitSample="auto"` fits on a stratified sample of a large table and projects
  the rest, which is SCIMAP Pro's own speed path;
* `imageId` and the coordinate columns are the working file's, so a spatial
  graph never crosses from one image to another.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

from plexora.plugins.scimap.server import resultpairs, tissueshare, units
from plexora.plugins.scimap.server.adapter import RunError
from plexora.server.models.adapters.inspection import is_field_of_view

#: Sidebar order, by category: the order a first analysis runs in. A category
#: is a heading only; notebooks store tool ids, never these.
#: ROIs and Subset are the top bar's data tools: the page lists neither here.
#: Gate in the viewer is reached from the Gate step's View in tissue, so
#: Gating is one row.
CATEGORIES = (
    # Data preparation after the checks: Normalize and PCA & neighbors (listed for counts data only), then
    # Batch correction, which reads them (counts) and writes the input Clustering and UMAP use.
    ("qc", "QC", ("prepare", "quality", "normalize", "pca", "batch", "regions", "subset")),
    ("gating", "Gating", ("gate", "gating")),
    ("phenotyping", "Phenotyping", ("celltypes", "cluster", "markers", "name_groups", "umap")),
    ("distribution", "Distribution", ("composition", "density", "expression")),
    ("spatial", "Spatial", ("distance", "interaction", "neighborhoods", "region_enrichment", "region_expression",
                            "svg")),
    # Tests between groups of samples, or against an outcome: each sample (or patient) counted once.
    ("statistics", "Statistics", ("compare", "association", "survival")),
    # The Advanced analysis library (LIBRARY): used less often than the sections above.
    ("advanced", "Advanced analysis", ("proximity", "aggregates", "hotspots", "gradients", "boundary",
                                       "polarization", "mixed_model", "fold_change")),
)

#: Categories the tool list leaves out: a quiet "Advanced analysis" link at the end of the list opens them as a
#: library of cards (scimapAnalysisLibrary.js). A search in the tool list still finds them.
LIBRARY = frozenset({"advanced"})

#: Each library tool's card: a diagram of what the analysis looks at (scimapDiagrams.js), one line on what it
#: reveals (imaging words; modes.TEXT `line` words it for the other data), and the group the library sorts it
#: under once it holds enough cards to need groups. tests/test_analysis_library.py keeps every line one short
#: sentence and every diagram drawn.
CARDS = {
    "proximity": {"diagram": "proximity", "group": "Spatial",
                  "line": "Where several cell types meet, and whether more than by chance."},
    "aggregates": {"diagram": "aggregates", "group": "Spatial",
                   "line": "Patches one cell type fills, and whether more than by chance."},
    "hotspots": {"diagram": "hotspots", "group": "Spatial",
                 "line": "Where cell types or markers are concentrated, each and together."},
    "gradients": {"diagram": "gradients", "group": "Spatial",
                  "line": "How markers change with distance from a structure."},
    "boundary": {"diagram": "boundary", "group": "Spatial",
                 "line": "The cells on the interface between two regions."},
    "polarization": {"diagram": "polarization", "group": "Spatial",
                     "line": "Which proteins point toward which neighbors, inside each cell."},
    "mixed_model": {"diagram": "mixed_model", "group": "Statistics",
                    "line": "Group differences, each patient's images kept together."},
    "fold_change": {"diagram": "fold_change", "group": "Statistics",
                    "line": "Each cell type's share against a reference, as a ratio."},
}

#: Sidebar rows that add another tool's step opened on one of its views:
#: `{id: {name, icon, summary, opens, view}}`. Not tools: a notebook never
#: stores these ids, and agents add the tool itself.
SHORTCUTS = {
    "density": {"name": "Cell density", "icon": "density", "opens": "composition", "view": "density",
                "summary": "Cells of each kind per mm² of tissue, per image."},
}

#: The steps of Statistics: each tests across samples, never across cells.
STAT_TOOLS = frozenset({"compare", "association", "survival"})

#: The layer Normalize writes and every expression step reads on counts data:
#: each cell scaled to the same total, then log1p.
LOG_LAYER = "log"
#: The layer PCA reads on imaging: the logged values, scaled per marker.
SCALED_LAYER = "scaled"
#: Up to this many cells PCA & neighbors lets SCIMAP Pro's ledger reuse an unchanged PCA (its UNS_RESULT_LIMIT).
PCA_REUSE_CELLS = 1_000_000
#: The scaled counts Normalize writes on the way.
NORMALIZED_LAYER = "normalized"


#: The steps that read expression: on counts data they read the logged layer Normalize writes.
READS_LOG = frozenset({"cluster", "umap", "markers", "expression", "svg", "pca"})
#: The steps that read the expression graph PCA & neighbors builds, on counts data.
READS_GRAPH = frozenset({"cluster", "umap"})
#: The steps whose defaults are SCIMAP Pro's standard workflow for the data (`catalog.datafacts.recipe`).
COUNTS_TOOLS = frozenset({"normalize", "pca", "svg"})
#: D10: what a UMAP step with no seed says under its Seed field.
UMAP_NO_SEED = "No seed: the layout will differ each run. Add a seed for a reproducible layout."
#: What a step makes when its label is an obs column it wrote.
COLUMN_PRODUCTS = frozenset({"labels", "clusters", "neighborhoods", "same", "flags", "regions", "aggregates",
                             "boundary", "custom"})
#: The column fields a step reads, as its run records them: `{field: (where, key)}`.
#: Resolved at the first run and pinned into the step's settings (proposal A5).
PINNED_FIELDS = {"source": ("inputs", "source"), "by": ("inputs", "by"), "roi": ("inputs", "roi"),
                 "replicate": ("kwargs", "replicateBy"), "labels": ("inputs", "labels"),
                 "patient": ("kwargs", "nestedIn"), "use": ("inputs", "use"), "group": ("inputs", "group"),
                 "outcome": ("inputs", "outcome"), "time": ("inputs", "time"), "event": ("inputs", "event")}
#: Survival's two halves of one endpoint: another choice of one lets the other's kept default go, so it is the one
#: that goes with the new choice (`survival_pair`), never the event of the time read before.
SURVIVAL_PAIR = {"time": "event", "event": "time"}
#: The field kinds pinned at the first run (PINNED_FIELDS): columns, and the corrected input Clustering and UMAP use.
PINNED_KINDS = frozenset({"column", "representation"})


def _rna(work) -> bool:
    """Counts data: single-cell RNA, spots or bins (`modes.work_facts`)."""
    return str((work or {}).get("data_mode") or "").startswith("st-")

#: Tools a notebook may still hold under an earlier id, and the id they open
#: as. Annotating and merging were four tools making one call (`tl.rename`):
#: giving several groups one name is a merge.
LEGACY = {"annotate_clusters": "name_groups", "merge_clusters": "name_groups",
          "annotate_neighborhoods": "name_groups", "merge_neighborhoods": "name_groups",
          "autophenotype": "celltypes"}

#: Compare groups' What under its earlier names, and the name each opens as. "shares" was the only
#: composition there was; SCIMAP Pro's own names are taken too.
COMPARE_WHAT_OLD = {"shares": "composition", "proportion": "composition", "score": "measure"}
#: What a Statistics step compares, as `tl.compareGroups`' `what`.
SCIMAP_WHAT = {"composition": "proportion", "expression": "expression", "measure": "score", "result": "result",
               "density": "result"}


def stat_what(tool_id, params) -> str:
    """What a Statistics step reads: composition, expression, measure or result, and for Survival group. An older
    notebook's names (`shares`) open as today's."""
    what = str((params or {}).get("what") or "composition")
    if tool_id == "survival" and what == "group":
        return what
    what = COMPARE_WHAT_OLD.get(what, what)
    return what if what in SCIMAP_WHAT else "composition"


def mixed_what(params) -> str:
    """What a Mixed model step models: the composition of a label column, or a spatial step's per-image result
    (the two `tl.mixedModel` reads as `values`)."""
    return "result" if str((params or {}).get("what") or "") == "result" else "composition"


#: Tools whose result is one categorical column of cell labels (`label`).
LABEL_TOOLS = frozenset({"cluster", "name_groups", "neighborhoods", "celltypes", "aggregates"})

#: A nuclear stain's channel, matched on the whole name (DNA1, DNA_2, DAPI, Hoechst33342, H3): a gene symbol
#: such as DNAAF1 or DNAJB1 is never one (BEGINNER-R5-07). Read on imaging only (`is_stain`).
NUCLEAR = re.compile(r"^(dna|dapi|hoechst|nuclear|nucleus|nuclei|h3|hh3|draq|sytox)[\s_.\-]*\d*$", re.I)


def is_stain(name, work=None) -> bool:
    """Whether a channel is a nuclear stain: imaging only, by its whole name. Counts data has no stain."""
    if work is not None and _rna(work):
        return False
    return bool(NUCLEAR.match(str(name)))


def controls_in_matrix(work) -> list:
    """The control probes still analysed as genes: features of the working file that SCIMAP Pro's control
    rule (`_controls.controlMask`, by name) calls a control. Empty once Prepare set them aside, and on
    imaging. A file prepared before the readers set controls aside still holds them (INTERPRETATION-R5-03)."""
    if not _rna(work):
        return []
    names = [str(m) for m in (work or {}).get("markers") or ()]
    try:
        from scimappro._controls import controlMask
    except ImportError:  # an older SCIMAP Pro: nothing is called a control
        return []
    return [n for n, m in zip(names, controlMask(names)) if m]


def _f(name, label, kind, default=None, **extra):
    return {"name": name, "label": label, "kind": kind, "default": default, **extra}


#: Clustering's Leiden resolution when none is chosen (owner, 2026-12-05: 1.0
#: split most panels into more clusters than there are cell types).
LEIDEN_RESOLUTION = 0.6

#: The Use field's value for the marker values themselves, uncorrected (Clustering, UMAP).
MARKER_VALUES = "expression"
USE_HELP = "Automatic: the latest Batch correction, else the marker values (never changed)."
#: Help shared by many fields (one wording each, short: owner, 2026-12-09).
LAYER_HELP = "Automatic: Prepare's log layer, else raw (logged), else X."
#: The radii a Proximity score is compared with chance at, as multiples of the one chosen.
RADII_AROUND = (0.5, 1.0, 1.5, 2.0)
#: The settings Cell aggregates is compared with chance at, around the ones chosen: points of purity, times the radius.
PURITIES_AROUND, PATCH_RADII = (-20, -10, 0, 10, 20), (2 / 3, 1.0, 1.5)
#: The random layouts chance is averaged over in each image: enough beside how much images differ, at half the time.
PATCH_LAYOUTS = 50
UNIT_HELP = "Choose the patient when one has several images: each is counted once."
LABELS_HELP = "Automatic: the labels the spatial steps read, else the latest."
NUMBER_HELP = "A per-cell number; its mean per sample is {}."
#: The same for whoever writes the call: a number that no column holds yet, in words.
NUMBER_IN_WORDS = ("A column of numbers, its mean per sample; or one number of each sample in words: \"share of Treg in T cell\", \"ratio of T cell to Macrophage\", \"density of T cell\", "
                   "\"mean PD-L1 in Macrophage within 25 µm of T cell\", or a gap, one number \"minus\" another.")
WHAT_HELP = "What is tested per sample: label shares, marker means, a number column's mean, or a spatial step's result."
CHANCE_HELP = ("Cells sit closer where there are more of them. Against chance leaves that out: each image's value "
               "next to the one its shuffled labels give.")
#: Batch correction's methods, as `pp.integrate`'s `method`.
BATCH_METHODS = ("harmony", "combat")


TOOLS = {
    "prepare": {
        "name": "Prepare data", "icon": "table", "call": None,
        "summary": "Makes the working AnnData every other step reads and writes.",
        "fields": [],
    },
    "gate": {
        "name": "Gate on the data", "icon": "sliders", "call": "hl.syncToViewer", "produces": "table",
        "summary": "Auto gate every marker, or drag gates on each image's histogram. Shared with the viewer's gates.",
        "fields": [],
    },
    "gating": {
        "name": "Gate in the viewer", "icon": "image", "call": None, "viewer": True,
        "summary": "Gate on the tissue in the image viewer: the same gates as Gate on the data.",
        "fields": [],
    },
    "celltypes": {
        "name": "Cell types from gates", "icon": "tag", "call": "sc.phenotype", "produces": "labels",
        "summary": "Names cell types from your gates and a few simple rules, such as CD3+ is a T cell.",
        "fields": [_f("rules", "Rules", "rules", []), _f("label", "Result name", "label", None)],
    },
    "cluster": {
        "name": "Clustering", "icon": "cluster", "call": "tl.cluster", "produces": "clusters",
        "summary": "Groups cells by their marker expression.",
        "fields": [
            # C9: method choices and the seed sit under More settings.
            _f("method", "Method", "segmented", "leiden", group="advanced",
               choices=[["leiden", "Leiden"], ["kmeans", "k-means"]],
               help="Leiden finds the number of clusters; k-means makes as many as asked."),
            _f("resolution", "Resolution", "slider", LEIDEN_RESOLUTION, min=0.1, max=3.0, step=0.1,
               show_if={"method": "leiden"}, help="Higher: more, smaller clusters."),
            _f("k", "Clusters", "number", 10, min=2, max=60, step=1, show_if={"method": "kmeans"}),
            _f("markers", "Markers", "markers", None),
            # Named `parts`: `split` is the views' facet control (views.controls).
            _f("within", "Split further", "column", None, role="labels", optional=True, naming=False, no_default=True,
               placeholder="No, all cells", takes=("tl.cluster", "collapseLabels"), group="advanced",
               help="Divides groups found before. Every other cell keeps its label, so the new column is complete."),
            _f("parts", "Groups to split", "categories", None, of="within", optional=True, noun="groups", naming=False,
               placeholder="Every group", show_if_set="within", group="advanced"),
            # Shown once a Batch correction step has run on this data (scimapCells.js `visible`).
            _f("use", "Use", "representation", None, optional=True, help=USE_HELP),
            _f("label", "Result name", "label", None),
            _f("seed", "Seed", "seed", 0, group="advanced"),
            _f("fit", "Fit on", "segmented", "auto", group="advanced", short="fit",
               choices=[["auto", "A sample of large tables"], ["all", "Every cell"]],
               help="A sample of 200,000 cells, chosen per image, then every cell is assigned."),
            _f("layer", "Expression values", "layer", None, group="advanced",
               help=LAYER_HELP),
        ],
    },
    "umap": {
        "name": "UMAP", "icon": "scatter", "call": "tl.umap", "produces": "embedding",
        "summary": "A two-dimensional map of the cells by expression.",
        "fields": [
            _f("neighbors", "Neighbors", "number", 15, min=2, max=200, step=1),
            _f("min_dist", "Minimum distance", "slider", 0.1, min=0.0, max=1.0, step=0.05),
            _f("use", "Use", "representation", None, optional=True, help=USE_HELP),
            _f("label", "Result name", "label", None),
            # D10: seedless by default (it is the slowest step), said on the step.
            _f("seed", "Seed", "seed", None, optional=True, placeholder="None", warn_empty=UMAP_NO_SEED),
            _f("color", "Color by", "column", None, role="labels", display=True, optional=True),
            _f("fit", "Fit on", "segmented", "auto", group="advanced", short="fit",
               choices=[["auto", "A sample of large tables"], ["all", "Every cell"]]),
            _f("layer", "Expression values", "layer", None, group="advanced",
               help=LAYER_HELP),
        ],
    },
    "markers": {
        "name": "Find markers", "icon": "list", "call": "sc.rankFeatures", "produces": "table",
        "summary": "The markers that set each cluster apart. Read before naming.",
        "fields": [_f("source", "Groups", "column", None, role="clusters_first"),
                   _f("method", "Test", "segmented", "ttest",
                      choices=[["ttest", "t-test"], ["wilcoxon", "Wilcoxon"]], group="advanced",
                      help="Which statistic ranks the markers. Cells are the unit, so it describes the groups and tests nothing."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True, group="advanced",
                      takes=("pl.rankFeatures", "significance"), help=UNIT_HELP),
                   _f("label", "Result name", "label", None)],
    },
    "name_groups": {
        "name": "Name groups", "icon": "pen", "call": "tl.rename", "produces": "same",
        "summary": "Names each cluster or neighborhood; the same name on several joins them. Writes a new column.",
        "fields": [_f("source", "Groups", "column", None, role="clusters_first"),
                   _f("names", "Labels", "mapping", {}), _f("label", "Result name", "label", None)],
    },
    "composition": {
        "name": "Cell composition", "icon": "bars", "call": None,
        "summary": "How many cells of each kind, per image, ROI or other group.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels_states",
                      help="The labels to count."),
                   # Not `split`: that is the views' facet control (views.controls).
                   _f("split_by", "Split by", "column", None, role="splits",
                      help="Counts per image by default, or per value of another column. Places inside an image (ROIs, "
                           "neighborhoods, aggregates, a half or a margin) are also compared with the rest of it."),
                   # Shown when Split by is ROIs, neighborhoods or aggregates: one of its values as the reference the
                   # others are set against, image by image, each patient counted once (`_roi_enrichment`).
                   _f("against", "Compare with", "category", None, of="split_by", optional=True,
                      placeholder="The whole image", takes=("sp.roiEnrichment", "reference"),
                      show_if_area="split_by",
                      help="Each value against this one, in the same image."),
                   _f("leave_out", "Leave out", "categories", None, of="source", optional=True, noun="cell types",
                      placeholder="None", takes=("sp.roiEnrichment", "omit"), show_if_area="split_by",
                      help="Cells not counted. Leave out the type an ROI was drawn around: it differs because of the "
                           "drawing."),
                   _f("measure", "Compare", "segmented", "share", choices=[["share", "Share"], ["density", "Per mm²"]],
                      takes=("sp.roiEnrichment", "measure"), show_if_area="split_by",
                      help="Share: of the cells counted there. Per mm²: of the tissue there. It needs Compare with "
                           "and the pixel size."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      show_if_area="split_by", help=UNIT_HELP)],
    },
    "expression": {
        "name": "Marker expression", "icon": "grid", "call": None,
        "summary": "Mean marker expression of each group; between two ROIs, which markers differ.",
        "fields": [_f("source", "Group by", "column", None, role="labels"),
                   _f("markers", "Markers", "markers", None),
                   # Shown when Group by is ROIs, neighborhoods or aggregates (`show_if_area`): two of its values
                   # compared, each sample counted once (SCIMAP Pro sp.roiPseudobulkDE).
                   _f("target", "Compare", "category", None, of="source", optional=True,
                      placeholder="No comparison", show_if_area="source",
                      help="Tests which markers differ between two values of the column, each sample counted once."),
                   _f("reference", "Against", "category", None, of="source", optional=True,
                      placeholder="Not set", show_if_area="source"),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      show_if_area="source",
                      help=UNIT_HELP),
                   _f("by_type", "Within each cell type", "toggle", True, group="advanced", show_if_area="source",
                      help="Compare within each cell type. Off pools every cell of a value."),
                   _f("labels", "Cell labels", "column", None, role="labels", optional=True, group="advanced",
                      show_if={"by_type": True}, show_if_area="source",
                      help=LABELS_HELP)],
    },
    "distance": {
        "name": "Spatial distance", "icon": "distance", "call": "sp.spatialDistance",
        "produces": "table",
        "summary": "How far each kind of cell is from the nearest cell of each other kind, and the share with one near.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels"),
                   _f("statistic", "Summary", "segmented", "median",
                      choices=[["median", "Median"], ["mean", "Mean"]]),
                   _f("reach", "Count within", "number", 0, naming=False, min=0, max=1000, step=1, unit="px",
                      takes=("sp.spatialDistance", "within"),
                      help="Also keeps, for each image, the share of one type's cells with another this near: Compare "
                           "groups tests it. Choose it before you look at the groups. 0 skips it."),
                   _f("shuffles", "Shuffles", "number", 0, min=0, max=200, step=10, group="advanced",
                      help="Label shuffles per image for the distance expected by chance. 0 skips it."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      group="advanced",
                      help="With 3+ images and shuffles, each pair is tested across them, each of these counted once. "
                           "Choose the patient when one has several images."),
                   # INTERPRETATION-R5-01: the headline's kinds, as Cell-cell interaction's.
                   # What the headline names, not what is computed: never part of the result's name.
                   _f("min_cells", "Name types with at least", "number", 50, min=0, max=100000, step=10,
                      unit="cells", group="advanced", naming=False,
                      help="The headline names only cell types this large in a typical image. "
                           "Smaller types stay in the matrix."),
                   _f("min_share", "And at least", "number", 0.5, min=0, max=100, step=0.1,
                      unit="% of an image", group="advanced", naming=False),
                   _f("label", "Result name", "label", None)],
    },
    "interaction": {
        "name": "Cell–cell interaction", "icon": "network", "call": "sp.spatialCooccurrence",
        "produces": "table",
        "summary": "Which kinds of cell are neighbors more, or less, often than by chance.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels"),
                   _f("graph", "Neighbors", "segmented", "radius",
                      choices=[["radius", "Within a radius"], ["knn", "Nearest cells"]]),
                   _f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px",
                      show_if={"graph": "radius"}),
                   _f("knn", "Nearest", "number", 10, min=1, max=100, step=1,
                      show_if={"graph": "knn"}),
                   _f("area", "Areas", "number", 0, naming=False, min=0, max=10000, step=10, unit="px",
                      group="advanced", takes=("sp.spatialCooccurrence", "areaSize"),
                      help="Also finds in how much of the tissue two types meet more than by chance, looking in "
                           "squares this wide. 200 µm suits most tissue: in smaller ones a rare type cannot be "
                           "tested. At least three times the Radius. 0 skips it."),
                   _f("fixed", "Held in place", "categories", None, of="source", optional=True, noun="cell types",
                      placeholder="None", group="advanced", takes=("sp.spatialCooccurrence", "areaSize"), naming=False,
                      help="For Areas: the cell types the others stay out of, such as tumor cells. Types kept out of "
                           "the same nests are crowded into the rest and seem to meet for that alone."),
                   # POWER-USER-13: Permutations first, then Seed, both under More settings.
                   _f("permutations", "Permutations", "number", 1000, min=10, max=10000, step=10,
                      group="advanced", help="Label shuffles per image. More: slower, finer p-values."),
                   _f("seed", "Seed", "seed", 0, group="advanced"),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      group="advanced",
                      help="With 3+ images, each pair is tested across them, each of these counted once. Choose the patient "
                           "when one has several images."),
                   # INTERPRETATION-R5-01: the headline's kinds; smaller ones stay in the matrix.
                   _f("min_cells", "Name types with at least", "number", 50, min=0, max=100000, step=10,
                      unit="cells", group="advanced", naming=False,
                      help="The headline names only cell types this large in a typical image. "
                           "Smaller types stay in the matrix."),
                   _f("min_share", "And at least", "number", 0.5, min=0, max=100, step=0.1, unit="% of an image",
                      group="advanced", naming=False),
                   _f("label", "Result name", "label", None)],
    },
    "neighborhoods": {
        "name": "Neighborhood detection", "icon": "hexes", "call": "sp.spatialDomains",
        "produces": "neighborhoods",
        "summary": "Finds recurring mixtures of cell kinds around each cell.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels"),
                   _f("graph", "Neighbors", "segmented", "radius",
                      choices=[["radius", "Within a radius"], ["knn", "Nearest cells"]]),
                   _f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px",
                      show_if={"graph": "radius"}),
                   _f("knn", "Nearest", "number", 10, min=1, max=100, step=1,
                      show_if={"graph": "knn"}),
                   # 10 by default (owner, 2026-12-06; was 6): a few too many is the usual start, and the step
                   # offers to merge neighborhoods that hold the same mix.
                   _f("n", "Neighborhoods", "number", 10, min=2, max=40, step=1,
                      help="Ask for a few more than you expect: two that hold the same mix can be merged "
                           "afterwards, one that hides two cannot be split."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      group="advanced", takes=("sp.domainEnrichment", "replicateBy"),
                      help="What counts once when the table says in how many a neighborhood comes back. Choose the "
                           "patient when one has several images."),
                   _f("seed", "Seed", "seed", 0, group="advanced"),
                   _f("label", "Result name", "label", None)],
    },
    "compare": {
        "name": "Compare groups", "icon": "compare", "call": "tl.compareGroups", "produces": "table",
        "summary": "Tests a share, marker, measure or spatial result between sample groups, counting each "
                    "sample once.",
        "fields": [_f("what", "What", "segmented", "composition",
                      choices=[["composition", "Composition"], ["density", "Cells per mm²"],
                               ["expression", "Marker expression"], ["measure", "Numeric measure"],
                               ["result", "A spatial result"]],
                      help="What is compared per sample: label shares, cells per mm², marker means, a number column's "
                           "mean, or a spatial step's result."),
                   _f("by", "Compare", "column", None, role="samples",
                      how="A sample column that holds the groups, or a place, each image compared with itself: \"inside Tumor nest\", "
                          "\"within 25 µm of Tumor\", \"inside large Tumor nest\" (against the small ones)."),
                   # Only a column of three groups or more has some to leave out (scimapCells.js `show_if_groups`).
                   _f("groups", "Groups", "categories", None, of="by", noun="groups", optional=True,
                      show_if_groups=3, placeholder="Every group",
                      help="Choose some to leave the others out, such as a group with too few samples."),
                   _f("source", "Labels", "column", None, role="labels", show_if={"what": ["composition", "density"]},
                      help="What each cell is called."),
                   _f("markers", "Markers", "markers", None, show_if={"what": "expression"},
                      help="Leave empty to compare every marker."),
                   _f("layer", "Expression values", "layer", None, group="advanced", show_if={"what": "expression"},
                      help=LAYER_HELP),
                   _f("measure", "Measure", "column", None, role="numbers", show_if={"what": "measure"},
                      help=NUMBER_HELP.format("compared"), how=NUMBER_IN_WORDS),
                   _f("result", "Spatial step", "column", None, role="result", show_if={"what": "result"}),
                   _f("measured", "Read", "segmented", "chance",
                      choices=[["chance", "Against chance"], ["distance", "As measured"]],
                      show_if={"what": "result"}, show_if_chance="result",
                      help=CHANCE_HELP),
                   # Values of the labels the chosen spatial step read (scimapCells.js `categoryItems`).
                   _f("pair_a", "Between", "categories", None, of="@result", noun="cell types", optional=True,
                      show_if={"what": "result"}, show_if_pairs="result", placeholder="Every cell type",
                      help="Name the pairs you ask about before you look: p is then corrected for those alone, "
                           "not for every pair."),
                   _f("pair_b", "And", "categories", None, of="@result", noun="cell types", optional=True,
                      show_if={"what": "result"}, show_if_pairs="result", placeholder="Every cell type"),
                   # Cell polarization's pairs are markers, one toward the other, in one kind of cell.
                   _f("polar_marker", "Marker", "categories", None, of="@result", side="marker", noun="markers",
                      optional=True, show_if={"what": "result"}, show_if_pairs="result", placeholder="Every marker",
                      help="Name the pairs you ask about before you look: p is then corrected for those alone, "
                           "not for every pair."),
                   _f("polar_toward", "Toward", "categories", None, of="@result", side="toward", optional=True,
                      show_if={"what": "result"}, show_if_pairs="result", placeholder="Everything it was tested on"),
                   _f("polar_in", "In cells", "categories", None, of="@result", side="in", noun="cell types",
                      optional=True, show_if={"what": "result"}, show_if_pairs="result",
                      placeholder="All cells and every cell type"),
                   # Every other spatial result: one name per value (a cell type's hot cells, a marker's trend).
                   _f("which", "Values", "categories", None, of="@result", side="which", noun="values", optional=True,
                      show_if={"what": "result"}, show_if_pairs="result", placeholder="Every value",
                      help="Name the ones you ask about before you look: p is then corrected for those alone, not "
                           "for every one."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      help=UNIT_HELP),
                   _f("pair", "Paired by", "column", None, role="samples", optional=True, placeholder="None",
                      group="advanced",
                      help="A column naming the pairs, such as a patient seen before and after. Two groups only."),
                   _f("adjust", "Adjusted for", "columns", None, role="covariates", group="advanced", placeholder="None",
                      noun="columns",
                      help="Holds these equal in one test, such as age, sex or batch: the difference between two samples "
                           "alike in them. Numbers are read as a scale, words as groups."),
                   _f("strata", "Within each", "column", None, role="samples", optional=True, placeholder="None",
                      group="advanced",
                      help="A test of its own within each level of this column, such as batch. Each level needs 3 "
                           "samples per group."),
                   _f("reference", "Against", "category", None, of="by", optional=True, placeholder="Not set",
                      group="advanced",
                      help="The baseline group the others are compared with. Not set: one test across every "
                           "group."),
                   _f("label", "Result name", "label", None)],
    },
    "association": {
        "name": "Association with outcome", "icon": "strip", "call": "cl.responseAssociation", "produces": "table",
        "summary": "Tests a share, marker, measure or spatial result against a two-group outcome (e.g. responders), "
                    "counting each sample or patient once.",
        "fields": [_f("what", "What", "segmented", "composition",
                      choices=[["composition", "Composition"], ["density", "Cells per mm²"],
                               ["expression", "Marker expression"], ["measure", "Numeric measure"],
                               ["result", "A spatial result"]],
                      help=WHAT_HELP),
                   _f("outcome", "Outcome", "column", None, role="outcome",
                      help="A sample column with two values, such as responder and non-responder. With more "
                           "(CR, PR, SD, PD), Responding group splits them in two."),
                   _f("source", "Labels", "column", None, role="labels", show_if={"what": ["composition", "density"]},
                      help="What each cell is called."),
                   _f("markers", "Markers", "markers", None, show_if={"what": "expression"},
                      help="Leave empty to test every marker."),
                   _f("layer", "Expression values", "layer", None, group="advanced", show_if={"what": "expression"},
                      help=LAYER_HELP),
                   _f("measure", "Measure", "column", None, role="numbers", show_if={"what": "measure"},
                      help=NUMBER_HELP.format("tested"), how=NUMBER_IN_WORDS),
                   _f("result", "Spatial step", "column", None, role="result", show_if={"what": "result"}),
                   _f("measured", "Read", "segmented", "chance",
                      choices=[["chance", "Against chance"], ["distance", "As measured"]],
                      show_if={"what": "result"}, show_if_chance="result", help=CHANCE_HELP),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      help=UNIT_HELP),
                   _f("responder", "Responding group", "text", None, optional=True, group="advanced",
                      help="The outcome value that counts as responding, which sets which way higher reads. "
                           "Several, with commas (CR, PR), are pooled. Empty: the second value in sorted order."),
                   _f("adjust", "Adjusted for", "columns", None, role="covariates", group="advanced",
                      placeholder="None", noun="columns", takes=("cl.responseAssociation", "covariates"),
                      help="Compares samples alike in these columns, such as age or stage. Numbers are read as a "
                           "scale, words as groups."),
                   _f("label", "Result name", "label", None)],
    },
    "survival": {
        "name": "Survival", "icon": "survival", "call": "cl.survivalAnalysis", "produces": "table",
        "summary": "Tests a share, marker, measure, spatial result or sample group against time to an event, counting "
                    "each sample or patient once.",
        "fields": [_f("what", "What", "segmented", "composition",
                      choices=[["composition", "Composition"], ["density", "Cells per mm²"],
                               ["expression", "Marker expression"], ["measure", "Numeric measure"],
                               ["result", "A spatial result"], ["group", "Sample groups"]],
                      help="What is tested per sample: label shares, marker means, a number column's mean, a spatial "
                           "step's result, or the group it is in."),
                   _f("group", "Groups", "column", None, role="samples", show_if={"what": "group"},
                      help="A sample column, such as an arm or a stage: one curve per group."),
                   _f("time", "Follow-up time", "column", None, role="time",
                      help="A sample column holding the time each was followed for, in one unit."),
                   _f("event", "Event", "column", None, role="event",
                      help="A sample column holding whether the event happened (1, yes, dead) or not "
                           "(0, no, alive)."),
                   _f("source", "Labels", "column", None, role="labels", show_if={"what": ["composition", "density"]},
                      help="What each cell is called."),
                   _f("markers", "Markers", "markers", None, show_if={"what": "expression"},
                      help="Leave empty to test every marker."),
                   _f("layer", "Expression values", "layer", None, group="advanced", show_if={"what": "expression"},
                      help=LAYER_HELP),
                   _f("measure", "Measure", "column", None, role="numbers", show_if={"what": "measure"},
                      help=NUMBER_HELP.format("tested"), how=NUMBER_IN_WORDS),
                   _f("result", "Spatial step", "column", None, role="result", show_if={"what": "result"}),
                   _f("measured", "Read", "segmented", "chance",
                      choices=[["chance", "Against chance"], ["distance", "As measured"]],
                      show_if={"what": "result"}, show_if_chance="result", help=CHANCE_HELP),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      help=UNIT_HELP),
                   _f("adjust", "Adjusted for", "columns", None, role="covariates", group="advanced",
                      show_if={"what": ["composition", "expression", "measure", "result"]},
                      placeholder="None", noun="columns",
                      help="Compares samples alike in these columns, such as age or stage. Numbers are read as a "
                           "scale, words as groups. Each needs about 10 events."),
                   _f("label", "Result name", "label", None)],
    },
    "normalize": {
        "name": "Normalize", "icon": "violin", "call": "pp.normalizeTotal", "produces": "layer",
        "summary": "Scales each cell to the same total count, then logs it, into a layer every later step reads.",
        "fields": [_f("target", "Counts per cell", "number", 10000, min=10, max=1000000, step=10,
                      help="Each cell's counts are scaled to add up to this before the log. Near what the middle cell "
                           "holds suits cells with few counts."),
                   _f("counts", "Raw counts", "layer", None, group="advanced",
                      help="Which matrix holds the raw counts. Automatic uses the raw layer when the file has one; "
                           "else X.")],
    },
    "pca": {
        "name": "PCA & neighbors", "icon": "layers", "call": "pp.neighbors", "produces": "graph",
        "summary": "PCA, then the nearest-neighbor graph Clustering and UMAP read.",
        "fields": [_f("components", "Components", "number", 30, min=2, max=200, step=1,
                      help="How many principal components are kept. At most one fewer than the markers used."),
                   _f("variable", "Variable genes only", "toggle", True, only="counts",
                      help="Reduce only the most variable genes, found first. Off uses every gene."),
                   _f("scale", "Scale each marker", "toggle", True, only="imaging",
                      help="Give every marker the same spread before the reduction, so a bright stain "
                           "does not outweigh a dim one."),
                   _f("markers", "Markers", "markers", None, only="imaging",
                      help="Leave empty to use every marker."),
                   _f("neighbors", "Neighbors", "number", 15, min=2, max=200, step=1)],
    },
    "batch": {
        "name": "Batch correction", "icon": "layers", "call": "pp.integrate", "produces": "representation",
        "summary": ("Corrects batch effects into a new representation, mixing measured before and after. "
                    "Marker values unchanged."),
        "fields": [_f("by", "Batch", "column", None, role="batches",
                      help="What differs for technical reasons: a slide, run or staining day when there is one, else the "
                           "images. Never the groups you will compare."),
                   _f("method", "Method", "segmented", "harmony",
                      choices=[["harmony", "Harmony"], ["combat", "ComBat"]],
                      help="Harmony adjusts the principal components. ComBat adjusts each marker's values in a "
                           "layer of their own, then reduces them."),
                   _f("markers", "Markers", "markers", None, only="imaging",
                      help="The markers Clustering and UMAP will read from the correction."),
                   _f("labels", "Cell labels", "column", None, role="labels", optional=True,
                      placeholder="None",
                      help="Also checks that cell types stay apart after the correction. Empty measures the "
                           "mixing only."),
                   _f("components", "Components", "number", 30, min=2, max=200, step=1, group="advanced", only="imaging",
                      short="pc", help="Principal components of the logged values, before and after."),
                   _f("theta", "Mixing strength", "number", 2.0, min=0.0, max=10.0, step=0.5, group="advanced",
                      show_if={"method": "harmony"}, help="Higher mixes the batches harder, and pulls cell types together sooner. 0 is the "
                                                       "gentlest (Harmony's diversity penalty)."),
                   _f("seed", "Seed", "seed", 0, group="advanced"),
                   _f("label", "Result name", "label", None)],
    },
    "svg": {
        "name": "Spatially variable genes", "icon": "map", "call": "sp.spatiallyVariableFeatures",
        "produces": "table",
        "summary": "Ranks the genes whose expression is patterned in the tissue, and shows which only follow a cell "
                   "type.",
        "fields": [_f("method", "Statistic", "segmented", "moran", group="advanced",
                      choices=[["moran", "Moran's I"], ["geary", "Geary's C"]]),
                   _f("graph", "Neighbors", "segmented", "knn",
                      choices=[["knn", "Nearest"], ["radius", "Within a radius"]]),
                   _f("knn", "Nearest", "number", 6, min=2, max=50, step=1, show_if={"graph": "knn"}),
                   _f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px",
                      show_if={"graph": "radius"}),
                   _f("markers", "Genes", "markers", None, help="Leave empty to rank every gene."),
                   # BIOLOGIST-14 (WP32): genes that mark a cell type are patterned wherever that type
                   # clusters; within each type, each type's mean is taken out first.
                   _f("within", "Within each cell type", "toggle", False,
                      help="Removes each cell type's mean first, so genes patterned only by cell type drop out."),
                   _f("labels", "Cell labels", "column", None, role="labels", optional=True,
                      show_if={"within": True},
                      help=LABELS_HELP),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      takes=("pl.spatiallyVariableFeatures", "significance"), help=UNIT_HELP),
                   _f("label", "Result name", "label", None)],
    },
    "regions": {
        "name": "ROIs", "icon": "map", "call": "hl.syncFromViewer", "produces": "regions",
        "summary": "Labels each cell with its ROI. Draw ROIs here or in the viewer, or import them; kept in sync.",
        "fields": [],
    },
    "subset": {
        "name": "Subset", "icon": "filter", "call": "tl.subset", "produces": "data",
        "summary": "Keeps the matching cells as data for later steps. Nothing is deleted.",
        "fields": [],
    },
    # Retired from the page's tool list (owner, 2026-12-05): Cell composition split by ROIs and Marker
    # expression grouped by ROIs make these calls. Notebooks holding them open, show and rerun as before.
    "region_enrichment": {
        "name": "Cell types by ROI", "icon": "pie", "call": "sp.roiEnrichment", "produces": "table", "retired": True,
        "summary": "Which cell types are over- or under-represented in each ROI, image by image.",
        "fields": [_f("roi", "ROIs", "column", None, role="regions"),
                   # BIOLOGIST-R5-12: an ROIs category can hold several named ROIs.
                   _f("by_name", "Compare by", "segmented", "category",
                      choices=[["category", "Category"], ["name", "ROI name"]],
                      help="A category of ROIs (Imported) can hold several named ROIs (Zone A, Zone B): "
                           "Category pools them, ROI name compares each."),
                   _f("source", "Cell labels", "column", None, role="labels"),
                   _f("min_cells", "Fewest cells", "number", 10, min=1, max=1000, step=1, group="advanced",
                      help="An ROI with fewer cells than this is left out."),
                   _f("label", "Result name", "label", None)],
    },
    "region_expression": {
        "name": "Expression between ROIs", "icon": "compare", "call": "sp.roiPseudobulkDE",
        "produces": "table", "retired": True,
        "summary": "Which markers differ between two ROIs, each sample counted once.",
        "fields": [_f("roi", "ROIs", "column", None, role="regions"),
                   _f("by_name", "Compare by", "segmented", "category",
                      choices=[["category", "Category"], ["name", "ROI name"]],
                      help="A category of ROIs (Imported) can hold several named ROIs (Zone A, Zone B): "
                           "Category pools them, ROI name compares each."),
                   _f("target", "ROI", "text", None, help="The ROI to test, as the ROIs column names it."),
                   _f("reference", "Against", "text", None, help="The ROI to compare it with."),
                   _f("by_type", "Within each cell type", "toggle", True,
                      help="Compare the ROIs within each cell type, which is usually the question worth "
                           "asking. Off pools every cell of an ROI."),
                   # DEFENDER-R2-01: which labels, named and pinned, never the latest in silence.
                   _f("labels", "Cell labels", "column", None, role="labels", optional=True,
                      show_if={"by_type": True},
                      help=LABELS_HELP),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      help=UNIT_HELP),
                   _f("label", "Result name", "label", None)],
    },
    # Advanced: spatial steps used less often than the Spatial ones, each image on its own.
    "proximity": {
        "name": "Proximity score", "icon": "radii", "call": "sp.spatialProximityScore", "produces": "table",
        "summary": "Where several cell types meet: how much of each image, and whether that is more than "
                   "their numbers explain.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels"),
                   # A value list of the column chosen above (scimapCells.js `categories`).
                   # `need`: how many the step cannot run without; Run waits for them (scimapCells.js `needs`).
                   _f("types", "Cell types", "categories", None, of="source", noun="cell types",
                      placeholder="Choose two or more", need=2, need_text="Choose two or more cell types",
                      help="A cell is in the zone when every chosen type is in its neighborhood, itself included. "
                           "Choose two or more."),
                   _f("fixed", "Held in place", "categories", None, of="source", optional=True, noun="cell types",
                      placeholder="None", takes=("sp.spatialProximityScore", "fixed"),
                      help="The cell types the others stay out of, such as tumor cells. Types kept out of the same "
                           "structure share what is left; holding it in place keeps that out of the comparison with "
                           "chance."),
                   _f("radius", "Radius", "number", 20, min=1, max=1000, step=1, unit="px",
                      help="How far around each cell its neighborhood reaches. The zone grows with it, so "
                           "compare only runs at one radius."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      group="advanced", takes=("sp.spatialProximityScore", "fixed"),
                      help="What counts once when the zone is tested against chance across the images. Choose the "
                           "patient when one has several."),
                   _f("label", "Result name", "label", None)],
    },
    "aggregates": {
        "name": "Cell aggregates", "icon": "clump", "call": "sp.spatialAggregate", "produces": "aggregates",
        "summary": "Patches where one cell type fills most of each cell's neighborhood, such as tumor nests or "
                   "lymphoid aggregates: how many, how large, and whether more than by chance.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels",
                      help="Coarse labels work best: fine ones split each neighborhood, and few cells pass. "
                           "Name groups can give several types one name."),
                   _f("fixed", "Held in place", "categories", None, of="source", optional=True, noun="cell types",
                      placeholder="None", takes=("sp.spatialAggregate", "fixed"), short="held",
                      help="The cell types the others stay out of, such as tumor cells. Cells kept out of them are "
                           "crowded into the rest and form patches for that alone; holding them in place keeps that "
                           "out of the comparison with chance."),
                   _f("purity", "Purity", "number", 60, min=1, max=100, step=5, unit="%",
                      help="The share of a cell's neighborhood one cell type must fill. Lower finds broad "
                           "patches, higher only dense cores."),
                   _f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px",
                      help="How far around each cell its neighborhood reaches: the smallest patch it can find."),
                   # `quiet`: said in the result's name only when it is not the default.
                   _f("min_patch", "Smallest patch", "number", 10, min=1, max=100000, step=1, unit="cells",
                      short="min", quiet=True,
                      takes=("sp.spatialAggregate", "minPatch"),
                      help="Cells a patch must have. Smaller groups are left out."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      group="advanced", takes=("sp.spatialAggregate", "fixed"),
                      help="What counts once when the patches are tested against chance across the images. Choose the "
                           "patient when one has several."),
                   _f("label", "Result name", "label", None)],
    },
    "hotspots": {
        "name": "Hotspots", "icon": "crosshair", "call": "sp.spatialHotspots", "produces": "table",
        "summary": "Where cell types or markers are concentrated (hot spots) or missing (cold spots, deserts), each and "
                    "together, a p-value per cell (Getis-Ord, per image).",
        "fields": [_f("what", "Map", "segmented", "celltype",
                      choices=[["celltype", "Cell types"], ["marker", "Markers"]],
                      help="Hot where it is higher than in the rest of its image, cold where lower. For patches "
                           "one cell type fills, use Cell aggregates."),
                   _f("source", "Cell labels", "column", None, role="labels", show_if={"what": "celltype"}),
                   _f("celltype", "Cell types", "categories", None, of="source", optional=True, noun="cell types",
                      counted="types", placeholder="Every cell type", show_if={"what": "celltype"},
                      help="Choose several to find the places where they are concentrated together. Empty maps "
                           "every one, each on its own."),
                   _f("marker", "Markers", "categories", None, of="@markers", noun="markers",
                      counted="markers", placeholder="Choose one or more", show_if={"what": "marker"},
                      need=1, need_text="Choose the markers to map",
                      help="Choose several to find the places where they are high together."),
                   _f("at_least", "Hot at once", "number", None, min=2, max=40, step=1, optional=True,
                      placeholder="All", takes=("sp.spatialHotspots", "together"), show_if_several=True,
                      help="How many of the chosen must be concentrated in the same place. Empty is all of them."),
                   _f("fixed", "Held in place", "categories", None, of="source", optional=True, noun="cell types",
                      placeholder="None", takes=("sp.spatialHotspots", "fixed"), show_if={"what": "celltype"},
                      help="The cell types the others stay out of, such as tumor cells. Types kept out of the same "
                           "structure share what is left; holding it in place keeps that out of the comparison with "
                           "chance."),
                   _f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px",
                      help="How far around each cell its neighborhood reaches: the size of what it finds."),
                   _f("alpha", "False discovery rate", "number", 0.05, min=0.001, max=0.5, step=0.01,
                      group="advanced",
                      help="The expected share of false calls among the hot and cold cells, within each image. "
                           "Higher calls more."),
                   _f("replicate", "Count each", "column", None, role="replicates", optional=True,
                      group="advanced", takes=("sp.spatialHotspots", "together"),
                      help="What counts once when shared hotspots are tested across the images. Choose the patient "
                           "when one has several."),
                   _f("label", "Result name", "label", None)],
    },
    "gradients": {
        "name": "Distance gradients", "icon": "steps", "call": "sp.spatialGradients", "produces": "table",
        "summary": "How each marker changes with distance from a structure, such as an ROI or a cell type, in all "
                   "cells and in each cell type, tested across images.",
        "fields": [_f("source", "Measure from", "column", None, role="labels",
                      help="The column that holds the structure: cell types, ROIs, neighborhoods or aggregates."),
                   _f("reference", "Structure", "categories", None, of="source", noun="values",
                      placeholder="Choose one or more", need=1, need_text="Choose the structure",
                      help="What is the structure, such as the Tumor cell type or an ROI. Each cell's distance is "
                           "to the nearest cell of it, in its own image. Several count as one structure."),
                   _f("markers", "Markers", "markers", None,
                      need_only={"kind": "counts", "placeholder": "Every gene",
                                 "help": "The genes scored for a rise or fall with distance. Leave empty for every gene; "
                                         "with few samples a short list is easier to prove."},
                      help="The markers scored for a rise or fall with distance. Leave empty for every marker."),
                   _f("labels", "Cell types", "column", None, role="labels", optional=True,
                      help="Each marker is also read inside each of these. Over all cells a marker can seem to change "
                           "only because one cell type gets rarer."),
                   _f("bins", "Distance bins", "number", 10, min=3, max=50, step=1, group="advanced",
                      help="Steps of distance on the profile, the same in every image. More steps show more shape, "
                           "with fewer cells behind each."),
                   _f("min_distance", "Nearest distance", "number", None, min=0, max=100000, step=1, short="nd",
                      takes=("sp.spatialGradients", "minDistance"),
                      unit="px", optional=True, placeholder="0", group="advanced",
                      help="Cells closer than this are left out. Light from a bright structure reaches the cells "
                           "beside it: a trend that stays without them is less likely to be that light."),
                   _f("max_distance", "Farthest distance", "number", None, min=1, max=100000, step=1,
                      unit="px", optional=True, placeholder="Every cell", group="advanced",
                      help="Cells farther than this from the structure are left out. Empty keeps every cell, "
                           "so a far corner of the tissue counts as much as the edge."),
                   _f("min_cells", "Fewest cells", "number", 30, min=3, max=10000, step=1, group="advanced",
                      help="A cell type is read in an image only with this many cells, and an image with fewer is "
                           "left out."),
                   _f("label", "Result name", "label", None)],
    },
    "boundary": {
        "name": "Boundaries", "icon": "voronoi", "call": "sp.boundaryAnalysis", "produces": "boundary",
        "summary": "The cells on the interface between two regions, and which cell types stand there.",
        "fields": [_f("source", "Regions", "column", None, role="areas",
                      help="ROIs, neighborhoods or aggregates: the regions whose edges are found."),
                   _f("focus", "Edge of", "category", None, of="source", optional=True, placeholder="Every region",
                      takes=("sp.boundaryAnalysis", "focus"),
                      help="One region, such as the tumor: who stands at its edge, on each side. Empty finds the "
                           "edges between every two regions."),
                   _f("labels", "Cell labels", "column", None, role="labels", optional=True,
                      help="Says which cell types sit on each interface. Automatic uses the labels this "
                           "notebook's spatial steps read, else the latest."),
                   _f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px", group="advanced",
                      help="How far around each cell its neighbors are counted. Larger makes every interface "
                           "thicker."),
                   _f("min_foreign", "Foreign neighbors", "number", 25, min=1, max=99, step=5, unit="%",
                      group="advanced",
                      help="The share of a cell's neighbors in another region before it counts as on the "
                           "interface. Lower makes the interface thicker."),
                   _f("stretch", "Stretches", "number", 0, naming=False, min=0, max=10000, step=10, unit="px",
                      takes=("sp.boundaryAnalysis", "stretch"),
                      help="With Edge of: also finds along how much of the edge each cell type gathers, looking in "
                           "stretches this long. 200 µm suits most tissue. At least three times the Radius. 0 skips "
                           "it."),
                   _f("label", "Result name", "label", None)],
    },
    # Advanced, from Statistics' side: images kept as repeated measurements of their patient.
    # Read from the pixels: each cell's marker gathered to one side, measured from the image and the cell mask
    # (sm.im.polarization), then every marker pair tested (sp.spatialPolarization): does a cell point its X toward
    # the neighbors that carry Y, more than chance. No cell types needed (2026-12-14).
    "polarization": {
        "name": "Cell polarization", "icon": "polar", "call": "sp.spatialPolarization", "produces": "table",
        "summary": "Which way each marker is gathered inside each cell, read from the image and its cell mask, and "
                   "which markers point toward the neighbors that carry which others (each image tested on its "
                   "own).",
        "fields": [_f("markers", "Markers", "markers", None,
                      help="The markers measured, each read from the image's pixels: choose the few you ask about. "
                           "Every pair of them is tested: does a cell point one toward the neighbors that carry "
                           "the other."),
                   _f("source", "Cell labels", "column", None, role="labels", optional=True,
                      help="Results for each cell type as well as for all cells. With Toward set to Cell types, "
                           "the markers are tested pointing toward each cell type."),
                   _f("roi", "Split by", "column", None, role="regions", optional=True,
                      help="Results for each ROI of each image, so regions can be compared."),
                   # Only the three fields above sit on the card; the rest are folded under More settings with a
                   # default that suits most data.
                   _f("toward", "Toward", "segmented", "markers", group="advanced",
                      choices=[["markers", "Markers"], ["types", "Cell types"]],
                      help="Markers: toward the neighbors that carry each other marker. Cell types: toward the "
                           "neighbors of each cell type of Cell labels."),
                   _f("gates", "Use gates", "toggle", True, group="advanced",
                      help="When you set gates (the Gate step), a neighbor carries a marker only when its gate "
                           "agrees with the measurement, and a cell counts only when it is positive for its "
                           "own marker."),
                   _f("neighbors", "Neighbors", "segmented", "radius", group="advanced",
                      choices=[["radius", "Within radius"], ["contact", "Touching"]],
                      help="Touching: the cells whose outlines meet in the cell mask, each weighted by the border "
                           "they share (measured with the vectors). Within radius: every cell this near."),
                   _f("radius", "Radius", "number", 60, min=1, max=1000, step=1, unit="px", group="advanced",
                      show_if={"neighbors": "radius"},
                      help="How near a neighbor is: about two cell widths. The spatial blocks behind the p-values "
                           "are five times it."),
                   _f("min_cells", "Fewest cells", "number", 30, min=2, max=10000, step=1, group="advanced",
                      help="A pair is tested in an image only when this many cells of the marker have neighbors "
                           "carrying the other, spread over 8 spatial blocks or more. Lower it to test rare cell "
                           "types; a pair resting on fewer cells is less sure."),
                   _f("method", "Measure", "segmented", "localized", group="advanced",
                      choices=[["localized", "Where it sits"], ["gradient", "How it rises"]],
                      help="Where it sits: the signal gathered at one side, a cap or a synapse (recommended). How it "
                           "rises: a smooth front-to-back gradient across the cell."),
                   _f("min_snr", "Signal above background", "number", 3, min=0, max=100, step=0.5, unit="x",
                      group="advanced",
                      help="A cell is measured only when its own signal is this many times the background noise "
                           "above the background."),
                   _f("remeasure", "Measure again", "toggle", False, group="advanced",
                      help="When Segment & Quantify already measured polarization with the table, it is used as "
                           "it is. On: measured again with these settings."),
                   _f("label", "Result name", "label", None)],
    },
    "mixed_model": {
        "name": "Mixed model", "icon": "forest", "call": "tl.mixedModel", "produces": "table",
        "summary": "Group differences with several images per patient, each patient's kept together.",
        "fields": [_f("what", "What", "segmented", "composition",
                      choices=[["composition", "Composition"], ["result", "A spatial result"]],
                      help="Each label's share per image, or a spatial step's value for each image."),
                   _f("by", "Compare", "column", None, role="samples",
                      help="A sample column whose groups are compared, such as condition. Each patient sits in "
                           "one group."),
                   _f("source", "Labels", "column", None, role="labels", show_if={"what": ["composition", "density"]},
                      help="Share of each label per image."),
                   _f("result", "Spatial step", "column", None, role="result", show_if={"what": "result"}),
                   _f("patient", "Patient", "column", None, role="samples",
                      help="The sample column naming each image's patient. Each patient gets its own baseline, "
                           "and the p-value rests on the patients, not the images."),
                   _f("covariate", "Adjusted for", "columns", None, role="covariates", placeholder="None",
                      group="advanced", noun="columns",
                      help="Sample columns held constant in one model while the groups are compared, such as the "
                           "tissue site and the batch."),
                   _f("reference", "Against", "category", None, of="by", optional=True, placeholder="Not set",
                      group="advanced",
                      help="The group every other is compared with. Not set: the first in sorted order."),
                   _f("label", "Result name", "label", None)],
    },
    "fold_change": {
        "name": "Fold change", "icon": "hbars", "call": "tl.foldChange", "produces": "table",
        "summary": "Each cell type's share against a reference, as a ratio. No test.",
        "fields": [_f("source", "Cell labels", "column", None, role="labels"),
                   _f("by", "Compare", "column", None, role="replicates",
                      help="Each image, or a sample column such as condition, whose images' cells are pooled "
                           "per group."),
                   # Values of the column chosen above (scimapCells.js `categories`).
                   _f("from", "From", "categories", None, of="by", noun="references",
                      first=True,
                      help="The reference: one or more, their cells pooled. Every ratio divides by its share. The "
                           "first in order until one is chosen."),
                   _f("to", "To", "categories", None, of="by", noun="samples", optional=True, placeholder="Every other",
                      help="Each one is set against the reference on its own. Empty compares every other."),
                   _f("normalize", "Shares, not counts", "toggle", True, group="advanced",
                      help="Divide each sample's counts by its own total first. Off compares raw counts, fair "
                           "only when the samples hold similar numbers of cells."),
                   _f("label", "Result name", "label", None)],
    },
    "quality": {
        "name": "Check quality", "icon": "shield", "call": "sp.filterSpatialOutliers", "produces": "flags",
        "summary": ("Flags cells image QC left out, isolated or crowded cells, odd sizes, faint nuclei, nuclei "
                    "lost in later cycles, and stains that failed. Nothing is deleted."),
        "fields": [_f("radius", "Radius", "number", 30, min=1, max=1000, step=1, unit="px",
                      help="How far around each cell its neighbors are counted."),
                   _f("strict", "Strictness", "segmented", "standard",
                      choices=[["lenient", "Lenient"], ["standard", "Standard"], ["strict", "Strict"]],
                      help="How far from its image's usual crowding, size and stain a cell must be to be flagged."),
                   _f("image_qc", "Plexora image QC", "toggle", True,
                      help="Flag the cells image QC excluded (artifacts, blur, lost tissue). Images with no QC are "
                    "skipped."),
                   _f("cells", "Size and nuclear stain", "toggle", True,
                      help="Flag cells far from their image's usual size and nuclear stain (on spatial RNA, "
                           "transcripts and control share). Also flags images whose cells differ as a whole."),
                   _f("artifacts", "Folds and bright artifacts", "toggle", True, only="imaging",
                      help="Flag cells bright in unrelated markers at once (tissue folds, lifted tissue, antibody "
                           "clumps) and cells with a saturated marker. Needs raw values and 12 markers or more."),
                   _f("edge", "Suggest leaving edge cells out", "toggle", False, group="advanced",
                      help="Edge cells are always measured; this sets what the review suggests for them. "
                           "You decide in the review."),
                   _f("nuclear", "Nuclear stain", "column", None, role="nuclear", optional=True,
                      group="advanced",
                      empty="No channel is named like a nuclear stain: the faint-nucleus check is skipped.",
                      help="The channel whose faintest cells are flagged. Automatic finds DNA, DAPI or Hoechst by "
                           "name."),
                   _f("cycle_stains", "Nuclear stain of each cycle", "channels", None, optional=True,
                      group="advanced", only="imaging",
                      help="On cyclic imaging, the nuclear stain imaged in each cycle, first cycle first. Automatic "
                           "reads the cycles set in image QC, else the channel names. Cells whose nucleus is gone "
                           "by a later cycle are flagged."),
                   _f("label", "Result name", "label", None)],
    },
}

#: Each choice's own help, shown beside a segmented field for the choice made (owner 2026-12-16: "toggling
#: Toward, Neighbors or Measure changes nothing in the explanation"). The field's `help` stays its whole text,
#: for hover and for the assistant.
CHOICE_HELP = {
    ("cluster", "method"): {"leiden": "Leiden finds the number of clusters itself; Resolution sets how fine.",
                            "kmeans": "k-means makes exactly as many clusters as asked (Clusters)."},
    ("cluster", "fit"): {"auto": "A large table is fit on a sample of 200,000 cells, chosen per image, then every "
                                 "cell is assigned.",
                         "all": "Fit on every cell: slower on a large table, the same cells each run."},
    ("umap", "fit"): {"auto": "A large table is fit on a sample of cells, chosen per image, then every cell is "
                              "placed on the map.",
                      "all": "Fit on every cell: slower on a large table."},
    ("markers", "method"): {"ttest": "t-test: compares the group means, and estimates the AUROC from them. Cells "
                                     "are the unit, so it describes the groups and tests nothing.",
                            "wilcoxon": "Wilcoxon: compares the groups by rank, less swayed by a few very bright "
                                        "cells, and counts the AUROC exactly. Cells are the unit, so it describes the "
                                        "groups and tests nothing."},
    ("distance", "statistic"): {"median": "Median: the typical distance, not pulled by a few far cells.",
                                "mean": "Mean: the average distance, pulled by a few far cells."},
    ("interaction", "graph"): {"radius": "Within a radius: every cell this near is a neighbor.",
                               "knn": "Nearest cells: each cell's few nearest, however far."},
    ("neighborhoods", "graph"): {"radius": "Within a radius: every cell this near is a neighbor.",
                                 "knn": "Nearest cells: each cell's few nearest, however far."},
    **{(tool, "measured"): {
        "chance": "Against chance: each value next to the one shuffled labels give.",
        "distance": "As measured: also changes where a kind is only more common."}
       for tool in ("compare", "association", "survival")},
    **{(tool, "what"): {"composition": "Composition: each label's share per sample.",
                        "expression": "Marker expression: each marker's mean per sample.",
                        "density": "Cells per mm²: each label's cells over the tissue area, so one type growing does "
                                   "not lower the others.",
                        "measure": "Numeric measure: a number column's mean per sample.",
                        "result": "A spatial result: a spatial step's value per sample.",
                        **({"group": "Sample groups: a sample column, one curve per group."}
                           if tool == "survival" else {})}
       for tool in ("compare", "association", "survival")},
    ("batch", "method"): {"harmony": "Harmony adjusts the principal components.",
                          "combat": "ComBat adjusts each marker's values in a layer of their own, then reduces "
                                    "them."},
    ("svg", "method"): {"moran": "Moran's I: whether near cells hold similar values.",
                        "geary": "Geary's C: the same question, more sensitive to differences between close "
                                 "neighbors."},
    ("svg", "graph"): {"knn": "Nearest: each cell's few nearest, however far.",
                       "radius": "Within a radius: every cell this near is a neighbor."},
    ("composition", "measure"): {"share": "Share: of the cells counted there. One falls when another rises.",
                                 "density": "Per mm²: of the tissue there. It needs Compare with and the pixel size."},
    ("region_enrichment", "by_name"): {"category": "Category: the ROIs of one category (Imported) pooled.",
                                       "name": "ROI name: each named ROI (Zone A, Zone B) compared on its own."},
    ("region_expression", "by_name"): {"category": "Category: the ROIs of one category (Imported) pooled.",
                                       "name": "ROI name: each named ROI (Zone A, Zone B) compared on its own."},
    ("hotspots", "what"): {"celltype": "Cell types: where each is more common than in the rest of its image.",
                           "marker": "Markers: where each is brighter than in the rest of its image."},
    ("polarization", "toward"): {"markers": "Markers: toward the neighbors that carry each other marker.",
                                 "types": "Cell types: toward the neighbors of each cell type of Cell labels."},
    ("polarization", "neighbors"): {"radius": "Within radius: every cell within Radius is a neighbor.",
                                    "contact": "Touching: the cells whose outlines meet in the cell mask, each "
                                               "weighted by the border they share."},
    ("polarization", "method"): {"localized": "Where it sits: the signal gathered at one side, a cap or a "
                                              "synapse (recommended).",
                                 "gradient": "How it rises: a smooth front-to-back gradient across the cell."},
    ("mixed_model", "what"): {"composition": "Composition: each label's share per image.",
                              "result": "A spatial result: a spatial step's value per image."},
    ("quality", "strict"): {"lenient": "Lenient: only cells far from their image's usual crowding, size and stain "
                                       "are flagged.",
                            "standard": "Standard: cells clearly off their image's usual crowding, size and stain "
                                        "are flagged.",
                            "strict": "Strict: cells a little off their image's usual crowding, size and stain "
                                      "are flagged too."},
}
for (_tool, _name), _said in CHOICE_HELP.items():
    next(f for f in TOOLS[_tool]["fields"] if f["name"] == _name)["choice_help"] = _said

# The result's name has a good default: under More settings wherever the step asks something else (owner 2026-12-29,
# "declutter the UI").
for _spec in TOOLS.values():
    _shown = [f for f in _spec["fields"] if not f.get("group") and f["kind"] != "label"]
    for _field in _spec["fields"]:
        if _field["kind"] == "label" and _shown and not _field.get("group"):
            _field["group"] = "advanced"

#: Which tool's result a "Requires …" reason names.
ROLE_WORDS = {"clusters": "clusters", "neighborhoods": "neighborhoods", "labels": "cell labels",
              "regions": "ROIs",
              "clusters_first": "clusters or neighborhoods", "samples": "a sample column with two groups or more",
              "covariates": "a sample column",
              "replicates": "another sample column", "labels_states": "cell labels",
              "result": "a spatial step", "numbers": "a number column",
              "outcome": "a sample column with two values", "time": "a follow-up time column",
              "event": "an event column", "aggregates": "cell aggregates", "areas": "ROIs or neighborhoods",
              "splits": "another column to split by", "batches": "the images or a sample column"}

#: What one value of a Split by column is called in a headline ("per ROI"), by the column's role.
SPLIT_NOUNS = {"regions": "ROI", "neighborhoods": "neighborhood", "aggregates": "aggregate", "clusters": "cluster",
               "labels": "group", "states": "state"}


def split_noun(column, roles) -> str:
    """One value of a Split by column in words: "ROI", "neighborhood", "cluster"; a sample column's own name
    ("condition")."""
    role = (roles or {}).get(column)
    return SPLIT_NOUNS.get(role) or str(column)

#: Strictness, as `filterSpatialOutliers`' `nDeviations`.
STRICTNESS = {"lenient": 7.0, "standard": 5.0, "strict": 3.0}
#: The cut-offs the QC review moves one at a time (Check quality's `cutoffs` param, by finding): MADs from the
#: image's median for these, and for `isolated` the fewest neighbors a cell needs. Strictness sets the rest.
CUTOFF_MADS = ("small", "large", "dna", "transcripts", "controls", "crowded")
CUTOFF_LIMITS = {"mads": (0.5, 50.0), "neighbors": (1, 1000)}


def quality_cutoffs(p) -> dict:
    """Check quality's cut-offs moved in the QC review, checked: `{finding: MADs}` and `isolated`: neighbors."""
    given = (p or {}).get("cutoffs")
    out = {}
    if not isinstance(given, dict):
        return out
    lo, hi = CUTOFF_LIMITS["mads"]
    for key in CUTOFF_MADS:
        value = given.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= float(value) <= hi:
            out[key] = round(float(value), 2)
    value = given.get("isolated")
    lo, hi = CUTOFF_LIMITS["neighbors"]
    if isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= int(value) <= hi:
        out["isolated"] = int(value)
    return out
#: Strictness, as the percent of cells at each extreme of size and nuclear
#: stain that `pp.filterCells` flags. Only on a SCIMAP Pro without per-image
#: bounds (`sampleBy`); otherwise the bounds are MADs (STRICTNESS) per image.
TAILS = {"lenient": 0.5, "standard": 1.0, "strict": 2.0}
#: Strictness of the whole-image check: how many MADs of the image medians an
#: image's median may lie from theirs (COMPUTATIONAL-R4-13).
IMAGE_MADS = {"lenient": 5.0, "standard": 3.5, "strict": 2.5}
#: How much of the panel's independent signal a cell must light up to be called an artifact
#: (`pp.imageQcMetrics` `artifactShare`), by strictness.
ARTIFACT_SHARE = {"lenient": 0.5, "standard": 0.4, "strict": 0.35}
#: The fewest channels (stains and background included) SCIMAP Pro judges artifacts on.
ARTIFACT_PANEL = 12
#: Images with fewer cells are judged together and left out of the image check.
MIN_IMAGE_CELLS = 300
#: Images (or replicates) a cross-image interaction test needs (one value, which the headline reads too).
from plexora.plugins.scimap.server.headlines import ACROSS_MIN, _and  # noqa: E402
#: A neighborhood counts in an image's evidence only with at least this many cells there
#: (sp.domainEnrichment's `minCells`).
NICHE_MIN_CELLS = 20
#: Check quality's reasons besides `filterSpatialOutliers`' own, in the order
#: they are folded into its column (Plexora's image QC wins over a position
#: reason; the others only name cells nothing earlier flagged).
QUALITY_REASONS = {"image": "image QC", "images": "odd image", "size": "size", "dna": "faint nucleus",
                   "transcripts": "transcript count",
                   "controls": "control probes", "fold": "tissue fold", "bright": "bright artifact",
                   "saturated": "saturated"}
#: The obs columns `pp.qcMetrics` writes that the spatial RNA checks read.
TRANSCRIPTS, CONTROL_SHARE = "total_counts", "pct_counts_control"
#: Where Normalize keeps `pp.qcMetrics`' table of the genes and of the images.
COUNTS_QC = "counts_qc"
_AREA = re.compile(r"^(area|cell_?area)$", re.I)


def area_column(work):
    """The working file's per-cell area column (`Area`, `cell_area`), or None."""
    numbers = [c["name"] for c in (work or {}).get("columns") or [] if c.get("kind") == "number"]
    return next((n for n in numbers if _AREA.match(n)), None)


def nuclear_choices(work) -> list:
    """The markers the Nuclear stain field offers: only those named like a nuclear stain (PR-6: it offered
    CD3...PD1 once Prepare had left DNA1 out). None on counts data; with none, the field says why."""
    if _rna(work):
        return []
    markers = [str(m) for m in (work or {}).get("markers") or []]
    return [m for m in markers if is_stain(m)] + stain_columns(work)


def stain_columns(work) -> list:
    """The nuclear stains Prepare kept in obs rather than as markers (DNA1 when Prepare left the stains out of
    the markers): number columns named like a stain (BIOLOGIST-R5-13). Imaging only."""
    if _rna(work):
        return []
    markers = {str(m) for m in (work or {}).get("markers") or []}
    return [c["name"] for c in (work or {}).get("columns") or []
            if c.get("kind") == "number" and c["name"] not in markers and is_stain(c["name"])]


def file_columns(document, work) -> set:
    """The label columns that came with the data (PR-6: offered in the pickers, marked "from the file"):
    categorical columns of the working file that no step, hand label or sample table wrote."""
    present = {c["name"] for c in (work or {}).get("columns") or [] if c.get("kind") == "category"}
    if not present:
        return set()
    made = {(work or {}).get("image_column") or "imageid"} | set(sample_columns(document))
    for cell in (document or {}).get("cells") or []:
        if cell.get("tool") == "prepare":
            continue
        run = cell.get("run") or {}
        for each in (run, run.get("previous") or {}):
            if (each.get("effective") or {}).get("label"):
                made.add(each["effective"]["label"])
            for spec in each.get("outputs") or []:
                kind, _, name = str(spec).partition(":")
                if kind == "obs":
                    made.add(name)
    try:
        from plexora.plugins.scimap.server import pseudo

        made |= {p.get("key") for p in pseudo.public(document) if p.get("key")}
    except Exception:  # noqa: BLE001 -- a mark is a courtesy
        pass
    return present - made


def _micron_call(document, work, tool_id, image, xy):
    """SCIMAP Pro's `pp.micronCoordinates` call when this spatial step's images are in pixels of different
    sizes (WP29, QA-DATA-16), else None. Refused, never pooled, when they are in different units and an image
    has no pixel size (`units.scale`); a SCIMAP Pro without the call refuses too."""
    if tool_id not in units.SPATIAL and tool_id != "function":
        return None
    found = units.scale(document, work)
    if found["refuse"]:
        raise RunError("validation_blocked", found["refuse"], {"tool": tool_id},
                       action={"label": "Set pixel sizes", "kind": "prepare", "target": "columns"})
    if not found["convert"]:
        return None
    from plexora.plugins.scimap.server import install

    if not install.has_function("pp.micronCoordinates"):
        raise RunError("not_available", "The images are in pixels of different sizes, and the installed SCIMAP "
                                        "Pro cannot convert them to micrometres yet. A newer release adds it.",
                       {"tool": tool_id})
    return {"key": "pp.micronCoordinates", "label": None, "writes": [f"obs:{units.X_UM}", f"obs:{units.Y_UM}"],
            "kwargs": {"micronsPerUnit": found["convert"], "imageId": image, **xy,
                       "xColumn": units.X_UM, "yColumn": units.Y_UM, "overwrite": True}}


def derived_radius(work):
    """A new step's radius from the cells' own spacing (PR-6): twice the median distance to the nearest
    cell, which reaches about the first ring of neighbors, as a round number of the unit it is shown in. None when Prepare measured no spacing."""
    median = ((work or {}).get("spacing") or {}).get("median")
    scale = (work or {}).get("spatial_scale") or {}
    if scale.get("convert") and scale.get("spacing"):
        median = scale["spacing"]  # per-image µm (WP29)
    try:
        median = float(median)
    except (TypeError, ValueError):
        return None
    from plexora.plugins.scimap.server import units

    return units.start(2 * median, work) if median > 0 else None


def lengths(tool_id) -> list:
    """The names of a step's settings that are a length in the coordinates' unit."""
    return [f["name"] for f in TOOLS.get(tool_id, {}).get("fields", []) if f.get("unit") == "px"]


def lengths_kept(tool_id, params, work) -> dict:
    """`params` with each length written with its unit ("10 µm", as the assistant may) in the unit the step keeps."""
    from plexora.plugins.scimap.server import units
    from plexora.plugins.scimap.server.views import unit_of

    out = dict(params or {})
    for name in lengths(tool_id):
        given = units.with_unit(out.get(name))
        if given is None:
            continue
        value, unit = given
        per = 1.0 if unit_of(work) == "µm" else units.per_px(work)
        if unit == "um" and not per:
            raise RunError("invalid_input", "The pixel size is not known, so this distance cannot be set in µm.", {"field": name})
        if unit == "px" and unit_of(work) == "µm":
            raise RunError("invalid_input", "The positions are in µm: set this distance in µm.", {"field": name})
        out[name] = units.kept(value, per) if unit == "um" else value
    return out


def _named_neighborhoods(document, work, source, label) -> list:
    """Neighborhoods named (or merged in Related neighborhoods): the step's per-image tables (`sp.domainEnrichment`)
    again on the named column, so the Neighborhoods step's edited version (v1-edit, edits.py) shows its table on the
    merged groups. The same call as the Neighborhoods run's, on `label`; [] when the column is no Neighborhoods
    step's or its run made no such tables."""
    from plexora.plugins.scimap.server import lineage

    try:
        cell, run = lineage.producer(document or {"cells": []}, source, (work or {}).get("data_id") or "main")
    except Exception:  # noqa: BLE001 -- no producer known: naming alone
        return []
    if not cell or cell.get("tool") != "neighborhoods":
        return []
    for step in (run.get("effective") or {}).get("after") or ():
        if step.get("key") == "sp.domainEnrichment":
            enriched = f"{label}_enrichment"
            old = str(step.get("label") or "")
            writes = [enriched + str(w)[len("uns:" + old):] for w in step.get("writes") or ()
                      if str(w).startswith("uns:" + old)]
            return [{"key": "sp.domainEnrichment", "label": enriched, "writes": [f"uns:{w}" for w in writes],
                     "kwargs": {**(step.get("kwargs") or {}), "domains": label, "label": enriched}}]
    return []


def field_basis(work) -> dict | None:
    """`{median, unit}`: what the Radius and Nearest notes are worked out from, so the page rewrites them as the
    value is typed (owner 2026-12-16); None without a measured spacing."""
    from plexora.plugins.scimap.server.views import unit_of

    median = ((work or {}).get("spacing") or {}).get("median")
    if not median:
        return None
    scale = (work or {}).get("spatial_scale") or {}
    if scale.get("convert") and scale.get("spacing"):
        # Images in pixels of different sizes are converted per image: the radius is in µm (WP29).
        median = scale["spacing"]
    from plexora.plugins.scimap.server import units

    per = units.per_px(work)
    return {"median": float(median), "unit": unit_of(work), **({"per": per} if per else {})}


#: Cells within r of a cell, over (r / the median nearest distance)^2. Points scattered at random give 0.79; cells take
#: up room, so their nearest distance says they are more crowded than that. Counted at 2 to 8 times the spacing: 1.7
#: to 1.8 in a Xenium ovary, an IMC cohort, a CODEX lymph node and tonsil, 1.4 in 43 CyCIF crops. The page's own copy
#: is in scimapCells.js `fieldNote`.
CELLS_AROUND = 1.6


def field_notes(tool_id, params, work) -> dict:
    """One line under the Radius and Nearest fields saying what the value means in this data (PR-6). The page
    words the same lines from `field_basis` as the value changes (scimapCells.js `fieldNote`)."""
    import math

    names = {f["name"]: f for f in TOOLS.get(tool_id, {}).get("fields", [])}
    basis = field_basis(work)
    if not basis or not ({"radius", "knn"} & set(names)):
        return {}
    per = basis.get("per") or 1.0
    median, unit, out = basis["median"] * per, "µm" if basis.get("per") else basis["unit"], {}
    apart = f"{median:.1f}" if basis.get("per") and median < 10 else f"{median:.0f}"
    if "radius" in names:
        radius = round(float(params.get("radius") or names["radius"]["default"] or 0) * per, 2)
        around = CELLS_AROUND * (radius / median) ** 2
        # The value's own reach first, so the line's shown sentence follows the field (owner 2026-12-16).
        out["radius"] = (f"{radius:g} {unit} reaches about {max(0, round(around)):,} cells around each; cells are "
                         f"{apart} {unit} apart here (median nearest cell).")
    if "knn" in names:
        k = int(params.get("knn") or names["knn"]["default"] or 0)
        out["knn"] = f"The {k} nearest cells reach about {median * math.sqrt(k / CELLS_AROUND):.0f} {unit} here."
    return out


def nuclear_left_out(work) -> list:
    """The nuclear-stain channels Prepare left out of the analysis (DNA1 by default)."""
    dropped = (work or {}).get("markers_dropped") or []
    names = [str(d.get("name") if isinstance(d, dict) else d) for d in dropped]
    kept = set(stain_columns(work))
    return [n for n in names if is_stain(n) and n not in kept]


def nuclear_marker(chosen, work):
    """The nuclear-stain channel: the one chosen, else the first marker named
    DNA, DAPI or Hoechst, else the first stain Prepare kept in obs (DNA1,
    BIOLOGIST-R5-13). None on counts data, which has no stain."""
    if _rna(work):
        return None
    choices = nuclear_choices(work)
    if chosen and str(chosen) in choices:
        return str(chosen)
    return choices[0] if choices else None


def _quality_checks(p, work, document, label, image, xy=None):
    """Check quality's other checks: `(before, after, checks)`.

    Before the spatial QC: Plexora's image QC brought back per project
    (`hl.syncFromViewer`, into `<label>_image`), and size and nuclear-stain
    cut-offs (`pp.filterCells`, into `<label>_size` and `<label>_dna`). After
    `filterSpatialOutliers` has written its reasons: each check's failures
    folded into that column (`tl.labelCells(where=)`), only where nothing
    earlier named a reason. A SCIMAP Pro without `where` runs the spatial
    check alone, as before."""
    from plexora.plugins.scimap.server import install

    before, after, checks = [], [], {}
    if not install.supports("quality_checks"):
        checks["missing"] = install.why_not("quality_checks")
        return before, after, checks
    tail = TAILS.get(p.get("strict"), 1.0)

    def fold(where, reason):
        after.append({"key": "tl.labelCells", "label": None, "writes": [f"obs:{label}"],
                      "kwargs": {"where": where, "value": reason, "label": label, "overwrite": True}})

    if p.get("image_qc", True):
        from plexora.plugins.scimap.server import gates as _gates

        skipped = []
        source, checks["qc_revision"] = _gates.qc_images(document, work, skipped)
        if skipped:
            checks["image_skipped"] = skipped
        column = f"{label}_image"
        for img, project in source.items():
            before.append({"key": "hl.syncFromViewer", "label": None,
                           "writes": [f"obs:{column}", f"obs:{column}_reason"],
                           "kwargs": {"what": ["qc"], "viewer": "plexora", "project": project,
                                      "subset": [img], "imageId": image, "qcLabel": column,
                                      "recompute": True, "peer": "inprocess"}})
        if source:
            # Over any position reason. Only the images QC came back for: a
            # column kept from an earlier run says nothing of an image whose
            # QC was since cleared.
            fold({column: False, image: sorted(source)}, QUALITY_REASONS["image"])
        checks["image"] = sorted(source)
    if p.get("cells", True):
        _cell_checks(p, work, label, image, before, fold, checks, tail)
    if p.get("artifacts", True):
        _artifact_checks(p, work, label, image, xy or {}, before, fold, checks)
    return before, after, checks


def _artifact_checks(p, work, label, image, xy, before, fold, checks):
    """Folds, bright artifacts and saturated markers, from the cell table: SCIMAP Pro's
    `pp.imageQcMetrics(artifacts=True)` into `<label>_panel_*`. It reads raw intensities; the stains and the
    background channels are found among the markers or in obs, where Prepare keeps them. What stopped it is
    `checks["artifact_note"]`; a small panel, which it cannot judge, is not worth a word."""
    from plexora.plugins.scimap.server import install, working

    if _rna(work):
        return
    columns = [c["name"] for c in (work or {}).get("columns") or [] if c.get("kind") == "number"]
    aside = set(stain_columns(work)) | set(working.non_marker_channels(columns))
    if len((work or {}).get("markers") or []) + len(aside) < ARTIFACT_PANEL:
        return
    if not install.has_param("pp.imageQcMetrics", "artifacts"):
        checks["artifact_note"] = "Folds and bright artifacts were not checked: this needs a newer SCIMAP Pro."
        return
    if not work.get("raw", True) and work.get("x_logged"):
        checks["artifact_note"] = ("Folds and bright artifacts were not checked: this data has no raw values, only "
                                   "logged ones.")
        return
    column, share = f"{label}_panel", ARTIFACT_SHARE.get(p.get("strict"), 0.4)
    before.append({"key": "pp.imageQcMetrics", "label": column,
                   "writes": [f"obs:{column}_artifact", f"obs:{column}_brightShare", f"obs:{column}_saturated",
                              f"uns:{column}", f"uns:{column}_markers", f"uns:{column}_flags",
                              f"uns:{column}_samples", f"uns:{column}_params", f"uns:{column}_artifacts",
                              f"uns:{column}_artifacts_samples", f"uns:{column}_artifacts_params"],
                   "kwargs": {"layer": "raw" if work.get("raw", True) else None, "imageId": image, **xy,
                              "areaColumn": None, "focusColumn": None, "artifacts": True, "artifactShare": share,
                              "nuclearMarkers": nuclear_choices(work) or "auto", "label": column}})
    fold({f"{column}_artifact": "fold", label: "keep"}, QUALITY_REASONS["fold"])
    fold({f"{column}_artifact": "bright", label: "keep"}, QUALITY_REASONS["bright"])
    fold({f"{column}_saturated": {"min": 1}, label: "keep"}, QUALITY_REASONS["saturated"])
    checks["artifacts"] = {"column": column, "share": share}


def _cell_checks(p, work, label, image, before, fold, checks, tail):
    """Size, nuclear stain and, on spatial RNA, transcript count and control
    share, each judged per image by MADs from that image's median, plus one
    whole-image check (COMPUTATIONAL-R2-01, COMPUTATIONAL-R4-13). A SCIMAP Pro
    without per-image bounds keeps the pooled percentile tails."""
    from plexora.plugins.scimap.server import install

    area = area_column(work)
    dna = nuclear_marker(p.get("nuclear"), work)
    if dna is None and not _rna(work) and nuclear_left_out(work):
        # Said in the headline, never silent (PR-2: Prepare's drop of DNA1 switched the check off).
        checks["no_stain"] = ", ".join(nuclear_left_out(work)) + " left out at Prepare"
    per_image = install.has_param("pp.filterCells", "sampleBy")
    if not per_image:
        _tail_checks(area, dna, label, before, fold, tail, in_obs=bool(dna) and dna in stain_columns(work))
        checks.update(size=area, dna=dna, tail=tail)
        return
    k = STRICTNESS.get(p.get("strict"), 5.0)
    moved = quality_cutoffs(p)
    cut = {key: moved.get(key, k) for key in CUTOFF_MADS}
    rna = _rna(work)
    controls = rna and any(c.get("name") == "control_counts" for c in (work or {}).get("columns") or [])
    if rna:
        layer = "raw" if "raw" in (work.get("layers") or []) else None
        before.append({"key": "pp.qcMetrics", "label": None,
                       "writes": [f"obs:{TRANSCRIPTS}", "obs:n_genes_by_counts"]
                       + ([f"obs:{CONTROL_SHARE}"] if controls else []) + [f"uns:{label}_metrics"],
                       "kwargs": {"layer": layer, "imageId": image, "label": f"{label}_metrics",
                                  "recompute": True}})
    common = {"sampleBy": image, "minGroupCells": MIN_IMAGE_CELLS, "recompute": True}

    def bound(key, ranges=None, markers=None):
        column = f"{label}_{key}"
        kwargs = {**common, "label": column}
        if ranges:
            kwargs["ranges"] = ranges
        if markers:
            kwargs["markers"] = markers
        before.append({"key": "pp.filterCells", "label": column,
                       "writes": [f"obs:{column}", f"uns:{column}", f"uns:{column}_groups"],
                       "kwargs": kwargs})
        return column

    # The whole-image check first: a cell of a failed image is named by that.
    n_images = len((work or {}).get("images") or [])
    whole, image_ranges, image_markers = IMAGE_MADS.get(p.get("strict"), 3.5), {}, {}
    if area:
        image_ranges[area] = {"minGroupMads": whole, "maxGroupMads": whole}
    # A stain kept in obs (DNA1 beside the markers) is a column of `ranges`, not a marker (BIOLOGIST-R5-13).
    in_obs = bool(dna) and dna in stain_columns(work)
    if dna:
        (image_ranges if in_obs else image_markers)[dna] = {"minGroupMads": whole}
    if rna:
        image_ranges[TRANSCRIPTS] = {"minGroupMads": whole}
    if n_images >= 3 and (image_ranges or image_markers):
        column = bound("images", image_ranges or None, image_markers or None)
        fold({column: "fail", label: "keep"}, QUALITY_REASONS["images"])
        checks["images"] = column
    if area:
        # Too small and too large are two findings with their own cut-off (the QC review): one call each.
        fold({bound("small", ranges={area: {"minMads": cut["small"]}}): "fail", label: "keep"}, QUALITY_REASONS["size"])
        fold({bound("large", ranges={area: {"maxMads": cut["large"]}}): "fail", label: "keep"}, QUALITY_REASONS["size"])
        checks["size_split"] = True
    if dna:
        stain = {dna: {"minMads": cut["dna"]}}
        fold({(bound("dna", ranges=stain) if in_obs else bound("dna", markers=stain)): "fail", label: "keep"},
             QUALITY_REASONS["dna"])
    if not rna:
        _cycle_checks(p, work, label, image, before, checks)
    if rna:
        fold({bound("transcripts", ranges={TRANSCRIPTS: {"minMads": cut["transcripts"], "maxMads": cut["transcripts"]}}): "fail",
              label: "keep"},
             QUALITY_REASONS["transcripts"])
        if controls:
            fold({bound("controls", ranges={CONTROL_SHARE: {"maxMads": cut["controls"]}}): "fail", label: "keep"},
                 QUALITY_REASONS["controls"])
    checks.update(size=area, dna=dna, dna_source="obs" if in_obs else "marker", mads=k,
                  cut_mads={key: cut[key] for key in CUTOFF_MADS if key != "crowded"},
                  image_mads=whole if "images" in checks else None,
                  per_image=True, transcripts=bool(rna), controls=bool(controls), n_images=n_images)


#: Check quality's flags in the categories the leave-out shows apart, in this order: each has a title, a line on
#: what it means and the reason values it gathers ("lost by cycle k" by pattern). Reasons named nowhere go to Other.
QUALITY_CATEGORIES = (
    {"key": "image_qc", "title": "Image QC", "reasons": ["image QC"],
     "help": "Cells in regions the viewer's image QC excluded: artifacts, blur, lost tissue."},
    {"key": "images", "title": "Whole images", "reasons": ["odd image"],
     "help": "Images unlike the others as a whole, or mostly lost across cycles. Left out whole."},
    {"key": "cells", "title": "Cell size and stain", "reasons": ["size", "faint nucleus", "transcript count",
                                                                 "control probes"],
     "help": "Cells far from their image's usual size or nuclear stain: debris, merged or empty segments."},
    {"key": "artifacts", "title": "Folds and bright artifacts",
     "reasons": ["tissue fold", "bright artifact", "saturated"],
     "help": "Cells bright in unrelated markers at once, or with a marker at the detector's limit."},
    {"key": "position", "title": "Position in the tissue", "reasons": ["isolated", "crowded", "overlapping", "edge"],
     "help": "Cells alone, in pile-ups, on top of another or on the tissue edge."},
)


def quality_check_of(call, label) -> str | None:
    """The review check (`qcfindings.CHECKS`) one of Check quality's planned calls belongs to, for the cell's
    checklist while it runs; None for a call that is bookkeeping (folding reasons) or a dataset note."""
    key = call.get("key")
    if key == "hl.syncFromViewer":
        return "image_qc"
    if key == "sp.detectSections":
        return "fragments"
    if key == "pp.cycleRetention":
        return "cycles"
    if key == "pp.imageQcMetrics":
        return "artifacts"
    if key == "pp.qcMetrics":
        return "transcripts"
    if key in ("sp.spatialQcMetrics", "sp.filterSpatialOutliers"):
        return "position"
    name = str(call.get("label") or "")
    if key == "pp.filterCells" and label and name.startswith(f"{label}_"):
        return {"images": "images", "small": "size", "large": "size", "size": "size", "dna": "dna",
                "transcripts": "transcripts", "controls": "transcripts"}.get(name[len(label) + 1:])
    return None


def quality_steps(effective) -> list[dict]:
    """The checks a Check quality plan runs, in the review's order: `[{key, title, text}]`, each once."""
    from plexora.plugins.scimap.server import qcfindings

    found = set(quality_run_order(effective))
    return [{"key": c["key"], "title": c["title"], "text": c["text"]} for c in qcfindings.CHECKS if c["key"] in found]


def quality_run_order(effective) -> list[str]:
    """The keys of the checks a Check quality plan runs, in the order its calls run them, each once: the cell's
    checklist ticks every check before the running one, even one the 1 Hz progress sample never caught."""
    calls = list((effective or {}).get("before") or []) + [effective or {}] + list((effective or {}).get("after") or [])
    order = []
    for call in calls:
        key = call.get("check") if isinstance(call, dict) else None
        if key and key not in order:
            order.append(key)
    return order


def quality_category(reason) -> str:
    """The key of the category a Quality reason belongs to ("other" when none names it)."""
    for category in QUALITY_CATEGORIES:
        if reason in category["reasons"]:
            return category["key"]
    return "other"


def channel_order(work) -> list | None:
    """The table's channels in imaging order, nuclear stains included: the project record's marker list (the
    file's column order), kept to the channels this data still has (markers and the stains Prepare moved beside
    them). None when no project says."""
    from plexora.plugins.scimap.server import context

    have = {str(m) for m in (work or {}).get("markers") or []} | set(stain_columns(work))
    for source in (work or {}).get("sources") or []:
        try:
            names = [str(n) for n in context.table_of(source.get("project")).get("markers") or []]
        except Exception:  # noqa: BLE001 -- a project gone or unreadable: try the next, then say so
            continue
        names = [n for n in names if n in have]
        if names:
            return names
    return None


def channel_choices(work) -> list:
    """What "Nuclear stain of each cycle" offers: the channels in imaging order, else the stains beside the markers
    and then the markers. None on counts data."""
    if _rna(work):
        return []
    order = channel_order(work)
    if order:
        return order
    return list(dict.fromkeys(stain_columns(work) + [str(m) for m in (work or {}).get("markers") or []]))


def _qc_cycle_groups(work):
    """The cycles a person set in Plexora's image QC (`set_qc_cycles`): groups of channel names, or None."""
    try:
        from plexora.plugins.qc.server import results as qc_results

        for source in (work or {}).get("sources") or []:
            groups = ((qc_results.load(source.get("project")) or {}).get("cycles_override") or {}).get("cycles")
            if groups:
                return [[str(c) for c in group] for group in groups]
    except Exception:  # noqa: BLE001 -- no QC record is no override
        return None
    return None


def _cycle_checks(p, work, label, image, before, checks):
    """Cells lost across imaging cycles: SCIMAP Pro's `pp.cycleRetention` into `<label>_cycles` (each cell's last
    cycle kept, each image's share per cycle, the suggestions). Plexora supplies what only it knows: the channel
    order from the project record, the stains chosen in Advanced, the cycles set in image QC. Not a Quality reason:
    the leave-out keeps cells by that column (`{column: {"min": k}}`) once a cycle is chosen. Whether the names give
    two cycles is asked of SCIMAP Pro's own resolver first, so a panel without them runs, says so and does not
    fail; `checks["cycle_problem"]` (headline) or `checks["cycle_note"]` (notes) say what was not done."""
    from plexora.plugins.scimap.server import install

    picked = [str(s) for s in p.get("cycle_stains") or []]
    stains = nuclear_choices(work)
    if not picked and len(stains) < 2:
        if not stains:
            checks["cycle_note"] = ("No channel is named like a nuclear stain, so cells lost in later imaging cycles "
                                    "cannot be found. On cyclic imaging, choose each cycle's nuclear stain under "
                                    "Advanced.")
        return
    if picked and len(picked) < 2:
        checks["cycle_problem"] = "Choose at least two nuclear stains, one per cycle."
        return
    if not install.has_function("pp.cycleRetention"):
        checks["cycle_problem"] = ("Cells lost across cycles were not checked: this needs a newer SCIMAP Pro "
                                   "(pp.cycleRetention).")
        return
    markers = {str(m) for m in work.get("markers") or []}
    if work.get("x_centred") and not work.get("raw", True) and any(s in markers for s in picked or stains):
        checks["cycle_problem"] = ("Cells lost across cycles were not checked: this data has no raw values, only "
                                   "centered ones.")
        return
    order = channel_order(work)
    groups = None if picked else _qc_cycle_groups(work)
    try:
        from scimappro.pp import _cycles as rules

        found, method = rules.resolveCycles(order or ([s for s in stains] + [str(m) for m in work.get("markers")
                                                                             or []]),
                                            stains=picked or None, cycles=groups,
                                            markers=[str(m) for m in work.get("markers") or []])
    except Exception:  # noqa: BLE001 -- an older resolver: let the call decide
        found, method = [None, None], None
    if len(found) < 2:
        checks["cycle_problem"] = ("The nuclear stains do not say which cycle each belongs to. Choose each cycle's "
                                   "nuclear stain under Advanced.")
        return
    column = f"{label}_cycles"
    before.append({"key": "pp.cycleRetention", "label": column,
                   "writes": [f"obs:{column}", f"uns:{column}", f"uns:{column}_cycles", f"uns:{column}_options",
                              f"uns:{column}_samples", f"uns:{column}_params"],
                   "kwargs": {"channelOrder": order, "stains": picked or None, "cycles": groups,
                              "imageId": image, "label": column, "recompute": True}})
    checks["cycles"] = {"column": column, "method": method,
                        "said": {"stains": "the stains chosen in Advanced", "cycles": "the cycles set in image QC",
                                 "stain order": "the stains in column order (a guess)"}.get(method, "the channel names")}


def _tail_checks(area, dna, label, before, fold, tail, in_obs=False):
    """The pooled percentile tails of a SCIMAP Pro without `sampleBy`."""
    if area:
        before.append({"key": "pp.filterCells", "label": f"{label}_size",
                       "writes": [f"obs:{label}_size"],
                       "kwargs": {"ranges": {area: {"minPercentile": tail, "maxPercentile": 100 - tail}},
                                  "label": f"{label}_size", "recompute": True}})
        fold({f"{label}_size": "fail", label: "keep"}, QUALITY_REASONS["size"])
    if dna:
        before.append({"key": "pp.filterCells", "label": f"{label}_dna",
                       "writes": [f"obs:{label}_dna"],
                       "kwargs": {("ranges" if in_obs else "markers"): {dna: {"minPercentile": tail}},
                                  "label": f"{label}_dna", "recompute": True}})
        fold({f"{label}_dna": "fail", label: "keep"}, QUALITY_REASONS["dna"])


def _phenostep():
    from plexora.plugins.scimap.server import phenostep

    return phenostep


def migrate(document) -> dict:
    """Open an older notebook's steps under today's tools, in place."""
    from plexora.plugins.scimap.server import install

    for cell in document.get("cells") or []:
        if cell.get("tool") == "compare" and isinstance(cell.get("params"), dict) \
                and isinstance(cell["params"].get("what"), str) and cell["params"]["what"] in COMPARE_WHAT_OLD:
            # Compare groups' What was "shares" before Statistics: the same call, the new name.
            cell["params"] = {**cell["params"], "what": COMPARE_WHAT_OLD[cell["params"]["what"]]}
        advanced = (cell.get("params") or {}).get("advanced") if isinstance(cell.get("params"), dict) else None
        if isinstance(advanced, dict) and "tl.autoPhenotype" in advanced and install.feature_one_phenotype() \
                and "sc.phenotype" not in advanced:
            # Advanced lines a strict-rules step saved for tl.autoPhenotype: the same engine is sc.phenotype on
            # SCIMAP Pro 0.1.38 or newer, and its box is keyed by the name it now has.
            advanced = {("sc.phenotype" if k == "tl.autoPhenotype" else k): v for k, v in advanced.items()}
            cell["params"] = {**cell["params"], "advanced": advanced}
        new = LEGACY.get(cell.get("tool"))
        if new is None:
            continue
        old = cell["tool"]
        params = dict(cell.get("params") or {})
        if old.startswith("merge_"):
            names = {}
            for group in params.pop("groups", None) or []:
                name = str(group.get("name") or "").strip()
                for member in group.get("members") or []:
                    if name:
                        names[str(member)] = name
            params["names"] = names
        cell["tool"] = new
        cell["params"] = params
        cell["views"] = None
    # The schema's own steps (store.SCHEMA_VERSION), after the tool names.
    from plexora.plugins.scimap.server import lineage

    return lineage.migrate(document)


# The step's primary button says what it does (owner, 2026-12-06): "Run clustering", "Generate UMAP". A tool not
# named here reads "Run <its name>" (`run_label`).
RUN_LABELS = {
    "celltypes": "Run phenotyping", "umap": "Generate UMAP", "markers": "Find markers", "name_groups": "Save names",
    "composition": "Compute composition", "distance": "Measure distances", "neighborhoods": "Find neighborhoods",
    "compare": "Compare groups", "association": "Test association", "survival": "Run survival analysis",
    "normalize": "Normalize", "svg": "Find variable genes", "subset": "Make the subset", "quality": "Check quality",
    "hotspots": "Find hotspots", "aggregates": "Find aggregates", "boundary": "Analyze boundaries",
    "gradients": "Compute gradients", "proximity": "Score proximity", "mixed_model": "Fit mixed model",
    "polarization": "Measure polarization",
    "fold_change": "Compute fold change", "region_expression": "Compare ROIs", "expression": "Summarize expression",
}


def run_label(tool_id, name) -> str:
    """The primary button's words: RUN_LABELS, else "Run " and the name with its first letter lowered unless the
    name opens on an acronym ("Run clustering", "Run PCA & neighbors", "Run ROIs")."""
    if tool_id in RUN_LABELS:
        return RUN_LABELS[tool_id]
    text = str(name or "").strip()
    if not text:
        return "Run"
    acronym = len(text) > 1 and text[1].isupper()
    return "Run " + (text if acronym else text[0].lower() + text[1:])


def describe(shortcuts=False) -> list:
    """The catalogue in sidebar order. `shortcuts`: the page's rows that open
    another tool's step on one view (SHORTCUTS), with `opens` and `view`.
    `plots`: the tool's result has views in the plot sidebar (views.CATALOGUE
    by its family), so a folded step says where they are, not "no plots"."""
    from plexora.plugins.scimap.server import registry, views

    out = []
    for key, title, ids in CATEGORIES:
        rows = []
        for i in ids:
            if i in TOOLS:
                rows.append({"id": i, **{k: v for k, v in TOOLS[i].items()},
                             "fields": [f for f in TOOLS[i]["fields"] if _taken(f)],
                             "run_label": run_label(i, TOOLS[i].get("name")),
                             "find": registry.find_words(i),
                             "plots": bool(views.CATALOGUE.get(views.FAMILY.get(i))),
                             **({"card": dict(CARDS[i])} if i in CARDS else {})})
            elif shortcuts:
                rows.append({"id": i, "fields": [], **SHORTCUTS[i]})
        out.append({"id": key, "title": title, "tools": rows, **({"library": True} if key in LIBRARY else {})})
    return out


def shortcut_availability(shortcut_id, base, document, work) -> dict:
    """A shortcut row is its tool's availability, narrowed by what its view
    needs: Cell density needs every image's pixel size and `tl.cellDensity`."""
    if not base.get("enabled") or shortcut_id != "density":
        return dict(base)
    from plexora.plugins.scimap.server import install

    if not install.supports("cell_density"):
        return {"enabled": False, "reason": install.why_not("cell_density"), "link": None}
    found = units.scale(document, work)
    if not (found.get("convert") or found.get("microns_per_unit")):
        asked = found.get("ask") or []
        return {"enabled": False, "link": None,
                "reason": found.get("refuse") or ("Needs the pixel size" + (f" of {', '.join(asked[:3])}" if asked else "")
                                                  + ": set it in Prepare.")}
    return dict(base)


# -- what exists in a notebook --------------------------------------------


#: Marks a spatial result whose name is also a cell column in `column_roles`: the two have a role each.
RESULT = "uns:"


#: A column of the file that says what each cell is, by its name.
_TYPES_NAMED = re.compile(r"phenotype|cell.?(type|class|state)|annotat|label|lineage|cluster|leiden|louvain|subtype|"
                          r"population|identity", re.I)
_YES_NO = frozenset({"true", "false", "yes", "no", "y", "n", "t", "f", "0", "1", "0.0", "1.0"})


def _says_little(name, values) -> bool:
    """A column of the file that tells no kinds of cell apart: one value for every cell, or yes and no
    ("TouchesBorder"). One named for cell types is taken at its word."""
    if values is None or _TYPES_NAMED.search(str(name)):
        return False
    said = {str(v).strip().lower() for v in values}
    return len(said) < 2 or said <= _YES_NO


#: The role of a number column that holds one value per image.
SAMPLE_NUMBER = "sample_numbers"


def column_roles(document, work) -> dict:
    """`{column: role}` for every categorical column a step can read.

    A column a step of this notebook produced has that step's role (Name
    groups passes on the role of what it named); a sample metadata column
    (patient, condition) is `samples`; a quality flag is `flags`; any other
    categorical column already in the working file (a phenotype column that
    came with the data, say) counts as cell labels, unless it has one value or
    only yes and no (`traits`: offered beside real labels, never read by default).

    In the file's own order, then the sample columns in the sheet's: the first of a role is what a step reads
    when none is chosen, so the order never varies from one start of Plexora to the next."""
    roles = {}
    columns = (work or {}).get("columns") or []
    present = dict.fromkeys(c["name"] for c in columns if c.get("kind") == "category")
    values = {c["name"]: c.get("categories") for c in columns if c.get("kind") == "category"}
    skip = (work or {}).get("image_column") or "imageid"
    sampled = [name for name in sample_columns(document) if name in present]
    for name in present:
        # The microscope's fields (CosMx: `fov`) are where a cell was imaged, never what it is.
        # A column kept as it came, before ROI labels were added to it, is no grouping of its own.
        if name != skip and name not in sampled and not is_field_of_view(name) and not name.endswith("_before_ROIs"):
            roles[name] = "traits" if _says_little(name, values[name]) else "labels"
    roles.update(dict.fromkeys(sampled, "samples"))
    # A number each image holds once (an age, a follow-up time): never a grouping, and what a test can be adjusted for.
    numbers = set(number_columns(work))
    roles.update({name: SAMPLE_NUMBER for name in sample_columns(document) if name in numbers and name not in roles})
    # Regions already in the file: a viewer's Map to cells, QC regions, a
    # column named for regions. Grouped and compared like the step's own.
    try:
        from plexora.plugins.scimap.server import regions as _regions

        for found in _regions.existing(document, work or {}):
            roles[found["name"]] = "regions"
    except Exception:  # noqa: BLE001 -- a role guess never stops the page
        pass
    # Results of the imported file the person chose to use (the data card's
    # "Use these"): their role, before any step's.
    from plexora.plugins.scimap.server import datacard

    roles.update(datacard.adopted_roles(document, work, present))
    uns = {str(k) for k in (work or {}).get("uns") or []}
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if run.get("status") != "done":
            continue
        produces = TOOLS.get(cell["tool"], {}).get("produces")
        eff = run.get("effective") or {}
        column = eff.get("label")
        if cell["tool"] == "function":
            from plexora.plugins.scimap.server import functionstep

            if functionstep.per_sample(eff, work):
                roles[column] = "result"
            elif column in present and column not in sampled and not str(eff.get("function") or "").startswith("sc."):
                # Where a cell is or how it was measured, not what it is: a grid's halves were the cell types the next
                # step counted (2026-12-30).
                roles[column] = "custom"
            continue
        if cell["tool"] in resultpairs.COMPARED and column and column in uns \
                and f"{column}_samples" in uns:
            # A per-image table Compare groups can test between conditions (BIOLOGIST-08). Where the step also wrote
            # an obs column of this name (Boundaries, Proximity), the column keeps its own role below.
            if f"{column}{resultpairs.EDGE}_samples" in uns:
                # Boundaries around one region: who stands at its edge, before how much of it is edge.
                roles[f"{column}{resultpairs.EDGE}"] = "result"
            roles[f"{RESULT}{column}" if column in present else column] = "result"
            for part in resultpairs.PARTS.get(cell["tool"], ()):
                # Hotspots: its shared hotspots and how far beyond chance they meet are tables of their own.
                name = f"{column}{part}"
                if f"{name}_samples" in uns:
                    roles[f"{RESULT}{name}" if name in present else name] = "result"
        if produces == "same":
            produces = roles.get((eff.get("inputs") or {}).get("source"))
        if produces in ("clusters", "neighborhoods", "aggregates", "flags"):
            # Its columns from earlier settings, kept beside the current one, keep its role.
            for name in ((cell.get("names") or {}).values()):
                if name != column and name in present:
                    roles[name] = produces
        if produces in ("clusters", "neighborhoods", "aggregates") and column in present:
            # Cell aggregates group cells as neighborhoods do: offered as labels, never the default ones.
            roles[column] = produces
        elif produces == "custom":
            # A column a script left (pystep.py) says what its script says: offered wherever cells are grouped,
            # never the one a step reads by default.
            from plexora.plugins.scimap.server import lineage

            for name in lineage.columns_made(run) | {column}:
                if name in present and name not in sampled:
                    roles[name] = "custom"
        elif produces == "regions" and cell["tool"] != "regions":
            if column in present:    # Outline regions: the name inside, "Outside" elsewhere
                roles[column] = "regions"
        elif produces == "regions":
            # A column of the data that got ROI labels keeps the role it has.
            added = (eff.get("regions") or {}).get("added") or {}
            for spec in run.get("outputs") or []:
                kind, _, name = str(spec).partition(":")
                if kind == "obs" and name in present and name not in added and not name.endswith("_before_ROIs"):
                    roles[name] = "regions"
        elif produces == "flags":
            for spec in run.get("outputs") or []:
                kind, _, name = str(spec).partition(":")
                if kind == "obs" and name in present:
                    roles[name] = "flags"
            if column in present:
                roles[column] = "flags"
            # What the calls before it wrote: the measures (`<label>_qc_isEdge`)
            # and each other check's verdict (`<label>_image`, `<label>_size`).
            for name in present:
                if column and name.startswith(f"{column}_"):
                    roles[name] = "flags"
        elif produces == "labels" and _phenostep().is_graph(eff) and column:
            # Strict cell types write per-cell records beside the label (`<label>_reason`, `_outcome`,
            # `_rationale`, ...): read in the result, not offered as cell labels.
            for suffix in ("outcome", "reason", "rationale", "lineage", "competing"):
                if f"{column}_{suffix}" in present:
                    roles[f"{column}_{suffix}"] = "details"
            # The named states ("M2-like macrophage", "Proliferating (cycling) cell"): Cell composition draws
            # them within each type per image (BIOLOGIST-09); no other step reads them as cell labels.
            if f"{column}_state" in present:
                roles[f"{column}_state"] = "states"
        elif cell["tool"] == "proximity" and column:
            # The zone's cells by type, and the chosen types' cells it reaches: for the tissue map.
            for name in (column, f"{column}_zone"):
                if name in present:
                    roles[name] = "details"
        elif cell["tool"] == "hotspots" and column:
            # Each mapped thing's hot / cold / none calls (`<label>_<name>`): read on the tissue map.
            for name in present:
                if name.startswith(f"{column}_") and roles.get(name) != "result":
                    roles[name] = "details"
        elif produces == "boundary" and column:
            # Interface or interior, per cell: a partition of the tissue, so it is offered where ROIs are
            # (Expression between ROIs: interface against interior). The region each interface cell faces
            # (`<label>_faces`, "none" inside) is for the tissue map.
            if column in present:
                roles[column] = "regions"
            for part in ("_faces", "_zone"):
                if f"{column}{part}" in present:
                    roles[f"{column}{part}"] = "details"
    return roles


def sample_columns(document) -> list:
    """The sample metadata columns of the notebook's data, with at least one value: the sample details' own,
    then the data's columns that hold one value per image (`image_level_columns`)."""
    try:
        from plexora.plugins.scimap.server import samples

        table = samples.get(document.get("context") or {}) or {}
    except Exception:  # noqa: BLE001 -- no context, no table
        table = {}
    rows = table.get("rows") or {}
    named = [c for c in table.get("columns") or [] if any((r or {}).get(c) for r in rows.values())]
    return named + [c for c in image_level_columns(document) if c not in named]


#: `{(path, mtime, image column, made): {column: {image: value}}}`, the last few working files read.
_IMAGE_LEVEL: dict = {}
#: `{(path, image column): {column: {image: value}}}`: the last reading, for a page asked while a step writes.
_IMAGE_LEVEL_LAST: dict = {}


def join_copy(work, columns=None, images=None) -> set:
    """`{"batch"}` when it is the image again: the join of a dataset's projects keeps each cell's project under that
    name. A `batch` the file came with holds fewer values than there are images, and stays a sample detail."""
    if (work or {}).get("mode") != "concatenate":
        return set()
    images = len((work.get("images") if images is None else images) or ())
    held = next((int(c.get("n") or 0) for c in (work.get("columns") if columns is None else columns) or []
                 if c.get("name") == "batch"), 0)
    return {"batch"} if images and held >= images else set()


def _as_written(column):
    """A column's values as text, a whole number without its ".0": 1 is "1" as the data's own categories say it."""
    import pandas as pd

    if pd.api.types.is_numeric_dtype(column) and not pd.api.types.is_bool_dtype(column):
        return column.map(lambda v: "" if v != v else str(int(v)) if float(v).is_integer() else repr(float(v)))
    return column.astype(str)


def image_level_columns(document) -> dict:
    """`{column: {image: value}}`: the categorical columns that came with the data or a script made (no other step wrote
    them) holding one value per image and two values or more across the images -- a condition or patient the person brought
    in their own table. Sample columns as the sample details' are, so Compare groups and the other sample
    steps offer them without the details being typed again (the user, 2026-12-22)."""
    import os

    work = (document or {}).get("working") or {}
    path = work.get("path")
    if not path:
        return {}
    image = work.get("image_column") or "imageid"
    from plexora.plugins.scimap.server import pieces as _pieces

    made = set(_pieces.columns(_pieces.FOUND))  # bookkeeping, never a sample detail
    for cell in (document or {}).get("cells") or []:
        if cell.get("tool") == "python":
            continue    # groups of samples a script made ("high" and "low" patients) are compared as any others are
        run = cell.get("run") or {}
        for each in (run, run.get("previous") or {}):
            if (each.get("effective") or {}).get("label"):
                made.add(each["effective"]["label"])
            for spec in each.get("outputs") or []:
                kind, _, name = str(spec).partition(":")
                if kind == "obs":
                    made.add(name)
    try:
        key = (str(path), os.stat(path).st_mtime_ns, image, tuple(sorted(made)))
    except OSError:
        return {}
    if key in _IMAGE_LEVEL:
        return _IMAGE_LEVEL[key]
    from plexora.plugins.scimap.server import working

    # Never beside a write: a file held open for reading makes the write fail ("already open for read-only").
    last = _IMAGE_LEVEL_LAST.get((str(path), image))
    lock = working.read_lock(path, wait=15.0 if last is None else 0.5)
    if lock is None:
        return {name: held for name, held in (last or {}).items() if name not in made}
    found = {}
    try:
        info = working.describe(path, image_column=image)
        n_images = len(info.get("images") or ())
        copied = join_copy(work, info.get("columns"), info.get("images"))
        # The pieces of tissue an earlier Check quality counted, in a file that came with its columns.
        have = {str(c["name"]) for c in info.get("columns") or []}
        copied |= {c for c in have for a in _pieces.columns("") if c.endswith(a) and c[:-len(a)] in have}
        names = [c["name"] for c in info.get("columns") or []
                 if c.get("kind") == "category" and c["name"] != image and c["name"] not in made | copied
                 and 2 <= int(c.get("n") or 0) <= max(n_images, 2)]
        # A number each image holds once is a sample's too: an age, a follow-up time, an event as 0 and 1. Until
        # 2027-01-01 only words were read, so "adjust for age" was refused and Survival found no follow-up times.
        names += [c for c in number_columns({**work, "columns": info.get("columns")}) if c not in made | copied]
        if names and n_images >= 2:
            frame = working.obs_columns(path, [image, *names])
            if image in frame.columns:
                keys = frame[image].astype(str)
                for name in names:
                    if name not in frame.columns:
                        continue
                    values = _as_written(frame[name]).where(frame[name].notna(), "")
                    per = values.groupby(keys, observed=True).nunique()
                    if len(per) and int(per.max()) == 1:
                        first = values.groupby(keys, observed=True).first()
                        mapping = {str(k): str(v) for k, v in first.items() if str(v) not in ("", "nan")}
                        if len(set(mapping.values())) >= 2:
                            found[str(name)] = mapping
    except Exception:  # noqa: BLE001 -- a guess at roles never stops the page
        found = {}
    finally:
        lock.release()
    if len(_IMAGE_LEVEL) > 8:
        _IMAGE_LEVEL.clear()
        _IMAGE_LEVEL_LAST.clear()
    _IMAGE_LEVEL[key] = _IMAGE_LEVEL_LAST[(str(path), image)] = found
    return found


#: Samples each group needs before Compare groups tests it (SCIMAP Pro's own
#: `minReplicates`).
MIN_SAMPLES = 3


def too_few_samples(document, columns) -> str:
    """Why no sample column can be compared yet, or "" when one can: each of
    two groups or more needs MIN_SAMPLES images."""
    rows = _sample_rows(document)
    worst = None
    tallies = []
    for column in columns:
        counts = {}
        for values in rows.values():
            value = str((values or {}).get(column) or "").strip()
            if value:
                counts[value] = counts.get(value, 0) + 1
        if len(counts) >= 2 and min(counts.values()) >= MIN_SAMPLES:
            return ""
        # A column with one sample per value (a patient id) is not a grouping.
        if len(counts) >= 2 and max(counts.values()) > 1:
            tallies.append((len(counts), column, counts))
    if tallies:
        _n, column, counts = min(tallies)
        worst = (column, counts)
    elif columns:
        return "Needs to know which group each sample is in, such as treated or control"
    if worst is None:
        return ""
    column, counts = worst
    have = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    return f"Needs {MIN_SAMPLES} samples per group ({column}: {have})"


def columns_for(role, roles, work=None) -> list:
    if role == "nuclear":
        return nuclear_choices(work)
    if role == "labels":
        # Regions group cells too: offered after the cell labels, never chosen
        # by default (`default_choice`).
        found = ([c for c, r in roles.items() if r in ("labels", "clusters", "neighborhoods", "aggregates")]
                 + [c for c, r in roles.items() if r == "regions"] + [c for c, r in roles.items() if r == "custom"])
        return found + ([c for c, r in roles.items() if r == "traits"] if found else [])
    if role == "areas":
        # Boundaries: partitions of the tissue, never cell labels -- ROIs, then neighborhoods and aggregates.
        order = {"regions": 0, "neighborhoods": 1, "aggregates": 2}
        return sorted((c for c, r in roles.items() if r in order), key=lambda c: order[roles[c]])
    if role == "parts":
        # What two places of one image can be compared by: those, then a column a script made or the data came with that
        # splits an image and names no cell types (left and right half, core and margin; 2026-12-30).
        counts = {c["name"]: int(c.get("n") or 0) for c in (work or {}).get("columns") or []}
        own = [c for c, r in roles.items() if (r == "custom" or r == "labels" and not _TYPES_NAMED.search(str(c)))
               and 2 <= counts.get(c, 0) <= SPLIT_TESTED]
        return columns_for("areas", roles, work) + sorted(own, key=lambda c: roles[c] != "custom")
    if role == "labels_states":
        # Cell composition: the cell labels, then the Cell types step's named states (BIOLOGIST-09).
        return columns_for("labels", roles, work) + [c for c, r in roles.items() if r == "states"]
    if role == "splits":
        # Cell composition's Split by: the image first (the default), then ROIs, neighborhoods and aggregates,
        # clusters and other cell labels, then the sample columns of two values or more.
        image = (work or {}).get("image_column") or "imageid"
        order = {"regions": 0, "neighborhoods": 1, "aggregates": 2, "clusters": 3, "labels": 4, "custom": 5, "traits": 6}
        found = sorted((c for c, r in roles.items() if r in order and c != image), key=lambda c: order[roles[c]])
        return [image] + found + [c for c in columns_for("samples", roles, work) if c != image]
    if role == "result":
        # Compare groups on a spatial result: the per-image tables of this notebook's distance and
        # interaction steps (BIOLOGIST-08).
        return [c.removeprefix(RESULT) for c, r in roles.items() if r == "result"]
    if role == "clusters_first":
        order = {"clusters": 0, "neighborhoods": 1, "labels": 2}
        return sorted((c for c, r in roles.items() if r in order), key=lambda c: order[roles[c]])
    if role == "samples":
        # Two groups or more to compare.
        counts = {c["name"]: int(c.get("n") or 0) for c in (work or {}).get("columns") or []}
        return [c for c, r in roles.items() if r == "samples" and (work is None or counts.get(c, 0) >= 2)]
    if role == "covariates":
        # Adjusted for: the sample columns, then a number each sample holds once (an age).
        return columns_for("samples", roles, work) + [c for c, r in roles.items() if r == SAMPLE_NUMBER]
    if role == "replicates":
        image = (work or {}).get("image_column") or "imageid"
        return [image] + [c for c, r in roles.items() if r == "samples"]
    if role == "batches":
        # Batch correction: the images first (the default), then the sample columns of two values or more
        # (batch, slide, patient), then a column of the file named like a batch that no step made.
        image = (work or {}).get("image_column") or "imageid"
        found = [image] + [c for c in columns_for("samples", roles, work) if c != image]
        counts = {c["name"]: int(c.get("n") or 0) for c in (work or {}).get("columns") or []}
        return found + [c for c, r in roles.items() if r == "labels" and c not in found and _BATCH_NAME.search(str(c))
                        and (work is None or counts.get(c, 0) >= 2)]
    if role == "numbers":
        return number_columns(work)
    if role == "outcome":
        # Association with outcome: a sample column with two values (responder, non-responder) first, then, when
        # SCIMAP Pro pools values into two arms, one with a few more (CR, PR, SD, PD).
        from plexora.plugins.scimap.server import install

        info = _category_info(work)
        two = [c for c, r in roles.items() if r == "samples" and len(info.get(c) or ()) == 2]
        two.sort(key=lambda c: not (_OUTCOME.search(c) or event_values(info[c])))  # named like an outcome first
        if not install.supports("pooled_arms"):
            return two
        return two + [c for c, r in roles.items()
                      if r == "samples" and 3 <= len(info.get(c) or ()) <= MAX_OUTCOME_VALUES]
    if role == "time":
        return time_columns(roles, work)
    if role == "event":
        return event_columns(roles, work)
    return [c for c, r in roles.items() if r == role]


#: A column of the file Batch correction offers as a batch, by its name: batch, slide, run, TMA, scanner, site.
_BATCH_NAME = re.compile(r"batch|slide|^run|_run|tma|chip|scanner|site|cohort|donor|patient|section", re.I)
#: A follow-up time column, by its name: months, days, OS, PFS, survival.
_TIME = re.compile(r"time|month|day|year|week|surviv|follow|duration|^os|_os|^pfs|_pfs|^dfs|^rfs|^efs|^ttp", re.I)
#: An event column, by its name: death, status, event, relapse, progression.
_EVENT = re.compile(r"event|death|dead|died|status|censor|relapse|recur|progress|vital", re.I)
#: An outcome column, by its name: response, benefit, or an event.
_OUTCOME = re.compile(r"respon|benefit|outcome|remission|" + _EVENT.pattern, re.I)
#: What a follow-up time and its event are both about, by name, in the order looked for: "Recurrence days" goes with
#: "Recurred", "PFS months" with "Progressed", "Survival days" with "Died". Death last: "Progression-free survival".
_ENDPOINTS = tuple(re.compile(p, re.I) for p in (
    r"recur|relaps|disease.?free|(?<![a-z])(rfs|dfs|rfi|dfi)(?![a-z])", r"progress|(?<![a-z])(pfs|pfi|ttp)(?![a-z])",
    r"metasta|(?<![a-z])(dmfs|mfs)(?![a-z])", r"event.?free|(?<![a-z])efs(?![a-z])",
    r"surviv|death|dead|died|deceas|alive|vital|mortal|(?<![a-z])(os|dss)(?![a-z])"))
#: A column that counts time in its name is a time, never an event ("Recurrence days").
_TIME_UNIT = re.compile(r"month|day|year|week", re.I)
#: The two values an event column may hold, and which one is the event (SCIMAP Pro reads 1 as the event).
EVENT_WORDS = {"1": 1, "0": 0, "1.0": 1, "0.0": 0, "true": 1, "false": 0, "yes": 1, "no": 0, "dead": 1,
               "alive": 0, "deceased": 1, "died": 1, "event": 1, "censored": 0}


def _category_info(work) -> dict:
    """`{column: [category, ...]}` of the working file's categorical columns."""
    return {c["name"]: [str(v) for v in c.get("categories") or ()]
            for c in (work or {}).get("columns") or [] if c.get("kind") == "category"}


def _is_number(text) -> bool:
    try:
        return float(str(text)) >= 0
    except (TypeError, ValueError):
        return False


def number_columns(work) -> list:
    """The number columns of the working file a Statistics step can read as a measure (a score per cell): never
    the positions, nor the number of the patch a cell is in (Cell aggregates)."""
    work = work or {}
    skip = {work.get("x_column") or "X_centroid", work.get("y_column") or "Y_centroid", "X_centroid",
            "Y_centroid", units.X_UM, units.Y_UM, work.get("image_column") or "imageid"}
    skip |= {f"{c['name']}_patch" for c in work.get("columns") or [] if c.get("kind") == "category"}
    return [c["name"] for c in work.get("columns") or [] if c.get("kind") == "number" and c["name"] not in skip]


def event_values(categories) -> dict | None:
    """`{value: 0 | 1}` for an event column's two values, or None when they are not an event and its absence."""
    values = [str(v).strip() for v in categories or () if str(v).strip()]
    if len(values) != 2:
        return None
    read = {v: EVENT_WORDS.get(v.lower()) for v in values}
    if None in read.values() or set(read.values()) != {0, 1}:
        return None
    return read


def event_columns(roles, work) -> list:
    """Survival's event: a sample column whose two values say event or not (1/0, yes/no, dead/alive), then a
    number column named like an event."""
    info = _category_info(work)
    found = [c for c, r in roles.items() if r == "samples" and event_values(info.get(c))]
    return found + [c for c in number_columns(work) if _EVENT.search(c) and not _TIME_UNIT.search(c)]


def time_columns(roles, work) -> list:
    """Survival's follow-up time: a sample column whose values are all numbers of 0 or more (named like a time
    first), then a number column named like one. Never an event column."""
    info = _category_info(work)
    numeric = [c for c, r in roles.items() if r == "samples" and len(info.get(c) or ()) >= 2
               and all(_is_number(v) for v in info[c]) and not event_values(info[c])]
    named = [c for c in numeric if _TIME.search(c)]
    return named + [c for c in numeric if c not in named] + [c for c in number_columns(work) if _TIME.search(c)]


def _endpoint(column) -> int | None:
    """What a follow-up time or an event is about, from its name (`_ENDPOINTS`), or None."""
    return next((k for k, found in enumerate(_ENDPOINTS) if found.search(str(column))), None)


def survival_pair(p, roles, work) -> tuple:
    """`(time, event)` Survival reads: the ones chosen, and for one that is not, the column that goes with the
    other. "Recurrence days" is never read with "Died" while the data has "Recurred": the hazard would be of
    neither. Names decide first, then the columns nearest each other in the sheet."""
    times, events = columns_for("time", roles, work), columns_for("event", roles, work)
    time, event = p.get("time") or None, p.get("event") or None
    place = {c: k for k, c in enumerate(roles)}

    def goes_with(column, choices):
        choices = [c for c in choices if c != column]
        about = _endpoint(column)
        same = [c for c in choices if about is not None and _endpoint(c) == about]
        here = place.get(column, len(place))
        return min(same or choices, key=lambda c: abs(place.get(c, len(place)) - here), default=None)

    if time is None and event is None:
        about = {_endpoint(c) for c in events} - {None}
        time = next((c for c in times if _endpoint(c) in about), times[0] if times else None)
    if time is None:
        time = goes_with(event, times)
    if event is None:
        event = goes_with(time, events)
    return time, event


def survival_groups(roles, work, taken=()) -> list:
    """The sample columns Survival can draw a curve each for: the likely groupings first (a stage, an arm), then
    a batch, a patient id, an event, and columns of numbers or of many values."""
    info = _category_info(work)

    def unlikely(c):
        values = info.get(c) or ()
        return bool(_BATCH_NAME.search(c) or _UNIT_NAME.search(c) or event_values(values)
                    or len(values) > MAX_OUTCOME_VALUES or (all(_is_number(v) for v in values) and (len(values) > 3 or _TIME.search(c))))

    return sorted((c for c in columns_for("samples", roles, work) if c not in taken), key=unlikely)


def availability(tool_id, document, work, status) -> dict:
    """`{enabled, reason, link}` for the sidebar."""
    TOOLS[tool_id]  # noqa: B018 -- an unknown tool is a KeyError, as before
    off = lambda reason, link=None: {"enabled": False, "reason": reason, "link": link}  # noqa: E731
    if not status.get("installed") or not status.get("compatible"):
        return off("")
    if tool_id == "prepare":
        # A table used in place is there before its Prepare ran: no check mark until that has.
        waiting = any(c.get("tool") == "prepare" and not c.get("run") for c in (document or {}).get("cells") or [])
        return {"enabled": True, "reason": "", "link": None,
                "done": bool(work and work.get("exists")) and not waiting,
                "start": not (work and work.get("exists"))}
    if tool_id == "gating":
        return {"enabled": True, "reason": "", "link": None, "viewer": True}
    # Everything else is the graph's: its needs, in the order the sidebar
    # says them (graph.yaml; a parity test pins the words).
    from plexora.plugins.scimap.server import graph

    return graph.availability(tool_id, graph.Context(document, work, status))


# -- turning a step into a call -------------------------------------------


def _unique(base, taken):
    name, i = base, 2
    while name in taken:
        name, i = f"{base}_{i}", i + 1
    return name


# -- result names from the settings -----------------------------------------
#
# A step whose result name is left empty gets one that says the settings that
# change its result: `leiden_r0p6`, `hotspots_CD3_r50`, `neighborhoods_r30_n6`.
# A rerun with other settings then writes a new column beside the old one; one
# with the same settings writes its own column again. The rule reads the field
# specs, so a new field names itself:
#
# * a number or slider of the main form always (`r30`), one under More
#   settings only when it differs from its default;
# * a choice, switch or seed only when it differs from its default (`knn`,
#   `wilcoxon`, `within`, `noscale`, `s1`); a choice that only decides which
#   other fields show is left out when one of those already names it;
# * a value or a list of values chosen (a marker, a cell type, markers) as it
#   is, a long list cut to its first two and a count;
# * never a column (what the step reads), a seed left at its default, the
#   result name itself, or a field marked `naming=False` (what the headline
#   says, not what is computed).

#: The longest automatic name; a longer one is cut and ends in a short digest of the whole.
NAME_MAX = 48
#: Steps whose result name is not read off the settings: Name groups keeps its column on a rerun.
FIXED_NAMES = frozenset({"name_groups"})
#: The field kinds that never name a result: the columns a step reads, its free-form tables, its name.
_UNNAMED_KINDS = frozenset({"label", "column", "rules", "mapping"})


def _word(text, size=16) -> str:
    """Letters and digits only, at most `size` of them."""
    return re.sub(r"[^A-Za-z0-9]+", "", str(text))[:size]


def _abbrev(field) -> str:
    """A number's short name: `short` when the spec gives one, else the initials of its words (radius -> r,
    min_dist -> md)."""
    return field.get("short") or "".join(w[0] for w in str(field["name"]).split("_") if w)


def _list_word(values, counted=None) -> str:
    """`counted`: the word a list of three or more is counted in ("3types_65d"), for a step with other long settings."""
    words = [w for w in (_word(v, 12) for v in values or ()) if w]
    if len(words) <= 2:
        return "_".join(words)
    import hashlib

    digest = hashlib.sha1("|".join(sorted(str(v) for v in values)).encode()).hexdigest()[:3]
    if counted:
        return f"{len(words)}{counted}_{digest}"
    return f"{words[0]}_{words[1]}_{len(words) - 2}more_{digest}"


def _taken(field) -> bool:
    """Whether the installed SCIMAP Pro takes the argument a field sets (`takes`: the call and the argument). A
    field without it would be on the form and do nothing (SCIMAP Pro 0.1.47, 2026-12-26)."""
    return not field.get("takes") or install_has(*field["takes"])


def several(p) -> list:
    """What a Hotspots step was asked to map, by name (a step made before 2026-12-26 kept one name, not a list)."""
    chosen = p.get("marker" if p.get("what") == "marker" else "celltype")
    return [chosen] if isinstance(chosen, str) and chosen else list(chosen or ())


def _shows(field, p, fields, work) -> bool:
    """Whether a field is on the form for these settings (`show_if`, `only`)."""
    if not _taken(field):
        return False
    by_name = {f["name"]: f for f in fields}
    for key, wanted in (field.get("show_if") or {}).items():
        value = p.get(key, (by_name.get(key) or {}).get("default"))
        if (value not in wanted) if isinstance(wanted, (list, tuple)) else (value != wanted):
            return False
    if field.get("show_if_set") and p.get(field["show_if_set"]) in (None, ""):
        return False
    if field.get("show_if_chance"):
        # Against chance or as measured: only for a distance that holds both.
        chosen = p.get(field["show_if_chance"])
        ending = f"{resultpairs.CHANCE}_samples"
        held = [k for k in map(str, (work or {}).get("uns") or [])
                if k.endswith(ending) and resultpairs.has_chance(work, k[:-len(ending)])]
        if not (resultpairs.has_chance(work, chosen) if chosen else held):
            return False
    if field.get("show_if_several") and len(several(p)) < 2:
        return False
    if field.get("show_if_pairs") and not install_has("tl.compareGroups", "features"):
        return False
    only = field.get("only")
    if only and (only == "counts") != _rna(work):
        return False
    return True


def _same(value, default) -> bool:
    if value in (None, "") or default in (None, ""):
        return value in (None, "") and default in (None, "")
    try:
        return float(value) == float(default)
    except (TypeError, ValueError):
        return str(value) == str(default)


def _field_word(field, value, advanced, work=None) -> str:
    """The part of a name one field gives, or "". A length set in µm says so ("r10um"); one kept as a whole number of
    pixels, as every step's was before 2026-12-28, keeps the name it had ("r30")."""
    kind, default = field["kind"], field.get("default")
    if kind in ("number", "slider"):
        if value in (None, "") or (advanced and _same(value, default)):
            return ""
        try:
            if field.get("unit") == "px" and float(value) != int(float(value)):
                from plexora.plugins.scimap.server import units

                per = units.per_px(work)
                if per:
                    return f"{_abbrev(field)}{_short(units.shown(value, per))}um"
            return f"{_abbrev(field)}{_short(value)}"
        except (TypeError, ValueError):
            return ""
    if kind == "seed":
        return "" if _same(value, default) or value in (None, "") else f"s{_word(value, 8)}"
    if kind == "segmented":
        if _same(value, default) or value in (None, ""):
            return ""
        return f"{field.get('short') or ''}{_word(value, 12)}"
    if kind == "toggle":
        if bool(value) == bool(default):
            return ""
        word = field.get("short") or _word(field["name"], 12).lower()
        return word if value else f"no{word}"
    if kind in ("category", "text", "layer"):
        return _word(value) if value not in (None, "") else ""
    if kind == "channels":
        return ""
    if kind in ("categories", "markers", "columns"):
        if not value:
            return ""
        return (field.get("short") or "") + _list_word(value if isinstance(value, (list, tuple)) else [value],
                                                       field.get("counted"))
    if kind == "representation":
        # A corrected input names the result (`leiden_r0p6_harmony_imageid`); the marker values add nothing,
        # so a step that never used a correction keeps its name.
        if value in (None, "", MARKER_VALUES):
            return ""
        return re.sub(r"[^A-Za-z0-9_]+", "", re.sub(r"^integrate_", "", str(value)))[:24].strip("_")
    return ""


def name_base(tool_id, params, source=None) -> str:
    """The word an automatic name starts with: Clustering's method, Find markers' groups, else the tool's id."""
    if tool_id == "cluster":
        if (params or {}).get("within"):
            return f"{_input_word(params['within'])}_split"
        return "kmeans" if (params or {}).get("method", "leiden") == "kmeans" else "leiden"
    if tool_id == "markers":
        return f"markers_{source}" if source else "rankFeatures"
    if tool_id == "batch":
        # SCIMAP Pro's call, its method and the batch column: `integrate_harmony_imageid`.
        method = (params or {}).get("method") or "harmony"
        return f"integrate_{_word(method, 12)}_{_word((params or {}).get('by') or source or 'imageid', 24)}"
    return tool_id


def _input_word(value) -> str:
    """A column a step reads, as a part of a name: `leiden_r1` as it is, at most 24 characters."""
    return re.sub(r"[^A-Za-z0-9_]+", "", str(value))[:24].strip("_")


def naming_inputs(tool_id, params, source=None, work=None) -> dict:
    """`{field: column}` of the columns a step reads that can tell two runs apart: its main column (`source`, as
    resolved) and every other column field the settings set and show. Not a column its base word already
    says (Find markers' groups, Batch correction's batches), nor a display-only one (UMAP's colour)."""
    if tool_id not in TOOLS or tool_id in FIXED_NAMES:
        return {}
    fields = TOOLS[tool_id]["fields"]
    p = {**defaults(tool_id), **{k: v for k, v in (params or {}).items() if v not in (None, "")}}
    in_base = {"markers": {"source"}, "batch": {"by"}}.get(tool_id, set())
    out = {}
    for f in fields:
        if f["kind"] != "column" or f.get("display") or f.get("naming") is False or f["name"] in in_base:
            continue
        if not _shows(f, p, fields, work):
            continue
        value = source if f["name"] == "source" and source else p.get(f["name"])
        if value not in (None, ""):
            out[f["name"]] = str(value)
    return out


def run_inputs(tool_id, eff) -> dict:
    """`{field: column}` a run read, for the fields `naming_inputs` counts: what SCIMAP Pro was called on,
    pinned values included."""
    if tool_id not in TOOLS:
        return {}
    in_base = {"markers": {"source"}, "batch": {"by"}}.get(tool_id, set())
    names = {f["name"] for f in TOOLS[tool_id]["fields"]
             if f["kind"] == "column" and not f.get("display") and f.get("naming") is not False
             and f["name"] not in in_base}
    out = {}
    for name in names:
        value = _pinned_value(eff, name) if name in PINNED_FIELDS else ((eff or {}).get("inputs") or {}).get(name)
        if value not in (None, ""):
            out[name] = str(value)
    return out


def first_inputs(cell) -> dict | None:
    """The columns a step's names were first made on (`cell["named_on"]`): a name made on them leaves them out,
    one made on other columns says them. A step that ran before this was kept: what its shown run read. None
    for a step that has not run."""
    if (cell or {}).get("named_on") is not None:
        return dict(cell["named_on"])
    from plexora.plugins.scimap.server import lineage

    shown = lineage.shown_run(cell) if cell else None
    eff = (shown or {}).get("effective") or {}
    if not eff:
        return None
    return run_inputs((cell or {}).get("tool"), eff)


def _differ(inputs, first) -> dict:
    """The inputs that are not the step's first choice. A field the first run did not record (or this one does
    not set) is not a difference: it was resolved to the same default."""
    if first is None:
        return {}
    return {k: v for k, v in sorted(inputs.items()) if k in first and str(first[k]) != str(v)}


def name_key(name, differ) -> str:
    """The key a step keeps a name under (`cell["names"]`): the setting name, then each input that is not its
    first choice (`hotspots_r42_a0p1|source=leiden_r1`). On the first choice it is the setting name alone, as
    a step that ran before inputs took part keeps it."""
    return name + "".join(f"|{k}={v}" for k, v in sorted((differ or {}).items()))


def setting_name(tool_id, params, work=None, source=None, inputs=None) -> str:
    """The automatic result name of a step with these settings, before it is made unique: the tool's word, then
    the columns in `inputs` (`{field: column}`, the ones that are not the step's first choice), then what its
    settings say (module comment above). Deterministic: the same settings give the same name."""
    fields = TOOLS[tool_id]["fields"]
    p = {**defaults(tool_id), **{k: v for k, v in (params or {}).items() if v not in (None, "")}}
    skip = {"method"} if tool_id in ("cluster", "batch") else set()
    if tool_id == "batch" and not p.get("by"):
        p["by"] = source or (work or {}).get("image_column") or "imageid"
    words = {}
    for f in fields:
        if f["kind"] in _UNNAMED_KINDS or f.get("display") or f.get("naming") is False or f["name"] in skip:
            continue
        if not _shows(f, p, fields, work):
            continue
        words[f["name"]] = _field_word(f, p.get(f["name"]), f.get("group") == "advanced" or f.get("quiet"), work)
    # A choice that only decides which fields show (Map: a cell type or a marker) is said by the field it shows.
    for name in list(words):
        revealed = [f["name"] for f in fields if name in (f.get("show_if") or {})]
        if revealed and any(words.get(r) for r in revealed):
            words[name] = ""
    said = [_input_word(v) for _, v in sorted((inputs or {}).items())]
    parts = [name_base(tool_id, p, source)] + [w for w in said if w] + [w for w in words.values() if w]
    name = "_".join(parts)
    if len(name) > NAME_MAX:
        import hashlib

        digest = hashlib.sha1(name.encode()).hexdigest()[:4]
        name = name[:NAME_MAX - 5].rstrip("_") + "_" + digest
    return name


def own_names(cell) -> dict:
    """`{setting name: column}` of the automatic names a step's runs wrote (`cell["names"]`). A step that ran
    before names were read off the settings counts its shown result's name, under the name its own settings
    would give now, so a rerun with the same settings writes the same column as before."""
    from plexora.plugins.scimap.server import lineage

    names = dict((cell or {}).get("names") or {})
    tool_id = (cell or {}).get("tool")
    if names or tool_id not in TOOLS or tool_id in FIXED_NAMES:
        return names
    shown = lineage.shown_run(cell) or {}
    eff = shown.get("effective") or {}
    label = eff.get("label")
    if not label or not eff.get("key"):
        return names
    said = shown.get("params")
    if said is None:
        # No settings were kept with that run: read it as made from today's.
        said = (cell or {}).get("params") or {}
    elif str(said.get("label") or "").strip():
        return names  # a name the person typed
    source = (eff.get("inputs") or {}).get("source")
    try:
        # Only a name the older rule gave these settings (`_2` aside): Clustering's `leiden_r1`, made when 1.0
        # was the default, is not today's default resolution.
        name = setting_name(tool_id, said, None, source)
        if re.sub(r"_\d+$", "", label) not in (default_label(tool_id, said, set(), source), name):
            return names
        names[name] = label
    except Exception:  # noqa: BLE001 -- an old run whose settings no longer read: nothing kept
        pass
    return names


def other_labels(document, cell_id) -> set:
    """The result names of every other step's runs (shown and kept), on any data."""
    out = set()
    for cell in document.get("cells") or []:
        if cell["id"] == cell_id:
            continue
        for run in ((cell.get("run") or {}), (cell.get("run") or {}).get("previous") or {}):
            if (run.get("effective") or {}).get("label"):
                out.add(run["effective"]["label"])
    return out


def _key_inputs(key, first) -> dict:
    """The inputs a name was made on, from its key (`name_key`) and the step's first choice."""
    out = dict(first or {})
    for part in str(key).split("|")[1:]:
        field, _, value = part.partition("=")
        out[field] = value
    return out


def _writer_inputs(document, column, cell_id) -> dict | None:
    """The inputs another step wrote `column` from, or None when no other step wrote it (a column of the file)."""
    for cell in (document or {}).get("cells") or []:
        if cell["id"] == cell_id:
            continue
        for key, value in own_names(cell).items():
            if value == column:
                return _key_inputs(key, first_inputs(cell))
        for run in ((cell.get("run") or {}), (cell.get("run") or {}).get("previous") or {}):
            eff = run.get("effective") or {}
            if eff.get("label") == column:
                return run_inputs(cell.get("tool"), eff)
    return None


def auto_label(tool_id, params, work, document, cell_id, source=None, taken=None) -> tuple:
    """`(label, key)`: the result name a step gets when none is typed, and the key its names keep it under.

    A rerun never overwrites an earlier column made otherwise (owner, 2026-12-06). Its own earlier column of the
    same settings on the same columns is written again; a name made on columns that are not the step's first
    choice says them (`hotspots_leiden_r1_r42_a0p1`), and so does one another step already wrote from other
    columns; any other name in the file, used by another step or by this step's other settings makes a new one
    (`_2`, `_3`)."""
    cell = next((c for c in (document or {}).get("cells") or [] if c["id"] == cell_id), None)
    inputs = naming_inputs(tool_id, params, source, work)
    first = first_inputs(cell)
    differ = _differ(inputs, first)
    short = setting_name(tool_id, params, work, source)
    key = name_key(short, differ)
    mine = own_names(cell)
    others = other_labels(document or {}, cell_id)
    if taken is None:
        taken = {c["name"] for c in (work or {}).get("columns") or []} | \
                {str(k) for k in (work or {}).get("uns") or []} | others
    if mine.get(key) and mine[key] not in others:
        return mine[key], key
    # This step's columns from other settings or columns are as taken as anyone's. Its shown run's column is
    # free only when no recorded name says what made it (a run from before names were kept).
    blocked = set(taken) | set(mine.values())
    if tool_id == "markers" and source:
        # The ranking Clustering made after itself on these groups is not "taken": the same name and settings
        # here reuse it (`cluster_name_calls`).
        blocked -= offered_markers(document, source, cell_id) - others
    shown_label = (((cell or {}).get("run") or {}).get("effective") or {}).get("label")
    if shown_label and shown_label not in mine.values() and shown_label not in others:
        blocked.discard(shown_label)
    name = setting_name(tool_id, params, work, source, differ) if differ else short
    if name in blocked and not differ and inputs:
        # Written already: from other columns (another step's), say ours; from the same ones, a number.
        wrote = _writer_inputs(document, name, cell_id)
        other = {k: v for k, v in inputs.items() if wrote is not None and k in wrote and str(wrote[k]) != str(v)}
        if other:
            name = setting_name(tool_id, params, work, source, other)
    return _unique(name, blocked), key


def preview_label(document, work, cell, source=None) -> str | None:
    """The name the form shows in an empty Result name field: what the next run would write."""
    tool_id = (cell or {}).get("tool")
    if tool_id not in TOOLS or not any(f["kind"] == "label" for f in TOOLS[tool_id]["fields"]):
        return None
    params = (cell or {}).get("params") or {}
    if tool_id in FIXED_NAMES:
        own = ((cell.get("run") or {}).get("effective") or {}).get("label")
        return own or default_label(tool_id, params, set(), source)
    if tool_id in ("cluster", "umap"):
        # The corrected input it would read names the result, as the run names it (`effective`).
        try:
            rep = representation(params, document, work)
        except ValueError:
            rep = None
        if rep:
            params = {**params, "use": rep}
    return auto_label(tool_id, params, work, document, cell["id"], source)[0]


def default_label(tool_id, params, taken, source=None) -> str:
    """The fixed name of a step that does not read its name off its settings (Name groups), and the older
    rule's name of any other step (kept for the export of runs made under it)."""
    if tool_id == "cluster":
        if params.get("within"):
            base = f"{params['within']}_split"
        elif params.get("method", "leiden") == "kmeans":
            base = f"kmeans_k{int(params.get('k', 10))}"
        else:
            base = f"leiden_r{_short(params.get('resolution', LEIDEN_RESOLUTION))}"
    elif tool_id == "umap":
        base = "umap"
    elif tool_id == "name_groups":
        base = f"{source or 'labels'}_named"
    elif tool_id == "celltypes":
        base = "celltypes"
    elif tool_id == "markers":
        base = f"markers_{source}" if source else "rankFeatures"
    elif tool_id == "compare":
        base = "compareGroups"
    elif tool_id == "association":
        base = "responseAssociation"
    elif tool_id == "survival":
        base = "survivalAnalysis"
    elif tool_id == "quality":
        base = "spatialOutlier"
    elif tool_id == "normalize":
        base = LOG_LAYER
    elif tool_id == "svg":
        base = "spatiallyVariableFeatures"
    elif tool_id == "distance":
        base = "spatialDistance"
    elif tool_id == "interaction":
        base = "spatialCooccurrence"
    elif tool_id == "neighborhoods":
        base = "neighborhoods"
    elif tool_id == "region_enrichment":
        base = "roiEnrichment"
    elif tool_id == "region_expression":
        base = "roiPseudobulkDE"
    elif tool_id == "proximity":
        base = "spatialProximityScore"
    elif tool_id == "aggregates":
        base = "spatialAggregate"
    elif tool_id == "hotspots":
        base = "spatialHotspots"
    elif tool_id == "gradients":
        base = "spatialGradients"
    elif tool_id == "boundary":
        base = "boundaryAnalysis"
    elif tool_id == "polarization":
        base = "spatialPolarization"
    elif tool_id == "mixed_model":
        base = "mixedModel"
    elif tool_id == "fold_change":
        base = "foldChange"
    else:
        base = tool_id
    return _unique(base, taken)


def _short(value):
    text = f"{float(value):.2f}".rstrip("0").rstrip(".")
    return text.replace(".", "p") if "." in text else text


def defaults(tool_id) -> dict:
    return {f["name"]: f["default"] for f in TOOLS[tool_id]["fields"]
            if f["default"] is not None}


#: SCIMAP Pro calls whose layers are a transform of the marker values (expression): logged, normalized, scaled,
#: rescaled by gates, batch-corrected (ComBat). Anything else that writes a layer (a spatial lag, a neighborhood
#: mean, an aggregate) is not expression.
EXPRESSION_WRITERS = frozenset({"pp.transform", "pp.log1p", "pp.normalizeTotal", "pp.scale", "pp.rescale",
                                "pp.integrate", "pp.regressOut"})
#: What a reader may record a matrix as holding (`work["matrix"]`, datacard.matrix_kinds) that is expression.
EXPRESSION_KINDS = frozenset({"intensity", "log", "log1p", "counts", "normalized", "scaled", "centred", "arcsinh"})
#: The layers this notebook's own expression steps write (`LOG_LAYER`, `NORMALIZED_LAYER`, `SCALED_LAYER`,
#: `GATED_LAYER`): the name fallback, only when no run and no reader records the layer.
EXPRESSION_LAYER_NAMES = ("log", "normalized", "scaled", "gated")


def writer_of(document, spec):
    """The SCIMAP Pro call that wrote `spec` ("layers:x", "obsm:x") in this notebook's runs, from their records
    (each call's declared writes, and the main call's outputs); None when no run of this notebook wrote it."""
    for cell in reversed((document or {}).get("cells") or []):
        for run in ((cell.get("run") or {}), ((cell.get("run") or {}).get("previous") or {})):
            if run.get("status") != "done":
                continue
            eff = run.get("effective") or {}
            if spec in {str(s) for s in run.get("outputs") or ()} and eff.get("key"):
                return eff["key"]
            for call in (eff.get("before") or []) + [eff] + (eff.get("after") or []):
                if spec in {str(s) for s in call.get("writes") or ()} and call.get("key"):
                    return call["key"]
    return None


def matrix_is_expression(document, work, layer=None, use_rep=None) -> bool:
    """Whether a matrix a step reads is expression (owner, 2026-12-06): the marker values (X, raw, or a layer an
    expression transform wrote), or a Batch correction of them. From provenance: the runs' records (`writer_of`),
    then the reader's record of what each matrix holds, then, as a fallback only, the names this notebook's own
    expression steps give their layers. Unknown is False: no names rather than wrong names."""
    if use_rep:
        if use_rep in corrected_reps(document, work):
            return True
        return writer_of(document, f"obsm:{use_rep}") == "pp.integrate"
    if layer in (None, "", "X", "raw"):
        return True
    made = writer_of(document, f"layers:{layer}")
    if made is not None:
        return made in EXPRESSION_WRITERS
    from plexora.plugins.scimap.server import datacard

    kind = datacard.matrix_kinds(work or {}).get(str(layer))
    if kind:
        return str(kind) in EXPRESSION_KINDS
    return str(layer) in EXPRESSION_LAYER_NAMES


def clusters_expression(p, document, work, use_rep=None) -> bool:
    """Whether a Clustering step clusters expression, so its clusters may be named from markers (`tl.nameClusters`)
    and checked for a slide effect: Automatic Matrix (the logged marker values) or a chosen one that is expression,
    or a corrected input (`matrix_is_expression`). A clustering of a spatial, smoothed or aggregated layer is not."""
    if use_rep:
        return matrix_is_expression(document, work, use_rep=use_rep)
    return matrix_is_expression(document, work, layer=(p or {}).get("layer") or None)


def run_on_expression(effective, document, work) -> bool:
    """`clusters_expression` for a Clustering run already made, from the call it made (its `layer` and `useRep`)."""
    kwargs = (effective or {}).get("kwargs") or {}
    if ((effective or {}).get("graph") or {}).get("from") == "file":
        return False  # a graph the file came with: no provenance
    return matrix_is_expression(document, work, layer=kwargs.get("layer"), use_rep=kwargs.get("useRep"))


class StepFirst(ValueError):
    """What a step reads is not there yet, and one routine step makes it (`step`, a tool): the page says so, and an
    assistant's own step runs it (agentsteps.`_run`)."""

    def __init__(self, step, message, params=None):
        super().__init__(message)
        self.step, self.params = step, dict(params or {})


def expression_layer(work, chosen=None) -> dict:
    """`{layer, log}` for a function that reads expression.

    `chosen` is the step's Matrix setting ("raw", "X" or a named layer). Left
    automatic: the `log` layer Prepare's reader writes (log1p of the
    originals, which stay in `raw`) when the file has one; else the raw layer,
    logged on the fly (SCIMAP Pro's default); else `X`, logged only if it is
    not already (working._matrix_facts). `raw` is always logged; `X` only when
    it is not logged yet; a named layer is read as it is."""
    available = work.get("layers") or (["raw", "X"] if work.get("raw", True) else ["X"])
    if chosen and chosen not in available:
        raise ValueError(f"The working file has no matrix {chosen!r}. Choose one of: {', '.join(available)}.")
    if not chosen and _rna(work):
        # Counts: the normalized, logged layer Normalize wrote; never raw
        # counts logged on the fly, which keep each cell's depth.
        if LOG_LAYER not in available:
            raise StepFirst("normalize", "Normalize the counts first: this step reads the logged layer Normalize writes.")
        return {"layer": LOG_LAYER, "log": False}
    layer = chosen or (LOG_LAYER if LOG_LAYER in available else "raw" if "raw" in available else "X")
    if layer == "raw":
        return {"layer": "raw", "log": True}
    if layer == "X":
        return {"layer": None, "log": not work.get("x_logged", False)}
    return {"layer": layer, "log": False}


def logged_matrix(work, chosen=None) -> tuple[dict, list]:
    """`({"layer": name}, before)`: a matrix holding log1p values, for a
    function that reads expression and cannot log it itself (`pp.pca`,
    `sc.rankFeatures`, `sp.spatiallyVariableFeatures`,
    `pp.highlyVariableGenes`).

    The `log` layer when the file has one; X when it is logged already; a
    named layer the person chose, as it is. Otherwise the raw values (or X)
    are logged into the `log` layer first by SCIMAP Pro (`pp.transform`), so
    no step reads raw intensities where it expects logged ones. On counts:
    the layer Normalize writes, or a refusal saying to normalize."""
    available = work.get("layers") or (["raw", "X"] if work.get("raw", True) else ["X"])
    if chosen and chosen not in available:
        raise ValueError(f"The working file has no matrix {chosen!r}. Choose one of: {', '.join(available)}.")
    if _rna(work) and not chosen:
        if LOG_LAYER not in available:
            raise StepFirst("normalize", "Normalize the counts first: this step reads the logged layer Normalize writes.")
        return {"layer": LOG_LAYER}, []
    if not chosen and LOG_LAYER in available:
        return {"layer": LOG_LAYER}, []
    layer = chosen or ("raw" if "raw" in available else "X")
    if layer == "X" and work.get("x_logged"):
        return {"layer": None}, []
    if layer not in ("raw", "X"):
        return {"layer": layer}, []
    from plexora.plugins.scimap.server import install

    source = None if layer == "X" else "raw"
    # No `recompute`: SCIMAP Pro's ledger fingerprints the source layer and the method, so an unchanged log
    # layer is kept instead of rebuilt on every step that reads it (2026-12-22).
    if install.has_function("pp.transform"):
        call = {"key": "pp.transform", "kwargs": {"method": "log1p", "layer": source, "targetLayer": LOG_LAYER}}
    else:
        call = {"key": "pp.log1p", "kwargs": {"layer": source, "targetLayer": LOG_LAYER}}
    return {"layer": LOG_LAYER}, [{**call, "label": None, "writes": [f"layers:{LOG_LAYER}"]}]


def matrix_for(work, chosen=None, *, takes_log=True) -> tuple[dict, list]:
    """`(kwargs, before)`: the one place a step's matrix is decided.

    `takes_log`: the function logs on the fly when asked (`tl.cluster`,
    `tl.umap`), so `{layer, log}` is passed; otherwise a logged matrix is
    made first where needed (`logged_matrix`). A required log is never
    dropped either way."""
    if takes_log:
        return expression_layer(work, chosen), []
    return logged_matrix(work, chosen)


def markers_kwargs(source, method, label, matrix) -> dict:
    """Find markers' `sc.rankFeatures` arguments: the one place they are made, for the step and for the ranking
    Clustering makes after itself (`cluster_name_calls`), so the two are the same call and SCIMAP Pro reuses
    the stored result instead of ranking again."""
    return {"groupBy": source, "method": method or "ttest", "label": label, **matrix}


#: What `tl.nameClusters` may call the ranking it reads; the first one the installed release takes is passed.
NAME_RANKING_ARGS = ("rankLabel", "rankFeaturesLabel", "markersLabel", "rankKey", "ranking")


def names_label(label) -> str:
    """Where Clustering's suggested names are kept: `uns["<clusters>_names"]`, a result of the step itself."""
    return f"{label}_names"


def _split_further(within, parts, work, roles, mine) -> dict:
    """The settings of `tl.cluster` that divide groups found before and keep every other cell's label."""
    if within in mine:
        raise ValueError(f"Clustering cannot split {within}, its own result. Choose other labels.")
    if within not in roles:
        raise ValueError(gone(within, "labels", work))
    held = next((c.get("categories") for c in work.get("columns") or () if c["name"] == within), None)
    parts = [str(v) for v in ([parts] if isinstance(parts, (str, int)) else parts or ())]
    missing = [v for v in parts if held and v not in map(str, held)]
    if missing:
        raise ValueError(f"{within} has no group {', '.join(missing)}. It has: {', '.join(map(str, held[:40]))}.")
    return {"subCluster": within, "subClusterGroup": parts or None, "collapseLabels": True}


def cluster_name_calls(work, label, image, before=(), document=None) -> list:
    """The calls Clustering makes after itself for suggested names (owner, 2026-12-06): Find markers' ranking
    under the name and settings a Find markers step on these clusters would use, then `tl.nameClusters` on it.
    Nothing when the installed SCIMAP Pro has no `tl.nameClusters`, or no `sc.rankFeatures`. The ranking is left
    out when a Find markers step already holds that name: a rerun never rewrites another step's result (that step
    is out of date and ranks again itself)."""
    from plexora.plugins.scimap.server import install

    if not label or not install.has_function("tl.nameClusters") or not install.has_function("sc.rankFeatures"):
        return []
    try:
        matrix, made = matrix_for(work, takes_log=False)
    except ValueError:
        return []  # counts that are not normalized yet: Find markers would refuse too
    # The logged layer Clustering's own calls made already is not made twice.
    logged = any(c.get("key") == "pp.transform" and (c.get("kwargs") or {}).get("targetLayer") == LOG_LAYER
                 for c in before or ())
    calls = [] if logged else list(made)
    ranked = setting_name("markers", {}, work, label)
    owned = {((c.get("run") or {}).get("effective") or {}).get("label") for c in (document or {}).get("cells") or ()
             if c.get("tool") != "cluster"}
    if ranked not in owned:
        # Optional too: one cluster has nothing to rank against, and is still the answer.
        calls.append({"key": "sc.rankFeatures", "label": ranked, "role": "markers", "optional": True,
                      "writes": [f"uns:{ranked}", f"uns:{ranked}_params"],
                      "kwargs": markers_kwargs(label, defaults("markers").get("method"), ranked, matrix)})
    named = names_label(label)
    kwargs = {"groupBy": label, "label": named}
    for arg in NAME_RANKING_ARGS:
        if install.has_param("tl.nameClusters", arg):
            kwargs[arg] = ranked
            break
    if install.has_param("tl.nameClusters", "imageId") and image:
        kwargs["imageId"] = image
    if install.has_param("tl.nameClusters", "layer") and "layer" in matrix:
        kwargs["layer"] = matrix["layer"]
    # Optional: clusters stand without names (a panel whose channels are dye names, not markers, has none to
    # name them by); the card says why in a warning (`skip_note`).
    calls.append({"key": "tl.nameClusters", "label": named, "role": "names", "optional": True,
                  "skip_note": "The clusters were not named",
                  "writes": [f"uns:{named}", f"uns:{named}_params", f"uns:{named}_markers"], "kwargs": kwargs})
    return calls


#: The SCIMAP Pro call behind the slide effect check (owner, 2026-12-06).
SLIDE_CALL = "pp.detectBatchEffect"


def slide_label(label) -> str:
    """Where a step's slide effect check is kept: `uns["<label>_slide"]`."""
    return f"{label}_slide"


def slide_condition(document, work, roles=None):
    """The sample column the slide effect check reads as the condition: the one Compare groups proposes
    (`compare_prefill`), never a column named like a batch or slide. None without one."""
    roles = roles if roles is not None else column_roles(document, work)
    try:
        by = compare_prefill(document, work, roles).get("by")
        if by and _BATCH_NAME.search(str(by)):
            # A slide column ranked first: Compare groups' own ranking over the groupings that are not batch-like.
            image = (work or {}).get("image_column") or "imageid"
            _candidates, tallies, groupings = _tallies(document, work, roles)
            replicate = _nested_replicate(tallies, groupings) or image
            ranked = sorted((c for c in groupings if c != replicate and not _UNIT_NAME.search(str(c))
                             and not _BATCH_NAME.search(str(c))),
                            key=lambda c: (-min(tallies[c][0].values() or [0]), len(tallies[c][0])))
            by = ranked[0] if ranked else None
    except Exception:  # noqa: BLE001 -- no sample table, no condition
        return None
    return by if by and not _BATCH_NAME.search(str(by)) else None


def slide_call(document, work, label, image, roles=None, group_by=None, mixing=True):
    """`pp.detectBatchEffect` as a call after a step (Check quality, Clustering): whether the images differ for
    technical reasons before clusters are read as cell types. None when the installed SCIMAP Pro has no such
    function, or the data holds one image (nothing to compare). `optional`: a check that fails never fails the
    step it follows."""
    from plexora.plugins.scimap.server import install

    if not label or not install.has_function(SLIDE_CALL) or len((work or {}).get("images") or []) < 2:
        return None
    named = slide_label(label)
    kwargs = {"imageId": image, "label": named}
    if group_by:
        kwargs["groupBy"] = group_by
    condition = slide_condition(document, work, roles)
    if condition and install.has_param(SLIDE_CALL, "condition"):
        kwargs["condition"] = condition
    if not mixing:
        kwargs["mixing"] = False
    return {"key": SLIDE_CALL, "label": named, "role": "slide", "optional": True,
            "writes": [f"uns:{named}", f"uns:{named}_params", f"uns:{named}_samples"], "kwargs": kwargs}


def offered_markers(document, source, cell_id=None) -> set:
    """The rankings another step's shown run made after itself on `source` (Clustering's, `cluster_name_calls`):
    a Find markers step on those groups may take the same name, and then reuses the ranking."""
    out = set()
    for cell in (document or {}).get("cells") or []:
        if cell.get("id") == cell_id:
            continue
        eff = ((cell.get("run") or {}).get("effective") or {})
        if (cell.get("run") or {}).get("status") != "done":
            eff = (((cell.get("run") or {}).get("previous") or {}).get("effective") or {})
        for call in eff.get("after") or ():
            if call.get("key") == "sc.rankFeatures" and (call.get("kwargs") or {}).get("groupBy") == source \
                    and call.get("label"):
                out.add(call["label"])
    return out


def raw_confirmed(document, work) -> bool:
    """D7: the data card was confirmed, and it says the raw layer (or X, with
    no raw layer) holds raw values, not logged ones."""
    from plexora.plugins.scimap.server import datacard

    said = (document or {}).get("data_card") or {}
    kinds = said.get("kinds")
    if not said.get("signature") or not isinstance(kinds, dict):
        return False
    now = datacard.matrix_kinds(work or {})
    if {k: v for k, v in now.items() if v} != {k: v for k, v in kinds.items() if v}:
        return False  # the card changed since it was confirmed
    has_raw = (work or {}).get("raw", True)
    read = kinds.get("raw") if has_raw else kinds.get("X")
    if read is None and has_raw and kinds.get("X") == "log":
        read = "intensity"  # Prepare logged X and kept the originals in raw
    return read in ("intensity", "counts")


def corrected_reps(document, work) -> list:
    """The corrected representations (`obsm` keys) this notebook's Batch correction steps wrote on this data,
    oldest first. Only a done run's, and only while the data still holds it. A subset made after a correction holds
    it for its own cells: read there too, before its own corrections (owner, 2026-12-28: correct, then check quality,
    and the UMAP went back to the uncorrected values)."""
    work = work or {}
    data_id = work.get("data_id") or "main"
    held = set(work.get("obsm") or []) if "obsm" in work else None
    came_from = {d.get("id"): d.get("source") or "main" for d in (document or {}).get("data") or []}
    line = [data_id]
    while held is not None and line[0] in came_from and came_from[line[0]] not in line:
        line.insert(0, came_from[line[0]])
    out = []
    for where in line:
        for cell in (document or {}).get("cells") or []:
            run = cell.get("run") or {}
            if cell.get("tool") != "batch" or run.get("status") != "done" or (cell.get("data_id") or "main") != where:
                continue
            rep = ((run.get("effective") or {}).get("display") or {}).get("rep")
            if rep and (held is None or rep in held) and rep not in out:
                out.append(rep)
    return out


def correction_read(params, document, work) -> dict | None:
    """What the Markers field of a Clustering or UMAP step says once a Batch correction ran: `{markers}`, the
    names the correction was made on (every marker: None), when the step reads the correction; `{unused: True}`
    when its own markers send it to the uncorrected values. None with no correction, or one not asked for."""
    reps = corrected_reps(document, work)
    if not reps or str((params or {}).get("use") or "") == MARKER_VALUES:
        return None
    try:
        rep = representation(params, document, work)
    except ValueError:
        return None  # the form already says what is wrong with the choice
    if rep is None:
        return {"unused": True} if (params or {}).get("markers") else None
    for cell in (document or {}).get("cells") or []:
        eff = (cell.get("run") or {}).get("effective") or {}
        if cell.get("tool") == "batch" and (eff.get("display") or {}).get("rep") == rep:
            return {"markers": (eff.get("display") or {}).get("markers")}
    return {"markers": None}


def use_choices(document, work) -> list:
    """The Use field's choices besides Automatic: the marker values, then each corrected representation. Empty
    while there is no correction, which hides the field."""
    reps = corrected_reps(document, work)
    return [MARKER_VALUES] + reps if reps else []


def representation(p, document, work):
    """The corrected representation a Clustering or UMAP step reads, or None for the marker values.

    Chosen: used or refused, never swapped for another. Automatic: the latest correction of this data, unless the
    step chose markers or a matrix of its own (a representation reads neither)."""
    use = str((p or {}).get("use") or "").strip()
    reps = corrected_reps(document, work)
    if use == MARKER_VALUES:
        return None
    if use:
        if use not in reps:
            raise ValueError(f"{use} is no longer in the data. Choose another input under Use, or run Batch "
                             "correction again.")
        if (p or {}).get("markers") or (p or {}).get("layer"):
            raise ValueError("A corrected input reads every marker of its correction: clear Markers and Expression "
                             "values, or use the marker values.")
        return use
    if (p or {}).get("markers") or (p or {}).get("layer") or (p or {}).get("leave_out"):
        return None
    return reps[-1] if reps else None


def _graph_neighbors(document, work=None):
    """The neighbor count of the shared graph (`obsp['connectivities']`) the
    PCA & neighbors step built, or None when no step built one. With `work`,
    only a step on that data object counts."""
    run = _graph_run(document, work)
    if run is None:
        return None
    value = ((run.get("effective") or {}).get("kwargs") or {}).get("nNeighbors")
    return int(value) if value is not None else None


def _graph_run(document, work=None):
    """The done run of this notebook's PCA & neighbors step that built the
    graph `work` holds (`obsp['connectivities']`), or None. `work=None`: any
    data object (the earlier rule, kept for UMAP)."""
    data_id = (work or {}).get("data_id") or "main"
    for cell in document.get("cells") or []:
        run = cell.get("run") or {}
        if cell.get("tool") != "pca" or run.get("status") != "done":
            continue
        if work is not None and (cell.get("data_id") or "main") != data_id:
            continue
        if work is not None and "obsp" in work and "connectivities" not in (work.get("obsp") or ()):
            continue  # the graph is no longer in the file
        return run
    return None


#: Neighbors in the graph Clustering builds when it partitions none (SCIMAP Pro's own default, said).
CLUSTER_NEIGHBORS = 15
#: Principal components Clustering reduces counts to when it builds its own graph.
CLUSTER_PCS = 50


def _asked(p, call) -> dict:
    """`{argument: value}` the step's Advanced box sets for `call`, parsed but
    not yet checked (the check comes with the rest, in `effective`)."""
    from plexora.plugins.scimap.server import advanced as _advanced

    text = (p.get("advanced") or {}).get(call) if isinstance(p.get("advanced"), dict) else None
    if not str(text or "").strip():
        return {}
    rows, _ = _advanced.parse(text)
    return {name: value for _, name, value in rows}


def _graph_words(run, work) -> dict:
    """What the PCA & neighbors step's graph was built from: `{neighbors,
    features, layer}` (POWER-USER-R5-04)."""
    eff = (run or {}).get("effective") or {}
    pca = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.pca"), {})
    chosen = pca.get("subsetMarkers")
    noun = "genes" if _rna(work) else "markers"
    if pca.get("useHighlyVariable"):
        features = "variable genes"
    else:
        features = f"{len(chosen) if chosen else len(work.get('markers') or [])} {noun}"
    return {"neighbors": (eff.get("kwargs") or {}).get("nNeighbors"), "features": features,
            "layer": pca.get("layer") or "X"}


def _two_features(name, n, work):
    """QA-R5-13: PCA and UMAP need at least two features to reduce."""
    if n < 2:
        noun = "genes" if _rna(work) else "markers"
        raise ValueError(f"{name} needs at least 2 {noun}; this data has {n}.")


def _file_graph(work) -> dict:
    """The check on a neighbor graph the file came with, before Clustering
    partitions it (QA-R5-03): one row per cell, and how many cells have no
    neighbor. `{rows, isolated}`, or ValueError saying why it cannot be used."""
    from plexora.plugins.scimap.server import working

    if "connectivities" not in (work.get("obsp") or ()):
        raise ValueError("useGraph = True: this file has no neighbor graph (obsp connectivities). "
                         "Remove that line to build one from the markers.")
    found = working.graph_check(work["path"]) if work.get("path") else None
    if found is None:
        raise ValueError("The neighbor graph that came with the file could not be read. "
                         "Remove useGraph = True to build one from the markers.")
    n = int(work.get("n_cells") or 0)
    if not (found["rows"] == found["cols"] == n):
        raise ValueError(f"The neighbor graph that came with the file has {found['rows']:,} rows for "
                         f"{n:,} cells, so it was made for other cells. Remove useGraph = True to build "
                         "one from the markers.")
    return {"rows": found["rows"], "isolated": found["isolated"]}


#: The neighbors `pp.batchMetrics` measures mixing over (its own default, said).
BATCH_NEIGHBORS = 15


def batch_count(work, by) -> int:
    """How many values the batch column holds in this data: the images, or a sample column's values."""
    work = work or {}
    if by == (work.get("image_column") or "imageid"):
        return len(work.get("images") or [])
    found = next((c for c in work.get("columns") or [] if c.get("name") == by), None)
    return int((found or {}).get("n") or 0)


def _batch(p, roles, work, document, label, image, said):
    """Batch correction's calls: `(kwargs, before, after, inputs, display)`.

    The logged values reduced to principal components (imaging: scaled per marker into the layer PCA & neighbors
    writes, then `pp.pca` into `<label>_uncorrected`; counts: the X_pca PCA & neighbors made), then
    `pp.integrate`: Harmony corrects those components into `obsm[label]`; ComBat corrects each marker's logged
    values into `layers[label]`, reduced the same way into `obsm[<label>_pca]`. `pp.batchMetrics` measures the
    mixing on both, before and after, under `<label>_before` and `<label>_after`. Nothing reads or writes the
    marker values themselves."""
    method = str(p.get("method") or "harmony")
    if method not in BATCH_METHODS:
        raise ValueError(f"Method is Harmony or ComBat, not {method}.")
    by = p.get("by") or image
    if by not in columns_for("batches", roles, work):
        raise ValueError(gone(by, "batches", work))
    n = batch_count(work, by)
    if n < 2:
        raise ValueError(f"{by} holds {n} value{'' if n == 1 else 's'} in this data: a batch needs two or more "
                         "to correct.")
    labels = p.get("labels") or None
    if labels:
        plain = [c for c in columns_for("labels", roles, work) if roles.get(c) != "regions"]
        if labels not in plain:
            raise ValueError(gone(labels, "labels", work))
    seed = int(p.get("seed") or 0)
    rna = _rna(work)
    # Imaging: the markers chosen, else every one but the nuclear stains, as Clustering reads them by default.
    # Clustering and UMAP read the correction whole, so this is where a corrected clustering's markers are chosen.
    markers = None if rna else _markers(p.get("markers"), work)
    n_features = len(markers) if markers is not None else len(work.get("markers") or [])
    _two_features("Batch correction", n_features, work)
    n_comps, variable = max(1, min(int(p.get("components") or 30), n_features - 1)), rna
    if rna:
        # Counts: PCA & neighbors chose the components and the genes; ComBat's values are reduced the same way, so
        # before and after differ by the correction alone.
        built = ((_graph_run(document, work) or {}).get("effective") or {}).get("before") or ()
        pca = next((c.get("kwargs") or {} for c in built if c.get("key") == "pp.pca"), {})
        n_comps, variable = int(pca.get("nComps") or n_comps), bool(pca.get("useHighlyVariable", True))
    matrix, before = matrix_for(work, takes_log=False)
    layer = matrix["layer"]
    after = []

    def reduce(source, key, scaled):
        """`pp.scale` (imaging) then `pp.pca` of `source` into `obsm[key]`."""
        calls, read = [], source
        if not rna:
            calls.append({"key": "pp.scale", "label": None, "writes": [f"layers:{scaled}"],
                          "kwargs": {"layer": source, "targetLayer": scaled, "maxValue": 10.0, "recompute": True}})
            read = scaled
        pca = {"layer": read, "nComps": n_comps, "useHighlyVariable": variable, "randomState": seed, "label": key,
               "recompute": True}
        if markers is not None:
            pca["subsetMarkers"] = markers
        calls.append({"key": "pp.pca", "label": None, "writes": [f"obsm:{key}"], "kwargs": pca})
        return calls

    if rna:
        # Counts: the components PCA & neighbors made (a need of the step on counts).
        if "X_pca" not in (work.get("obsm") or []):
            raise StepFirst("pca", "Run PCA & neighbors first: Batch correction corrects its components on counts data.")
        uncorrected = "X_pca"
    else:
        uncorrected = f"{label}_uncorrected"
        before += reduce(layer, uncorrected, SCALED_LAYER)
    if method == "harmony":
        kwargs = {"batch": by, "method": "harmony", "useRep": uncorrected, "label": label,
                  "theta": float(p.get("theta") if p.get("theta") not in (None, "") else 2.0),
                  "randomState": seed, "recompute": True}
        rep = label
    else:
        kwargs = {"batch": by, "method": "combat", "layer": layer, "log": False, "label": label, "recompute": True}
        rep = f"{label}_pca"
        after += reduce(label, rep, f"{label}_scaled")
    from plexora.plugins.scimap.server import install

    measured, grouped = {}, install.supports("batch_groups")
    for when, key in (("before", uncorrected), ("after", rep)):
        name = f"{label}_{when}"
        metrics = {"batch": by, "useRep": key, "nNeighbors": BATCH_NEIGHBORS, "randomState": seed, "label": name,
                   "recompute": True}
        if labels:
            metrics["groupBy"] = labels
        after.append({"key": "pp.batchMetrics", "label": name,
                      "writes": [f"uns:{name}", f"uns:{name}_params", f"obs:{name}_iLISI"]
                      + ([f"uns:{name}_groups"] if grouped else [])
                      + ([f"obs:{name}_cLISI"] if labels else []),
                      "kwargs": metrics})
        measured[when] = name
    inputs = {"by": by, **({"labels": labels} if labels else {})}
    display = {"method": method, "batch": by, "n_batches": n, "rep": rep, "uncorrected": uncorrected,
               "metrics": measured, "labels": labels, "layer": layer or "X", "components": n_comps,
               "markers": markers, "groups": grouped, "condition": slide_condition(document, work, roles)}
    return kwargs, before, after, inputs, display


def effective(tool_id, params, work, document, cell_id) -> dict:
    """The step's settings with every default and implicit argument filled in:
    `{key, kwargs, label, inputs}`. What is stored with the run is what was
    called, so an export writes exactly this."""
    tool = TOOLS[tool_id]
    # On counts data a step opens with SCIMAP Pro's standard workflow for the
    # data (`catalog.datafacts.recipe`): its arguments are the defaults, the form's fields
    # the person's own.
    said = None
    if _rna(work):
        from plexora.plugins.scimap.server import modes

        said = modes.advice(document, work)
    p = {**defaults(tool_id), **(_field_defaults(said, tool_id) if said else {}),
         # An empty field is one left alone, but for Cell types' likely word: "" there is the choice to count
         # likely calls as their type.
         **{k: v for k, v in (params or {}).items() if v not in (None, "") or (k == "likely" and v == "")}}
    image = work.get("image_column") or "imageid"
    # The per-image key of the steps that build neighbor graphs: each piece of tissue on its own when an image
    # holds pieces of one sample (pieces.spatial_key), so no edge joins two pieces. Statistics keep the image.
    from plexora.plugins.scimap.server import pieces as _pieces_key

    space = _pieces_key.spatial_key(work)
    if tool_id == "gate":
        from plexora.plugins.scimap.server import gatestep

        made = gatestep.plan(document, work, p, image)
        return {**made, "extra": {}, "advanced": {}, "display": {}}
    if tool_id == "regions":
        from plexora.plugins.scimap.server import regionstep

        made = regionstep.plan(document, work, p, image, cell_id)
        return {**made, "extra": {}, "advanced": {}, "display": {}}
    if tool_id == "subset":
        from plexora.plugins.scimap.server import subsetstep

        made = subsetstep.plan(document, work, p, cell_id)
        return {**made, "extra": {}, "advanced": {}, "display": {}}
    from plexora.plugins.scimap.server import registry

    entry = registry.added(tool_id)
    if entry is not None and entry.plan is not None:
        # A tool that arrived whole (registry.register) turns its own settings into its call.
        return {"extra": {}, "advanced": {}, "display": {}, **entry.plan(p, work, document, cell_id)}
    xy = {"xCoordinate": work.get("x_column") or "X_centroid",
          "yCoordinate": work.get("y_column") or "Y_centroid"}
    scaled = _micron_call(document, work, tool_id, image, xy)
    if scaled:
        xy = {"xCoordinate": units.X_UM, "yCoordinate": units.Y_UM}
    roles = column_roles(document, work)
    # Result names are unique across the notebook and every slot: the file's
    # columns and uns keys, and the label of every other step on any data
    # (INTERPRETATION-23: two Distance steps wrote one uns key;
    # ARCHITECTURE-R2-01: one name on two data objects).
    taken = {c["name"] for c in work.get("columns") or []} | {str(k) for k in work.get("uns") or []}
    own = own_source = None
    taken |= other_labels(document, cell_id)
    # This step's own previous label is not "taken": a rerun overwrites it.
    for cell in document.get("cells") or []:
        if cell["id"] == cell_id:
            own = ((cell.get("run") or {}).get("effective") or {}).get("label")
            own_source = (((cell.get("run") or {}).get("effective") or {}).get("inputs") or {}).get("source")
            taken.discard(own)
    source = p.get("source")
    field = next((f for f in tool["fields"] if f["name"] == "source"), None)
    if tool_id in STAT_TOOLS and stat_what(tool_id, p) not in ("composition", "density") \
            and not p.get("describe"):
        # A spatial result reads its own per-image table (BIOLOGIST-08), a marker or a measure its own values:
        # no cell labels.
        source, field = None, None
    elif tool_id in STAT_TOOLS and field is not None and not source \
            and not columns_for("labels", roles, work):
        raise ValueError(f"{tool['name']} on composition needs cell labels first: run Clustering or Cell types"
                         + (", or compare Marker expression." if tool_id == "compare" else
                            ", or test Marker expression."))
    elif tool_id == "hotspots" and p.get("what") == "marker":
        # A marker's hotspots read its values: no cell labels.
        source, field = None, None
    elif tool_id == "hotspots" and not source and not columns_for("labels", roles, work):
        raise ValueError("Hotspots of a cell type needs cell labels first: run Clustering or Cell types, or map "
                         "a marker.")
    elif tool_id == "gradients" and not source and not columns_for("labels", roles, work):
        raise ValueError("Distance gradients needs a column holding the structure first: cell types (Clustering "
                         "or Cell types), ROIs (top bar) or neighborhoods.")
    elif tool_id == "boundary" and not source and not columns_for("areas", roles, work):
        raise ValueError("Boundaries needs regions to find the edges between: draw ROIs (ROIs in the top bar) or "
                         "run Neighborhood detection first.")
    elif tool_id == "mixed_model" and mixed_what(p) == "result":
        # A spatial result reads its own per-image table: no cell labels.
        source, field = None, None
    elif tool_id == "mixed_model" and not source and not columns_for("labels", roles, work):
        raise ValueError("Mixed model on composition needs cell labels first: run Clustering or Cell types, or "
                         "model a spatial result.")
    elif tool_id == "fold_change" and not source and not columns_for("labels", roles, work):
        raise ValueError("Fold change needs cell labels first: run Clustering or Cell types.")
    elif tool_id == "polarization" and not source and (str(p.get("toward") or "markers") != "types"
                                                         or not columns_for("labels", roles, work)):
        # Cell labels are optional: without them every marker pair is tested over all cells. Toward Cell types
        # takes the latest labels (and says so when there are none).
        source, field = None, None
    mine = own_outputs(next((c for c in document.get("cells") or [] if c["id"] == cell_id), None))
    if field is not None and source:
        # A chosen (or pinned) column is used or refused, never swapped for
        # another one (QA-DATA-11), and never the step's own output (PRINCIPLES-02).
        if source in mine:
            raise ValueError(f"{tool['name']} cannot read {source}, its own result. Choose other "
                             f"{ROLE_WORDS.get(field.get('role'), 'labels')}.")
        if source not in roles:
            raise ValueError(gone(source, field.get("role"), work))
    elif field is not None:
        choices = columns_for(field.get("role"), roles, work)
        source = default_choice(field.get("role"), choices, roles, document, exclude=mine, tool=tool_id,
                                cell_id=cell_id)
        if source is None:
            raise ValueError(f"{tool['name']} needs {ROLE_WORDS.get(field.get('role'), 'labels')} first.")
    # Clustering and UMAP: the corrected representation they read, or None for the marker values (as before any
    # Batch correction ran, so an older notebook calls exactly as it did).
    use_rep = representation(p, document, work) if tool_id in ("cluster", "umap") else None
    label = str(p.get("label") or "").strip()
    named = None
    if label:
        pass
    elif tool_id in FIXED_NAMES or not any(f["kind"] == "label" for f in tool["fields"]):
        # A rerun of Name groups keeps its column, so the steps reading it stay put.
        # Read from another column it names other groups: a column of its own, never the earlier one overwritten.
        keep = tool_id == "name_groups" and own and (not own_source or own_source == source)
        label = own if keep else default_label(tool_id, p, taken | ({own} if own else set()), source)
    else:
        # Named by its settings (`auto_label`): other settings, a new column; the same, its own again. A corrected
        # input chosen automatically names the result as a chosen one does.
        said_p = {**p, "use": use_rep} if use_rep else p
        label, named = auto_label(tool_id, said_p, work, document, cell_id,
                                  p.get("by") or image if tool_id == "batch" else source, taken)
    if p.get("label") and tool_id == "name_groups":
        # A name the user typed: never the column it renames, never another
        # step's column (a rerun of this step may reuse its own).
        if label == source:
            raise ValueError("The output column must differ from the groups it names.")
        if label in taken:
            raise ValueError(f"A column named {label} already exists; choose another name.")
    inputs = {"source": source} if source else {}
    kwargs = {}
    before = []
    # Calls made after the step's own, on what it wrote (Check quality folds
    # its other checks into the reasons `filterSpatialOutliers` wrote).
    after = []
    quality = None
    across_n = None
    gates_revision = None
    gate_thresholds = gate_logged = None
    gated_key = None
    gmm_gates = None
    read_as = None
    cluster_graph = None
    display = {}
    call = tool.get("call")
    if tool_id == "cluster":
        kwargs = {"method": p["method"], "randomState": int(p.get("seed", 0)), "label": label,
                  "imageId": image, "useGraph": False,
                  "fitSample": "auto" if p.get("fit", "auto") == "auto" else None,
                  **expression_layer(work, p.get("layer"))}
        if p["method"] == "leiden":
            kwargs["leidenResolution"] = float(p.get("resolution", LEIDEN_RESOLUTION))
        else:
            kwargs["k"] = int(p.get("k", 10))
        markers = _markers(p.get("markers"), work)
        leave = {str(m) for m in p.get("leave_out") or ()}
        if leave:
            # Find markers' offer (WP30, BIOLOGIST-R5-06): every feature it read but the ones left out.
            every = markers if markers is not None else list(work.get("markers") or [])
            markers = [m for m in every if str(m) not in leave] or None
        if markers is not None:
            kwargs["subsetMarkers"] = markers
        within = p.get("within")
        if within:
            kwargs.update(_split_further(within, p.get("parts"), work, roles, mine))
            inputs["within"] = within
        n_used = len(markers) if markers is not None else len(work.get("markers") or [])
        asked = _asked(p, "tl.cluster")
        own = _graph_run(document, work)
        # The stored graph joins all cells: a part of them is clustered over a graph of its own.
        chosen = markers is not None or bool(p.get("layer")) or bool(within)
        graph = None
        if use_rep:
            # The corrected representation of a Batch correction step: SCIMAP Pro clusters it in place of the
            # marker values, over a graph of its own (never the stored one other steps read).
            kwargs.pop("subsetMarkers", None)
            kwargs.update(useRep=use_rep, useGraph=False)
            inputs["use"] = use_rep
            if p["method"] == "leiden":
                graph = {"from": "rep", "rep": use_rep,
                         "neighbors": int(asked.get("leidenNearestNeighbors") or CLUSTER_NEIGHBORS)}
                kwargs["leidenNearestNeighbors"] = graph["neighbors"]
        elif p["method"] == "leiden":
            # QA-R5-03: a graph is partitioned only when this notebook's PCA &
            # neighbors step built it on this data. A graph the file came with
            # is used only when asked (Advanced: useGraph = True), after a check.
            if asked.get("useGraph") is True and chosen:
                raise ValueError("useGraph = True partitions a stored graph, which ignores the chosen "
                                 "markers or values. Read every marker, or remove that line.")
            if asked.get("useGraph") is True and own is None:
                graph = {"from": "file", **_file_graph(work)}
            elif own is not None and not chosen and asked.get("useGraph") is not False:
                graph = {"from": "step", **_graph_words(own, work)}
            else:
                graph = {"from": "built", "neighbors": int(asked.get("leidenNearestNeighbors") or CLUSTER_NEIGHBORS),
                         "features": n_used}
        if use_rep:
            pass  # set above: the corrected representation, its own graph
        elif graph and graph["from"] in ("step", "file"):
            kwargs["useGraph"] = True
            if said and graph["from"] == "step":
                # The graph PCA & neighbors built, read as SCIMAP Pro's workflow reads it.
                kwargs = {**_recipe(said, "tl.cluster"), **kwargs}
            if asked.get("leidenNearestNeighbors") is not None:
                kwargs["leidenNearestNeighbors"] = asked["leidenNearestNeighbors"]
            built = _graph_neighbors(document, work)
            if kwargs.get("leidenNearestNeighbors") and (built is None or int(kwargs["leidenNearestNeighbors"]) != built):
                # Another neighbor count than the stored graph's: its own graph,
                # never a silent rebuild of the one other steps read (ADVQA-R4-09).
                kwargs["graphKey"] = f"connectivities_{label}"
        else:
            # Chosen markers, a chosen matrix (COMPUTATIONAL-03), no graph of
            # this notebook (QA-R5-03), or k-means: SCIMAP Pro builds its own
            # neighbors over what the step reads and stores none.
            if p.get("on_log") and not p.get("layer") and not _rna(work) and kwargs.get("layer") != LOG_LAYER \
                    and raw_confirmed(document, work):
                # D7: clustering reads log expression from a layer of its own.
                # The data card confirmed the raw values; SCIMAP Pro logs them
                # into the `log` layer first (`pp.transform`), and the step
                # reads it. Not when a graph is partitioned: the matrix is not
                # read then (COMPUTATIONAL-R5-09).
                matrix, made = logged_matrix(work)
                if made:
                    before += made
                    kwargs.update(layer=matrix["layer"], log=False)
            for knob in ("graphKey", "useRep"):
                kwargs.pop(knob, None)
            if graph:
                kwargs["leidenNearestNeighbors"] = graph["neighbors"]
                if _rna(work):
                    # Counts are sparse and wide: reduced first, as PCA & neighbors would.
                    graph["pcs"] = int(asked.get("nPcs") or max(1, min(CLUSTER_PCS, n_used - 1)))
                    kwargs["nPcs"] = graph["pcs"]
                graph["layer"] = kwargs.get("layer") or "X"
        cluster_graph = graph
        from plexora.plugins.scimap.server import install

        if install.has_function("tl.groupDistinctness"):
            # BIOLOGIST-R5-06 (WP32): the pairs of clusters that agree but for one feature.
            distinct = f"{label}_distinctness"
            after.append({"key": "tl.groupDistinctness", "label": distinct,
                          "writes": [f"uns:{distinct}", f"uns:{distinct}_params"],
                          "kwargs": {"groupBy": label, "profile": "expression",
                                     "layer": kwargs.get("layer"), "leaveOut": 1, "label": distinct,
                                     "recompute": True}})
        # Suggested names (owner, 2026-12-06): Find markers' own call, as that step would make it on these
        # clusters (same settings, same result name), so a Find markers step run later reuses it; then
        # tl.nameClusters on that ranking. Skipped where the installed SCIMAP Pro lacks either, and on anything but
        # expression (owner, 2026-12-06): clusters of a spatial, smoothed or aggregated layer are not cell types,
        # and naming them from markers would be wrong. Unknown provenance is not expression.
        # A graph the file came with (Advanced: useGraph = True) has no provenance here: unknown, so not expression.
        on_expression = clusters_expression(p, document, work, use_rep) and \
            (cluster_graph or {}).get("from") != "file"
        if on_expression:
            after += cluster_name_calls(work, label, image, before, document)
        if use_rep is None and on_expression:
            # The slide effect check again, on these clusters (owner, 2026-12-06): clusters of one suggested name
            # split by image are a slide effect Check quality cannot see. After the names, which it reads. Only on
            # the marker values: a corrected input has had the images taken out. Mixing is not measured twice.
            from plexora.plugins.scimap.server import slide as _slide

            measured = (_slide.quality_finding(document)[1] or {}).get("mixing") is not None
            check = slide_call(document, work, label, image, roles, group_by=label, mixing=not measured)
            if check:
                after.append(check)
    elif tool_id == "umap":
        if not use_rep:
            _two_features("UMAP", len(work.get("markers") or []), work)
        kwargs = {"nNeighbors": int(p.get("neighbors", 15)), "minDist": float(p.get("min_dist", 0.1)),
                  "randomState": None if p.get("seed") in (None, "") else int(p["seed"]),
                  "label": label, "imageId": image, "useGraph": True, "fitSample": "auto" if p.get("fit", "auto") == "auto" else None,
                  **expression_layer(work, p.get("layer"))}
        if use_rep:
            # A Batch correction's representation, over a graph of its own: never a rebuild of the stored graph
            # Clustering reads (SCIMAP Pro overwrites it when asked for another representation).
            kwargs.update(useRep=use_rep, useGraph=False)
            inputs["use"] = use_rep
        elif p.get("layer"):
            # A chosen matrix is embedded as it is: not X_pca, not a stored graph.
            kwargs.update(useRep=None, useGraph=False)
        else:
            # Only a graph a PCA & neighbors step built on this data object counts, as for Clustering: a subset
            # keeps its parent's graph cut to its cells (tl.subset keeps obsp), and reusing that laid the subset
            # out on the parent's neighbors with every edge to a dropped cell gone.
            built = _graph_neighbors(document, work)
            subset = ((work or {}).get("data_id") or "main") != "main"
            if (built is None and (subset or not _rna(work))) or built not in (None, kwargs["nNeighbors"]):
                # The stored graph has another neighbor count (or no step built one here): UMAP builds its own
                # under its own key instead of writing the graph Clustering reads (COMPUTATIONAL-R4-01).
                kwargs["graphKey"] = f"connectivities_{label}"
    elif tool_id == "name_groups":
        names = {str(k): str(v).strip() for k, v in (p.get("names") or {}).items() if str(v).strip()}
        rename = {}
        for old, new in names.items():
            rename.setdefault(new, []).append(old)
        if not rename:
            raise ValueError('Give at least one name: `names` is {"group": "name"}, such as {"0": "T cells"}.')
        kwargs = {"rename": rename, "fromColumn": source, "toColumn": label}
        after += _named_neighborhoods(document, work, source, label)
    elif tool_id == "markers":
        matrix, made = matrix_for(work, takes_log=False)
        before += made
        kwargs = markers_kwargs(source, p.get("method", "ttest"), label, matrix)
        across_n = _markers_across(p, roles, work, document, kwargs, after, inputs) or across_n
    elif tool_id == "celltypes":
        from plexora.plugins.scimap.server import gates as _gates
        from plexora.plugins.scimap.server import install

        if not install.supports("gated_layer"):
            raise ValueError(install.why_not("gated_layer"))
        # The intensities the gates sit on: the raw ones, or X in a file that keeps one matrix only.
        base = "raw" if work.get("raw", True) else "X"
        if base == "X" and work.get("x_centred"):
            raise ValueError("Cell types from gates needs intensities, and this file holds only centred values.")
        from plexora.plugins.scimap.server import phenostep

        strict = phenostep.strict(p) and install.supports(phenostep.FEATURE)
        if strict and phenostep.auto(p):
            # The builder's Automatic route: SCIMAP Pro's automatic mode, no table.
            rules, states, used = [], [], []
        elif strict:
            # Every marker a rule names is read as a channel or the rule is refused (QA-R5-02).
            rules, states, names = phenostep._read(work, p)
            if not rules:
                raise ValueError("Add at least one cell type.")
            used = phenostep.used(rules, states, work.get("markers") or (), names)
            read_as = phenostep.read_as(names)
        else:
            names = phenostep.Names(work, p.get("matches"))
            rules = clean_rules(p.get("rules"), work, names=names)
            read_as = phenostep.read_as(names)
            if not rules:
                raise ValueError("Add at least one rule: a cell type and the markers it is positive for.")
            used = sorted({m for r in rules for m in r["pos"] + r["neg"]})
        source_of = _gates.sources(document, work)
        missing = _gates.missing(source_of, used)
        # A rule's marker with no gate is refused unless the person chose GMM gates for them (the builder's
        # Use GMM gates, `ungated: "gmm"`, on either route; owner 2026-12-10).
        if missing and p.get("ungated") != "gmm":
            marker, image = missing[0]
            more = f" (and {len(missing) - 1} more)" if len(missing) > 1 else ""
            raise ValueError(f"{marker} has no gate in {image}{more}. Set it in Gating, use GMM gates, "
                             "or take it out of the rules.")
        # pp.rescale gates every marker left ungated by GMM. The Automatic route names no marker, and reads
        # every marker a cell type of the knowledge base reads -- so those are asked about (the builder: Set
        # gates, or Use GMM gates), and the run keeps which gates were fitted.
        auto_route = strict and phenostep.auto(p)
        reads = phenostep.auto_reads(work, p) if auto_route else used
        gmm_gates = _gates.fitted(source_of, list(work.get("markers") or []), reads)
        if auto_route and gmm_gates["read"] and p.get("ungated") != "gmm":
            raise ValueError(ungated_refusal(gmm_gates["read"], len(source_of["projects"])))
        # SCIMAP Pro reads the gates out of this Plexora (`hl.syncFromViewer`,
        # into uns['gates']), rescales the raw values into their own layer so
        # 0.5 is each gate, then names the cells from the rules. Plexora stores
        # a gate on the scale it read that project's table on, so each project's
        # gates are converted to the one scale pp.rescale reads (log1p of raw
        # when the projects' log switches differ; `_gates.sources`). With a
        # SCIMAP Pro that cannot convert, the gates are read as stored, which
        # `sources` allows only when every project is on one scale.
        # One read per viewer project, with every image value on it (pieces of one image share its project
        # until they have their own): the viewer's numbers are over all its cells, so they are matched on all
        # of them, and on the main data's when this step runs on a subset (`scaleData`, gatestep.scale_data).
        from plexora.plugins.scimap.server import gatestep as _gatestep

        # The scale the notebook's Gate step saved them on, when there is one: the same gates on the same
        # scale leave uns['gates'] as that step wrote it (`saved_scale`).
        logged = bool(source_of["logged"])
        if install.supports("gate_scale"):
            saved = _gatestep.saved_scale(document, work)
            logged = logged if saved is None else saved
        if base == "X" and work.get("x_logged") and install.supports("gate_scale"):
            logged = False    # X is logged already: the gates are brought to X as it is
        scale = {"layer": base, "log": logged} if install.supports("gate_scale") else {}
        on_project = _gatestep.viewer_groups([{"name": img, "project": project}
                                              for img, project in source_of["projects"].items()])
        whole = _gatestep.scale_data(document, work)
        # A project with no gate yet has nothing to bring back: GMM gates it, as the person chose above
        # (2026-12-23: Automatic with GMM gates and none set by hand failed on the empty answer).
        before = [{"key": "hl.syncFromViewer", "label": None, "empty_ok": True,
                   "kwargs": {"what": ["gates"], "viewer": "plexora", "project": project, "subset": imgs,
                              "imageId": image, "overwrite": True, "recompute": True, "peer": "inprocess",
                              **scale, **({"scaleData": whole} if whole else {})}}
                  for project, imgs in on_project.items()]
        before.append({"key": "pp.rescale", "label": None, "writes": [f"layers:{GATED_LAYER}"],
                       "ungated": _gates.ungated(source_of, list(work.get("markers") or [])),
                       "kwargs": {"log": logged, "layer": base, "targetLayer": GATED_LAYER,
                                  "imageId": image, "randomState": 0, "recompute": True}})
        # The layer it reads was just rewritten, which SCIMAP Pro's ledger
        # cannot see: recompute, never reuse an earlier answer.
        if strict:
            # The table as a workflow SCIMAP Pro holds strictly (rows with markers) or weighs (suggested rows):
            # its marker-graph engine, `sc.phenotype` (`tl.autoPhenotype` before SCIMAP Pro 0.1.38).
            call = install.graph_key()
            kwargs = phenostep.plan_kwargs(p, work, rules, states, label, image, GATED_LAYER)
        else:
            # A step saved before strict rules: the classic gating engine, the same labels on every release.
            kwargs = install.classic_kwargs(rules_frame(rules, used), gate=0.5, label=label, imageId=image,
                                            layer=GATED_LAYER, recompute=True)
        gates_revision = _gates.revision(document)
        # What the rescaled layer is made from: every gate in every project (pp.rescale reads them all, not only
        # the rules' markers), the reads and the rescale as called, and the markers left to GMM. The same key
        # and the same layer still in the file: the run reuses the layer instead of reading the gates and
        # rescaling again (notebooks._gated_reuse; owner, 2026-12-22).
        gated_key = hashlib.sha1(json.dumps({"calls": [[b["key"], b["kwargs"]] for b in before],
                                             "gates": _gates.thresholds(document, None), "gmm": gmm_gates,
                                             "ungated": p.get("ungated")},
                                            sort_keys=True, default=str).encode()).hexdigest()[:20]
        # The thresholds themselves, stored with the run (proposal A6).
        # The Automatic route names no markers: it reads every gate, so it keeps every one.
        gate_thresholds = _gates.thresholds(document, used or None)
        gate_logged = _gates.logged(document)
    elif tool_id == "compare" and p.get("by") and p["by"] not in columns_for("samples", roles, work) \
            and stat_what(tool_id, p) == "measure" and p["by"] in columns_for("parts", roles, work):
        kwargs, display = _in_two_places(p, roles, work, document, image, label, inputs)
    elif tool_id == "compare":
        samples = columns_for("samples", roles, work)
        by = p.get("by")
        if by and by not in samples:
            # A sample column still in the data with one group is said so, not "no longer in the data" (QA-R5-17).
            said = one_group(document, by) if by in roles else ""
            raise ValueError(said or gone(by, "samples", work))
        # Not the first column in table order (a patient id): the proposal,
        # confirmed once before the first run (PRINCIPLES-24).
        prefill = None if by and p.get("replicate") else compare_prefill(document, work, roles)
        by = by or prefill["by"]
        if by is None:
            raise ValueError("Compare groups needs a sample column with two groups or more, "
                             "such as condition; add it in Prepare data.")
        replicate = _replicate(p, roles, work, (prefill or {}).get("replicate") or image)
        if replicate == by:
            raise ValueError("Count each sample by another column than the groups compared.")
        tally = group_tally(document, work, by, replicate)
        every = tally
        tally, only = _chosen_groups(p, document, work, by, replicate, tally)
        # Described because a group had too few samples: with enough in every group now (10 and 23 patients read
        # "A test needs 3 patients per group", 2027-01-01) the shares are tested, as asked without it.
        enough = len(tally) >= 2 and min(tally.values()) >= MIN_SAMPLES and stat_what(tool_id, p) == "composition"
        if p.get("describe") and not enough:
            # Added anyway with too few samples (owner D14, UX-R5-19): each image's shares side by side by the
            # group column, from the file at every view. No SCIMAP Pro test, so no p and no fold.
            call, label = None, None
            kwargs = {"groupBy": source, "imageId": image}
            inputs.update(by=by, **({"name_by": _name_column(document, work, roles, by)}
                                    if _name_column(document, work, roles, by) else {}))
            display = {"described": True, "groups": tally,
                       **({"unit": str(replicate)} if replicate not in (None, image) else {})}
        else:
            what = stat_what(tool_id, p)
            short = {g: n for g, n in tally.items() if n < MIN_SAMPLES}
            if tally and (short or len(tally) < 2):
                raise too_few(by, tally, replicate, work, describe=what == "composition", regroup=True)
            values, matrix, read, made = _stat_values(p, what, "compare", roles, work, document, source, inputs, label)
            before += made
            if what == "result":
                _measured_enough(document, work, values, by, replicate, tally)
            what = "result" if what == "density" else what
            kwargs = {"groupBy": by, "what": SCIMAP_WHAT[what], "values": values, "replicateBy": replicate,
                      "label": label, **matrix}
            chosen = chosen_pairs(p, values, work, read["result"]["tool"], document) if what == "result" else None
            if chosen is None and what == "result" and read["result"]["tool"] == "svg":
                chosen, kept = patterned_genes(values, work)
                read["result"] = {**read["result"], **({"patterned": kept} if kept else {})}
            elif chosen is None and what == "result" and read["result"]["tool"] == "markers":
                chosen, kept = leading_markers(values, work)
                read["result"] = {**read["result"], **({"leading": kept} if kept else {})}
            elif chosen is None and what == "result" and read["result"]["tool"] == "density":
                # The labels alone: "All cells" beside them is no cell type, its range hid every other row's.
                chosen = _held_labels(work, source)
            if chosen:
                kwargs["features"] = chosen
            if only:
                kwargs["includeSamples"] = only
            reference = str(p.get("reference") or "").strip()
            if reference:
                if tally and reference not in tally:
                    raise ValueError(f"{reference} is not a group of {by}: choose one of {', '.join(tally)}.")
                kwargs["reference"] = reference
            pair = _sample_field(p, "pair", roles, work, by, replicate)
            if pair:
                if not install_has("tl.compareGroups", "pairBy"):
                    raise ValueError("Paired by needs a newer SCIMAP Pro (tl.compareGroups pairBy).")
                if len(tally) != 2:
                    raise ValueError(f"Paired by compares two groups; {by} has {len(tally)}.")
                kwargs["pairBy"] = pair
                inputs["pair"] = pair
            same = None
            # The image named as the sample changes nothing: the step's confirmation fills it in by itself, and a
            # patient in two groups is one patient whoever chose the unit (the assistant's comparison of 9 patients
            # before and after ran unpaired over 18 images, 2027-01-01).
            if not pair:
                same = _one_group_each(document, work, roles, by, replicate, pair, tally)
            if same:
                # The same patients in both groups: each against themselves, a patient's images of a group together
                # (as two places of the same images are compared, `_in_two_places`).
                pair, replicate = same["unit"], same["unit"]
                kwargs.update(pairBy=pair, replicateBy=f"{pair}::{by}")
                if install_has("tl.compareGroups", "includeSamples"):
                    kwargs["includeSamples"] = [f"{u}::{g}" for u in same["both"] for g in tally]
                inputs["pair"] = pair
                tally = {g: len(same["both"]) for g in tally}
            strata = _sample_field(p, "strata", roles, work, by, replicate)
            if strata:
                if not install_has("tl.compareGroups", "strataBy"):
                    raise ValueError("Within each needs a newer SCIMAP Pro (tl.compareGroups strataBy).")
                if pair and strata == pair:
                    raise ValueError("Within each needs another column than the one the samples are paired by.")
                _strata_check(document, work, by, replicate, strata, list(tally) if only else None)
                kwargs["strataBy"] = strata
                inputs["strata"] = strata
            adjust = _held_equal(p, roles, work, (by, replicate, strata), pair)
            if adjust:
                kwargs["covariates"] = adjust
                inputs.update({f"adjust_{i + 1}": column for i, column in enumerate(adjust)})
            # The refusal is the point: fewer than this per group is a study-size problem (SCIMAP Pro's own
            # check, said explicitly).
            kwargs["minReplicates"] = MIN_SAMPLES
            if not (reference or pair or strata) and tests_pairs(tally):
                # No baseline and three or more groups: which of them differ, beside whether they do.
                kwargs["pairwise"] = True
            if what == "result" and tally and not pair and not adjust:
                # A spatial result holds measured values, so every feature is ranked. Left to choose, SCIMAP Pro reads
                # one with two different values (0 in all images but one) as a yes or no, and its odds ratio would
                # stand among differences in share.
                kwargs["method"] = "mannwhitney" if reference or len(tally) == 2 else "kruskal"
            display = {"what": what, "groups": tally, **read,
                       # The pairing was code's, from the sample details: said with the result.
                       **({"paired_by_code": same["said"]} if same else {}),
                       **({"without": [g for g in every if g not in tally]} if only else {}),
                       **({"adjust": adjust} if adjust else {})}
            left_out = leave_one_out(label, sum(tally.values()),
                                     (len(chosen) if chosen else compared(what, values, inputs, document, work))
                                     * (max(1, len(tally) - 1) if reference else 1))
            if left_out:
                after.append(left_out)
                display["leave_one_out"] = left_out["label"]
        inputs["by"] = by
    elif tool_id == "association":
        kwargs, inputs, display, made = _association(p, roles, work, document, source, label, image, inputs)
        before += made
    elif tool_id == "survival":
        kwargs, inputs, display, made = _survival(p, roles, work, document, source, label, image, inputs)
        before += made
        # The curves view: Kaplan-Meier curves of each feature split at its median, with the log-rank p, under a
        # key of their own beside the Cox fit (SCIMAP Pro fits a share as a number, which draws no curve). Groups
        # of samples are the curves themselves.
        km = display["curves"]
        if km != label:
            after.append({"key": "cl.survivalAnalysis", "label": km,
                          "writes": [f"uns:{km}{part}" for part in ("", "_features", "_curves", "_params")],
                          "kwargs": {**{k: v for k, v in kwargs.items() if k != "covariates"}, "method": "kaplanMeier",
                                     "threshold": "median", "label": km}})
    elif tool_id == "quality":
        before, after, checks = _quality_checks(p, work, document, label, image, xy)
        # The slide effect check (owner, 2026-12-06): are the images dominated by slide-specific effects, so
        # that clustering would sort cells by slide before cell type? One image has nothing to compare.
        slide = slide_call(document, work, label, image, roles)
        if slide:
            after.append(slide)
            checks["slide"] = slide["label"]
        elif len(work.get("images") or []) < 2:
            from plexora.plugins.scimap.server import install

            if install.has_function(SLIDE_CALL):
                checks["slide_skipped"] = "one image"
        from plexora.plugins.scimap.server import install as _install

        # The tissue pieces first (sp.detectSections, positions only): the QC review asks what they are.
        from plexora.plugins.scimap.server import pieces as _pieces

        found, said = _pieces.plan(work, label, xy)
        before = found + list(before)
        checks.update(said)
        qc = f"{label}_qc"
        before.append({"key": "sp.spatialQcMetrics", "label": qc,
                       "kwargs": {"radius": float(p.get("radius", 30)), "graphMethod": "radius",
                                  "label": qc, "imageId": space, **xy}})
        k = STRICTNESS.get(p.get("strict"), 5.0)
        moved = quality_cutoffs(p)
        # Crowded on a column of its own: the main column holds one reason per cell, so a crowded cell that
        # image QC also excluded would read "image QC" there (the QC review counts every flag a cell has).
        crowded = f"{label}_crowded"
        before.append({"key": "sp.filterSpatialOutliers", "label": crowded,
                       "writes": [f"obs:{crowded}", f"uns:{crowded}_params"],
                       "kwargs": {"metrics": qc, "minNeighbors": None, "nDeviations": moved.get("crowded", k), "dropEdge": False,
                                  "removeCells": False, "label": crowded, "imageId": space}})
        kwargs = {"metrics": qc, "nDeviations": moved.get("crowded", k),
                  "dropEdge": bool(p.get("edge")), "removeCells": False, "label": label,
                  "imageId": space}
        if "isolated" in moved:
            kwargs["minNeighbors"] = moved["isolated"]
        checks.update(position={"metrics": qc, "crowded": crowded, "min_neighbors": moved.get("isolated", 1),
                                "mads": moved.get("crowded", k), "default_mads": k,
                                "edge": bool(p.get("edge")),
                                "edge_rule": "outline" if _install.has_param("sp.spatialQcMetrics", "edgeDistance")
                                else "hull"})
        if moved:
            checks["moved"] = moved
        # Each call names the review check it serves: the cell's checklist follows the running one.
        for planned in list(before) + list(after):
            check = quality_check_of(planned, label)
            if check:
                planned["check"] = check
        quality = checks
    elif tool_id in ("region_enrichment", "region_expression"):
        found = columns_for("regions", roles, work)
        if p.get("roi") and p["roi"] not in found:
            raise ValueError(gone(p["roi"], "regions", work))
        roi = p.get("roi") or (_latest(found, document) if found else None)
        if roi is None:
            raise ValueError(f"{tool['name']} needs regions first: add them with Regions.")
        inputs["roi"] = roi
        # BIOLOGIST-R5-12: compare the named regions of a category one by one.
        if p.get("by_name") == "name" and f"{roi}_name" in found:
            roi = f"{roi}_name"
        if tool_id == "region_enrichment":
            kwargs = _roi_enrichment(roi, source, image, p.get("min_cells", 10), label)
        else:
            target = str(p.get("target") or "").strip()
            reference = str(p.get("reference") or "").strip()
            if not target or not reference:
                raise ValueError("Name the ROI to test and the ROI to compare it with.")
            if target == reference:
                raise ValueError("Compare an ROI with a different one.")
            kwargs, made = _pseudobulk(p, roles, work, document, image, roi, target, reference, label, call,
                                       inputs)
            before += made
    elif tool_id == "distance":
        kwargs = {"phenotype": source, "summary": p.get("statistic", "median"), "label": label,
                  "imageId": image, **xy}
        # A7: the label-shuffle expectation, when asked for and the installed
        # SCIMAP Pro has it. Left out at 0, so older steps call as before.
        shuffles = int(p.get("shuffles") or 0)
        if shuffles > 0 and _named(call, "nPerms", "") == "nPerms":
            kwargs["nPerms"] = shuffles
        from plexora.plugins.scimap.server import install
        from plexora.plugins.scimap.server.headlines import DISTANCE_MIN_CELLS

        if float(p.get("reach") or 0) > 0 and install.has_param(call, "within"):
            kwargs["within"] = float(p["reach"])  # in the coordinates' unit, as a radius

        if install.has_param(call, "minCells"):
            # The per-image tables a comparison reads leave out what the plots leave out: three cells in one corner
            # of a slide are far from everything.
            kwargs["minCells"] = DISTANCE_MIN_CELLS
        if kwargs.get("nPerms") and len((work or {}).get("images") or []) >= ACROSS_MIN \
                and install.has_function("tl.summarizeSamples") and install.distance_against_chance_per_image():
            # As Cell-cell interaction's: each pair's log ratio to chance in each replicate, against 0.
            replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
            across = f"{label}_across"
            after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                          "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                          "kwargs": {"values": f"{label}{resultpairs.CHANCE}", "nullValue": 0.0,
                                     "replicateBy": replicate, "label": across, "recompute": True}})
            inputs["replicate"] = replicate
            across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
    elif tool_id == "interaction":
        # 0.1.29 renamed these (`graphMethod`, `nPerms`); the installed
        # release's own names are used.
        kwargs = {"phenotype": source, _named(call, "graphMethod", "method"): p.get("graph", "radius"),
                  "radius": float(p.get("radius", 30)), "knn": int(p.get("knn", 10)),
                  _named(call, "nPerms", "permutation"): int(p.get("permutations", 1000)),
                  "randomState": int(p.get("seed", 0)), "label": label, "imageId": space, **xy}
        areas = tissueshare.asked("interaction", p, kwargs["radius"] if kwargs.get(
            _named(call, "graphMethod", "method")) == "radius" else 0)
        if areas:
            held = _values_of(source, p.get("fixed"), work, "a cell type")
            kwargs.update(areas, **({"fixed": held} if held else {}))
        # A7 / WP17: across images, each pair's per-image log ratio against 0
        # (`tl.summarizeSamples`, the signed-rank test), with the replicate
        # pinned (a patient groups its images). Three images or more.
        # COMPUTATIONAL-R5-03: the replicate every tool starts from (a patient
        # that groups several images), shown in the chip and pinned after the run.
        replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
        if len((work or {}).get("images") or []) >= ACROSS_MIN:
            from plexora.plugins.scimap.server import install

            if install.has_function("tl.summarizeSamples"):
                across = f"{label}_across"
                after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                              "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                              "kwargs": {"values": label, "nullValue": 0.0, "replicateBy": replicate,
                                         "label": across, "recompute": True}})
                if areas:
                    after.append(tissueshare.test_of("interaction", label, replicate))
                inputs["replicate"] = replicate
                across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
    elif tool_id == "neighborhoods":
        kwargs = {"method": "count", "phenotype": source, "graphMethod": p.get("graph", "radius"),
                  "radius": float(p.get("radius", 30)), "knn": int(p.get("knn", 10)),
                  "nDomains": int(p.get("n", 6)), "randomState": int(p.get("seed", 0)),
                  "label": label, "imageId": space, **xy}
        from plexora.plugins.scimap.server import install

        if install.has_function("sp.domainEnrichment"):
            # BIOLOGIST-13, BEGINNER-R5-09 (WP32): each neighborhood against the tissue-wide mix, and the
            # neighborhoods that hold nearly the same mix.
            enriched = f"{label}_enrichment"
            parts = ["", "_shares", "_counts", "_pairs", "_params"]
            enrich = {"domains": label, "phenotype": source, "label": enriched, "recompute": True}
            if install.has_param("sp.domainEnrichment", "imageId"):
                # Each image counted once (owner, 2026-12-04): per-image ratios, "enriched in k of n images",
                # presence per image and suggested names. An older SCIMAP Pro runs the call as before.
                enrich.update(imageId=image, minCells=NICHE_MIN_CELLS)
                parts += ["_images", "_reproducible", "_domains"]
                if len((work or {}).get("images") or []) > 1 and install.has_param("sp.domainEnrichment", "replicateBy"):
                    # Two images of one patient are one patient (owner's rule for every spatial step).
                    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
                    if replicate != image:
                        enrich["replicateBy"] = replicate
                    inputs["replicate"] = replicate
                    across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
            after.append({"key": "sp.domainEnrichment", "label": enriched,
                          "writes": [f"uns:{enriched}{part}" for part in parts], "kwargs": enrich})
    elif tool_id == "proximity":
        # Scored per image (`scoreBy` the image column). A name that is not a label of the column is refused
        # here: SCIMAP Pro drops it without a word, which turns a two-type zone into a one-type one.
        kinds = _values_of(source, p.get("types"), work, "a cell type")
        if len(kinds) < 2:
            raise ValueError(f"Choose two or more cell types of {source}: the zone is where they all meet.")
        kwargs = {"proximity": kinds, "phenotype": source, "scoreBy": image, "graphMethod": "radius",
                  "radius": float(p.get("radius", 20)), "imageId": space, "label": label, **xy}
        if install_has("sp.spatialProximityScore", "fixed"):
            fixed = _values_of(source, p.get("fixed"), work, "a cell type")
            if not set(kinds) - set(fixed):
                raise ValueError("Leave at least one of the chosen cell types free: with all of them held in place "
                                 "there is nothing to compare with chance.")
            # The same comparison at half to twice the radius: an answer that holds at one only is worth knowing.
            kwargs.update({"fixed": fixed} if fixed else {}, radii=[f * kwargs["radius"] for f in RADII_AROUND])
            display = {"overlap": True}
            if len((work or {}).get("images") or []) >= ACROSS_MIN:
                replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
                for part, across in ((resultpairs.BEYOND, f"{label}_across"), ("_radii", f"{label}_radii_across")):
                    after.append({"key": "tl.summarizeSamples", "label": across, "unit": part == resultpairs.BEYOND,
                                  "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                                  "kwargs": {"values": f"{label}{part}", "nullValue": 0.0, "replicateBy": replicate,
                                             "label": across, "recompute": True}})
                inputs["replicate"] = replicate
                across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
            # The cells in the zone, of any type, as `obs[label_zone]` names them.
            after += tissueshare.covered_by(label, f"{label}_zone", {" + ".join(kinds): [*kinds, "other type"]},
                                            document, work, space, xy)
        # The chosen types stay in `kwargs` only: `inputs` holds the columns a step reads, and every reader of
        # it (lineage, the stale-Regions check) takes its values as column names. A list there made the run
        # fail with "unhashable type: 'list'" before it started.
    elif tool_id == "aggregates":
        purity = int(round(float(p.get("purity", 60))))
        if not 1 <= purity <= 100:
            raise ValueError("Purity is a percentage between 1 and 100.")
        kwargs = {"phenotype": source, "purity": purity, "graphMethod": "radius",
                  "radius": float(p.get("radius", 30)), "imageId": space, "label": label, **xy}
        if install_has("sp.spatialAggregate", "fixed"):
            fixed = _values_of(source, p.get("fixed"), work, "a cell type")
            least = int(round(float(p.get("min_patch", 10))))
            if least < 1:
                raise ValueError("The smallest patch is a number of cells, 1 or more.")
            kwargs.update({"fixed": fixed} if fixed else {}, minPatch=least, nPerms=PATCH_LAYOUTS,
                          purities=sorted({min(95, max(5, purity + d)) for d in PURITIES_AROUND} | {purity}),
                          radii=[round(f * kwargs["radius"], 2) for f in PATCH_RADII])
            found = units.scale(document, work)
            scale = 1.0 if found.get("convert") else found.get("microns_per_unit")
            if scale:  # patches per mm² of tissue
                kwargs["micronsPerUnit"] = float(scale)
            display = {"chance": True}
            if len((work or {}).get("images") or []) >= ACROSS_MIN:
                replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
                for part, across in ((resultpairs.CHANCE, f"{label}_across"),
                                     ("_settings", f"{label}_settings_across")):
                    after.append({"key": "tl.summarizeSamples", "label": across, "unit": part == resultpairs.CHANCE,
                                  "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                                  "kwargs": {"values": f"{label}{part}", "nullValue": 0.0, "replicateBy": replicate,
                                             "label": across, "recompute": True}})
                inputs["replicate"] = replicate
                across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
            after += tissueshare.covered_by(label, label, {n: [n] for n in _category_info(work).get(source) or []},
                                            document, work, space, xy)
    elif tool_id == "hotspots":
        kwargs, made, inputs, display = _hotspots(p, work, source, label, space, xy, inputs)
        before += made
        if kwargs.get("overlap") and len((work or {}).get("images") or []) >= ACROSS_MIN:
            from plexora.plugins.scimap.server import install

            if install.has_function("tl.summarizeSamples"):
                # As Cell-cell interaction: how far beyond chance each pair's hotspots meet in each image, against 0,
                # each replicate counted once.
                replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
                across = f"{label}_across"
                after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                              "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                              "kwargs": {"values": f"{label}{resultpairs.BEYOND}", "nullValue": 0.0,
                                         "replicateBy": replicate, "label": across, "recompute": True}})
                inputs["replicate"] = replicate
                across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
        if display.get("together"):
            after += tissueshare.covered_by(label, f"{label}_together", {display["together"]: ["hot"]},
                                            document, work, space, xy)
    elif tool_id == "gradients":
        kwargs, made, display = _gradients(p, work, document, roles, source, label, image, xy, inputs)
        before += made
        # Each marker's trend in each image, against 0 across the patients: a cell's own p says little.
        if len((work or {}).get("images") or []) >= ACROSS_MIN and _has_function("tl.summarizeSamples"):
            replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
            across = f"{label}_across"
            after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                          "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                          "kwargs": {"values": label, "nullValue": 0.0, "replicateBy": replicate,
                                     "label": across, "recompute": True}})
            inputs["replicate"] = replicate
            across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
    elif tool_id == "boundary":
        kwargs = _boundary(p, work, document, roles, source, label, space, xy, inputs)
        from plexora.plugins.scimap.server import install

        if (kwargs.get("focus") and kwargs.get("phenotype") and install.has_function("tl.summarizeSamples")
                and len((work or {}).get("images") or []) >= ACROSS_MIN):
            # Each cell type's per-image score at the edge against 0, each patient counted once.
            replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
            across = f"{label}_across"
            after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                          "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                          "kwargs": {"values": f"{label}{resultpairs.EDGE}", "nullValue": 0.0,
                                     "replicateBy": replicate, "label": across, "recompute": True}})
            if kwargs.get("stretch"):
                after.append(tissueshare.test_of("boundary", label, replicate))
            inputs["replicate"] = replicate
            across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
    elif tool_id == "mixed_model":
        kwargs, display = _mixed_model(p, roles, work, document, source, label, image, inputs)
    elif tool_id == "fold_change":
        kwargs, display = _fold_change(p, roles, work, document, source, label, image, inputs)
    elif tool_id == "polarization":
        kwargs, made, display, call = _polarization(p, document, work, source, label, image, space, xy)
        before += made
        if display.get("roi"):
            # The ROI column it split by, as a column it reads (lineage, the stale-Regions check).
            inputs["roi"] = display["roi"]
        # As Cell-cell interaction: across images, each pair's per-image mean score against 0
        # (`tl.summarizeSamples`, signed-rank), each replicate counted once, for the heatmap's Significant
        # only. Three images or more; not with ROIs, whose regions the test would pool into one pair.
        if (call == "sp.spatialPolarization" and not display.get("roi")
                and len((work or {}).get("images") or []) >= ACROSS_MIN):
            from plexora.plugins.scimap.server import install

            if install.has_function("tl.summarizeSamples"):
                replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
                across = f"{label}_across"
                after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                              "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                              "kwargs": {"values": label, "nullValue": 0.0, "replicateBy": replicate,
                                         "label": across, "recompute": True}})
                inputs["replicate"] = replicate
                across_n = {"replicate": replicate, "n": replicate_count(document, work, replicate)}
    elif tool_id == "normalize":
        source_layer = p.get("counts") or ("raw" if "raw" in (work.get("layers") or []) else "X")
        # How many counts each cell held, before they are scaled: what "Counts per cell" draws, and what PCA &
        # neighbors is held against. Reused when Check quality measured the same counts.
        before = [{"key": "pp.qcMetrics", "label": None,
                   "writes": [f"obs:{TRANSCRIPTS}", "obs:n_genes_by_counts", f"uns:{COUNTS_QC}"],
                   "kwargs": {"layer": None if source_layer == "X" else source_layer, "imageId": image,
                              "label": COUNTS_QC, "qcVars": {}, "percentTop": []}},
                  {"key": "pp.normalizeTotal", "label": None, "writes": [f"layers:{NORMALIZED_LAYER}", "uns:normalizeTotal"],
                   "kwargs": {**_recipe(said, "pp.normalizeTotal"), "targetSum": float(p.get("target", 10000)),
                              "layer": None if source_layer == "X" else source_layer,
                              "targetLayer": NORMALIZED_LAYER, "recompute": True}}]
        # 0.1.29 folded log1p into pp.transform; 0.1.28 has pp.log1p.
        from plexora.plugins.scimap.server import install

        if install.has_function("pp.transform"):
            call = "pp.transform"
            kwargs = {"method": "log1p", "layer": NORMALIZED_LAYER, "targetLayer": LOG_LAYER, "recompute": True}
        else:
            call = "pp.log1p"
            kwargs = {"layer": NORMALIZED_LAYER, "targetLayer": LOG_LAYER, "recompute": True}
        label = LOG_LAYER
        inputs = {"layer": source_layer}
    elif tool_id == "pca" and not _rna(work):
        # Imaging: no variable-feature step (it is for counts, and on raw
        # intensities its expm1 overflows). The logged values, scaled per
        # marker, reduced on the chosen markers.
        matrix, made = matrix_for(work, p.get("layer"), takes_log=False)
        before += made
        layer = matrix["layer"]
        if p.get("scale", True):
            before.append({"key": "pp.scale", "label": None, "writes": [f"layers:{SCALED_LAYER}"],
                           "kwargs": {"layer": layer, "targetLayer": SCALED_LAYER, "maxValue": 10.0}})
            layer = SCALED_LAYER
        markers = _markers(p.get("markers"), work)
        n_markers = len(markers) if markers is not None else len(work.get("markers") or [])
        _two_features("PCA & neighbors", n_markers, work)
        # QA-R5-13: never more components than features minus one.
        n_comps = max(1, min(int(p.get("components", 30)), n_markers - 1))
        # SCIMAP Pro's ledger decides whether scaling, PCA and the graph run again: their settings and what
        # they read are fingerprinted, so an unchanged rerun reuses them (2026-12-22: every run redid all
        # three). PCA is still forced on a large or unknown cell count: above 1,000,000 cells a ledger match
        # with Batch correction's uncorrected PCA is kept as a pointer, and nothing writes obsm["X_pca"].
        try:
            n_cells = int(work.get("n_cells"))
        except (TypeError, ValueError):
            n_cells = None
        pca = {"layer": layer, "nComps": n_comps, "useHighlyVariable": False,
               "randomState": int(p.get("seed", 0))}
        if n_cells is None or n_cells > PCA_REUSE_CELLS:
            pca["recompute"] = True
        if markers is not None:
            pca["subsetMarkers"] = markers
        before.append({"key": "pp.pca", "label": None, "kwargs": pca})
        kwargs = {"nNeighbors": int(p.get("neighbors", 15)), "randomState": int(p.get("seed", 0))}
        label = None
    elif tool_id == "pca":
        layer = expression_layer(work)["layer"]
        variable = bool(p.get("variable", True))
        n_features = len(work.get("markers") or [])
        _two_features("PCA & neighbors", n_features, work)
        if variable:
            before.append({"key": "pp.highlyVariableGenes", "label": None,
                           "kwargs": {**_recipe(said, "pp.highlyVariableGenes"), "layer": layer}})
        from plexora.plugins.scimap.server import install

        # Whether a component still follows how much was read of a cell, which Normalize is there to take out.
        depth = {"covariate": TRANSCRIPTS} if install.supports("pca_covariate") and any(
            c.get("name") == TRANSCRIPTS for c in work.get("columns") or ()) else {}
        before.append({"key": "pp.pca", "label": None,
                       "kwargs": {**_recipe(said, "pp.pca"), "layer": layer, **depth,
                                  # QA-R5-13: never more components than features minus one.
                                  "nComps": max(1, min(int(p.get("components", 30)), n_features - 1)),
                                  "useHighlyVariable": variable, "randomState": int(p.get("seed", 0))}})
        kwargs = {**_recipe(said, "pp.neighbors"), "nNeighbors": int(p.get("neighbors", 15)),
                  "randomState": int(p.get("seed", 0))}
        label = None
    elif tool_id == "batch":
        kwargs, before, after, inputs, display = _batch(p, roles, work, document, label, image, said)
    elif tool_id == "svg":
        genes = _markers(p.get("markers"), work)
        matrix, made = matrix_for(work, takes_log=False)
        before += made
        kwargs = {**_recipe(said, "sp.spatiallyVariableFeatures"),
                  "method": p.get("method", "moran"), "layer": matrix["layer"],
                  "graphMethod": p.get("graph", "knn"), "knn": int(p.get("knn", 6)),
                  "radius": float(p.get("radius", 30)), "genes": genes, "label": label,
                  "imageId": space, **xy}
        if p.get("within"):
            # BIOLOGIST-14 (WP32): within each cell type, on the labels chosen, else the ones this
            # notebook's spatial steps read, pinned and named in the chip.
            if _named(call, "groupBy", "") != "groupBy":
                raise ValueError("Within each cell type needs a newer SCIMAP Pro (sp.spatiallyVariableFeatures "
                                 "groupBy=).")
            plain = [c for c in columns_for("labels", roles) if roles.get(c) != "regions"]
            if not plain:
                raise ValueError("Within each cell type needs cell labels: run Cell types or Name groups first.")
            chosen = p.get("labels")
            if chosen and chosen not in plain:
                raise ValueError(gone(chosen, "labels", work))
            kwargs["groupBy"] = chosen or spatial_labels(document, plain, roles)
            inputs["labels"] = kwargs["groupBy"]
        across_n = _svg_across(p, roles, work, document, kwargs, before, after, inputs) or across_n
    elif tool_id in ("composition", "expression"):
        kwargs = {"groupBy": source, "imageId": image}
        # A summary makes nothing (below); a folded SCIMAP Pro call names its table.
        folded = None
        if tool_id == "composition":
            # Split by: the image (today's step, nothing stored), or another column, whose values stand where
            # the images stand. ROIs, neighborhoods and aggregates also run sp.roiEnrichment (owner, 2026-12-05).
            split = str(p.get("split_by") or "").strip()
            if split == image:
                split = ""
            if split:
                if split not in columns_for("splits", roles, work):
                    raise ValueError(gone(split, "splits", work))
                if split == source:
                    raise ValueError("Split by a column other than the cell labels.")
                inputs["split"] = split
                display["split_noun"] = split_noun(split, roles)
                from plexora.plugins.scimap.server import install

                # A column the data came with is only counted until one of its values is chosen to compare with.
                if install.has_function("sp.roiEnrichment") and split in columns_for("parts", roles, work) \
                        and (roles.get(split) != "labels" or p.get("against") not in (None, "", [])):
                    call = "sp.roiEnrichment"
                    folded = _unique("roiEnrichment", taken)
            # The confirmed condition column orders and labels the images; never a QC column or a column the
            # sample table does not hold (PRINCIPLES-08, BIOLOGIST-R5-11).
            # A step made for a comparison stands its images by that comparison's column (`by`, set with the call),
            # or by none where the images cannot be grouped by it: never by another column (2027-01-01).
            _c, _t, groupings = _tallies(document, work, roles)
            asked = str(p.get("by") or "").strip()
            grouping = None if split else (asked if asked in groupings else None) if asked \
                else compare_prefill(document, work, roles)["by"]
            if grouping:
                inputs["by"] = grouping
                named = _name_column(document, work, roles, grouping)
                if named:
                    inputs["name_by"] = named
            # Cells per mm² from the tissue area (BIOLOGIST-10), when every image has a scale (D12). Never asked
            # of cells without positions: there is no tissue area to measure.
            from plexora.plugins.scimap.server import install, pieces

            placed = not pieces.no_positions(work)
            found = units.scale(document, work) if placed else {}
            microns = found.get("convert") or found.get("microns_per_unit")
            if not placed:
                display.pop("density_ask", None)
            elif microns and not install.supports("cell_density"):
                display.update({"density_ask": install.why_not("cell_density")})
            else:
                from plexora.plugins.scimap.server import tissuearea

                display.update({"density": {"microns": microns, "bin": float(p.get("bin", 50)),
                                            **({"tissue": whole} if (whole := tissuearea.around(document, work)) else {})}} if microns else
                               {"density_ask": found.get("refuse") or (
                                   "Cells per mm² needs the pixel size"
                                   + (f" of {', '.join(found['ask'][:3])}" if found.get("ask") else "")
                                   # Three named of twelve read as if only those three lacked it.
                                   + (f" and {len(found['ask']) - 3} more" if len(found.get("ask") or ()) > 3
                                      else "")
                                   + ": set it in Prepare.")})
            # The columns the images may be grouped by: the sample table's groupings, the condition first
            # (PRINCIPLES-08). Never a QC column, never a column such as "batch" the sample table does not hold.
            display["splits"] = ([grouping] if grouping else []) + [g for g in groupings if g != grouping]
            if folded:
                # Cells per mm² stays per image; the enrichment is SCIMAP Pro's table under its own name.
                from plexora.plugins.scimap.server.results import BELOW_PURITY

                kwargs = _roi_enrichment(split, source, image, p.get("min_cells", 10), folded,
                                         [v for v in _category_info(work).get(split, ()) if v == BELOW_PURITY])
                kwargs.update(_against(p, split, source, work, display, xy))
                across_n = _split_across(p, roles, work, document, split, folded, after, inputs) or across_n
        if tool_id == "expression":
            markers = _markers(p.get("markers"), work)
            if markers is not None:
                kwargs["markers"] = markers
            # Grouped by ROIs, neighborhoods or aggregates, two of its values may be compared (owner,
            # 2026-12-05): Expression between ROIs' call, each sample counted once. Hidden otherwise.
            pair = None
            sides = [v for name in ("target", "reference") for v in (p.get(name) if isinstance(p.get(name), (list, tuple)) else [p.get(name)])]
            if source in columns_for("areas", roles, work) or (source in columns_for("parts", roles, work)
                                                               and {str(v) for v in sides} & set(_category_info(work).get(source) or ())):
                pair = _compare_values(p, source, work)    # on cell labels the fields are hidden: left from another column, not read
            if pair:
                call = "sp.roiPseudobulkDE"
                folded = _unique("roiPseudobulkDE", taken)
                kwargs, made = _pseudobulk(p, roles, work, document, image, source, pair[0], pair[1], folded,
                                           call, inputs)
                before += made
                if markers is not None:
                    display["markers"] = markers
        # A summary makes nothing: its label is None, so producer() and
        # dependents() never name it as the maker of the column it reads
        # (ARCHITECTURE-R5-08, QA-STATE-10). A folded call's label names its table, never a column.
        label = folded
    # None is meaningful for fitSample ("every cell"), layer (X), likely (the plain name) and useRep
    # ("embed the matrix itself"), and nowhere else.
    kwargs = {k: v for k, v in kwargs.items() if v is not None or k in ("fitSample", "layer", "useRep", "likely")}
    # The Advanced box: checked against each function's signature, refused
    # whole if any line is wrong, and passed exactly as written.
    from plexora.plugins.scimap.server import advanced as _advanced

    extra = _advanced.for_step(tool_id, p.get("advanced"), kwargs)
    if call and extra.get(call):
        kwargs.update(extra[call])
    if scaled:
        # Each image's positions in µm first, then the step reads them (WP29).
        before = [scaled] + list(before)
    return {"key": call, "kwargs": kwargs, "label": label, "inputs": inputs, "before": before,
            **({"after": after} if after else {}),
            # The setting name an automatic label was made from (`auto_label`); the run records it on the step.
            **({"named": named} if named and label else {}),
            # What Check quality's other checks found to read (and the QC
            # revision, which makes a rerun after the QC changed a new run).
            **({"checks": quality, "check": "position"} if quality is not None else {}),
            **({"gates": gates_revision} if gates_revision else {}),
            **({"gate_thresholds": gate_thresholds, "gate_logged": gate_logged} if gate_thresholds is not None else {}),
            **({"gated_key": gated_key} if gated_key else {}),
            # The gates pp.rescale fitted by GMM, not the person's: {read: {marker: [image]}, unread: {...}}.
            **({"gmm_gates": gmm_gates} if gmm_gates and (gmm_gates["read"] or gmm_gates["unread"]) else {}),
            # Marker names a rule wrote otherwise than the panel ("Ki-67 as KI67"), said on the step (QA-R5-02).
            **({"read_as": read_as} if read_as else {}),
            # The graph Clustering partitioned or built: where from, k, features, layer (QA-R5-03, POWER-USER-R5-04).
            **({"graph": cluster_graph} if cluster_graph else {}),
            # The cross-image test's replicate and how many there are, for the chip (COMPUTATIONAL-R5-03).
            **({"across": across_n} if across_n else {}),
            "extra": extra.get(call) or {} if call else {},
            "advanced": {k: v for k, v in extra.items() if k != call},
            # The colour a UMAP is drawn in is settled when it runs, so a label
            # column made later does not repaint it by itself.
            "display": ({"color": p.get("color") if p.get("color") in roles
                         else default_choice("labels", columns_for("labels", roles), roles, document)} if tool_id == "umap" else
                        # INTERPRETATION-R5-01: which kinds the headline may name.
                        {"headline_floor": {"cells": float(p.get("min_cells", 50)),
                                            "share": float(p.get("min_share", 0.5))}}
                        if tool_id in ("interaction", "distance") else display)}


#: The layer Cell types from gates rescales: a copy of the raw values, so the
#: matrix (X) the other steps read is left as it is.
GATED_LAYER = "gated"


def frame(columns, rows) -> dict:
    """A table argument, kept as plain JSON with the run; the adapter hands
    SCIMAP Pro a DataFrame and the export writes one."""
    return {"__frame__": {"columns": list(columns), "rows": [list(r) for r in rows]}}


def marker_list(markers, shown=4) -> str:
    """"CD20, CD68 and 2 more"."""
    markers = list(markers)
    if len(markers) <= shown:
        return markers[0] if len(markers) == 1 else ", ".join(markers[:-1]) + " and " + markers[-1]
    return ", ".join(markers[:shown]) + f" and {len(markers) - shown} more"


def ungated_refusal(found, n_images) -> str:
    """The Automatic route's refusal of markers it reads with no gate (`gates.fitted`'s `read`)."""
    some = sorted(m for m, images in found.items() if len(images) < n_images)
    n = len(found)
    where = f" ({marker_list(some, 3)} in some images only)" if some and n_images > 1 else ""
    return (f"{n} marker{'' if n == 1 else 's'} Automatic reads {'has' if n == 1 else 'have'} no gate: "
            f"{marker_list(sorted(found))}{where}. Set {'it' if n == 1 else 'them'} in Gating, "
            "or choose Use GMM gates.")


def clean_rules(rules, work, names=None) -> list:
    """`[{parent, name, pos, neg}]`: named rows whose markers are in the panel,
    each parent defined above it (or `all`). Every marker a rule names is read
    as a panel channel ("Ki-67" as KI67, phenostep.Names), and a rule naming a
    marker the panel does not give is refused, never run on fewer markers than
    written (QA-R5-02)."""
    from plexora.plugins.scimap.server import phenostep

    names = names or phenostep.Names(work)
    out, seen, refused = [], set(), []
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        name = str(rule.get("name") or "").strip()[:80]
        said = []
        pos = phenostep._markers(rule.get("pos"), names, said)
        neg = [m for m in phenostep._markers(rule.get("neg"), names, said) if m not in pos]
        if said and name:
            refused.append((name, said))
            seen.add(name)
            continue
        if not name or not (pos or neg):
            continue
        parent = str(rule.get("parent") or "all").strip() or "all"
        if parent != "all" and parent not in seen:
            raise ValueError(f"{name} sits inside {parent}, which is not defined above it.")
        seen.add(name)
        out.append({"parent": parent, "name": name, "pos": pos, "neg": neg})
    phenostep._refuse(refused)
    return out


def rules_frame(rules, markers) -> dict:
    """The rules as SCIMAP Pro's gating workflow: parent, cell type, then one
    column per marker holding pos / neg (allpos / allneg for several)."""
    rows = []
    for rule in rules:
        word_pos = "allpos" if len(rule["pos"]) > 1 else "pos"
        word_neg = "allneg" if len(rule["neg"]) > 1 else "neg"
        rows.append([rule["parent"], rule["name"]] + [
            word_pos if m in rule["pos"] else word_neg if m in rule["neg"] else "" for m in markers])
    return frame(["parent", "celltype", *markers], rows)


def _named(key, *names):
    """The first of `names` the installed SCIMAP Pro's `key` takes."""
    from plexora.plugins.scimap.server import advanced

    known, _extra = advanced.signature(key)
    return next((n for n in names if n in known), names[-1])


def default_choice(role, choices, roles, document, exclude=(), tool=None, cell_id=None):
    """The column a field reads when none is chosen: the latest made, and for
    Find markers and Name groups the latest clusters before any neighborhoods.
    A new Name groups step (`tool`, `cell_id`) opens on the first grouping no
    other Name groups step names yet: the clusters, then the neighborhoods
    (the guided analysis names the neighborhoods after finding them).

    Cell labels default to the cell labels and clusters, never to
    neighborhoods or regions while those exist (BIOLOGIST-18); both stay
    selectable. `exclude` is the step's own output, never its input
    (PRINCIPLES-02)."""
    choices = [c for c in choices or () if c not in set(exclude or ())]
    if not choices:
        return None
    if role in ("splits", "batches"):
        return choices[0]  # the image: today's Cell composition, Batch correction's default batch
    if role in ("labels", "labels_states"):
        plain = [c for c in choices if roles.get(c) not in ("regions", "neighborhoods", "states", "aggregates")]
        plain = [c for c in plain if roles.get(c) not in ("traits", "custom")]
        choices = plain or [c for c in choices if roles.get(c) not in ("regions", "traits", "custom")] or choices
        made = {((c.get("run") or {}).get("effective") or {}).get("label") for c in document.get("cells") or []}
        if not made & set(choices):
            # Nothing named here yet: of the file's own columns, one named for cell types before a condition or a site.
            choices = [c for c in choices if _TYPES_NAMED.search(str(c))] or choices
        if tool in NAMED_FIRST:
            # Where cells sit reads as "CD8 T cells near tumor", not "7 near 1": numbered clusters only where the
            # data has no names, or once Name groups named them.
            choices = [c for c in choices if roles.get(c) != "clusters"
                       and (c in made or _TYPES_NAMED.search(str(c)))] or choices
    if role == "clusters_first" and tool == "name_groups":
        named = set()
        for other in document.get("cells") or []:
            if other.get("tool") != "name_groups" or other.get("id") == cell_id:
                continue
            read = ran_on(other).get("source") or (other.get("params") or {}).get("source")
            if read:
                named.add(read)
        for kind in ("clusters", "neighborhoods"):
            fresh = [c for c in choices if roles.get(c) == kind and c not in named]
            if fresh:
                return _latest(fresh, document)
    if role == "clusters_first":
        for kind in ("clusters", "neighborhoods"):
            own = [c for c in choices if roles.get(c) == kind]
            if own:
                return _latest(own, document)
    if role == "areas":
        # Never another Boundaries step's interface / interior column by default: the edges of an edge.
        edges = {((c.get("run") or {}).get("effective") or {}).get("label") for c in document.get("cells") or []
                 if c.get("tool") == "boundary"}
        choices = [c for c in choices if c not in edges] or choices
        # Regions drawn or found across the tissue before cell aggregates, which are many and small.
        choices = [c for c in choices if roles.get(c) != "aggregates"] or choices
    return _latest(choices, document)


#: Steps that open on named cell types before numbered clusters.
NAMED_FIRST = frozenset({"distance", "interaction", "neighborhoods", "proximity", "aggregates", "hotspots", "boundary",
                         "gradients"})
#: Steps that read cell labels with positions: the labels a region comparison defaults to.
SPATIAL_READERS = ("distance", "interaction", "neighborhoods", "region_enrichment", "proximity", "aggregates")


def spatial_labels(document, choices, roles):
    """The labels this notebook's spatial steps read (the latest such run's), else the ones any step reads
    (DEFENDER-R2-01). Never a place a script marked: "tumor cells near T cells against the others" was tested within
    a quality column's pieces, one an image (2026-12-30)."""
    read = [((c.get("run") or {}).get("effective") or {}).get("inputs", {}).get("source")
            for c in document.get("cells") or []
            if c.get("tool") in SPATIAL_READERS and (c.get("run") or {}).get("status") == "done"]
    read = [r for r in read if r in choices and roles.get(r) != "custom"]
    return read[-1] if read else default_choice("labels", choices, roles, document)


def counts_layer(work):
    """The matrix holding raw counts, for a pseudobulk sum: the raw layer, else
    X when it is not logged (COMPUTATIONAL-07). Never the log layer."""
    kinds = dict((work or {}).get("matrix") or {})
    layers = (work or {}).get("layers") or (["raw", "X"] if (work or {}).get("raw", True) else ["X"])
    if kinds.get("raw") == "counts" or ("raw" in layers and kinds.get("raw") in (None, "counts")):
        return "raw"
    if kinds.get("X") == "counts" or (not kinds.get("X") and not (work or {}).get("x_logged")):
        return None
    raise ValueError("Expression between ROIs sums raw counts, and this data holds none (only logged values).")


def _latest(choices, document):
    """The most recently produced of `choices`, else the first. What a supporting step made (the assistant's `check`
    steps, folded away on the page) is read only where nothing else is there."""
    produced, supporting = [], []
    for cell in document.get("cells") or []:
        label = ((cell.get("run") or {}).get("effective") or {}).get("label")
        into = supporting if (cell.get("by") or {}).get("role") == "check" else produced
        if label in choices:
            into.append(label)
        if label and f"{label}{resultpairs.EDGE}" in choices:
            into.append(f"{label}{resultpairs.EDGE}")
    return produced[-1] if produced else next((c for c in choices if c not in supporting), choices[0])


# -- pinned inputs (proposal A5, RC-5) --------------------------------------------


def gone(column, role=None, work=None) -> str:
    """Why a step whose chosen column left the data, or is there and holds something else, cannot run (QA-DATA-11)."""
    words = ROLE_WORDS.get(role, "another column") if role else "another column"
    if work and any(c["name"] == column for c in work.get("columns") or ()):
        return f"{column} is in the data but does not hold {words}. Choose {words} in the step's settings."
    return (f"{column} is no longer in the data. Choose {words} in the step's settings, "
            "or run the step that makes it again.")


def _svg_across(p, roles, work, document, kwargs, before, after, inputs):
    """Spatially variable genes over a cohort: the plain ranking beside a run within the cell types, and the test
    across patients of how far each gene stands past the control probes (past random placement where the data has
    none), each patient counted once. Nothing with a SCIMAP Pro that cannot draw them."""
    from plexora.plugins.scimap.server import install

    if not install.variable_across():
        return None
    label = kwargs["label"]
    if kwargs.get("groupBy"):
        # What the cell types explain is read off the same genes without taking them out.
        plain = f"{label}{SVG_PLAIN}"
        before.append({"key": "sp.spatiallyVariableFeatures", "label": plain, "unit": True,
                       "writes": [f"uns:{plain}{part}" for part in ("", "_samples", "_params", "_controls",
                                                                    "_margin_samples", "_scores")],
                       "kwargs": {**{k: v for k, v in kwargs.items() if k != "groupBy"}, "label": plain}})
        inputs["against"] = plain
    if len((work or {}).get("images") or []) < ACROSS_MIN:
        return None
    # Probes still among the genes are scored only when every gene is.
    probes = bool((work.get("controls") or {}).get("n") or (controls_in_matrix(work) and not kwargs.get("genes")))
    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
    across = f"{label}_across"
    after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                  "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                  "kwargs": {"values": f"{label}_margin" if probes else label,
                             "nullValue": 0.0 if probes or kwargs.get("method") != "geary" else 1.0,
                             "replicateBy": replicate, "label": across, "recompute": True}})
    inputs["replicate"] = replicate
    return {"replicate": replicate, "n": replicate_count(document, work, replicate)}


#: The suffix of the ranking a run within the cell types keeps beside it: every cell as it is.
SVG_PLAIN = "_all"


def _markers_across(p, roles, work, document, kwargs, after, inputs):
    """Find markers over a cohort: each group against the rest inside every image, then whether each feature is
    higher in the group across the patients, each counted once. The ranking over all cells is the same one. Nothing
    under 3 images, or with a SCIMAP Pro that cannot do it."""
    from plexora.plugins.scimap.server import install

    if len((work or {}).get("images") or []) < ACROSS_MIN or not install.markers_across():
        return None
    kwargs["imageId"] = work.get("image_column") or "imageid"
    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
    across = f"{kwargs['label']}_across"
    # Optional: the ranking stands when no group has cells enough in any image to be compared inside it.
    after.append({"key": "tl.summarizeSamples", "label": across, "unit": True, "optional": True,
                  "skip_note": "Not tested across samples",
                  "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                  "kwargs": {"values": kwargs["label"], "nullValue": 0.5, "replicateBy": replicate, "label": across,
                             "recompute": True}})
    inputs["replicate"] = replicate
    return {"replicate": replicate, "n": replicate_count(document, work, replicate)}


def _replicate(p, roles, work, image):
    chosen = p.get("replicate")
    if chosen and chosen not in columns_for("replicates", roles, work):
        raise ValueError(gone(chosen, "replicates", work))
    return chosen or image


def _roi_enrichment(roi, source, image, min_cells, label, outside=()) -> dict:
    """`sp.roiEnrichment`'s arguments: each value of `roi` against its whole image, image by image, for
    the kinds of `source`. Cell types by ROI's call, and Cell composition's split by ROIs, neighborhoods or
    aggregates. `outside`: more values that are no place of their own, such as the cells in no patch."""
    return {"roi": roi, "feature": source, "imageId": image, "perImage": True,
            "exclude": ["Outside", "No regions", *outside], "minCells": int(min_cells or 10), "label": label}


#: Cell composition's split is tested across patients up to this many values: a column naming each region of its own
#: image ("P01 tumor core 3") holds one value per image, and no two images to test.
SPLIT_TESTED = 40


def _against(p, split, source, work, display, xy) -> dict:
    """What Cell composition's split sets each value against: another value of the same image (`reference`), the kinds
    left out of the count, and shares or cells per mm². Nothing with a SCIMAP Pro that compares with the whole image
    only."""
    from plexora.plugins.scimap.server import install

    if not install.has_param("sp.roiEnrichment", "reference"):
        return {}
    out = {}
    if p.get("against") not in (None, "", []):
        out["reference"] = _one_value(p["against"], split, work, "a value")
    omit = _values_of(source, p.get("leave_out"), work, "a value")
    if omit:
        out["omit"] = omit
    if p.get("measure") == "density":
        if "reference" not in out:
            raise ValueError("Per mm² compares one value with another: choose Compare with.")
        microns = (display.get("density") or {}).get("microns")
        if not microns:
            raise ValueError(display.get("density_ask") or "Cells per mm² needs the pixel size: set it in Prepare.")
        if display["density"].get("tissue"):
            raise ValueError("Per mm² of each part counts its tissue by all the cells there, and this data holds only some of "
                             "them: run it on the data they were taken from.")
        out.update(measure="density", micronsPerUnit=microns, binSize=float(display["density"].get("bin") or 50),
                   **xy)
    return out


def _split_across(p, roles, work, document, split, label, after, inputs):
    """Cell composition's split tested across the images: each kind's log ratio in each value against 0, each patient
    counted once. None with too few images, or a split that names each image's own regions."""
    if len((work or {}).get("images") or []) < ACROSS_MIN or not _has_function("tl.summarizeSamples") \
            or len(_category_info(work).get(split) or ()) > SPLIT_TESTED:
        return None
    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
    across = f"{label}_across"
    after.append({"key": "tl.summarizeSamples", "label": across, "unit": True,
                  "writes": [f"uns:{across}", f"uns:{across}_samples", f"uns:{across}_params"],
                  "kwargs": {"values": label, "nullValue": 0.0, "replicateBy": replicate, "label": across,
                             "recompute": True}})
    inputs["replicate"] = replicate
    return {"replicate": replicate, "n": replicate_count(document, work, replicate)}


def _pseudobulk(p, roles, work, document, image, roi, target, reference, label, call, inputs):
    """`sp.roiPseudobulkDE`'s arguments and the calls before it: `target` against `reference` in `roi`, each
    replicate counted once. Expression between ROIs' call, and Marker expression's comparison of two values.
    Sets `inputs["labels"]` when the test runs within each cell type."""
    before = []
    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
    kwargs = {"roiColumn": roi, "target": target, "reference": reference, "replicateBy": replicate, "label": label,
              # The house minimum: a marker or cell type with fewer is left out of the test. With fewer in all, the
              # arithmetic floor, so the table can describe; its p is never shown (`headlines.region_expression`).
              "minReplicates": MIN_SAMPLES if replicate_count(document, work, replicate) >= MIN_SAMPLES else 2}
    # COMPUTATIONAL-07: a pseudobulk sums counts (spatial RNA); imaging compares the mean log
    # intensity of each region. Paired by image: each image's target against its own reference.
    if _named(call, "aggregate", "") == "aggregate":
        if _rna(work):
            kwargs.update(layer=counts_layer(work), aggregate="sum")
        else:
            matrix, made = matrix_for(work, takes_log=False)
            before += made
            kwargs.update(matrix, aggregate="mean")
    else:
        matrix, made = matrix_for(work, takes_log=False)
        before += made
        kwargs.update(matrix)
    if _named(call, "pairBy", "") == "pairBy":
        kwargs["pairBy"] = image
    plain = [c for c in columns_for("labels", roles) if roles.get(c) != "regions" and c != roi]
    if p.get("by_type", True) and plain:
        # Collapsed per region and cell type: the test runs within each type, on the labels
        # chosen, else the ones this notebook's spatial steps read (DEFENDER-R2-01).
        chosen = p.get("labels")
        if chosen and chosen not in plain:
            raise ValueError(gone(chosen, "labels", work))
        kwargs["cellType"] = chosen or spatial_labels(document, plain, roles)
        inputs["labels"] = kwargs["cellType"]
    return kwargs, before


def _one_value(value, column, work, word):
    """One value of `column` for a side of a comparison: refused when several are given or it is not one of the
    column's values."""
    if isinstance(value, (list, tuple)):
        if len(value) != 1:
            raise ValueError(f"Choose one value of {column} on each side.")
        value = value[0]
    picked = _values_of(column, [value], work, word)
    return picked[0] if picked else ""


def _compare_values(p, source, work):
    """Marker expression's two values (`target`, `reference`) of a region-like Group by column, or None when
    no comparison is asked. Refused when only one is named, or both are the same."""
    target, reference = p.get("target"), p.get("reference")
    if target in (None, "", []) and reference in (None, "", []):
        return None
    if target in (None, "", []) or reference in (None, "", []):
        raise ValueError(f"Choose two values of {source} to compare, one on each side.")
    target = _one_value(target, source, work, "a value")
    reference = _one_value(reference, source, work, "a value")
    if not target or not reference:
        raise ValueError(f"Choose two values of {source} to compare, one on each side.")
    if target == reference:
        raise ValueError(f"Compare {target} with another value of {source}.")
    return target, reference


def own_outputs(cell) -> set:
    """The columns a step's own runs wrote: never offered as its input. A
    step whose label names a table or a view (Cell composition's is the
    column it summarizes) writes no column."""
    out = set()
    if TOOLS.get((cell or {}).get("tool"), {}).get("produces") not in COLUMN_PRODUCTS:
        return out
    run = (cell or {}).get("run") or {}
    for each in (run, run.get("previous") or {}):
        label = (each.get("effective") or {}).get("label")
        if label:
            out.add(label)
        if (cell or {}).get("tool") == "python":
            out |= {s[4:] for s in (each.get("effective") or {}).get("writes_columns") or () if s.startswith("obs:")}
    # The columns its earlier settings wrote, still in the file beside the current one.
    out |= set(((cell or {}).get("names") or {}).values())
    return out


def ran_on(cell) -> dict:
    """`{field: column}` the step's shown run read, for each pinned field."""
    run = (cell or {}).get("run") or {}
    if run.get("status") != "done" and (run.get("previous") or {}).get("status") == "done":
        run = run["previous"]
    eff = run.get("effective") or {}
    if not eff:
        return {}
    fields = {f["name"] for f in TOOLS.get((cell or {}).get("tool"), {}).get("fields") or ()
              if f["kind"] in PINNED_KINDS and not f.get("display")}
    out = {}
    for name in PINNED_FIELDS:
        value = _pinned_value(eff, name)
        if name in fields and value:
            out[name] = value
    return out


def _pinned_value(eff, name):
    """The column a run read for a pinned field. A replicate given to a call
    after the main one (Cell-cell interaction's cross-image test) is the
    run's `inputs.replicate` (COMPUTATIONAL-R5-03)."""
    where, key = PINNED_FIELDS[name]
    value = ((eff or {}).get(where) or {}).get(key)
    if not value and name == "replicate":
        value = ((eff or {}).get("inputs") or {}).get("replicate")
    return value


def pins(tool_id, params, effective) -> dict:
    """`{field: column}` resolved by this run for each column field the
    settings left empty: stored in the settings and marked default, so a
    later column never moves the step (PRINCIPLES-02)."""
    fields = {f["name"] for f in TOOLS.get(tool_id, {}).get("fields") or ()
              if f["kind"] in PINNED_KINDS and not f.get("display")}
    out = {}
    for name in PINNED_FIELDS:
        if name not in fields or (params or {}).get(name) not in (None, ""):
            continue
        value = _pinned_value(effective, name)
        if not value and name == "use" and effective:
            # Clustering and UMAP on the marker values: pinned to them, so a Batch correction made later
            # never moves a step that already ran.
            value = MARKER_VALUES
        if value:
            out[name] = value
    return out


def unpinned_use(cell) -> str | None:
    """What a Clustering or UMAP step that ran without a Use value read (`MARKER_VALUES`, or the correction its
    run names), to pin when the notebook opens; None when there is nothing to pin (a new step, or one pinned)."""
    tool_id = (cell or {}).get("tool")
    fields = TOOLS.get(tool_id, {}).get("fields") or ()
    if not any(f["kind"] == "representation" for f in fields):
        return None
    if str(((cell or {}).get("params") or {}).get("use") or "").strip():
        return None
    from plexora.plugins.scimap.server import lineage

    shown = lineage.shown_run(cell) or {}
    eff = shown.get("effective") or {}
    if shown.get("status") != "done" or not eff:
        return None
    return _pinned_value(eff, "use") or MARKER_VALUES


def _sample_rows(document) -> dict:
    """`{image: {column: value}}`: the sample details, with the data's own per-image columns
    (`image_level_columns`) where the details leave them blank."""
    try:
        from plexora.plugins.scimap.server import samples

        rows = (samples.get(document.get("context") or {}) or {}).get("rows") or {}
    except Exception:  # noqa: BLE001 -- no context, no table
        rows = {}
    level = image_level_columns(document)
    if not level:
        return rows
    merged = {k: dict(v or {}) for k, v in rows.items()}
    for column, per in level.items():
        for img, value in per.items():
            row = merged.setdefault(str(img), {})
            if not str(row.get(column) or "").strip():
                row[column] = value
    return merged


#: Sample columns named for the unit of replication, not a condition.
_UNIT_NAME = re.compile(r"patient|donor|subject|participant|individual|mouse|animal|case|^sample|_id$|^id$", re.I)
#: Sample columns named for what a patient is described by (where the tumor sits, its stage, its batch), never the
#: unit of replication, even where each value happens to fall inside one condition.
_TRAIT_NAME = re.compile(r"site|location|region|organ|tissue|anatom|side$|stage|grade|type|status|group|arm$|class|"
                         r"cohort|batch|sex|gender|response|treat|condition|diagnos|histolog", re.I)


def _tallies(document, work, roles):
    """The sample columns as `{column: (counts per value, images per value)}`,
    and which of them are groupings (some value holds several images)."""
    candidates = columns_for("samples", roles, work)
    rows = _sample_rows(document)

    def groups(column):
        counts, members = {}, {}
        for img, values in rows.items():
            value = str((values or {}).get(column) or "").strip()
            if value:
                counts[value] = counts.get(value, 0) + 1
                members.setdefault(value, set()).add(img)
        return counts, members

    tallies = {c: groups(c) for c in candidates}
    ids = {c for c, (counts, _m) in tallies.items() if counts and max(counts.values()) == 1}
    # A follow-up time or an age (numbers, many values) is neither a grouping nor a unit, even where two images
    # happen to share a value (Statistics: Survival reads such columns from the same table).
    # Patients numbered 1, 2, 3 stay the unit.
    ids |= {c for c, (counts, _m) in tallies.items()
            if len(counts) > 3 and not _UNIT_NAME.search(str(c)) and all(_is_number(v) for v in counts)}
    return candidates, tallies, [c for c in candidates if c not in ids]


def _nested_replicate(tallies, groupings):
    """A sample column that groups several images and nests inside another
    grouping with fewer values (a patient inside a condition); else a column
    named for the unit (patient, donor) that groups images and nests inside
    every other grouping. None when neither, and when a patient or donor
    column already names one image each: the image is the unit then, whatever
    else nests (a tumor site whose patients all share one MMR status). A
    column named for a trait (site, stage) is never the unit."""
    def nests(inner, outer):
        """Every value of `inner` falls in one value of `outer`."""
        inner_m = tallies[inner][1]
        outer_of = {img: v for v, imgs in tallies[outer][1].items() for img in imgs}
        return all(len({outer_of.get(img) for img in imgs}) == 1 for imgs in inner_m.values())

    images = {img for _counts, members in tallies.values() for imgs in members.values() for img in imgs}
    if any(_UNIT_NAME.search(str(c)) and counts and len(counts) == len(images) for c, (counts, _m) in tallies.items()):
        return None
    groupings = [c for c in groupings if tallies[c][0]]  # a column with no value yet holds nothing to nest in
    for column in groupings:
        if _TRAIT_NAME.search(str(column)) and not _UNIT_NAME.search(str(column)):
            continue
        others = [o for o in groupings if o != column and nests(column, o)]
        if others and len(tallies[column][0]) > len(tallies[others[0]][0]):
            return column  # a patient with several images, inside one condition
    for column in groupings:
        if _UNIT_NAME.search(str(column)) and all(nests(column, o) for o in groupings if o != column):
            return column
    return None


def known_unit(document, work, roles) -> str | None:
    """The sample column that says which patient an image is from, where that is known and some patient has several
    images: the one a person named (the study's profile), else (a default) one named for the unit and for nothing
    else. Whether its patients sit inside the groups of another column is not asked: a patient is one whichever
    groups their images are in."""
    from plexora.plugins.scimap.server import designcheck

    _c, tallies, groupings = _tallies(document, work, roles)

    def repeats(column):
        counts = tallies[column][0]
        return bool(counts) and max(counts.values()) > 1

    said = _declared_unit(document)
    if said in tallies:
        return said if repeats(said) else None
    return next((c for c in groupings if _UNIT_NAME.search(str(c)) and not _TRAIT_NAME.search(str(c))
                 and not designcheck.TECHNICAL.search(str(c)) and repeats(c)), None)


def unit_said(document, work, roles) -> bool:
    """Whether anything says which patient an image is from: a column a person named, or one named for the unit. Where
    nothing does, images counted as samples are a guess nobody confirmed."""
    from plexora.plugins.scimap.server import designcheck

    _c, tallies, _g = _tallies(document, work, roles)
    return _declared_unit(document) in tallies or any(
        counts and _UNIT_NAME.search(str(c)) and not _TRAIT_NAME.search(str(c)) and not designcheck.TECHNICAL.search(str(c))
        for c, (counts, _m) in tallies.items())


def replicate_for(document, work, roles) -> str:
    """The replicate every tool with a replicate field starts from (Compare,
    Cell-cell interaction's cross-image test, Expression between regions):
    the patient a person named, else compare_prefill's nested-patient rule, else a column named for the patient
    whichever groups its images are in, else the image column (COMPUTATIONAL-R5-03). A choice in the step's
    settings wins."""
    image = (work or {}).get("image_column") or "imageid"
    _c, tallies, groupings = _tallies(document, work, roles)
    unit = known_unit(document, work, roles)
    if unit and unit == _declared_unit(document):
        return unit
    return _nested_replicate(tallies, groupings) or unit or image


def _declared_unit(document):
    from plexora.plugins.scimap.server import designcheck

    held = (document or {}).get("id")
    return str(designcheck.declared(held).get("unit") or "") or None if held else None


def in_several_groups(document, work, by, unit, groups=None) -> dict:
    """`{patient: [groups]}` for the values of `unit` whose images fall in more than one group of `by` (of `groups`,
    when only some are compared), over the images the data has."""
    rows = _sample_rows(document)
    images = [str(i) for i in (work or {}).get("images") or () if str(i) in rows] or list(rows)
    held = {}
    for img in images:
        row = rows.get(img) or {}
        who, group = str(row.get(unit) or "").strip(), str(row.get(by) or "").strip()
        if who and group and (groups is None or group in groups):
            held.setdefault(who, set()).add(group)
    return {who: sorted(g) for who, g in sorted(held.items()) if len(g) > 1}


def _one_group_each(document, work, roles, by, replicate, pair, tally):
    """What a comparison between groups does where the data say a patient has images in more than one of them: those
    images are not separate samples, and the patient belongs to no one group. None where nobody does.

    Two groups, and at least half the patients (MIN_SAMPLES or more) in both: the same patients twice, so the test is
    paired, each patient against themselves; `{unit, both, left_out, said}`. A patient in one group only has no pair
    and is left out, by name. Fewer in both, or three groups or more (no test here takes repeated visits): refused,
    with who is in several groups."""
    from plexora.plugins.scimap.server.adapter import RunError

    image = (work or {}).get("image_column") or "imageid"
    unit = known_unit(document, work, roles)
    if not unit or unit in (by, pair) or replicate not in (image, unit):
        return None
    compared = set(tally) if tally else None
    crossing = in_several_groups(document, work, by, unit, compared)
    if not crossing:
        return None
    rows = _sample_rows(document)
    everyone = sorted({who for r in rows.values() if (who := str((r or {}).get(unit) or "").strip())
                       and (compared is None or str((r or {}).get(by) or "").strip() in compared)})
    named = list(crossing)
    groups = sorted({g for held in crossing.values() for g in held})
    detail = {"reason": "unit_in_several_groups", "by": by, "unit": unit, "crossing": named[:20], "of": len(everyone)}
    title = "One patient, several groups"
    if len(tally or groups) > 2:
        raise RunError("invalid_input",
                       f"{len(named)} of {len(everyone)} values of {unit} have images in more than one group of {by}, so "
                       "the groups are not separate samples, and no test here takes three or more visits of the same "
                       f"patients. Compare two groups at a time (Groups): each {unit} is then compared with itself.",
                       detail, title=title)
    both = f"both {groups[0]} and {groups[1]}"
    if len(named) >= max(MIN_SAMPLES, len(everyone) / 2) and install_has("tl.compareGroups", "pairBy"):
        left = [who for who in everyone if who not in crossing]
        said = (f"Paired by {unit} because {'all ' if not left else ''}{len(named)} "
                f"{'' if not left else f'of {len(everyone)} '}have images in {both}: each is compared with itself."
                + (f" Left out, in one group only: {_and(left[:5])}{f' and {len(left) - 5} more' if len(left) > 5 else ''}."
                   if left else ""))
        return {"unit": unit, "both": named, "left_out": left, "said": said}
    said = _and(named[:3]) + (f" and {len(named) - 3} more" if len(named) > 3 else "")
    one = len(named) == 1
    raise RunError("invalid_input",
                   f"{said} {'has' if one else 'have'} images in {both}, so images cannot be counted as separate "
                   f"samples, and {unit} cannot be counted once. Leave {'its' if one else 'their'} images of one group "
                   f"out, or correct {by} in Sample details.", detail, title=title)


def replicate_count(document, work, replicate) -> int:
    """How many replicates the images hold: distinct values of `replicate`
    over the images read, or the images themselves."""
    images = [str(i) for i in (work or {}).get("images") or []]
    if replicate == ((work or {}).get("image_column") or "imageid"):
        return len(images)
    rows = _sample_rows(document)
    values = {str((rows.get(i) or {}).get(replicate) or "").strip() for i in images}
    values.discard("")
    return len(values) or len(images)


def compare_prefill(document, work, roles) -> dict:
    """`{by, replicate, why}`: what Compare groups proposes, to be confirmed
    once (RC-5, PRINCIPLES-24). Never a column with one image per value (a
    patient id is the unit, not a grouping); the replicate is a sample column
    that groups several images and sits inside one group each, else the image
    (`replicate_for`, the rule every tool with a replicate field shares)."""
    image = (work or {}).get("image_column") or "imageid"
    candidates, tallies, groupings = _tallies(document, work, roles)
    said = known_unit(document, work, roles)
    replicate = (said if said and said == _declared_unit(document) else None) or _nested_replicate(tallies, groupings) or image
    # A column named for the unit (patient, donor, subject) is never proposed as the thing to compare (PR-6),
    # even when its values happen to group several images; the person can still pick it.
    ranked = sorted((c for c in groupings if c != replicate and not _UNIT_NAME.search(str(c))),
                    key=lambda c: (-min(tallies[c][0].values() or [0]), len(tallies[c][0])))
    by = ranked[0] if ranked else None
    why = None
    if by is None and candidates:
        why = "Every sample column has one image per value; add a grouping such as condition."
    return {"by": by, "replicate": replicate, "why": why}


def image_groups(document, work) -> list:
    """The sample columns a plot of one column per image can stand its images by, the one Compare groups would
    propose first. Each has one value per image and holds several images in some value."""
    roles = column_roles(document, work)
    _candidates, _counts, groupings = _tallies(document, work, roles)
    first = compare_prefill(document, work, roles)["by"]
    return sorted(groupings, key=lambda c: c != first)


#: The setting that names the groups a step compares.
_COMPARED_BY = {"compare": "by", "association": "outcome", "survival": "group", "composition": "by"}


def images_stood_by(document, work) -> str | None:
    """The sample column a plot of one column per image stands its images by when none is chosen on it: the one a step
    of this notebook compares by (the latest), which somebody chose. None without one: each image stands on its own,
    never by a column picked from how the sample table happens to split (a spatial plot read "by run_day" in a study
    of a treatment, live 2027-01-01). The study card names the patient and the batches, not what is compared."""
    groups = image_groups(document, work)
    for cell in reversed(document.get("cells") or []):
        setting = _COMPARED_BY.get(cell.get("tool"))
        by = (cell.get("params") or {}).get(setting) if setting else None
        if isinstance(by, str) and by in groups:
            return by
    return None


def group_tally(document, work, by, replicate) -> dict:
    """`{group: replicates}`: how many distinct replicates (images, or patients) each group of `by` holds, over
    the images the data has."""
    rows = _sample_rows(document)
    image = (work or {}).get("image_column") or "imageid"
    images = [str(i) for i in (work or {}).get("images") or () if str(i) in rows] or list(rows)
    seen = {}
    for img in images:
        values = rows.get(img) or {}
        group = str(values.get(by) or "").strip()
        if not group:
            continue
        unit = img if replicate in (None, image) else str(values.get(replicate) or "").strip() or img
        seen.setdefault(group, set()).add(unit)
    return {g: len(u) for g, u in sorted(seen.items())}


def one_group(document, by) -> str:
    """Why a sample column cannot be compared when it holds one group (QA-R5-17), in plain words, or ""."""
    rows = _sample_rows(document)
    if not rows:
        return ""
    values = [str((r or {}).get(by) or "").strip() for r in rows.values()]
    groups = sorted({v for v in values if v})
    blank = sum(1 for v in values if not v)
    if len(groups) >= 2:
        return ""
    have = f"one group ({groups[0]})" if groups else "no groups"
    tail = f" and {blank} blank {'image' if blank == 1 else 'images'}" if blank else ""
    return f"{by} has {have}{tail}: choose a sample column with two groups or more."


def _measured_enough(document, work, values, by, replicate, tally):
    """Refuse a comparison of a spatial result that too few samples have a value of, before it runs: Distance
    gradients from an ROI is measured only in the images holding one."""
    from plexora.plugins.scimap.server import pieces, results

    try:
        frame = results._samples_frame(work["path"], values).drop(columns="nCells", errors="ignore")  # noqa: SLF001
        whole = pieces.images_of(work)    # one row per piece of tissue: its image is measured
        held = {whole.get(str(i), str(i)) for i in frame.index[frame.notna().any(axis=1)]}
    except Exception:  # noqa: BLE001 -- not a table of images: SCIMAP Pro's own check stands
        return
    unit_of = _units_of(document, work, replicate)
    if not held & set(unit_of):
        return
    rows, seen = _sample_rows(document), {g: set() for g in tally}
    for img, unit in unit_of.items():
        group = str((rows.get(img) or {}).get(by) or "").strip()
        if group in seen and img in held:
            seen[group].add(unit)
    left = {g: len(u) for g, u in seen.items()}
    if left != tally and min(left.values(), default=0) < MIN_SAMPLES:
        raise too_few(by, left, replicate, work, describe=False, regroup=True,
                      of=resultpairs.step_said(document, values, work) or values)


def said_tally(tally) -> str:
    """`{group: samples}` in words: "dMMR (5) and pMMR, no recurrence (2)". A group's name may hold a comma."""
    said = [f"{g} ({n})" for g, n in (tally or {}).items()]
    return " and ".join(([", ".join(said[:-1])] if said[1:] else []) + said[-1:]) or "none"


def _in_two_places(p, roles, work, document, image, label, inputs) -> tuple:
    """Compare groups' arguments where `by` splits every image (near the tumor and far from it): a measure of each part,
    each image (or patient) its own control. SCIMAP Pro counts a patient's part as a replicate and pairs them."""
    import pandas as pd

    from plexora.plugins.scimap.server import results

    if not install_has("tl.compareGroups", "pairBy") or not install_has("tl.compareGroups", "includeSamples"):
        raise ValueError("Two places of the same images need a newer SCIMAP Pro (tl.compareGroups pairBy).")
    by, measure = p["by"], _measure(p, work)
    unit = _replicate(p, roles, work, replicate_for(document, work, roles) or image)
    read = lambda column: pd.Series(results.obs_column(work["path"], column)).astype(object).astype(str)  # noqa: E731
    cells = pd.DataFrame({"unit": read(unit), "part": read(by), "value": pd.to_numeric(
        pd.Series(results.obs_column(work["path"], measure)), errors="coerce")}).dropna()
    held = cells.groupby(["unit", "part"]).size().unstack()
    there = [g for g in held.columns if g not in ("nan", "None", "")]
    groups = [str(g) for g in p.get("groups") or there if str(g) in there]
    if len(groups) != 2:
        raise ValueError(f"{by} splits each image in {len(there)} ({', '.join(there[:8])}): choose the two to compare under Groups.")
    both = held[groups].dropna().index
    if len(both) < MIN_SAMPLES:
        raise ValueError(f"{len(both)} of {len(held)} have {measure} in both {groups[0]} and {groups[1]}; the test needs {MIN_SAMPLES}.")
    reference = str(p.get("reference") or "")
    reference = reference if reference in groups else groups[1]
    inputs.pop("source", None)
    inputs.update(by=by, measure=measure, replicate=unit)
    if unit != image:
        inputs["pair"] = unit
    return {"groupBy": by, "what": SCIMAP_WHAT["measure"], "values": measure, "replicateBy": f"{unit}::{by}", "pairBy": unit,
            "includeSamples": [f"{u}::{g}" for u in both for g in groups], "reference": reference, "label": label,
            "minReplicates": MIN_SAMPLES}, {"what": "measure", "groups": {g: len(both) for g in groups}, "within": unit}


def _chosen_groups(p, document, work, by, replicate, tally):
    """Compare groups' Groups: `(the tally of the ones compared, their samples)`, `(tally, None)` when every group
    is. SCIMAP Pro is told which samples to read, so a group left out is in neither the test nor its plots."""
    picked = [str(g) for g in p.get("groups") or [] if str(g) in tally]
    if not picked or set(picked) == set(tally):
        return tally, None
    if len(picked) < 2:
        raise ValueError(f"Choose two groups of {by} or more, or none to compare every group.")
    if not install_has("tl.compareGroups", "includeSamples"):
        raise ValueError("Leaving a group out needs a newer SCIMAP Pro (tl.compareGroups includeSamples).")
    rows = _sample_rows(document)
    held = {}
    for img, unit in _units_of(document, work, replicate).items():
        group = str((rows.get(img) or {}).get(by) or "").strip()
        if group:
            held.setdefault(unit, set()).add(group)
    both = [u for u, g in held.items() if g & set(picked) and g - set(picked)]
    if both:
        raise ValueError(f"{replicate} {both[0]} has samples in a group left out too: count each image, or compare "
                         "every group.")
    return ({g: n for g, n in tally.items() if g in picked},
            sorted(u for u, g in held.items() if g & set(picked)))


def too_few(by, tally, replicate, work, describe=True, regroup=False, of=None):
    """The refusal of a test with under MIN_SAMPLES per group, and what can still be done (BEGINNER-R5-06,
    POWER-USER-R5-06): describe the shares per image by the groups, or choose another grouping. `describe`: the
    shares can be shown instead (a composition); otherwise the refusal says only that there is no test."""
    from plexora.plugins.scimap.server.adapter import RunError

    image = (work or {}).get("image_column") or "imageid"
    unit = "image" if replicate in (None, image) else str(replicate)
    have = said_tally(tally)
    message = f"Testing needs {MIN_SAMPLES} {unit}s per group{'.' if of else ';'} " + (
        f"{of} has a value in {sum(tally.values())} {unit}s: {have}." if of else f"{by} has {have}.")
    detail = {"reason": "too_few_samples", "by": by, "groups": dict(tally), "unit": unit}
    enough = [g for g, n in tally.items() if n >= MIN_SAMPLES]
    if len(enough) > 1 and regroup:
        # The other groups can still be compared: the small one left out, in one click.
        short = [g for g in tally if g not in enough]
        detail["enough"] = enough
        action = {"label": f"Compare without {short[0]}" if len(short) == 1 else f"Compare the other {len(enough)}",
                  "kind": "step_params", "target": "groups", "params": {"groups": enough}}
        detail["describe"] = bool(describe)
    elif describe:
        message += f" You can still describe the shares per image by {by}, without a test."
        action = {"label": f"Show composition per image by {by}", "kind": "add_step", "target": "composition"}
    else:
        message += " No test was run."
        action = None
    return RunError("too_few_samples", message, detail, title="Too few samples to test", action=action)


def _has_function(key) -> bool:
    from plexora.plugins.scimap.server import install

    return install.has_function(key)


def install_has(key, name) -> bool:
    """Whether the installed SCIMAP Pro's `key` takes the argument `name`."""
    from plexora.plugins.scimap.server import install

    return install.has_param(key, name)


#: The most pairs of groups Compare groups tests one by one, as Abundance (25 groups).
MAX_PAIRS = 300
#: The most tests leaving out one sample at a time may repeat, about 1 ms each.
MAX_LEFT_OUT = 10_000


def tests_pairs(tally) -> bool:
    """Whether a comparison of these groups with no baseline also tests every pair of them."""
    n = len(tally or ())
    return n > 2 and n * (n - 1) // 2 <= MAX_PAIRS and install_has("tl.compareGroups", "pairwise")


def result_kinds(document, result) -> str | None:
    """The label column a spatial result's pairs are values of: the one its step read."""
    cell, _part = resultpairs.step_of(document, result)
    return ((cell["run"].get("effective") or {}).get("inputs") or {}).get("source") if cell else None


def polar_sides(document, result) -> dict | None:
    """What a Cell polarization step's pairs are made of: `{marker, toward, in}`, the markers tested, what they were
    tested toward (None: the values of the label column read) and the cells they were read in (None likewise, beside
    all cells). None for another step's result."""
    run = next((c["run"]["effective"] for c in (document or {}).get("cells") or [] if c.get("tool") == "polarization"
                and ((c.get("run") or {}).get("effective") or {}).get("label") == result), None)
    if run is None:
        return None
    kwargs = run.get("kwargs") or {}
    markers = [str(m) for m in kwargs.get("markers") or ()]
    return {"marker": markers, "toward": None if kwargs.get("toward") else markers,
            "in": None if kwargs.get("groupBy") else []}


#: The most values of a spatial result Compare groups lists to choose from (a whole transcriptome is not).
MAX_NAMED = 2000


#: `(path, result)` -> `(the file's time, the columns of its samples table)`: the page asks at every refresh.
_VALUE_COLUMNS: dict = {}


def _value_columns(work, result, leading) -> list:
    """The values `result` holds per image, read once per version of the file, and only while no step writes it: a file
    open here for reading makes that step's write fail. During one, the names last read. `leading`: of a Find markers result, the genes that mark their group, never all of them."""
    from plexora.plugins.scimap.server import results, working

    path = work["path"]
    key = (str(path), result)
    known = _VALUE_COLUMNS.get(key)
    try:
        stamp = os.stat(path).st_mtime_ns
        if known and known[0] == stamp:
            return known[1]
        with working.reading(path, timeout=0.2):
            stamp = os.stat(path).st_mtime_ns
            held = (leading and leading_markers(result, work)[0]) or [
                str(c) for c in results._samples_frame(path, result).columns]  # noqa: SLF001
    except TimeoutError:
        return known[1] if known else []
    except (KeyError, OSError):
        return []
    if len(_VALUE_COLUMNS) > 500:
        _VALUE_COLUMNS.clear()
    _VALUE_COLUMNS[key] = (stamp, held)
    return held


def value_names(document, work, result) -> list | None:
    """The values a spatial result holds per image, in the page's words, when they are not pairs
    (`resultpairs.VALUES`); None for a result of pairs."""
    read = resultpairs.describe(document, work, result)
    if resultpairs.value(read) is None or not (work or {}).get("path"):
        return None
    held = _value_columns(work, result, read["tool"] == "markers")
    return [resultpairs.name(c, read) for c in held]


def pair_kinds(document, result, kinds, work=None):
    """What Compare groups offers to name a result's pairs by: its cell types, or `polar_sides` with the values."""
    values = value_names(document, work, result)
    if values is not None:
        return {"which": values if len(values) <= MAX_NAMED else []}
    sides = polar_sides(document, result)
    types = kinds.get(result_kinds(document, result)) or []
    if sides is None:
        return types
    return {k: types if v is None and k == "toward" else [resultpairs.EVERY_SAID, *(types if v is None else v)]
            if k == "in" else v for k, v in sides.items()}


def _chosen_polar(p, held) -> list | None:
    """`chosen_pairs` of a Cell polarization result: the markers, what each points toward, and the cells."""
    asked = [{str(v) for v in p.get(k) or ()} for k in ("polar_marker", "polar_toward", "polar_in")]
    if not any(asked):
        return None
    asked[2] = {resultpairs.EVERY if v == resultpairs.EVERY_SAID else v for v in asked[2]}
    # A step without cell labels names a pair by its two markers: read in all cells.
    found = [c for c in held if all(not a or v in a for a, v in zip(
        asked, [*c.split(resultpairs.SEPARATOR), resultpairs.EVERY]))]
    if not found:
        raise ValueError("Too few images could measure "
                         + (f"{_and(sorted(asked[0]))}" if asked[0] else "these markers")
                         + (f" toward {_and(sorted(asked[1]))}" if asked[1] else "") + " in these cells.")
    return found


def chosen_pairs(p, values, work, tool=None, document=None) -> list | None:
    """The pairs of Compare groups' Between and And, as SCIMAP Pro names them: one side of each in the first, the
    other in the second, either way round; None when neither is set. Read from what the spatial step stored, so a
    pair no image held is never asked for."""
    from plexora.plugins.scimap.server import results

    if not install_has("tl.compareGroups", "features"):
        return None
    if tool == "density":
        return None
    if tool in resultpairs.VALUES:
        asked = [str(v) for v in p.get("which") or ()]
        if not asked:
            return None
        read = resultpairs.describe(document, work, values)
        held = {resultpairs.name(c, read): str(c)
                for c in results._samples_frame(work["path"], values).columns}  # noqa: SLF001
        found = [held[v] for v in asked if v in held]
        if not found:
            raise ValueError(f"{_and(sorted(asked))} {'is' if len(asked) == 1 else 'are'} not in this spatial step's "
                             "result.")
        return found
    if tool == "polarization":
        named = any(p.get(k) for k in ("polar_marker", "polar_toward", "polar_in"))
        return _chosen_polar(p, [str(c) for c in results._samples_frame(work["path"], values).columns]  # noqa: SLF001
                             if named else ())
    sides = [{str(v) for v in p.get(k) or ()} for k in ("pair_a", "pair_b")]
    if not any(sides):
        return None
    first, second = sides if sides[0] else sides[::-1]
    held = [str(c) for c in results._samples_frame(work["path"], values).columns]  # noqa: SLF001

    def fits(a, b):
        return any(x in first and (not second or y in second) for x, y in ((a, b), (b, a)))

    found = [c for c in held if c.count(resultpairs.SEPARATOR) == 1 and fits(*c.split(resultpairs.SEPARATOR))]
    if not found:
        raise ValueError(f"No pair between {_and(sorted(first))}" + (f" and {_and(sorted(second))}" if second else "")
                         + " was measured in this spatial step.")
    return found


def _held_labels(work, source):
    """The labels of a column, as `tl.cellDensity` names its rows; None when they are not known."""
    if not install_has("tl.compareGroups", "features"):
        return None
    column = next((c for c in (work or {}).get("columns") or [] if c.get("name") == source), None)
    return [str(v) for v in (column or {}).get("categories") or []] or None


def patterned_genes(values, work) -> tuple:
    """`(genes, {"n", "of", "least"})`: the genes of a Spatially variable genes result a comparison of groups tests,
    those past every control probe in at least 3 images, and in more than a gene without a pattern would be by chance
    (one image in 20 with 19 probes; as many or more in 1 gene of 100). A gene patterned nowhere has nothing to compare, and each one tested makes the others harder to pass. The
    groups are never looked at. `(None, None)`: all of them (no control probes, or none left out)."""
    from plexora.plugins.scimap.server import results

    if not install_has("tl.compareGroups", "features"):
        return None, None
    try:
        margin = results._samples_frame(work["path"], f"{values}_margin").drop(columns="nCells", errors="ignore")  # noqa: SLF001
        probes = int(results._uns_dict(work["path"], f"{values}_params").get("nControls") or 0)  # noqa: SLF001
    except (KeyError, OSError):
        return None, None
    from scipy.stats import binom

    least = max(3, int(binom.ppf(0.99, int(margin.notna().any(axis=1).sum()), 1.0 / (probes + 1))) + 1)
    genes = [str(g) for g in margin.columns[((margin > 0).sum() >= least).to_numpy()]]
    if not genes or len(genes) == margin.shape[1]:
        return None, None
    return genes, {"n": len(genes), "of": int(margin.shape[1]), "least": least}


def leading_markers(values, work) -> tuple:
    """`(features, {"n", "of"})`: the values of a Find markers result a comparison of groups tests, the genes that set
    their group apart over all cells (AUROC 0.6 or more, in 1 cell in 10 of it), whichever patients they come from.
    Clusters times genes are thousands of values, and each one tested makes the others harder to pass. `(None, None)`:
    all of them."""
    from plexora.plugins.scimap.server import results, topmarkers

    try:
        frame = results._uns_frame(work["path"], values)  # noqa: SLF001
        held = [str(c) for c in results._samples_frame(work["path"], values).columns if c != "nCells"]  # noqa: SLF001
    except (KeyError, OSError):
        return None, None
    if not install_has("tl.compareGroups", "features") or "auroc" not in frame.columns:
        return None, None
    lead = frame[(frame["auroc"].astype(float) >= results.WEAK_AUROC)
                 & (frame["pctGroup"].fillna(0.0).astype(float) >= topmarkers.PREVALENCE)]
    lead = lead[~lead["feature"].astype(str).isin(topmarkers.excluded(set(lead["feature"].astype(str)), work))]
    want = {results.markers_key(g, f) for g, f in zip(lead["group"], lead["feature"])}
    kept = [c for c in held if c in want]
    if not kept or len(kept) == len(held):
        return None, None
    return kept, {"n": len(kept), "of": len(held)}


def compared(what, values, inputs, document, work) -> int:
    """How many features a comparison tests: a column's labels, the markers, one measure, a spatial result's pairs."""
    if what == "measure":
        return 1
    if what == "expression":
        return len(values)
    source = inputs.get("source")
    if what == "result":
        if not inputs.get("result"):  # cells per mm²: every label, and all cells
            return 1 + (next((c.get("n") or len(c.get("categories") or ()) for c in (work or {}).get("columns") or []
                              if c["name"] == source), 0) or 20)
        named = value_names(document, work, inputs.get("result"))
        if named is not None:
            return len(named) or 1
        source = result_kinds(document, inputs.get("result"))
        sides = polar_sides(document, inputs.get("result"))
        if sides:
            types = next((len(c.get("categories") or ()) for c in (work or {}).get("columns") or []
                          if c["name"] == source), 0)
            return len(sides["marker"]) * (types if sides["toward"] is None else len(sides["toward"])) * (
                1 + (types if sides["in"] is None else 0))
    kinds = next((c.get("n") or len(c.get("categories") or ()) for c in (work or {}).get("columns") or []
                  if c["name"] == source), 0) or 20
    return kinds * kinds if what == "result" else kinds


def leave_one_out(label, replicates, tests) -> dict | None:
    """The comparison run again without each sample in turn (`tl.leaveOneOut`, on the values it stored, the cells
    not read): whether one of them carries a difference. A check beside the step, so it never fails it; none when
    it would take long."""
    if not label or not install_has("pl.leaveOneOut", "sortBy") or not 0 < replicates * tests <= MAX_LEFT_OUT:
        return None
    named = f"{label}_loo"
    return {"key": "tl.leaveOneOut", "label": named, "optional": True,
            "writes": [f"uns:{named}{part}" for part in ("", "_drops", "_params")],
            "kwargs": {"values": label, "label": named, "recompute": True}}


def _measure(p, work) -> str:
    """The number column a Statistics step reads as a measure: the one chosen, else the first."""
    found = number_columns(work)
    chosen = p.get("measure")
    if chosen and chosen not in found:
        raise ValueError(gone(chosen, "numbers", work))
    if not (chosen or found):
        raise ValueError("Numeric measure needs a number column per cell, such as a score; this data has none.")
    return chosen or found[0]


def _sample_field(p, name, roles, work, by, replicate):
    """A sample column the step's settings name for `name` (Paired by, Adjusted for), checked; None when empty."""
    chosen = str(p.get(name) or "").strip()
    if not chosen:
        return None
    if chosen not in columns_for("samples", roles, work):
        raise ValueError(gone(chosen, "samples", work))
    word = {"pair": "Paired by", "strata": "Within each"}[name]
    if chosen == by:
        raise ValueError(f"{word} needs another column than the groups compared.")
    if chosen == replicate:
        raise ValueError(f"{word} needs another column than Count each.")
    return chosen


def _units_of(document, work, replicate) -> dict:
    """`{image: unit}`: each image read and the replicate it counts as (itself, or its patient)."""
    rows = _sample_rows(document)
    image = (work or {}).get("image_column") or "imageid"
    images = [str(i) for i in (work or {}).get("images") or () if str(i) in rows] or list(rows)
    out = {}
    for img in images:
        unit = img if replicate in (None, image) else str((rows.get(img) or {}).get(replicate) or "").strip()
        if unit:
            out[img] = unit
    return out


def _held_equal(p, roles, work, used, pair) -> list:
    """The sample columns Compare groups holds equal in one test (`covariates`), checked. "Compare T cells by MMR status
    but adjust for age" could not be asked: the only adjustment was a test within each value (2026-12-30)."""
    asked = p.get("adjust") or []
    chosen = list(dict.fromkeys(str(c) for c in ([asked] if isinstance(asked, str) else asked) if str(c).strip()))
    if not chosen:
        return []
    if not install_has("tl.compareGroups", "covariates"):
        raise ValueError("Adjusted for needs a newer SCIMAP Pro (tl.compareGroups covariates).")
    found = columns_for("covariates", roles, work)
    for column in chosen:
        if column not in found:
            raise ValueError(gone(column, "covariates", work))
        if column in used:
            raise ValueError(f"Adjusted for needs another column than {column}, which this step reads already.")
    if pair:
        raise ValueError("Paired by holds each pair's own age and site equal already: leave it or Adjusted for out.")
    return chosen


def _strata_check(document, work, by, replicate, strata, groups=None):
    """Within each: every level holds two groups or more, each with MIN_SAMPLES replicates; else a refusal that
    names the level, the groups and how many. `groups`: the ones compared, when some are left out."""
    rows = _sample_rows(document)
    seen = {}
    for img, unit in _units_of(document, work, replicate).items():
        values = rows.get(img) or {}
        level, group = str(values.get(strata) or "").strip(), str(values.get(by) or "").strip()
        if level and group and (groups is None or group in groups):
            seen.setdefault(level, {}).setdefault(group, set()).add(unit)
    for level, groups in sorted(seen.items()):
        tally = {g: len(u) for g, u in sorted(groups.items())}
        if len(tally) < 2 or min(tally.values()) < MIN_SAMPLES:
            have = said_tally(tally)
            raise ValueError(f"Within each {strata}: in {level}, {by} has {have}. Each level needs two groups "
                             f"with {MIN_SAMPLES} samples each. Adjusted for {strata} (`adjust`) holds it equal in one "
                             "test of all the samples instead.")


def unit_values(document, work, replicate, column) -> dict:
    """`{unit: value}` of a sample column, one value per replicate (an image, or a patient). A patient whose images
    disagree is refused, never averaged: the row is the patient."""
    rows = _sample_rows(document)
    out, clash = {}, {}
    for img, unit in _units_of(document, work, replicate).items():
        value = str((rows.get(img) or {}).get(column) or "").strip()
        if not value:
            continue
        if unit in out and out[unit] != value:
            clash.setdefault(unit, {out[unit]}).add(value)
        out[unit] = value
    if clash:
        unit, values = next(iter(sorted(clash.items())))
        raise ValueError(f"{unit} has more than one value of {column} ({', '.join(sorted(values))}): each "
                         f"{replicate} needs one. Fix it in Sample details, or count each image.")
    return out


#: The verb a Statistics refusal is said with.
_STAT_VERB = {"compare": "compare"}


def _density_call(document, work, source, label) -> dict:
    """SCIMAP Pro's `tl.cellDensity` for a Statistics step: each label's cells per mm² of tissue in each image, as
    a per-image result the comparison reads. Refused when an image has no pixel size or the cells no positions."""
    from plexora.plugins.scimap.server import install, pieces

    if not install.supports("cell_density"):
        raise ValueError(install.why_not("cell_density"))
    if pieces.no_positions(work):
        raise ValueError("Cells per mm² needs cell positions; this data has none.")
    found = units.scale(document, work)
    microns = found.get("convert") or found.get("microns_per_unit")
    if not microns:
        asked = found.get("ask") or []
        raise ValueError(found.get("refuse") or "Cells per mm² needs the pixel size" + (
            f" of {', '.join(asked[:3])}" if asked else "") + ": set it in Prepare.")
    named = f"{label}_density"
    from plexora.plugins.scimap.server import tissuearea

    whole, area = tissuearea.around(document, work), {}
    if whole:
        if not install_has("tl.cellDensity", "areaMm2"):
            raise ValueError("Cells per mm² of only some of the cells needs a newer SCIMAP Pro: compare them on the data they were "
                             "taken from.")
        area = {"areaMm2": tissuearea.areas(whole, microns, 50.0, (work or {}).get("image_column") or "imageid",
                                        (work or {}).get("x_column") or "X_centroid", (work or {}).get("y_column") or "Y_centroid")}
    return {"key": "tl.cellDensity", "label": named,
            "writes": [f"uns:{named}{part}" for part in ("", "_samples", "_params")],
            "kwargs": {"phenotype": source, "imageId": (work or {}).get("image_column") or "imageid",
                       "xCoordinate": (work or {}).get("x_column") or "X_centroid",
                       "yCoordinate": (work or {}).get("y_column") or "Y_centroid",
                       "micronsPerUnit": microns, "label": named, **area,
                       # "All cells" is no cell type: it took a row, and a share of the correction, in each test.
                       **({"includeTotal": False} if install_has("tl.cellDensity", "includeTotal") else {})}}


def _stat_values(p, what, tool_id, roles, work, document, source, inputs, label=None):
    """`(values, matrix, display, before)` of what a Statistics step reads: a label column (the share of each label
    per sample), the markers (each one's mean, on logged values, never raw intensities or counts), a number column,
    or a spatial step's per-image result (BIOLOGIST-08)."""
    verb = _STAT_VERB.get(tool_id, "test")
    if what == "composition":
        return source, {}, {}, []
    if what == "density":
        call = _density_call(document, work, source, label)
        return call["label"], {}, {"result": {"tool": "density", "chance": False}}, [call]
    if what == "measure":
        inputs.pop("source", None)
        inputs["measure"] = _measure(p, work)
        return inputs["measure"], {}, {}, []
    if what == "expression":
        markers = _markers(p.get("markers"), work)
        values = markers if markers is not None else [m for m in work.get("markers") or [] if not is_stain(m, work)]
        if not values:
            raise ValueError(f"Choose at least one marker to {verb}.")
        matrix, made = matrix_for(work, p.get("layer"), takes_log=False)
        return values, {"layer": matrix["layer"]}, {}, made
    found = columns_for("result", roles, work)
    values = p.get("result") or (_latest(found, document) if found else None)
    if values is None:
        raise ValueError(f"{verb.capitalize()} a spatial result after a spatial step, such as Spatial distance, "
                         "has run.")
    if values not in found:
        raise ValueError(gone(values, "result"))
    inputs.pop("source", None)
    inputs["result"] = values
    read = resultpairs.describe(document, work, values, p.get("measured"))
    return values + (resultpairs.CHANCE if read["chance"] else ""), {}, {"result": read}, []


def _outcome_values(p, tool_id, roles, work, document, source, inputs, label=None):
    """`_stat_values` of an Association or Survival step, with what was read: markers and spatial results need a
    SCIMAP Pro that takes them against an outcome."""
    from plexora.plugins.scimap.server import install

    what = stat_what(tool_id, p)
    if what in ("expression", "result", "density") and not install.supports("outcome_inputs"):
        raise ValueError(install.why_not("outcome_inputs"))
    values, matrix, display, made = _stat_values(p, what, tool_id, roles, work, document, source, inputs, label)
    what = "result" if what == "density" else what
    return what, values, matrix, {"what": what, **display}, made


def _tested_chip(eff, features) -> str:
    """What an Association or Survival step tested, in a word for its chip."""
    inputs, read = eff.get("inputs") or {}, (eff.get("display") or {}).get("result") or {}
    if inputs.get("measure"):
        return f"Mean of {inputs['measure']}"
    if inputs.get("result"):
        return f"From {inputs['result']}" + (", against chance" if read.get("chance") else "")
    if read.get("tool") == "density":
        return f"{inputs.get('source')} per mm²"
    if isinstance(features, list):
        return f"{len(features)} marker" + ("" if len(features) == 1 else "s")
    return f"Share of {features}"


#: Association with outcome: samples in each outcome, and in all (SCIMAP Pro's `minPerArm`, `minReplicates`).
MIN_PER_ARM, MIN_OUTCOME = 3, 5
#: The most values an outcome may have to be pooled into two arms (RECIST's CR, PR, SD, PD and a few more).
MAX_OUTCOME_VALUES = 6
#: Survival: samples with a follow-up time and an event (SCIMAP Pro's `minReplicates`).
MIN_SURVIVAL = 5
#: The clinical columns Survival hands SCIMAP Pro, read from the sample table (the time as a number, the event as
#: 1 or 0); named apart from the obs columns they come from, so nothing has to agree with the text there.
CLINICAL_TIME, CLINICAL_EVENT = "plexora_time", "plexora_event"
#: The start of each Adjusted for column's name there; results say the name without it.
CLINICAL_ADJUST = "plexora_adjust_"


def _replicate_word(replicate, work) -> str:
    image = (work or {}).get("image_column") or "imageid"
    return "image" if replicate in (None, image) else str(replicate)


def _association(p, roles, work, document, source, label, image, inputs):
    """Association with outcome: `cl.responseAssociation` on the outcome column, each replicate counted once;
    refused before the run with fewer than MIN_PER_ARM per outcome, naming each and how many."""
    found = columns_for("outcome", roles, work)
    outcome = p.get("outcome")
    if outcome and outcome not in found:
        raise ValueError(one_group(document, outcome) or gone(outcome, "outcome", work))
    outcome = outcome or (found[0] if found else None)
    if outcome is None:
        raise ValueError("Association with outcome needs a sample column with two values, such as responder and "
                         "non-responder; add it in Sample details.")
    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
    if replicate == outcome:
        raise ValueError("Count each sample by another column than the outcome.")
    what, features, matrix, display, made = _outcome_values(p, "association", roles, work, document, source, inputs, label)
    values = unit_values(document, work, replicate, outcome)
    tally = {}
    for value in values.values():
        tally[value] = tally.get(value, 0) + 1
    tally = dict(sorted(tally.items()))
    unit = _replicate_word(replicate, work)
    have = ", ".join(f"{g} {n}" for g, n in tally.items()) or "none"
    from plexora.plugins.scimap.server import install

    responding = [v.strip() for v in str(p.get("responder") or "").split(",") if v.strip()]
    wrong = [v for v in responding if tally and v not in tally]
    if wrong:
        raise ValueError(f"{wrong[0]} is not a value of {outcome}: choose from {', '.join(tally)}.")
    arms = tally
    if tally and len(tally) > 2:
        if not install.supports("pooled_arms"):
            raise ValueError(f"{outcome} has {len(tally)} values ({have}); an association with outcome needs two. "
                             + install.why_not("pooled_arms"))
        if not responding:
            raise ValueError(f"{outcome} has {len(tally)} values ({have}). Name the responding ones under Responding "
                             f"group, such as {', '.join(list(tally)[:2])}; the rest are pooled as the other group.")
        if len(responding) == len(tally):
            raise ValueError("Leave at least one value of the outcome out of Responding group, to compare with.")
        rest = [v for v in tally if v not in responding]
        arms = {" + ".join(responding): sum(tally[v] for v in responding),
                " + ".join(rest): sum(tally[v] for v in rest)}
    elif len(responding) > 1:
        raise ValueError(f"{outcome} has two values: name one under Responding group.")
    if arms and (min(arms.values()) < MIN_PER_ARM or sum(arms.values()) < MIN_OUTCOME):
        from plexora.plugins.scimap.server.adapter import RunError

        shown = ", ".join(f"{g} {n}" for g, n in arms.items())
        raise RunError("too_few_samples",
                       f"Testing needs {MIN_PER_ARM} {unit}s in each outcome and {MIN_OUTCOME} in all; {outcome} has "
                       f"{shown}. No test was run.",
                       {"reason": "too_few_samples", "by": outcome, "groups": arms, "unit": unit},
                       title="Too few samples to test")
    responder = (responding[0] if len(responding) == 1 else responding) if responding else None
    kwargs = {"response": outcome, "features": features, "responder": responder, "replicateBy": replicate,
              "minReplicates": MIN_OUTCOME, "minPerArm": MIN_PER_ARM, "label": label, **matrix}
    adjust = _outcome_adjusted(p, roles, work, (outcome, replicate))
    if adjust:
        kwargs["covariates"] = adjust
        inputs.update({f"adjust_{i + 1}": column for i, column in enumerate(adjust)})
        display = {**display, "adjust": adjust}
    inputs.update(outcome=outcome, replicate=replicate)
    return kwargs, inputs, {**display, "groups": arms}, made


def _outcome_adjusted(p, roles, work, used) -> list:
    """The sample columns Association with outcome holds equal (`covariates`), checked as Compare groups' are."""
    asked = p.get("adjust") or []
    chosen = list(dict.fromkeys(str(c) for c in ([asked] if isinstance(asked, str) else asked) if str(c).strip()))
    if not chosen:
        return []
    if not install_has("cl.responseAssociation", "covariates"):
        raise ValueError("Adjusted for needs a newer SCIMAP Pro (cl.responseAssociation covariates).")
    found = columns_for("covariates", roles, work)
    for column in chosen:
        if column not in found:
            raise ValueError(gone(column, "covariates", work))
        if column in used:
            raise ValueError(f"Adjusted for needs another column than {column}, which this step reads already.")
    return chosen


def _survival(p, roles, work, document, source, label, image, inputs):
    """Survival: `cl.survivalAnalysis` as a Cox fit per feature (a hazard ratio with its interval), each
    replicate counted once, then Kaplan-Meier curves split at the median for the curves view. The follow-up time
    and the event are read from the sample table, one per replicate, and handed over as numbers."""
    times, events = columns_for("time", roles, work), columns_for("event", roles, work)
    time, event = p.get("time"), p.get("event")
    if time and time not in times:
        raise ValueError(gone(time, "time", work))
    if event and event not in events:
        raise ValueError(gone(event, "event", work))
    time, event = survival_pair(p, roles, work)
    if time is None or event is None:
        raise ValueError("Survival needs a follow-up time and an event per sample, such as months and dead or "
                         "alive; add them in Sample details.")
    if time == event:
        raise ValueError("Choose another column for the event than for the follow-up time.")
    replicate = _replicate(p, roles, work, replicate_for(document, work, roles))
    if replicate in (time, event):
        raise ValueError("Count each sample by another column than the follow-up time or the event.")
    group = stat_what("survival", p) == "group"
    if group:
        features, matrix, made = _survival_group(p, roles, work, replicate, time, event), {}, []
        what, display = "group", {"what": "group"}
        inputs.pop("source", None)
        inputs["group"] = features
        tally = {}
        for value in unit_values(document, work, replicate, features).values():
            tally[value] = tally.get(value, 0) + 1
        if len(tally) < 2:
            raise ValueError(f"{features} has {'one value' if tally else 'no value'} across these samples: a "
                             "comparison needs two groups.")
        display["groups"] = dict(sorted(tally.items()))
    else:
        what, features, matrix, display, made = _outcome_values(p, "survival", roles, work, document, source, inputs, label)
    adjust = [] if group else _adjusted(p, roles, work, replicate, time, event)
    numbers = set(number_columns(work))
    index, columns, kwargs_time, kwargs_event = None, [], time, event
    clinical = {}
    if time not in numbers:
        clinical[CLINICAL_TIME] = {u: float(v) for u, v in unit_values(document, work, replicate, time).items()}
        kwargs_time = CLINICAL_TIME
    if event not in numbers:
        read = event_values(_category_info(work).get(event)) or {}
        clinical[CLINICAL_EVENT] = {u: read.get(v, None) for u, v in
                                    unit_values(document, work, replicate, event).items()}
        kwargs_event = CLINICAL_EVENT
    for column in adjust:
        clinical[CLINICAL_ADJUST + column] = _covariate(unit_values(document, work, replicate, column))
    unit = _replicate_word(replicate, work)
    if clinical:
        units_seen = sorted(set().union(*[set(v) for v in clinical.values()]))
        columns = list(clinical)
        index = units_seen
        complete = [u for u in units_seen if all(clinical[c].get(u) is not None for c in columns)]
        n_events = sum(1 for u in complete if clinical.get(CLINICAL_EVENT, {}).get(u) == 1) \
            if CLINICAL_EVENT in clinical else None
        if len(complete) < MIN_SURVIVAL:
            from plexora.plugins.scimap.server.adapter import RunError

            raise RunError("too_few_samples",
                           f"Testing needs {MIN_SURVIVAL} {unit}s with a follow-up time and an event"
                           + (f", and {_and(adjust)}" if adjust else "") + "; this data has "
                           f"{len(complete)}. No test was run.",
                           {"reason": "too_few_samples", "unit": unit, "n": len(complete)},
                           title="Too few samples to test")
        if n_events == 0:
            raise ValueError(f"No {unit} has the event in {event}: there is nothing to test.")
        if adjust:
            _can_adjust(adjust, clinical, complete, n_events, unit)
    kwargs = {"time": kwargs_time, "event": kwargs_event, "feature": features, "replicateBy": replicate,
              "method": "kaplanMeier" if group else "coxPH", "minReplicates": MIN_SURVIVAL, "label": label, **matrix}
    from plexora.plugins.scimap.server import install

    if what in ("expression", "result") or (what == "composition" and install.supports("hazard_per")):
        # Per standard deviation: markers and distances each have a scale of their own, and 10 points of share is
        # nothing for one cell type and more than any sample holds of another (its ratio read 0.000).
        kwargs["hazardPer"] = "sd"
    if adjust:
        kwargs["covariates"] = [CLINICAL_ADJUST + column for column in adjust]
        # One input each, as every input is one column: a change to any of them outdates the step.
        inputs.update({f"adjust_{i + 1}": column for i, column in enumerate(adjust)})
        display["adjust"] = adjust
    if clinical:
        kwargs["clinical"] = {"__frame__": {"columns": columns,
                                            "rows": [[clinical[c].get(u) for c in columns] for u in index],
                                            "index": index}}
    inputs.update(time=time, event=event, replicate=replicate)
    return kwargs, inputs, {**display, "curves": label if group else f"{label}_km"}, made


def _survival_group(p, roles, work, replicate, time, event) -> str:
    """The sample column whose groups Survival draws a curve each for."""
    from plexora.plugins.scimap.server import install

    if not install.supports("sample_groups"):
        raise ValueError(install.why_not("sample_groups"))
    taken = (replicate, time, event)
    found = survival_groups(roles, work, taken)
    chosen = p.get("group") or (found[0] if found else None)
    if chosen is None:
        raise ValueError("Sample groups needs a sample column with two groups or more, such as an arm or a stage; add "
                         "it in Sample details.")
    if chosen in taken:
        raise ValueError(f"Choose another column for the groups than {chosen}, which this step reads already.")
    if chosen not in found:
        raise ValueError(gone(chosen, "samples", work))
    return chosen


def _adjusted(p, roles, work, replicate, time, event) -> list:
    """The sample columns Survival is adjusted for, checked."""
    from plexora.plugins.scimap.server import install

    chosen = [str(c) for c in p.get("adjust") or [] if str(c).strip()]
    if not chosen:
        return []
    if not install.supports("sample_groups"):
        raise ValueError(install.why_not("sample_groups"))
    found = columns_for("covariates", roles, work)
    for column in chosen:
        if column not in found:
            raise ValueError(gone(column, "covariates", work))
        if column in (replicate, time, event):
            raise ValueError(f"Adjusted for needs another column than {column}, which this step reads already.")
    return list(dict.fromkeys(chosen))


def _covariate(values) -> dict:
    """A sample column as Survival adjusts for it: numbers when every value is one (age), words otherwise."""
    try:
        return {u: float(v) for u, v in values.items()}
    except ValueError:
        return dict(values)


def _can_adjust(adjust, clinical, complete, n_events, unit) -> None:
    """Refused before the run: a column with one value, or more groups than the events can tell apart."""
    terms = 0
    for column in adjust:
        values = {clinical[CLINICAL_ADJUST + column][u] for u in complete}
        if len(values) < 2:
            raise ValueError(f"{column} has one value across the {len(complete)} {unit}s tested: there is nothing to "
                             "adjust for.")
        terms += 1 if all(isinstance(v, float) for v in values) else len(values) - 1
    if n_events is not None and terms + 1 >= n_events:
        raise ValueError(f"{_and(adjust)} split{'s' if len(adjust) == 1 else ''} the {unit}s into too many groups for "
                         f"{n_events} events. Adjust for a column with fewer, such as stage without its letters.")


#: The slices around each cell's outline measured with the contacts (Neighbors Touching).
POLAR_SECTORS = 16
def _polarization(p, document, work, source, label, image, space, xy) -> tuple:
    """Cell polarization's calls: `sm.im.polarization` on every image with an image and a cell mask, then
    `sm.sp.spatialPolarization` on what it measured, every marker pair (or every marker toward every cell type).
    Returns `(kwargs, before, display, call)`.

    Neighbors Touching measures the mask's contact graph with the vectors and scores over it
    (`graphMethod="contact"`), which also adds the border's brightness (the interface columns)."""
    from plexora.plugins.scimap.server import polar

    every = [str(m) for m in work.get("markers") or []]
    if p.get("markers"):
        # A nuclear stain Prepare left out of the markers is still a channel of the image: chosen, it is measured
        # (`im.polarization` reads a channel by name), and its row is the screen's negative control.
        allowed = set(every) | set(nuclear_left_out(work)) | set(stain_columns(work))
        chosen = list(dict.fromkeys(str(m) for m in p["markers"] if str(m) in allowed))
    else:
        # Untouched, the field shows every marker but the nuclear stains ("5 of 6 selected, DAPI left out"):
        # that is what is measured, as every step reads its markers field (_markers).
        chosen = [m for m in every if not NUCLEAR.search(m)]
    if not chosen:
        raise ValueError("Choose the markers to measure: each one is read from the image's pixels, so choose the "
                         "few you ask about.")
    toward = str(p.get("toward") or "markers")
    if toward not in ("markers", "types"):
        raise ValueError("Toward is Markers or Cell types.")
    if toward == "types" and not source:
        raise ValueError("Toward Cell types points the markers toward each cell type: choose the cell labels.")
    if toward == "markers" and len(chosen) < 2:
        raise ValueError("Toward Markers tests one marker toward the neighbors that carry another: choose two "
                         "markers or more, or point toward Cell types.")
    roi = str(p.get("roi") or "").strip() or None
    if roi and roi not in {str((c or {}).get("name")) for c in work.get("columns") or []}:
        raise ValueError(f"{roi} is not a column of this data.")
    contact = str(p.get("neighbors") or "radius") == "contact"
    found, missing = polar.masked_images(document, work)
    if not found:
        raise ValueError(polar.none_reason(missing))
    polar.cell_ids(work)
    # Segment & Quantify's layers hold no contact graph: Touching measures again.
    stored = polar.stored_layers(work, chosen) and not p.get("remeasure") and not contact
    values = "polarization" if stored else f"{label}_vectors"
    method = str(p.get("method") or "localized")
    if method not in ("localized", "gradient"):
        raise ValueError("Measure is Where it sits or How it rises.")
    radius = float(p.get("radius", 60))
    if radius <= 0:
        raise ValueError("Radius is a distance above 0.")
    measure = {"image": {v: found[v][0] for v in found}, "cells": {v: found[v][1] for v in found},
               "markers": chosen, "method": method, "minSnr": float(p.get("min_snr", 3)), "imageId": image,
               "subset": sorted(found) if missing else None, "label": values}
    if contact:
        measure.update(contacts=True, sectors=POLAR_SECTORS)
    named = {v: found[v][2] for v in found if found[v][2]}
    if named:
        # An image file often names its channels Channel_0, Channel_1: the project's names say which is which.
        measure["channelNames"] = named
    display = {"markers": chosen, "vectors": values, "tested": True, "measured_images": sorted(found),
               "unmeasured": dict(missing), "stored": bool(stored), "neighbors": "contact" if contact else "radius",
               "toward": toward, "group": source, "roi": roi}
    made = []
    if not stored:
        writes = [f"uns:{values}", f"uns:{values}_params", f"obsm:{values}"]
        if contact:
            writes += ["obsp:spatial_contact", "obsp:spatial_contact_dx", "obsp:spatial_contact_dy",
                       f"obsm:{values}_profile"] + [f"obsp:{values}_interface::{m}" for m in chosen]
        made.append({"key": "im.polarization", "label": values, "kwargs": measure, "writes": writes})
    kwargs = {"markers": chosen, "toward": source if toward == "types" else None, "groupBy": source or None,
              "roi": roi, "gates": "auto" if p.get("gates", True) else False, "values": values,
              "graphMethod": "contact" if contact else "radius", "radius": radius, "imageId": space,
              "minCells": _min_cells(p), "label": label, **xy}
    return kwargs, made, display, "sp.spatialPolarization"


def _min_cells(p) -> int:
    """Cell polarization's Fewest cells, as `sp.spatialPolarization`'s `minCells` (at least 2; 30 when unset)."""
    try:
        return max(2, int(float(p.get("min_cells", 30))))
    except (TypeError, ValueError):
        return 30


def _values_of(column, chosen, work, word) -> list:
    """The chosen labels of `column`, each once, refused when one is not a label of it (naming the ones it
    has): SCIMAP Pro's spatial calls skip a name they do not find."""
    picked = chosen if isinstance(chosen, (list, tuple)) else ([chosen] if chosen else [])
    picked = list(dict.fromkeys(str(v).strip() for v in picked if str(v).strip()))
    known = _category_info(work).get(column)
    missing = [v for v in picked if known is not None and v not in known]
    if missing:
        have = ", ".join(known[:8]) + (", ..." if len(known) > 8 else "")
        raise ValueError(f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not {word} of {column}; "
                         f"it has {have}.")
    return picked


def _hotspots(p, work, source, label, image, xy, inputs):
    """Hotspots: `sp.spatialHotspots` (Getis-Ord Gi*, the only statistic it has) on one cell type of a label
    column or every one, or on one marker's logged values; each cell against the rest of its own image, the
    false discovery rate applied per image. `(kwargs, before, inputs, display)`; `display.names` are the
    things mapped, each written as `<label>_<name>` (hot, cold or none)."""
    alpha = float(p.get("alpha", 0.05))
    if not 0 < alpha < 1:
        raise ValueError("The false discovery rate is a share between 0 and 1, such as 0.05.")
    common = {"method": "getisOrd", "graphMethod": "radius", "radius": float(p.get("radius", 30)),
              "alpha": alpha, "imageId": image, "label": label, **xy}
    shares = install_has("sp.spatialHotspots", "together")
    if p.get("what") == "marker":
        every = [str(m) for m in work.get("markers") or []]
        plain = [m for m in every if not is_stain(m, work)] or every
        markers = list(dict.fromkeys(str(m).strip() for m in several(p)))
        gone_ = [m for m in markers if m not in every]
        if gone_ or not every:
            raise ValueError(f"{gone_[0]} is not a marker of this data." if gone_ else "This data has no markers.")
        if not markers:
            # Never the panel's first by position: whoever asks says which.
            raise ValueError("Choose the markers to map" + (f", such as {plain[0]}." if plain else "."))
        if len(markers) > 1 and not shares:
            from plexora.plugins.scimap.server import install

            raise ValueError(install.why_not("hotspots_together"))
        # Logged values, never raw intensities or counts (the matrix every expression step reads).
        matrix, made = matrix_for(work, None, takes_log=False)
        together, shown = _hot_together(p, markers, markers, source, work)
        return ({"feature": markers if len(markers) > 1 else markers[0], "layer": matrix["layer"], **common,
                 **together}, made, {"marker": " or ".join(markers)},  # one name, as every input is: never a list
                {"what": "marker", "names": markers, **shown})
    picked = _values_of(source, several(p), work, "a cell type")
    names = picked or list(_category_info(work).get(source) or [])
    together, shown = _hot_together(p, picked, names, source, work) if shares else ({}, {})
    kwargs = {"feature": source, **({"values": picked} if picked else {}), **common, **together}
    return kwargs, [], inputs, {"what": "celltype", "names": names, **shown}


def _hot_together(p, picked, names, source, work):
    """The part of a Hotspots call about several at once: `(kwargs, display)`. The chosen are looked for together;
    every pair of the mapped is compared with chance, the held-in-place cell types not slid."""
    if len(names) < 2:
        return {}, {}
    kwargs = {"overlap": True}
    fixed = _values_of(source, p.get("fixed"), work, "a cell type") if p.get("what") != "marker" else []
    if len(picked) > 1:
        try:
            least = int(p.get("at_least") or len(picked))
        except (TypeError, ValueError):
            least = len(picked)
        if not 2 <= least <= len(picked):
            raise ValueError(f"Hot at once is a number from 2 to {len(picked)}, the {len(picked)} chosen.")
        both = [n for n in fixed if n in picked]
        if both:
            raise ValueError(f"{_and(both)} cannot be both looked for and held in place.")
        joined = " + ".join(picked)
        kwargs.update(together=list(picked), **({"atLeast": least} if least < len(picked) else {}))
        display = {"together": joined if least == len(picked) else f"{least} of {joined}", "at_least": least}
    else:
        display = {}
    if fixed:
        kwargs["fixed"] = fixed
        display["fixed"] = fixed
    return kwargs, {**display, "overlap": True}


def _cell_types(p, roles, document, prefer=None):
    """An optional cell-label field (`labels`): the column chosen, refused when it left the data; else `prefer`
    when it is cell labels itself, else the labels this notebook's spatial steps read, else the latest. Never
    regions, neighborhoods or aggregates by default. None when the notebook has no cell labels."""
    plain = [c for c in columns_for("labels", roles) if roles.get(c) not in ("regions", "neighborhoods", "aggregates")]
    chosen = p.get("labels")
    if chosen:
        if chosen not in roles:
            raise ValueError(gone(chosen, "labels"))
        return chosen
    if prefer in plain:
        return prefer
    return spatial_labels(document, plain, roles) if plain else None


def _whole(p, name, default, low, high, words) -> int:
    value = int(round(float(p.get(name, default))))
    if not low <= value <= high:
        raise ValueError(f"{words} is a whole number from {low} to {high}.")
    return value


def _gradients(p, work, document, roles, source, label, image, xy, inputs):
    """Distance gradients: `sp.spatialGradients`, each cell's distance to the nearest cell of the structure (one
    or more values of the reference column) in its own image, and a rank trend of each marker's logged values
    against it, per image: over all cells, and inside each cell type where the SCIMAP Pro can (`groupBy`).
    `(kwargs, before, display)`."""
    from plexora.plugins.scimap.server import install

    value = _values_of(source, p.get("reference"), work, "a value")
    if not value:
        have = _category_info(work).get(source) or []
        raise ValueError(f"Choose the value of {source} that is the structure"
                         + (f", such as {have[0]}." if have else "."))
    every = [str(m) for m in work.get("markers") or []]
    chosen = _markers(p.get("markers"), work)
    if chosen is None and p.get("markers"):
        chosen = [m for m in p["markers"] if m in every]
    features = chosen if chosen is not None else [m for m in every if not is_stain(m, work)] or every
    if not features:
        raise ValueError("This data has no markers to measure.")
    if len(features) * int(work.get("n_cells") or 0) > GRADIENT_VALUES and not install.gradients_in_batches():
        raise ValueError("Choose the genes to measure: this SCIMAP Pro would read every gene at once.")
    bins = _whole(p, "bins", 10, 3, 50, "Distance bins")
    min_cells = _whole(p, "min_cells", 30, 3, 100000, "Fewest cells")
    far = p.get("max_distance")
    far = float(far) if far not in (None, "") else None
    if far is not None and far <= 0:
        raise ValueError("The farthest distance must be above 0, or empty to keep every cell.")
    near = float(p.get("min_distance") or 0)
    if far is not None and near >= far:
        raise ValueError("The nearest distance must be below the farthest.")
    # Logged values, never raw intensities or counts (the matrix every expression step reads).
    matrix, made = matrix_for(work, None, takes_log=False)
    types = _cell_types(p, roles, document, prefer=source)
    kwargs = {"reference": source, "referenceValue": value[0] if len(value) == 1 else value,
              "features": list(features), "layer": matrix["layer"], "nBins": bins, "maxDistance": far,
              "minCells": min_cells, "imageId": image, "label": label, **xy}
    if install.has_param("sp.spatialGradients", "groupBy"):
        # The same steps of distance in every image, so the images can be put on one plot; an image with a
        # handful of the structure's cells is left out, as Spatial distance leaves it out.
        kwargs.update(binBy="distance", minReference=min(GRADIENT_REFERENCE, min_cells),
                      **({"groupBy": types} if types else {}), **({"minDistance": near} if near else {}))
    elif near:
        raise ValueError("Nearest distance needs a newer SCIMAP Pro.")
    said = " or ".join(value)
    inputs["reference"] = said
    if types:
        inputs["labels"] = types
    return kwargs, made, {"names": list(features), "reference": said, "types": types}


#: The most values (cells times genes) read at once by a SCIMAP Pro that does not take the genes in batches: about 5 GB.
GRADIENT_VALUES = 200_000_000
#: Distance gradients reads an image only with this many cells of the structure in it.
GRADIENT_REFERENCE = 20


#: Boundaries' interface call (`sp.boundaryAnalysis`): a cell is on the interface or not.
INTERFACE, INTERIOR = "interface", "interior"


def _boundary(p, work, document, roles, source, label, image, xy, inputs):
    """Boundaries: `sp.boundaryAnalysis` on a partition of the tissue (ROIs, neighborhoods, aggregates), each
    image on its own; with cell labels, what each interface is made of. With Edge of, one region against everything
    around it, and each cell type scored there against its share of that side."""
    regions = _category_info(work).get(source)
    if regions is not None and len(regions) < 2:
        raise ValueError(f"{source} holds one region; an interface needs two to be between.")
    share = float(p.get("min_foreign", 25))
    if not 0 < share < 100:
        raise ValueError("Foreign neighbors is a percentage above 0 and below 100.")
    types = _cell_types(p, roles, document)
    if types == source:
        types = None
    if types:
        inputs["labels"] = types
    out = {"region": source, "phenotype": types, "graphMethod": "radius", "radius": float(p.get("radius", 30)),
           "minForeign": share / 100.0, "imageId": image, "label": label, **xy}
    focus = str(p.get("focus") or "").strip()
    if focus and install_has("sp.boundaryAnalysis", "focus"):
        if regions is not None and focus not in regions:
            raise ValueError(f"{focus} is not in {source}. Choose one of its regions in Edge of, or leave it empty.")
        out["focus"] = focus
        if types:
            out.update(tissueshare.asked("boundary", p, out["radius"]))
    return out


def _mixed_model(p, roles, work, document, source, label, image, inputs):
    """Mixed model: `tl.mixedModel` on a per-image value (each label's share, or a spatial step's result), the
    images nested in their patient (a random intercept), the group a fixed effect. Refused before the run, in
    plain words, when each patient has one image (Compare groups answers that), when a patient sits in two groups
    (a paired question), or with fewer than MIN_SAMPLES patients in a group (SCIMAP Pro's `minGroups`, passed
    as the same number). `(kwargs, display)`."""
    samples = columns_for("samples", roles, work)
    by, patient = p.get("by"), p.get("patient")
    if by and by not in samples:
        said = one_group(document, by) if by in roles else ""
        raise ValueError(said or gone(by, "samples", work))
    if patient and patient not in samples:
        raise ValueError(gone(patient, "samples", work))
    prefill = compare_prefill(document, work, roles)
    nested = prefill.get("replicate")
    patient = patient or (nested if nested and nested != image and nested != by else None)
    if patient is None:
        raise ValueError("Mixed model needs several images per patient, and a sample column naming each image's "
                         "patient (add it in Sample details). With one image per patient, use Compare groups.")
    by = by or (prefill.get("by") if prefill.get("by") != patient else None)
    if by is None:
        raise ValueError("Mixed model needs a sample column with two groups or more, such as condition; add it in "
                         "Sample details.")
    if by == patient:
        raise ValueError("Choose another column for Patient than the groups compared.")
    rows = _sample_rows(document)
    units = _units_of(document, work, patient)
    per_patient, arms, images = {}, {}, {}
    for img, unit in units.items():
        per_patient[unit] = per_patient.get(unit, 0) + 1
        group = str((rows.get(img) or {}).get(by) or "").strip()
        if group:
            arms.setdefault(unit, set()).add(group)
            images[group] = images.get(group, 0) + 1
    both = sorted(u for u, groups in arms.items() if len(groups) > 1)
    if both:
        raise ValueError(f"{both[0]} has images in {' and '.join(sorted(arms[both[0]]))} of {by}: a {patient} seen "
                         f"in both groups is a paired question. Use Compare groups with Paired by {patient}.")
    if per_patient and max(per_patient.values()) < 2:
        raise RunError("one_image_per_patient",
                       f"Each {patient} has one image: use Compare groups, which counts each {patient} once. A mixed "
                       f"model is for several images per {patient}. Compare groups also holds age or site equal (Adjusted for, `adjust`).",
                       {"reason": "one_image_per_patient", "patient": patient, "n": len(per_patient)},
                       title=f"One image per {patient}",
                       action={"label": "Add Compare groups", "kind": "add_step", "target": "compare"})
    tally = {}
    for unit, groups in arms.items():
        tally.setdefault(next(iter(groups)), set()).add(unit)
    tally = {g: len(u) for g, u in sorted(tally.items())}
    if tally and len(tally) < 2:
        raise ValueError(one_group(document, by) or f"{by} has one group: choose a sample column with two groups "
                                                     "or more.")
    if tally and min(tally.values()) < MIN_SAMPLES:
        raise too_few(by, tally, patient, work, describe=False)
    reference = str(p.get("reference") or "").strip() or None
    if reference and tally and reference not in tally:
        raise ValueError(f"{reference} is not a group of {by}: choose one of {', '.join(tally)}.")
    asked = p.get("covariate") or []    # one column, as a step saved before several could be held equal has it, or a list
    covariates = list(dict.fromkeys(str(c).strip() for c in ([asked] if isinstance(asked, str) else asked) if str(c).strip()))
    for covariate in covariates:
        if covariate not in columns_for("covariates", roles, work):
            raise ValueError(gone(covariate, "covariates", work))
        if covariate in (by, patient):
            raise ValueError("Adjusted for needs another column than the groups compared and the patient.")
    what = mixed_what(p)
    values = source
    if what == "result":
        found = columns_for("result", roles, work)
        values = p.get("result") or (_latest(found, document) if found else None)
        if values is None:
            raise ValueError("Model a spatial result after a spatial step, such as Spatial distance, has run.")
        if values not in found:
            raise ValueError(gone(values, "result"))
        inputs.pop("source", None)
        inputs["result"] = values
        # A plain distance, as ever; a share within a distance above chance where the step holds it, for more
        # cells of a kind alone raise it.
        near = resultpairs.step_of(document, values)[1] == resultpairs.NEAR
        read = resultpairs.describe(document, work, values, None if near else "distance")
        values += resultpairs.CHANCE if read["chance"] else ""
    inputs.update(by=by, patient=patient, **{f"covariate_{i + 1}": column for i, column in enumerate(covariates)})
    kwargs = {"values": values, "groupBy": by, "replicateBy": image, "nestedIn": patient,
              "covariates": covariates or None, "reference": reference, "minGroups": MIN_SAMPLES,
              "label": label}
    counts = sorted(per_patient.values())
    display = {"what": what, "groups": tally, "images": dict(sorted(images.items())),
               "per_patient": [counts[0], counts[-1]] if counts else [], "n_images": len(units),
               **({"result": read} if what == "result" else {})}
    return kwargs, display


def _fold_change(p, roles, work, document, source, label, image, inputs):
    """Fold change: `tl.foldChange`, each cell type's share in each To value over its share in the From values
    pooled, for values of the image column or of a sample column (its images' cells pooled per value). A ratio of
    one against another: no test. A value the column does not hold is refused, never dropped. `(kwargs, display)`."""
    asked = [p.get("from")] if isinstance(p.get("from"), str) else p.get("from") or ()
    images = {str(i) for i in work.get("images") or ()}
    # The sample column Compare groups would propose; the images when the reference named is one of them.
    by = p.get("by") or (image if asked and set(map(str, asked)) <= images else
                         compare_prefill(document, work, roles)["by"] or image)
    if by not in columns_for("replicates", roles, work):
        raise ValueError(gone(by, "replicates", work))
    have = _category_info(work).get(by) or ([str(i) for i in work.get("images") or ()] if by == image else [])

    def chosen(name):
        value = p.get(name)
        picked = [str(v).strip() for v in ([value] if isinstance(value, str) else value or ()) if str(v).strip()]
        unknown = [v for v in picked if have and v not in have]
        if unknown:
            raise ValueError(f"{by} has no {unknown[0]}: choose from {', '.join(have[:6])}"
                             + (", ..." if len(have) > 6 else "") + ".")
        return list(dict.fromkeys(picked))

    targets = chosen("to")
    # The first in order, as Compare groups' reference, until one is chosen.
    reference = chosen("from") or [v for v in have if v not in targets][:1]
    if not reference:
        raise ValueError(f"Choose the reference in From: one or more values of {by}.")
    both = [v for v in targets if v in reference]
    if both:
        raise ValueError(f"{both[0]} is in both From and To: a sample is not compared with itself.")
    if not targets and have and not [v for v in have if v not in reference]:
        raise ValueError(f"Every value of {by} is in From: there is nothing left to compare with it.")
    normalize = p.get("normalize", True)
    normalize = normalize if isinstance(normalize, bool) else str(normalize).lower() not in ("false", "0", "no")
    inputs["by"] = by
    kwargs = {"fromGroup": reference, "toGroup": targets or None, "imageId": by, "phenotype": source,
              "normalize": normalize, "label": label}
    return kwargs, {"from": reference, "to": targets, "pooled": by != image}


def _name_column(document, work, roles, by) -> str | None:
    """A sample column naming each image ("P01"): one value per image, named for the unit. Used to label the bars
    "P01 · reactive" (BIOLOGIST-R5-11); None when there is none."""
    _c, tallies, _g = _tallies(document, work, roles)
    for column, (counts, _m) in tallies.items():
        if column != by and counts and max(counts.values()) == 1 and _UNIT_NAME.search(str(column)):
            return column
    return None


def _markers(chosen, work):
    """The markers a step uses: the user's choice, else every marker that is not
    a nuclear stain (an image's DNA channel; genes such as DNAJB1 are not
    stains). None when that is every marker (no argument passed)."""
    every = list(work.get("markers") or [])
    if chosen:
        picked = [m for m in chosen if m in every]
    elif _rna(work):
        picked = every
    else:
        picked = [m for m in every if not NUCLEAR.search(m)]
    return None if picked == every or not picked else picked


def _recipe(said, function) -> dict:
    """What SCIMAP Pro's standard workflow passes `function` on this data, the step's own names left out."""
    if not said:
        return {}
    from plexora.plugins.scimap.server import modes

    return {k: v for k, v in modes.recipe_args(said, function).items() if k not in ("label", "imageId")}


def _field_defaults(said, tool_id) -> dict:
    from plexora.plugins.scimap.server import modes

    return modes.field_defaults(said, tool_id)


def _matrix_chip(kwargs, work) -> list:
    """The matrix a step read, named whenever the call names one."""
    if "layer" not in kwargs:
        return []
    layer = kwargs.get("layer") or "X"
    return [f"Matrix {layer}" + (", logged" if kwargs.get("log") else "")]


def _run_unit(k, work) -> str:
    """The unit a spatial run's distances are in: µm when the data's coordinates are, or when the run read the
    per-image µm columns `pp.micronCoordinates` wrote (images of different pixel sizes); else px."""
    from plexora.plugins.scimap.server import units

    converted = str((k or {}).get("xCoordinate") or "") == units.X_UM
    return "µm" if converted or (work or {}).get("coordinate_unit") == "um" else "px"


def length_said(value, k, work) -> str:
    """A run's length as people read it: "10 µm" where the size of a pixel is known, else "30 px"."""
    from plexora.plugins.scimap.server import units

    unit = _run_unit(k, work)
    per = units.per_px(work) if unit == "px" else None
    return f"{units.shown(value, per)} µm" if per else f"{float(value):g} {unit}"


def _across_chip(eff, work) -> list:
    """The replicates a spatial step tested its pairs across: ["Across 33 patients"], or nothing."""
    across = (eff or {}).get("across") or {}
    if not across.get("n"):
        return []
    from plexora.plugins.scimap.server import headlines, lexicon

    one, many = headlines._replicate_word(across.get("replicate"),
                                          lexicon.words((work or {}).get("data_mode")).get("sample") or "image")
    return [f"Across {across['n']} {headlines.plural(int(across['n']), one, many)}"]


def _radius_chip(k, work) -> str:
    """A radius in the unit the run measured in."""
    return f"Radius {length_said(k.get('radius') or 0, k, work)}"


def _pseudobulk_chips(k, work=None) -> list:
    """The settings line of an `sp.roiPseudobulkDE` run (Expression between ROIs, Marker expression's
    comparison)."""
    out = [f"{k.get('target')} against {k.get('reference') or 'the rest'}", _once(k.get("replicateBy"), work)]
    if k.get("pairBy"):
        out.append(f"Paired by {'image' if k['pairBy'] == 'imageid' else k['pairBy']}")
    if k.get("aggregate"):
        out.append("Summed counts" if k["aggregate"] == "sum" else "Mean intensity")
    if k.get("cellType"):
        out.append(f"By cell type: {k['cellType']}")
    return out


def _rep_words(rep) -> str:
    """A corrected representation as the settings line says it: "the Harmony-corrected values", never its key."""
    from plexora.plugins.scimap.server import headlines

    return "the " + headlines.column_title(rep)


def _feature(work) -> str:
    """One feature of this data in words: a marker, or a gene on counts."""
    from plexora.plugins.scimap.server import lexicon

    return lexicon.words((work or {}).get("data_mode"))["feature"]


def _once(column, work) -> str:
    """What is counted once, in words: the image, not the name of its column."""
    return f"Each {'image' if str(column) in ('imageid', str((work or {}).get('image_column'))) else column} once"


def chips(tool_id, eff, work, ran=None) -> list:
    """The settings line under a completed step's title. `ran` is the run's
    recorded lineage: what SCIMAP Pro reports it read wins over the form."""
    from plexora.plugins.scimap.server import registry

    entry = registry.added(tool_id)
    if entry is not None and entry.chips is not None:
        return list(entry.chips(eff, work))
    k = eff.get("kwargs") or {}
    out = []
    n_markers = len(work.get("markers") or [])
    graph = next((t["name"] for t in (ran or {}).get("reads") or [] if t.get("slot") == "obsp"), None)
    if tool_id == "cluster":
        if k.get("method") == "leiden":
            out += ["Leiden", f"Resolution {k.get('leidenResolution', 1.0):g}"]
        else:
            out += ["k-means", f"{k.get('k')} clusters"]
        if k.get("subCluster"):
            out.append(f"Splits {', '.join(k.get('subClusterGroup') or ()) or 'every group'} of {k['subCluster']}")
        used = len(k.get("subsetMarkers") or []) or n_markers
        said = eff.get("graph") or {}
        # What was read: the graph it partitioned, or the matrix it built its
        # own graph over (COMPUTATIONAL-03, COMPUTATIONAL-R5-09, POWER-USER-R5-04).
        partitioned = bool(graph) if ran is not None else (said.get("from") in ("step", "file"))
        if k.get("useRep"):
            # A Batch correction's representation, over a graph of its own.
            partitioned = True
            out.append(f"On {_rep_words(k['useRep'])}"
                       + (f", graph of {k['leidenNearestNeighbors']} neighbors" if k.get("leidenNearestNeighbors")
                          else ""))
        elif partitioned and said.get("from") == "file":
            # QA-R5-03: never called a PCA & neighbors graph when no step built it.
            iso = int(said.get("isolated") or 0)
            out.append("On the neighbor graph that came with the file"
                       + (f", {iso:,} cell{'' if iso == 1 else 's'} without neighbors" if iso else ""))
        elif partitioned:
            words = [f"{said['neighbors']} neighbors" if said.get("neighbors") else None,
                     said.get("features"), f"layer {said['layer']}" if said.get("layer") else None]
            words = [w for w in words if w]
            out.append("On the PCA & neighbors graph" + (f" ({', '.join(words)})" if words else ""))
        else:
            out.append(f"1 {_feature(work)}" if n_markers == 1 else f"{used} of {n_markers} {_feature(work)}s")
            left = [m for m in work.get("markers") or [] if m not in set(k.get("subsetMarkers") or ())] \
                if k.get("subsetMarkers") and len(work.get("markers") or []) - used <= 3 else []
            left = [m for m in left if not is_stain(m, work)]
            if left:
                out.append("Without " + ", ".join(left))
            if k.get("method") == "leiden" and k.get("leidenNearestNeighbors"):
                out.append(f"Graph of {k['leidenNearestNeighbors']} neighbors"
                           + (f" over {k['nPcs']} PCs" if k.get("nPcs") else ""))
        out.append(f"Seed {k.get('randomState', 0)}")
        out.append("Fit on a sample of large tables" if k.get("fitSample") == "auto" else "Fit on every cell")
        if not partitioned:
            made = next((b for b in eff.get("before") or () if b.get("key") in ("pp.transform", "pp.log1p")), None)
            # D7: the layer it read, and that the step made it from the raw values.
            out += ([f"Matrix {k.get('layer')}, logged from {(made.get('kwargs') or {}).get('layer') or 'X'}"]
                    if made else _matrix_chip(k, work))
    elif tool_id == "umap":
        out += [f"{k.get('nNeighbors')} neighbors", f"Minimum distance {k.get('minDist'):g}",
                "No seed" if k.get("randomState") is None else f"Seed {k.get('randomState')}"]
        out += [f"On {_rep_words(k['useRep'])}"] if k.get("useRep") else _matrix_chip(k, work)
    elif tool_id == "batch":
        shown = eff.get("display") or {}
        out += ["Harmony" if k.get("method") == "harmony" else "ComBat", f"Batch {k.get('batch')}",
                f"{len(shown['markers'])} of {n_markers} {_feature(work)}s"
                if shown.get("markers") and len(shown["markers"]) < n_markers else None,
                f"{shown.get('components')} components" if shown.get("components") else None,
                f"Mixing strength {k['theta']:g}" if k.get("theta") is not None else None,
                f"Checked on {shown['labels']}" if shown.get("labels") else None]
        out = [w for w in out if w]
    elif tool_id in ("distance",):
        out += [f"From {k.get('phenotype')}", k.get("summary", "median").capitalize()]
        if k.get("within"):
            out.append(f"Within {length_said(k['within'], k, work)}")
        if k.get("nPerms"):
            out.append(f"{int(k['nPerms'])} shuffles")
        out += _across_chip(eff, work)
    elif tool_id == "interaction":
        out += [f"From {k.get('phenotype')}",
                _radius_chip(k, work) if k.get("graphMethod", k.get("method")) == "radius" else f"{k.get('knn')} nearest",
                f"{k.get('nPerms', k.get('permutation'))} permutations", f"Seed {k.get('randomState')}"]
        if k.get("areaSize"):
            out.append(f"Areas {length_said(k['areaSize'], k, work)}")
        if k.get("fixed"):
            out.append(f"{', '.join(str(v) for v in k['fixed'])} held in place")
        out += _across_chip(eff, work)
    elif tool_id == "neighborhoods":
        out += [f"From {k.get('phenotype')}",
                _radius_chip(k, work) if k.get("graphMethod") == "radius" else f"{k.get('knn')} nearest",
                f"{k.get('nDomains')} neighborhoods", f"Seed {k.get('randomState')}"]
    elif tool_id in ("composition", "expression"):
        inputs = eff.get("inputs") or {}
        by = inputs.get("by") if tool_id == "composition" else None
        split = inputs.get("split") if tool_id == "composition" else None
        group = k.get("groupBy") if eff.get("key") is None else inputs.get("source")
        if eff.get("key") == "sp.roiPseudobulkDE":
            out += [f"By {group}"] + _pseudobulk_chips(k, work)
        else:
            out += [f"By {group}", f"Per {split}" if split else (f"Per image, by {by}" if by else "Per image")]
        if eff.get("key") == "sp.roiEnrichment":
            out.append(f"Against {k['reference']}" if k.get("reference") else "Against the whole image")
            if k.get("omit"):
                out.append(f"Without {', '.join(k['omit'])}")
            if k.get("measure") == "density":
                out.append("Per mm²")
            if inputs.get("replicate"):
                out.append(_once(inputs["replicate"], work))
    elif tool_id == "name_groups":
        rename = k.get("rename") or {}
        n = sum(len(v) for v in rename.values())
        out += [f"From {k.get('fromColumn')}", f"{n} named" if n == len(rename) else f"{n} groups into {len(rename)} names"]
    elif tool_id == "markers":
        out += [f"By {k.get('groupBy')}", {"wilcoxon": "Wilcoxon"}.get(k.get("method"), "t-test")]
        out += _across_chip(eff, work)
    elif tool_id == "celltypes":
        # The rules table: `phenotype=` before SCIMAP Pro 0.1.38, `workflow=` with method="classic" after.
        table = k.get("phenotype") if "phenotype" in k else (k.get("workflow") if k.get("method") == "classic"
                                                              else None)
        if table is None and isinstance(k.get("workflow"), dict):
            # Strict rules: the workflow tree's cell types (each row of the table).
            def count(nodes):
                return sum(1 + count(n.get("children")) for n in nodes or ())
            n = count(k["workflow"].get("types"))
            out += [f"{n} cell type" + ("" if n == 1 else "s"), "Gates from Plexora"]
        elif table is None:
            # The Cell Type Builder's Automatic route: SCIMAP Pro's automatic mode, no table.
            out += ["Automatic" + "".join(f" · {k[x]}" for x in ("tissue", "species") if k.get(x)),
                    "Gates from Plexora"]
        else:
            rows = ((table or {}).get("__frame__") or {}).get("rows") or []
            out += [f"{len(rows)} rule" + ("" if len(rows) == 1 else "s"), "Gates from Plexora"]
        fit = eff.get("gmm_gates") or {}
        if fit.get("read"):
            # Gates pp.rescale fitted by GMM for markers the calls or rules read (Use GMM gates, on either route).
            out.append("GMM gates: " + marker_list(sorted(fit["read"]), 3))
        if fit.get("unread"):
            n = len(fit["unread"])
            out.append(f"{n} unread marker{'' if n == 1 else 's'} gated by GMM")
        if eff.get("read_as"):
            # A unique match applied to a name written otherwise than the panel (QA-R5-02).
            read = eff["read_as"]
            out.append("Read " + ", ".join(read[:3]) + (f" and {len(read) - 3} more" if len(read) > 3 else ""))
    elif tool_id == "compare":
        if (eff.get("display") or {}).get("described"):
            out += [f"By {(eff.get('inputs') or {}).get('by')}", f"Shares of {k.get('groupBy')}",
                    "Not tested"]
        elif k.get("what") == "result":
            read = (eff.get("display") or {}).get("result") or {}
            source = (eff.get("inputs") or {}).get("result") or k.get("values")
            if read.get("tool") == "density":
                source = f"{(eff.get('inputs') or {}).get('source')} per mm²"
            out += [f"By {k.get('groupBy')}", (source if read.get("tool") == "density" else f"From {source}")
                    + (", against chance" if read.get("chance") else ""),
                    _once(k.get("replicateBy"), work)]
        elif k.get("what") == "expression":
            n = len(k.get("values") or ()) if isinstance(k.get("values"), list) else 1
            out += [f"By {k.get('groupBy')}", f"{n} marker" + ("" if n == 1 else "s"),
                    _once(k.get("replicateBy"), work)] + _matrix_chip(k, work)
        elif k.get("what") == "score":
            from plexora.plugins.scimap.server import headlines

            of = headlines.without_place(k.get("values"), k)
            out += [f"By {k.get('groupBy')}"] + ([of] if headlines.in_pairs(k) else [f"Mean of {of}", _once(k.get("replicateBy"), work)])
        else:
            out += [f"By {k.get('groupBy')}", f"Share of {k.get('values')}", _once(k.get("replicateBy"), work)]
        if (eff.get("display") or {}).get("without"):
            out.append("Without " + " and ".join(map(str, eff["display"]["without"])))
        if k.get("pairBy"):
            out.append(f"Paired by {'image' if k['pairBy'] == 'imageid' else k['pairBy']}")
        if k.get("strataBy"):
            out.append(f"Within each {k['strataBy']}")
        if k.get("covariates"):
            out.append("Adjusted for " + ", ".join(str(c) for c in k["covariates"]))
        if k.get("reference"):
            out.append(f"Against {k['reference']}")
    elif tool_id == "association":
        inputs = eff.get("inputs") or {}
        what = _tested_chip(eff, k.get("features"))
        out += [f"Outcome {k.get('response')}", what, _once(k.get("replicateBy"), work)]
        if k.get("responder"):
            out.append(f"Responding: {k['responder']}")
        if k.get("covariates"):
            out.append("Adjusted for " + ", ".join(str(c) for c in k["covariates"]))
    elif tool_id == "survival":
        inputs = eff.get("inputs") or {}
        what = _tested_chip(eff, k.get("feature"))
        out += [f"Time {inputs.get('time') or k.get('time')}", f"Event {inputs.get('event') or k.get('event')}",
                f"Groups {inputs['group']}" if inputs.get("group") else what, _once(k.get("replicateBy"), work)]
        adjust = (eff.get("display") or {}).get("adjust")
        if adjust:
            out.append("Adjusted for " + ", ".join(str(c) for c in adjust))
    elif tool_id == "normalize":
        scaled = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.normalizeTotal"),
                      {})
        out += [f"{float(scaled.get('targetSum') or 10000):,.0f} counts per cell", "log1p",
                f"Into layer {LOG_LAYER}"]
    elif tool_id == "pca":
        pca = next((s.get("kwargs") or {} for s in eff.get("before") or () if s.get("key") == "pp.pca"), {})
        out += [f"{pca.get('nComps')} components", "Variable genes" if pca.get("useHighlyVariable") else "Every gene",
                f"{k.get('nNeighbors')} neighbors"]
    elif tool_id == "svg":
        out += ["Geary's C" if k.get("method") == "geary" else "Moran's I",
                _radius_chip(k, work) if k.get("graphMethod") == "radius" else f"{k.get('knn')} nearest",
                f"{len(k['genes'])} genes" if k.get("genes") else "Every gene"]
        if k.get("groupBy"):
            out.append(f"Within each {k['groupBy']}")
        out += _across_chip(eff, work)
    elif tool_id == "regions":
        used = eff.get("regions") or {}
        cats = list(used.get("categories") or [])
        n = len(used.get("features") or [])
        out += [f"{n} ROI" + ("" if n == 1 else "s"),
                (", ".join(cats[:3]) + (f" and {len(cats) - 3} more" if len(cats) > 3 else "")) if cats else "QC only"]
        if used.get("columns"):
            out.append("In " + ", ".join(used["columns"]))
        # An older notebook's rule for cells in two ROIs.
        ruled = {"smallest": "Overlaps: smallest ROI", "order": "Overlaps: category order"}.get(used.get("overlap"))
        if ruled:
            out.append(ruled)
        if used.get("qc"):
            out.append(f"QC in {used.get('qc_column') or str(eff.get('label')) + '_qc'}")
    elif tool_id == "subset":
        out += list(eff.get("conditions") or [])
    elif tool_id == "region_enrichment":
        out += [f"Regions {k.get('roi')}", f"Of {k.get('feature')}", "Per image"]
    elif tool_id == "proximity":
        out += [f"From {k.get('phenotype')}", " + ".join(str(t) for t in k.get("proximity") or ()),
                _radius_chip(k, work), "Per image"]
        out.append(("Against chance" + (f", {', '.join(k['fixed'])} held in place" if k.get("fixed") else ""))
                   if k.get("radii") else "No test")
    elif tool_id == "polarization":
        markers = list(k.get("markers") or ())
        out.append(marker_list(markers, 3) if markers else "No marker")
        if eff.get("key") == "sp.spatialPolarization":
            if k.get("toward"):
                out.append(f"Toward each type of {k['toward']}")
            else:
                out.append("Toward each other")
            if k.get("groupBy"):
                out.append(f"By {k['groupBy']}")
            if k.get("roi"):
                out.append(f"Per {k['roi']}")
            out.append("Touching" if k.get("graphMethod") == "contact" else _radius_chip(k, work))
            if k.get("gates") is False:
                out.append("Gates off")
            out.append("Per image")
        else:
            out.append("Measured only")
    elif tool_id == "aggregates":
        out += [f"From {k.get('phenotype')}", f"Purity {k.get('purity')}%", _radius_chip(k, work)]
        if int(k.get("minPatch") or 1) > 1:
            out.append(f"At least {k['minPatch']} cells")
        out.append(("Against chance" + (f", {', '.join(k['fixed'])} held in place" if k.get("fixed") else ""))
                   if k.get("purities") else "No test")
    elif tool_id == "hotspots":
        marker = (eff.get("inputs") or {}).get("marker")
        values, shown = k.get("values") or (), eff.get("display") or {}
        out += [", ".join([marker] if isinstance(marker, str) else marker) if marker else
                (f"{', '.join(values)} of {k.get('feature')}" if values else f"Every type of {k.get('feature')}"),
                "Getis-Ord", _radius_chip(k, work), f"False discovery rate {float(k.get('alpha') or 0.05):g} per image"]
        if shown.get("together"):
            least, n = int(shown.get("at_least") or 0), len(k.get("together") or ())
            out.append("All at once" if least == n else f"At least {least} at once")
        if k.get("overlap"):
            out.append("Against chance" + (f", {', '.join(k['fixed'])} held in place" if k.get("fixed") else ""))
    elif tool_id == "gradients":
        n = len(k.get("features") or ())
        value = k.get("referenceValue")
        value = " or ".join(value) if isinstance(value, (list, tuple)) else value
        out += [f"From {value} of {k.get('reference')}", f"{n} marker{'' if n == 1 else 's'}",
                f"{int(k.get('nBins') or 10)} bins"]
        if k.get("groupBy"):
            out.append(f"In each {k['groupBy']}")
        if k.get("minDistance"):
            out.append(f"Beyond {length_said(k['minDistance'], k, work)}")
        if k.get("maxDistance") is not None:
            out.append(f"Within {length_said(k['maxDistance'], k, work)}")
        out += ["Spearman", "Per image"]
    elif tool_id == "boundary":
        out += [f"Regions {k.get('region')}"]
        if k.get("phenotype"):
            out.append(f"Cell types {k.get('phenotype')}")
        if k.get("focus"):
            out.append(f"Edge of {k['focus']}")
        if k.get("stretch"):
            out.append(f"Stretches {length_said(k['stretch'], k, work)}")
        across = _across_chip(eff, work)
        out += [_radius_chip(k, work), f"Foreign {100 * float(k.get('minForeign') or 0.25):g}%", "Per image",
                *(across or ["No test"])]
    elif tool_id == "mixed_model":
        inputs = eff.get("inputs") or {}
        what = f"From {inputs['result']}" if inputs.get("result") else f"Share of {k.get('values')}"
        out += [f"By {k.get('groupBy')}", what, f"Images within each {k.get('nestedIn')}"]
        if k.get("covariates"):
            out.append("Adjusted for " + ", ".join(str(c) for c in k["covariates"]))
        if k.get("reference"):
            out.append(f"Against {k['reference']}")
    elif tool_id == "fold_change":
        ref = list(k.get("fromGroup") or ())
        to = list(k.get("toGroup") or ())
        out += [f"Of {k.get('phenotype')}",
                "From " + (", ".join(ref[:2]) + (f" and {len(ref) - 2} more" if len(ref) > 2 else "")),
                ("To " + ", ".join(to[:2]) + (f" and {len(to) - 2} more" if len(to) > 2 else "")) if to
                else "To every other"]
        if k.get("imageId") and k.get("imageId") != ((work or {}).get("image_column") or "imageid"):
            out.append(f"Cells pooled by {k['imageId']}")
        out += ["Shares" if k.get("normalize", True) else "Raw counts", "No test"]
    elif tool_id == "region_expression":
        out += _pseudobulk_chips(k, work)
    elif tool_id == "quality":
        checks = eff.get("checks") or {}
        strict = (checks.get("position") or {}).get("default_mads") or k.get("nDeviations", 5.0)
        word = {7.0: "Lenient", 5.0: "Standard", 3.0: "Strict"}.get(float(strict), "Custom")
        out += [word, "Edge cells suggested out" if k.get("dropEdge") else "Edge cells suggested kept"]
        if checks.get("image"):
            n = len(checks["image"])
            out.append(f"Image QC of {n} image" + ("" if n == 1 else "s"))
        for skip in checks.get("image_skipped") or []:
            out.append(f"Image QC of {skip['project']} not applied: {skip['why']}")
        measured = [w for w in ("size" if checks.get("size") else None, checks.get("dna"),
                                "transcripts" if checks.get("transcripts") else None,
                                "control share" if checks.get("controls") else None) if w]
        if measured and checks.get("per_image"):
            out.append(f"{checks.get('mads', 5.0):g} MADs per image: " + ", ".join(measured))
            if checks.get("image_mads"):
                out.append(f"Whole images: {checks['image_mads']:g} MADs")
        elif measured:
            out.append(f"Extreme {checks.get('tail', 1.0):g}% of " + " and ".join(measured))
        if (checks.get("cycles") or {}).get("column"):
            out.append("Cycles checked")
        if checks.get("artifacts"):
            out.append("Folds and artifacts checked")
        moved = checks.get("moved") or {}
        if moved:
            names = {"small": "Too small", "large": "Too large", "dna": "Faint nucleus", "transcripts": "Transcript count",
                     "controls": "Control probes", "crowded": "Crowded", "isolated": "Isolated"}
            said = [f"{names.get(key, key)} {value:g} " + ("neighbors" if key == "isolated" else "MADs")
                    for key, value in moved.items()]
            out.append("Moved in the QC review: " + ", ".join(said))
    from plexora.plugins.scimap.server import labelbasis

    # WP36 (BIOLOGIST-R5-01): a step on the leave-out Subset says what it left out.
    said = labelbasis.chip(work) if tool_id in labelbasis.SPATIAL else None
    if said:
        out.append(said)
    for name, value in (eff.get("extra") or {}).items():
        out.append(f"{name} = {value!r}")
    return out


# Tools that arrive whole, through the registry (registry.register): last, once everything above exists.
from plexora.plugins.scimap.server import functionstep  # noqa: E402

functionstep.install()

from plexora.plugins.scimap.server import plotstep  # noqa: E402

plotstep.install()

from plexora.plugins.scimap.server import pystep  # noqa: E402

pystep.install()

from plexora.plugins.scimap.server import outlinestep  # noqa: E402

outlinestep.install()
