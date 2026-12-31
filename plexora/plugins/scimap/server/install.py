"""Is SCIMAP Pro here, and new enough? Answered without importing it.

`find_spec` locates the package through the import system's finder, which does
not execute it, and `importlib.metadata` reads its version from the
distribution's metadata. Importing `scimappro` would load numba, scanpy's
stack and the licence banner for a page that may only be showing "add a
licence" -- so the page asks this, and only a run imports the library.
"""

from __future__ import annotations

import functools
import importlib.metadata
import importlib.util
import os
import sys
from pathlib import Path

#: The oldest SCIMAP Pro whose API this plugin is written against.
MIN_VERSION = (0, 1, 48)


def _parse(text):
    parts = []
    for piece in str(text).split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def package_dir() -> Path | None:
    """The installed `scimappro/` directory, or None."""
    try:
        spec = importlib.util.find_spec("scimappro")
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.submodule_search_locations:
        return None
    return Path(list(spec.submodule_search_locations)[0])


@functools.lru_cache(maxsize=1)
def _probe_cached():
    root = package_dir()
    if root is None:
        return {"installed": False, "version": None, "compatible": False}
    try:
        version = importlib.metadata.version("scimappro")
    except importlib.metadata.PackageNotFoundError:
        version = "0"
    return {"installed": True, "version": version,
            "compatible": _parse(version) >= MIN_VERSION}


def desktop() -> bool:
    """Whether this process is the desktop app's bundled Python, whose packages
    are read-only and are set when the app is built."""
    return bool(os.environ.get("PLEXORA_DESKTOP")) or getattr(sys, "frozen", False)


def probe() -> dict:
    """`{installed, version, compatible, minimum, hint}` for the page."""
    found = dict(_probe_cached())
    minimum = ".".join(map(str, MIN_VERSION))
    found["minimum"] = minimum
    if found["installed"] and found["compatible"]:
        found["hint"] = ""
    elif desktop():
        found["hint"] = ("SCIMAP Pro is part of the desktop app. Reinstall Plexora from "
                         "plexoraapp.com to restore it.")
    else:
        found["hint"] = f'pip install "scimappro>={minimum}"'
    return found


def has_function(key: str) -> bool:
    """Whether the installed SCIMAP Pro offers `ns.fn`, from its catalogue."""
    from plexora.plugins.scimap.server import catalog

    return key in (catalog.load().get("functions") or {})


def has_param(key: str, name: str) -> bool:
    """Whether the installed SCIMAP Pro's `ns.fn` takes the argument `name`."""
    from plexora.plugins.scimap.server import catalog

    record = (catalog.load().get("functions") or {}).get(key) or {}
    return any((p.get("name") or "").lstrip("*") == name for p in record.get("params") or [])


