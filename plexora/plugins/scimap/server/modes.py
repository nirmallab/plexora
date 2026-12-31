"""Which tools a notebook lists, in which words, with which defaults and in which order -- as SCIMAP Pro says.

Plexora orchestrates; SCIMAP Pro decides. For the notebook's data this module
asks SCIMAP Pro three things, once per file state (`advice`):

    catalog.datafacts.roadmap   which catalogue analyses fit the data: a tool whose
                                analysis is `not_applicable` is not listed
    catalog.datafacts.recipe    the standard workflow for the data (st-cell, st-spot,
                                imaging-single ...): each counts step's default arguments
                                and the order "Suggested next" offers them in
    catalog.datafacts.facts     what the data is (inside the roadmap's answer): the words

Plexora's part is only the wiring -- which tool carries out which catalogue
analysis (`ANALYSIS`) and makes which call (`FUNCTIONS`), how a field maps to
an argument (`FIELD_ARGS`) -- and the wording (`TEXT`, `lexicon`). On a SCIMAP
Pro without these functions (0.1.28) nothing is hidden, nothing is reordered,
and the counts tools say they need a newer SCIMAP Pro.
"""

from __future__ import annotations

import copy
import json
import os
import threading

from plexora.plugins.scimap.server import facts, lexicon, tools

#: The catalogue analysis each tool carries out: `catalog.datafacts.roadmap` says whether it fits the data. A tool with none
#: is always listed.
ANALYSIS = {"gating": "annotate-cells-gating", "celltypes": "annotate-cells-gating",
            "normalize": "normalize-counts", "pca": "reduce-dimensions",
            "cluster": "cluster-expression", "markers": "rank-markers", "umap": "embed-umap",
            "name_groups": "rename-labels", "composition": "describe-composition",
            "distance": "measure-distances", "interaction": "test-cooccurrence",
            "neighborhoods": "detect-domains", "svg": "spatially-variable-features",
            "compare": "compare-composition", "quality": "spatial-qc",
            "proximity": "proximity-score", "aggregates": "find-aggregates", "hotspots": "spatial-hotspots",
            "gradients": "spatial-gradients", "boundary": "boundary-analysis",
            "mixed_model": "compare-feature", "fold_change": "describe-composition",
            "polarization": "measure-polarization"}
#: The tool that makes each call a recipe step names: how a recipe's order becomes "Suggested next".
FUNCTIONS = {"pp.normalizeTotal": "normalize", "pp.transform": "normalize", "pp.log1p": "normalize",
             "pp.highlyVariableGenes": "pca", "pp.pca": "pca", "pp.neighbors": "pca",
             "tl.cluster": "cluster", "sc.rankFeatures": "markers", "tl.umap": "umap",
             "sp.spatiallyVariableFeatures": "svg", "sp.spatialDomains": "neighborhoods",
             "sp.spatialCooccurrence": "interaction", "sp.spatialDistance": "distance",
             "tl.compareGroups": "compare", "sp.filterSpatialOutliers": "quality"}
#: A tool's field -> (the recipe call it sets, that call's argument), for the defaults a form opens with.
#: `"@name"` reads the recipe's parameters instead (`maxDistance`: a neighborhood's reach in the coordinates'
#: own units, from the cells' spacing).
FIELD_ARGS = {
    "normalize": {"target": ("pp.normalizeTotal", "targetSum")},
    "pca": {"components": ("pp.pca", "nComps"), "variable": ("pp.pca", "useHighlyVariable"),
            "neighbors": ("pp.neighbors", "nNeighbors")},
    # No "cluster" entry: the notebook's own Leiden resolution (tools.LEIDEN_RESOLUTION,
    # 0.6) holds; SCIMAP Pro's imaging workflow says 1.0, which over-splits most
    # panels (owner, 2026-12-05).
    "svg": {"method": ("sp.spatiallyVariableFeatures", "method"),
            "graph": ("sp.spatiallyVariableFeatures", "graphMethod"),
            "knn": ("sp.spatiallyVariableFeatures", "knn"), "radius": (None, "@maxDistance")},
    "interaction": {"radius": (None, "@maxDistance")},
    "neighborhoods": {"radius": (None, "@maxDistance")},
    "quality": {"radius": (None, "@maxDistance")},
    "proximity": {"radius": (None, "@maxDistance")},
    "aggregates": {"radius": (None, "@maxDistance")},
    "hotspots": {"radius": (None, "@maxDistance")},
    "boundary": {"radius": (None, "@maxDistance")},
    # No "polarization" entry: its own 60 px (about two cell widths) holds; at one cell width most cells have two
    # neighbors or fewer and few can be scored (SCIMAP Pro's benchmark, 2026-12-14).
}
#: The tools added for counts data. On other data they are listed only when a SCIMAP Pro roadmap says they fit
#: (its catalogue lets spatially variable features apply to an image's markers); with no roadmap, not at all.
COUNTS_ONLY = frozenset({"normalize", "pca", "svg"})