#: What a notebook feature needs from SCIMAP Pro, and the words it says when
#: the installed release does not have it.
NEEDS = {
    "metadata": (("tl.addMetadata", "overwrite"), "Sample metadata needs a newer SCIMAP Pro (tl.addMetadata)."),
    "gated_layer": (("pp.rescale", "targetLayer"), "Cell types from gates needs a newer SCIMAP Pro (pp.rescale with targetLayer)."),
    # Strict rules: Any of, May also have, only where measured, states and suggested types
    # (tl.autoPhenotype(workflow=), sc.phenotype since 0.1.38). Without it the step runs the classic engine on
    # Has and Lacks. `supports` also counts `one_phenotype` (below) as having it.
    "strict_rules": (("tl.autoPhenotype", "workflow"),
                     "Strict cell-type rules need SCIMAP Pro 0.1.35 or newer (tl.autoPhenotype with workflow)."),
    # SCIMAP Pro 0.1.38: one phenotyping function. sc.phenotype is the marker-graph engine that was
    # tl.autoPhenotype, and the classic gating engine sc.phenotype ran before is method="classic" (`graph_key`,
    # `classic_kwargs`).
    "one_phenotype": (("sc.phenotype", "method"), "Needs SCIMAP Pro 0.1.38 or newer (sc.phenotype with method)."),
    # Several markers in one Hotspots step, where they are hot together, and whether that is more than chance.
    "hotspots_together": (("sp.spatialHotspots", "together"),
                          "Hotspots of several markers at once need a newer SCIMAP Pro. Choose one marker."),
    # Proximity score's zone against chance, at one radius and at several, with cell types held in place.
    "proximity_chance": (("sp.spatialProximityScore", "fixed"),
                         "Comparing the zone with chance needs a newer SCIMAP Pro."),
    # Cell aggregates' patches: counted, measured and compared with chance, at one setting and around it.
    "patches_chance": (("sp.spatialAggregate", "fixed"),
                       "Comparing patches with chance needs a newer SCIMAP Pro."),
    # Batch correction's measures against shuffled batches, for every batch and every cell type.
    "batch_groups": (("pp.batchMetrics", "nShuffles"),
                     "Mixing per image and per cell type needs a newer SCIMAP Pro."),
    "pca_covariate": (("pp.pca", "covariate"),
                      "Whether a component follows the counts needs a newer SCIMAP Pro (pp.pca with covariate)."),
    "labels": (("tl.labelCells", None), "Naming chosen cells needs a newer SCIMAP Pro (tl.labelCells)."),
    # Statistics: an outcome of three or more values pooled into two arms, and a hazard ratio per 10 points
    # of share computed by SCIMAP Pro itself (0.1.35). Without them: two-valued outcomes only, and the ratio
    # per whole share rescaled here.
    "pooled_arms": (("cl.responseAssociation", "nonResponder"),
                    "An outcome with more than two values needs SCIMAP Pro 0.1.35 or newer."),
    "hazard_per": (("cl.survivalAnalysis", "hazardPer"), "Needs SCIMAP Pro 0.1.35 or newer."),
    # Association and Survival on each marker's mean per sample, or a spatial step's per-image result.
    "outcome_inputs": (("cl.responseAssociation", "layer"),
                       "Testing markers or a spatial result against an outcome needs a newer SCIMAP Pro."),
    # Survival between groups of samples (a column of Sample details as the feature) and adjusted for its columns,
    # words included. Both came with `reference`.
    "sample_groups": (("cl.survivalAnalysis", "reference"),
                      "Comparing or adjusting for sample groups in Survival needs a newer SCIMAP Pro."),
    # Gates put on one scale as they are read (`hl.syncFromViewer(layer=, log=)`): images whose
    # projects were gated with the log switch on and off go into one Cell types from gates run.
    "gate_scale": (("hl.syncFromViewer", "layer"),
                   "Gates set on different scales need a newer SCIMAP Pro (hl.syncFromViewer with layer)."),
    "regions": (("hl.syncFromViewer", "regionOptions"),
                "ROIs need SCIMAP Pro 0.1.31 or newer (hl.syncFromViewer with regionOptions)."),
    "subset": (("tl.subset", None), "Subset needs SCIMAP Pro 0.1.31 or newer (tl.subset)."),
    # The Regions sheet: single regions ticked or left out, each cell's region id, regions from a QuPath or
    # OMERO file, and the cells inside each region counted as the run counts them.
    "region_pick": (("hl.addExternalROI", "excludeRegions"),
                    "Choosing single ROIs needs SCIMAP Pro 0.1.35 or newer; whole categories still work."),
    "region_ids": (("hl.addExternalROI", "idLabel"), "Needs SCIMAP Pro 0.1.35 or newer (ROI ids)."),
    "region_files": (("hl.rois.read", None),
                     "ROIs from external tools' files need SCIMAP Pro 0.1.35 or newer (hl.rois)."),
    "region_counts": (("hl.rois.count", None), "Cell counts per ROI need SCIMAP Pro 0.1.35 or newer."),
    # The Subset sheet: a tree of subsets counted live, filters on markers and drawn shapes,
    # and/or/not (`tl.subsetTree`, and `tl.subset` taking expressions, both 0.1.35).
    "subset_tree": (("tl.subsetTree", None),
                    "The subset tree needs SCIMAP Pro 0.1.35 or newer (tl.subsetTree)."),
    "subset_markers": (("tl.subset", "markers"),
                       "Keeping only some markers needs SCIMAP Pro 0.1.35 or newer (tl.subset with markers)."),
    # Check quality folds Plexora's image QC and the size and nuclear-stain
    # cut-offs into its one column of reasons (`tl.labelCells(where=)`).
    "quality_checks": (("tl.labelCells", "where"),
                       "Image QC and the size and nuclear-stain checks need a newer SCIMAP Pro "
                       "(tl.labelCells with where)."),
    # What the data is, which analyses fit it and the standard workflow for it
    # (`catalog.datafacts`: `facts`, `roadmap`, `recipe`): what the notebook lists
    # and the defaults of the counts steps.
    "advice": (("catalog.datafacts.recipe", None), "Spatial transcriptomics needs SCIMAP Pro 0.1.48 or newer."),
    # The Gate (data) biplot's default partner: markers of cells that never overlap (`catalog.dataset.gatePairs`).
    "gate_pairs": (("catalog.dataset.gatePairs", None), "Suggested gate pairs need SCIMAP Pro 0.1.48 or newer."),
    "svg_plot": (("pl.spatiallyVariableFeatures", None),
                 "Spatially variable genes needs a newer SCIMAP Pro (pl.spatiallyVariableFeatures)."),
    # The Cell Type Builder's helpers (QA-R5-10): an older SCIMAP Pro answers this, not an AttributeError.
    "workflow": (("hl.markerGraph.workflow", None), "Needs SCIMAP Pro 0.1.35 or newer (hl.markerGraph.workflow)."),
    "workflows": (("hl.markerGraph.workflows", None),
                  "Needs SCIMAP Pro 0.1.35 or newer (hl.markerGraph.workflows)."),
    "check_workflow": (("hl.markerGraph.checkWorkflow", None),
                       "Needs SCIMAP Pro 0.1.35 or newer (hl.markerGraph.checkWorkflow)."),
    "workflow_tissue": (("hl.markerGraph.fromWorkflow", "tissue"),
                        "Needs SCIMAP Pro 0.1.35 or newer (hl.markerGraph.fromWorkflow with tissue)."),
    "match_markers": (("catalog.dataset.matchMarkers", None), "Marker names need SCIMAP Pro 0.1.48 or newer."),
    # The species the tissue is from (the Cell Type Builder's Context): a mouse panel reads the marker graph's
    # mouse variants of states (GL7 on germinal-centre B cells and Tfh). Every species-aware call ships together.
    "species": (("catalog.dataset.markerCoverage", "species"),
                "Choosing a species needs SCIMAP Pro 0.1.48 or newer."),
    # Which automatic cell-type rules made a result (D17, BIOLOGIST-R5-08): a kept Cell types result is reused
    # only under the same rules (`engine_version`).
    "engine": (("hl.markerGraph.engine", None), "Needs SCIMAP Pro 0.1.35 or newer (hl.markerGraph.engine)."),
    # Cells per mm² on a composition (BIOLOGIST-10); without it the step asks, as it does for a missing pixel size.
    "cell_density": (("tl.cellDensity", None), "Cells per mm² needs a newer SCIMAP Pro (tl.cellDensity)."),
    # The quick stability check reruns the step's own clustering (`rerun=`) against shuffled markers (`nullRuns=`).
    "stability": (("tl.clusterQuality", "rerun"),
                  "The stability check needs a newer SCIMAP Pro (tl.clusterQuality with rerun). "
                  "The clusters themselves are unchanged."),
}