#: Each tool's text with the words that change between kinds of data as `{slots}`. Filled for imaging, every
#: entry of a tool listed for imaging reads exactly as the tool table does (a test holds them to it).
TEXT = {
    "cluster": {"summary": "Groups {units} by their {feature} expression.",
                "fields": {"markers": {"label": "{Features}"}}},
    "umap": {"summary": "A two-dimensional map of the {units} by expression."},
    "markers": {"summary": "The {features} that set each cluster apart. Read before naming.",
                "fields": {"method": {"help": "Which statistic ranks the {features}. Cells are the unit, so it "
                                              "describes the groups and tests nothing."}}},
    "composition": {"name": "{Unit} composition", "summary": "How many {units} of each kind, per {sample}, ROI or "
                                                             "other group.",
                    "fields": {"source": {"label": "{Unit} labels"}}},
    "expression": {"name": "{Feature} expression",
                   "summary": "Mean {feature} expression of each group; between two ROIs, which {features} differ.",
                   "fields": {"markers": {"label": "{Features}"}}},
    "distance": {"summary": "How far each kind of {unit} is from the nearest {unit} of each other kind, and the share with one near.",
                 "fields": {"source": {"label": "{Unit} labels"}}},
    "interaction": {"summary": "Which kinds of {unit} are neighbors more, or less, often than by chance.",
                    "fields": {"source": {"label": "{Unit} labels"}}},
    "neighborhoods": {"summary": "Finds recurring mixtures of {unit} kinds around each {unit}.",
                      "fields": {"source": {"label": "{Unit} labels"}}},
    "compare": {"summary": "Tests a share, {feature}, measure or spatial result between sample groups, "
                           "counting each sample once.",
                "fields": {"markers": {"label": "{Features}", "help": "Leave empty to compare every {feature}."}}},
    "association": {"summary": "Tests a share, {feature}, measure or spatial result against a two-group outcome "
                               "(e.g. responders), counting each sample or patient once.",
                    "fields": {"markers": {"label": "{Features}", "help": "Leave empty to test every {feature}."}}},
    "survival": {"summary": "Tests a share, {feature}, measure, spatial result or sample group against time to an "
                            "event, counting each sample or patient once.",
                 "fields": {"markers": {"label": "{Features}", "help": "Leave empty to test every {feature}."}}},
    "regions": {"summary": "Labels each {unit} with its ROI. Draw ROIs here or in the viewer, or import "
                           "them; kept in sync."},
    "subset": {"summary": "Keeps the matching {units} as data for later steps. Nothing is deleted."},
    "region_enrichment": {"summary": "Which {identity}s are over- or under-represented in each ROI, "
                                     "{sample} by {sample}.",
                          "fields": {"source": {"label": "{Unit} labels"}}},
    "quality": {"summary": "Flags {units} image QC left out, isolated or crowded {units}, odd sizes, faint "
                           "nuclei, nuclei lost in later cycles, and stains that failed. Nothing is deleted.",
                "fields": {"radius": {"help": "How far around each {unit} its neighbors are counted."},
                           "strict": {"help": "How far from its {sample}'s usual crowding, size and stain a "
                                              "{unit} must be to be flagged."},
                           "image_qc": {"help": "Flag the {units} image QC excluded (artifacts, blur, lost tissue). "
                                                "{Sample}s with no QC are skipped."},
                           "cells": {"help": "Flag {units} far from their {sample}'s usual size and nuclear stain "
                                             "(on spatial RNA, transcripts and control share). Also flags "
                                             "{sample}s whose {units} differ as a whole."},
                           "edge": {"label": "Suggest leaving edge {units} out",
                                    "help": "Edge {units} are always measured; this sets what the review suggests "
                                            "for them. You decide in the review."}}},
    "normalize": {"summary": "Scales each {unit} to the same total count, then logs it, into a layer every later "
                             "step reads.",
                  "fields": {"target": {"label": "Counts per {unit}",
                                        "help": "Each {unit}'s counts are scaled to add up to this before the log. "
                                                "Near what the middle {unit} holds suits {units} with few counts."}}},
    "pca": {"summary": "Reduces the {features} to their main axes of variation and links each {unit} to the "
                       "{units} most like it: the graph clustering and UMAP read."},
    # `line`: the tool's card in the Advanced analysis library (tools.CARDS).
    "polarization": {"line": "Which proteins point toward which neighbors, inside each {unit}.",
                     "fields": {"source": {"label": "{Unit} labels"}}},
    "proximity": {"summary": "Where several {identity}s meet: how much of each {sample}, and whether that is "
                             "more than their numbers explain.",
                  "line": "Where several {identity}s meet, and whether more than by chance.",
                  "fields": {"source": {"label": "{Unit} labels"}}},
    "aggregates": {"summary": "Patches where one {identity} fills most of each {unit}'s neighborhood, such as "
                              "tumor nests or lymphoid aggregates: how many, how large, and whether more than by chance.",
                   "line": "Patches one {identity} fills, and whether more than by chance.",
                   "fields": {"source": {"label": "{Unit} labels"}}},
    "hotspots": {"summary": "Where {identity}s or {features} are concentrated (hot spots) or missing (cold spots, deserts), each and together, a p-value "
                            "per {unit} (Getis-Ord, per {sample}).",
                 "line": "Where {identity}s or {features} are concentrated, each and together.",
                 "fields": {"source": {"label": "{Unit} labels"},
                            "celltype": {"label": "{Identity}s", "noun": "{identity}s",
                                         "placeholder": "Every {identity}"},
                            "marker": {"label": "{Features}", "noun": "{features}",
                                       "need_text": "Choose the {features} to map"}}},
    "gradients": {"summary": "How each {feature} changes with distance from a structure, such as an ROI or a "
                             "{identity}, in all {units} and in each {identity}, tested across {sample}s.",
                  "line": "How {features} change with distance from a structure.",
                  "fields": {"markers": {"label": "{Features}",
                                         "help": "The {features} scored for a rise or fall with distance. Leave "
                                                 "empty for every {feature}."},
                             "labels": {"label": "{Identity}s",
                                        "help": "Each {feature} is also read inside each of these. Over all {units} "
                                                "a {feature} can seem to change only because one {identity} gets rarer."}}},
    "boundary": {"summary": "The {units} on the interface between two regions, and which {identity}s stand there.",
                 "line": "The {units} on the interface between two regions.",
                 "fields": {"labels": {"label": "{Unit} labels"}}},
    "mixed_model": {"summary": "Group differences with several {sample}s per patient, each patient's "
                               "kept together."},
    "fold_change": {"summary": "Each {identity}'s share against a reference, as a ratio. No test.",
                    "line": "Each {identity}'s share against a reference, as a ratio.",
                    "fields": {"source": {"label": "{Unit} labels"}}},
    "svg": {"name": "Spatially variable {features}",
            "summary": "Ranks the {features} whose expression is patterned in the tissue, and shows which only "
                       "follow a cell type.",
            "fields": {"markers": {"label": "{Features}", "help": "Leave empty to rank every {feature}."}}},
}