#: Not registry functions: answered from the package itself (`scimappro.catalog`, `scimappro.hl.markerGraph`).
_MODULES = {"catalog.datafacts.": "scimappro.catalog.datafacts", "catalog.dataset.": "scimappro.catalog.dataset",
            "hl.markerGraph.": "scimappro.hl.markerGraph", "hl.rois.": "scimappro.hl.rois"}


def _module_supports(module, attr, name) -> bool:
    import importlib
    import inspect

    try:
        try:
            found = importlib.import_module(module)
        except ImportError:  # a name the package loads on use (`scimappro.catalog.datafacts`)
            parent, _, child = module.rpartition(".")
            found = getattr(importlib.import_module(parent), child)
        fn = getattr(found, attr, None)
        if not callable(fn):
            return False
        return name is None or name in inspect.signature(fn).parameters
    except Exception:  # noqa: BLE001
        return False


def supports(feature: str) -> bool:
    if feature == "strict_rules" and feature_one_phenotype():
        return True
    (key, name), _why = NEEDS[feature]
    for prefix, module in _MODULES.items():
        if key.startswith(prefix):
            return _module_supports(module, key[len(prefix):], name)
    return has_function(key) and (name is None or has_param(key, name))


@functools.lru_cache(maxsize=1)
def exact_chance() -> bool:
    """Whether `sp.spatialColocalization(nPerms=0)` measures against the exact mean of all shuffles. Before that it
    measured against the cell counts alone, which reads scattered cells as together."""
    import importlib

    try:
        return hasattr(importlib.import_module("scimappro.sp.spatialColocalization"), "_shuffledMean")
    except Exception:  # noqa: BLE001 -- no SCIMAP Pro here: the shuffles are asked for
        return False