# -- SCIMAP Pro's advice for one notebook ----------------------------------------------------------------------

_cache: dict = {}
#: The last reading of each file, for a poll made while a step writes it.
_last: dict = {}
_lock = threading.Lock()


def advice(document, work) -> dict:
    """`{facts, states, recipe}` for the notebook's data, from SCIMAP Pro; cached on the data's file, its state,
    Plexora's records and the person's correction. `states` and `recipe` are empty when SCIMAP Pro has not read
    the data (no file yet, or a release without `catalog.datafacts.roadmap`).

    A full reading of a file is also kept beside the notebook (`keep`), under the file's path, modification
    time and size, the context and the feature count: the first open after a restart answers from there."""
    from plexora.plugins.scimap.server import keep

    infos = _infos(document)
    context = facts.context_for(infos, override=document.get("data_type"), working=document.get("working"))
    path = _data_path(work, infos)
    try:
        from plexora.api import records

        stamp = records.records_stamp()
    except Exception:  # noqa: BLE001
        stamp = None
    mtime = _mtime(path)
    key = json.dumps([path, mtime, context, stamp], sort_keys=True, default=str)
    with _lock:
        if key in _cache:
            return _cache[key]
    n_features = _n_features(work, infos)
    where = keep.folder(document.get("id")) if path else None
    file_key = keep.file_key(path) if where is not None else None
    kept_key = [file_key, context, n_features] if file_key and file_key[1] == mtime else None
    name = f"advice:{path}"
    kept = keep.load(where, name, kept_key)
    if isinstance(kept, dict) and set(kept) == {"facts", "states", "recipe"}:
        return _remember(key, path, kept)
    # SCIMAP Pro opens the file to read it. While a step writes it, HDF5
    # refuses that step's write if anyone else holds a handle: never read
    # it then; answer from the last reading of this file instead.
    from plexora.plugins.scimap.server import working

    held = None
    if path and str(path).endswith((".h5ad", ".h5")):
        held = working.read_lock(path)
        if held is None:
            with _lock:
                return _last.get(path) or {"facts": None, "states": {}, "recipe": {}}
    try:
        with _lock:
            if key in _cache:  # another request read it while this one waited
                return _cache[key]
        # Or kept it: the same file and context read under other records (a project opened meanwhile).
        kept = keep.load(where, name, kept_key)
        if isinstance(kept, dict) and set(kept) == {"facts", "states", "recipe"}:
            return _remember(key, path, kept)
        found, complete = _reading(path, context, n_features)
        # Kept before the file is let go of: a request waiting on it finds this reading, not none.
        if complete:
            keep.save(where, name, kept_key, found)
        return _remember(key, path, found)
    finally:
        if held is not None:
            held.release()