@functools.lru_cache(maxsize=1)
def distance_against_chance_per_image() -> bool:
    """Whether `sp.spatialDistance(nPerms=)` keeps each image's distance against chance (`{label}_chance_samples`),
    which the test across images reads. SCIMAP Pro 0.1.47 and before do not, and no argument tells."""
    import importlib

    try:
        return hasattr(importlib.import_module("scimappro.sp.spatialDistance"), "_chancePerImage")
    except Exception:  # noqa: BLE001 -- no SCIMAP Pro here: the step runs without the test
        return False


@functools.lru_cache(maxsize=1)
def many_projects() -> bool:
    """Whether `hl.syncFromViewer(project=)` takes `{image: project}`, so a dataset's ROIs are read in one call. SCIMAP
    Pro 0.1.47 and before read one project a call, each opening the working file again, and no argument tells."""
    import importlib

    try:
        return hasattr(importlib.import_module("scimappro.hl.syncFromViewer"), "_projectOfImages")
    except Exception:  # noqa: BLE001 -- no SCIMAP Pro here: one call a project
        return False


def variable_across() -> bool:
    """Whether Spatially variable genes can be read over many images: the margin past the control probes, its test
    across patients, and the views of `pl.spatiallyVariableFeatures` that draw them (2026-12-26)."""
    return has_param("pl.spatiallyVariableFeatures", "significance") and has_function("tl.summarizeSamples")


def markers_across() -> bool:
    """Whether Find markers can be read patient by patient: each group against the rest inside every image, and the
    views of `pl.rankFeatures` that draw it (2026-12-26)."""
    return (has_param("sc.rankFeatures", "imageId") and has_param("pl.rankFeatures", "significance")
            and has_function("tl.summarizeSamples"))


def gradients_in_batches() -> bool:
    """Whether Distance gradients reads a large panel a batch of genes at a time (2026-12-30)."""
    import importlib

    try:
        return hasattr(importlib.import_module("scimappro.sp.spatialGradients"), "_featureBatches")
    except Exception:  # noqa: BLE001
        return False


def has_kind(key: str, kind: str) -> bool:
    """Whether the installed SCIMAP Pro's plot `ns.fn` draws the view `kind` (its module's `KINDS`): a view added to
    a function that was already there, which no argument of it tells."""
    import importlib

    try:
        return kind in (getattr(importlib.import_module(f"scimappro.{key}"), "KINDS", None) or ())
    except Exception:  # noqa: BLE001
        return False


def feature_one_phenotype() -> bool:
    """Whether the installed SCIMAP Pro has the one phenotyping function (0.1.38: `sc.phenotype(method=)`)."""
    (key, name), _why = NEEDS["one_phenotype"]
    return has_function(key) and has_param(key, name)


#: Every key a marker-graph Cell types run has been saved under: `tl.autoPhenotype` before SCIMAP Pro 0.1.38,
#: `sc.phenotype` since.
GRAPH_KEYS = ("sc.phenotype", "tl.autoPhenotype")