def _remember(key, path, found) -> dict:
    with _lock:
        if len(_cache) > 32:
            _cache.clear()
        _cache[key] = found
        if path:
            _last[path] = found
    return found


def _n_features(work, infos):
    counts = {len(i.get("markers") or ()) for i in infos if i.get("markers")}
    return len((work or {}).get("markers") or ()) or (counts.pop() if len(counts) == 1 else None)


def _read(path, context, work, infos) -> dict:
    return _reading(path, context, _n_features(work, infos))[0]


def _reading(path, context, n_features) -> tuple[dict, bool]:
    """`(advice, complete)`: complete when SCIMAP Pro read the file, so the reading may be kept."""
    from plexora.plugins.scimap.server import install

    out = {"facts": None, "states": {}, "recipe": {}}
    complete = False
    if path and install.supports("advice"):
        try:
            import scimappro as sm

            resolved = sm.catalog.datafacts.roadmap(path, context=context)
            out["facts"] = facts.reduce(resolved.get("dataset_facts") or {})
            out["states"] = {k: v.get("state") for k, v in (resolved.get("states") or {}).items()}
            out["recipe"] = _recipe(sm, path, context)
            complete = True
        except Exception:  # noqa: BLE001 -- the notebook still opens, with every tool listed
            out["facts"] = None
    if out["facts"] is None:
        out["facts"] = facts.detect(None, context=context, n_features=n_features)
        complete = False
    return out, complete


_recipes: dict = {}


def _recipe(sm, path, context) -> dict:
    """`catalog.datafacts.recipe`, kept per file and context: the workflow a dataset gets does not change step by step, and
    reading its parameters measures the cells' spacing."""
    key = json.dumps([path, context], sort_keys=True, default=str)
    if key not in _recipes:
        if len(_recipes) > 16:
            _recipes.clear()
        _recipes[key] = sm.catalog.datafacts.recipe(path, context=context)
    return _recipes[key]


def _data_path(work, infos) -> str | None:
    """The AnnData SCIMAP Pro reads: the working file once prepared, else the project's own (a 10x conversion)."""
    if work and work.get("exists") and work.get("path"):
        return str(work["path"])
    tables = [str(i.get("table") or i.get("src") or "") for i in infos]
    if len(tables) == 1 and tables[0].endswith(".h5ad") and os.path.exists(tables[0]):
        return tables[0]
    return None


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns if path else None
    except OSError:
        return None


# -- what the page and the tools are given ---------------------------------------------------------------------

#: The tools that read where cells are. Without positions (owner, 2026-12-18: such a table is prepared for
#: expression-only steps) they are not listed, roadmap or not: the region tools and density have no
#: catalogue analysis to be judged by.
NEEDS_POSITIONS = frozenset({"regions", "region_enrichment", "region_expression", "density", "distance",
                             "interaction", "neighborhoods", "svg", "quality", "proximity", "aggregates",
                             "hotspots", "gradients", "boundary", "polarization"})


def hidden(said, work=None) -> frozenset:
    """The tools SCIMAP Pro says do not fit the data: their analysis is `not_applicable`. With no roadmap, the
    counts-only tools on data that is not counts. Given the working file's record (`work`), and its cells have
    no positions: every tool that reads them (`NEEDS_POSITIONS`)."""
    from plexora.plugins.scimap.server import pieces

    off = frozenset()
    if pieces.no_positions(work):
        off = NEEDS_POSITIONS
    states = (said or {}).get("states") or {}
    if states:
        return off | frozenset(t for t, a in ANALYSIS.items() if states.get(a) == "not_applicable")
    mode = ((said or {}).get("facts") or {}).get("mode")
    return off | (frozenset() if str(mode or "").startswith("st-") else COUNTS_ONLY)


def catalog(said, work=None) -> list:
    """`tools.describe(shortcuts=True)` for this notebook: the tools that fit, in its words, opening with
    SCIMAP Pro's defaults for its data. A shortcut row goes with the tool it opens. `work`, the working file's
    record: without positions, no tool that reads them (`NEEDS_POSITIONS`)."""
    mode = ((said or {}).get("facts") or {}).get("mode")
    leave_out = hidden(said, work)
    leave_out = leave_out | {s for s, row in tools.SHORTCUTS.items() if row["opens"] in leave_out}
    defaults = field_defaults_all(said)
    out = []
    for category in tools.describe(shortcuts=True):
        listed = [_for_mode(_worded(tool, mode, defaults.get(tool["id"]) or {}), mode)
                  for tool in category["tools"] if tool["id"] not in leave_out]
        if listed:
            out.append({**category, "tools": listed})
    return out


def _for_mode(tool, mode):
    """The tool without the fields meant only for the other kind of data
    (`only`: "counts" or "imaging"), and with what a field asks for on this kind alone (`need_only`)."""
    kind = "counts" if str(mode or "").startswith("st-") else "imaging"
    if not any(f.get("only") not in (None, kind) or (f.get("need_only") or {}).get("kind") == kind
               for f in tool.get("fields") or ()):
        return tool
    fields = []
    for f in tool["fields"]:
        if f.get("only") not in (None, kind):
            continue
        own = f.get("need_only")
        if own and own["kind"] == kind:
            f = {**{k: v for k, v in f.items() if k != "need_only"}, **{k: v for k, v in own.items() if k != "kind"}}
        fields.append(f)
    return {**tool, "fields": fields}


def _worded(tool, mode, defaults):
    text = TEXT.get(tool["id"]) or {}
    # "Marker expression" among a field's choices (Compare groups' What) is the tool's name on this data.
    marked = [f for f in tool.get("fields") or () if any(list(c)[1:2] == ["Marker expression"] for c in f.get("choices") or ()
                                                         if isinstance(c, (list, tuple)))]
    if not text and not defaults and not marked:
        return tool
    tool = copy.deepcopy(tool)
    for field in tool.get("fields") or () if marked else ():
        if isinstance(field.get("choices"), (list, tuple)):
            field["choices"] = [[c[0], lexicon.fill("{Feature} expression", mode), *c[2:]]
                                if isinstance(c, (list, tuple)) and list(c)[1:2] == ["Marker expression"] else c
                                for c in field["choices"]]
    for key in ("name", "summary"):
        if key in text:
            tool[key] = lexicon.fill(text[key], mode)
    # The primary button follows the name it is shown under, unless the tool has words of its own (RUN_LABELS).
    if "name" in text and "run_label" in tool:
        tool["run_label"] = tools.run_label(tool["id"], tool["name"])
    if "line" in text and tool.get("card"):
        tool["card"]["line"] = lexicon.fill(text["line"], mode)
    for field in tool.get("fields") or ():
        for key, value in (text.get("fields") or {}).get(field["name"], {}).items():
            field[key] = lexicon.fill(value, mode)
        if field["name"] in defaults:
            field["default"] = defaults[field["name"]]
    return tool