def graph_key() -> str:
    """The function a strict-rules Cell types step calls on the installed SCIMAP Pro."""
    return "sc.phenotype" if feature_one_phenotype() else "tl.autoPhenotype"


def current_key(key: str) -> str:
    """A function key as the installed SCIMAP Pro spells it: a saved `tl.autoPhenotype` is `sc.phenotype` on
    0.1.38 or newer. Anything else is unchanged."""
    return graph_key() if key == "tl.autoPhenotype" else key


def classic_kwargs(table, **rest) -> dict:
    """The classic gating engine's arguments for a rules table: `sc.phenotype(phenotype=)` before SCIMAP Pro
    0.1.38, `sc.phenotype(workflow=, method="classic")` since. The labels are the same either way."""
    if feature_one_phenotype():
        return {"workflow": table, "method": "classic", **rest}
    return {"phenotype": table, **rest}


def why_not(feature: str) -> str:
    return "" if supports(feature) else NEEDS[feature][1]


@functools.lru_cache(maxsize=1)
def engine_version() -> str | None:
    """The version of the marker-graph engine's assignment (`tl.autoPhenotype`, `sc.phenotype` since 0.1.38) in the installed SCIMAP Pro (`hl.markerGraph.engine`, 6
    from the direct marker match, D17), or None on a release without it. Part of a Cell types run's identity, so
    a result an older engine made is computed again, not put back as "Same settings"."""
    info = _engine()
    return None if info is None else str(info["version"])


@functools.lru_cache(maxsize=1)
def engine_rules_off() -> tuple[str, ...]:
    """The rules of the installed SCIMAP Pro's assignment that are off on this machine: `("direct_match",)` when
    the installed marker graph is too old for the direct match (biocognia-markers before graph 2026-11-30, WP37c).
    Part of a Cell types run's identity only when not empty, so a result made with the rule off is computed again
    once biocognia-markers is updated."""
    info = _engine()
    return () if info is None else tuple(str(r) for r in info.get("off") or ())


def _engine() -> dict | None:
    if not supports("engine"):
        return None
    try:
        from plexora.plugins.scimap.server.adapter import scimappro

        return dict(scimappro().hl.markerGraph.engine())
    except Exception:  # noqa: BLE001 -- no version: the identity stays as it was
        return None


@functools.lru_cache(maxsize=1)
def _marker_scale() -> str:
    """The `pl.heatmap` `standardScale` value that z-scores each marker across
    the groups. SCIMAP Pro up to 0.1.29 swapped `'row'` and `'column'`, so the
    installed release is asked once, on two groups and two markers."""
    try:
        import anndata
        import numpy as np
        import pandas as pd

        from plexora.plugins.scimap.server.adapter import scimappro

        cells = anndata.AnnData(
            X=np.array([[1.0, 10.0], [3.0, 50.0]]),
            obs=pd.DataFrame({"group": ["a", "b"]}, index=["0", "1"]),
            var=pd.DataFrame(index=["A", "B"]))
        out = scimappro().pl.heatmap(cells, groupBy="group", standardScale="column", clusterRows=False,
                                     clusterColumns=False, returnData=True, show=False, verbose=False)
        out = out[0] if isinstance(out, tuple) else out
        frame = out.loc[["a", "b"], ["A", "B"]].to_numpy(float)
        # Group b has more of both markers: scaled per marker, a's row is flat.
        return "column" if abs(frame[0, 0] - frame[0, 1]) < 1e-6 else "row"
    except Exception:  # noqa: BLE001
        return "column"


def heatmap_scale(axis: str | None) -> str | None:
    """`pl.heatmap`'s `standardScale` for scaling each `"marker"` across the
    groups or each `"group"` across the markers, on the installed release."""
    if axis not in ("marker", "group"):
        return None
    marker = _marker_scale()
    if axis == "marker":
        return marker
    return "row" if marker == "column" else "column"


def forget():
    """Drop the cached answer (a test, or after an install in place)."""
    _probe_cached.cache_clear()
    _marker_scale.cache_clear()