def recipe_args(said, function) -> dict:
    """The arguments SCIMAP Pro's workflow for this data passes `function`, placeholders it could not fill left
    out; `{}` when the workflow has no such step."""
    for steps in (((said or {}).get("recipe") or {}).get("plans") or {}).values():
        for step in steps:
            if step.get("function") == function:
                return {k: v for k, v in (step.get("arguments") or {}).items()
                        if not (isinstance(v, str) and v.startswith("{") and v.endswith("}"))}
    return {}


def field_defaults(said, tool_id) -> dict:
    """`{field: value}` a tool's form opens with on this data, from the workflow's arguments and parameters."""
    parameters = ((said or {}).get("recipe") or {}).get("parameters") or {}
    out = {}
    for name, (function, arg) in FIELD_ARGS.get(tool_id, {}).items():
        if arg.startswith("@"):
            value = parameters.get(arg[1:])
        else:
            value = recipe_args(said, function).get(arg)
        if value is not None:
            out[name] = value
    return out


def field_defaults_all(said) -> dict:
    return {tool_id: field_defaults(said, tool_id) for tool_id in FIELD_ARGS}


#: Custom analysis's "Start an analysis" cards, per kind of data (UX-11): the
#: first steps SCIMAP Pro's workflow runs on it, in the data's words.
START_CARDS = {
    "imaging": (("quality", "shield", "Check quality",
                 "Flag artifact regions, misplaced {units} and debris before anything else."),
                ("celltypes", "tag", "Name cell types", "From your gates and a few rules, such as CD3+ is a T cell."),
                ("cluster", "cluster", "Cluster {units}", "Group {units} by {feature} expression, then name the groups.")),
    "st": (("normalize", "violin", "Normalize", "Scale each {unit} to the same total count and log it. "
                                                "Every later step reads it."),
           ("cluster", "cluster", "Cluster {units}", "Group {units} by {feature} expression, then name the groups."),
           ("markers", "list", "Find markers", "The {features} that set each cluster apart: read them before naming it.")),
}


def start_cards(mode=None) -> list:
    """`[{id, icon, title, text}]`: the Custom start cards for data of `mode`."""
    kind = "st" if str(mode or "").startswith("st-") else "imaging"
    return [{"id": tid, "icon": glyph, "title": lexicon.fill(title, mode)[:1].upper() + lexicon.fill(title, mode)[1:],
             "text": lexicon.fill(text, mode)} for tid, glyph, title, text in START_CARDS[kind]]


#: What `work_facts` adds to the working-file record the tools read, under these names (the record's own `mode`
#: says project or dataset).
WORK_KEYS = {"data_mode": "mode", "coordinate_unit": "coordinate_unit", "microns_per_unit": "microns_per_unit",
             "panel": "panel", "raw_counts": "raw_counts", "n_features": "n_features"}


def work_facts(document, work) -> dict:
    """The facts a step needs (`WORK_KEYS`) for the working-file record; `{}` when nothing can be read, which
    leaves every step as it was for imaging."""
    try:
        found = advice(document, work)["facts"] or {}
    except Exception:  # noqa: BLE001
        return {}
    return {name: found.get(key) for name, key in WORK_KEYS.items()}


def _infos(document) -> list:
    """Plexora's record of each project the notebook reads, as `records.project_info` gives it."""
    context = document.get("context") or {}
    names = list(context.get("projects") or ()) if context.get("kind") == "dataset" else [context.get("id")]
    out = []
    for name in names:
        if not name:
            continue
        try:
            from plexora.api import records

            out.append(records.project_info(name))
        except Exception:  # noqa: BLE001 -- a project that cannot be read adds nothing
            continue
    return out


__all__ = ["ANALYSIS", "COUNTS_ONLY", "FIELD_ARGS", "FUNCTIONS", "TEXT", "advice", "catalog", "field_defaults",
           "hidden", "recipe_args", "start_cards", "work_facts"]
