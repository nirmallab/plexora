"""SCIMAP: a notebook of single-cell and spatial analyses, run by SCIMAP Pro.

A full page of its own, like Figure Builder's figure page: a sidebar of tools,
a column of steps ("cells"), and each step's result drawn under it. A step
runs one SCIMAP Pro function on the project's (or the dataset's) cell table
and writes its result into a working AnnData file in the results folder the
user picked. Every step can be looked at in the image viewer: its labels
colour the cells there, and the viewer offers the way back.

Three things shape this plugin.

**SCIMAP Pro does the analysis; this plugin never re-implements it.** Every
number on the page comes out of a `scimappro` call whose arguments are stored
with the step, so a notebook exports as a script that reruns without Plexora.

**SCIMAP Pro runs one analysis at a time.** Its kernels are numba
`parallel=True`, and numba's thread pool is not re-entrant: two runs in one
process corrupt each other. So every run, from a button or from an agent, goes
through one queue (server/runner.py) and the page says what it is waiting for.

**Importing `scimappro` is expensive and optional.** This module and the page
routes never import it; only a run, the data preparation and the licence
activation do, inside a function. Whether it is installed is answered with the
import system's finder, and the licence with `biocognia` reading the same file
SCIMAP Pro reads -- so the page opens in milliseconds, and opens to an honest
"not installed" state where it is missing.

Desktop only: on the website the page renders the desktop-app notice and runs
nothing (`browser/routes.py` FEATURES["scimap.workspace"]).
"""

import os
from pathlib import Path

from plexora.api.plugin import NavItem, Plugin, Requires

VERSION = "20270102_types_tree_use_for_all"


def _blueprint():
    from plexora.plugins.scimap.server.routes import scimap_bp
    from plexora.plugins.scimap.server import agenda_routes, assistant_routes, questions_routes, registry_routes, study_routes  # noqa: F401 -- on the same blueprint

    return scimap_bp


def _capabilities():
    from plexora.plugins.scimap.server.capabilities import capabilities

    return capabilities()


def _recent():
    from plexora.plugins.scimap.server.recent import rows

    return rows


def _annotations():
    from plexora.plugins.scimap.server.overlay import provider

    return provider


PLUGIN = Plugin(
    name="scimap",
    label="Single-cell analysis",
    version=VERSION,
    blueprint_factory=_blueprint,
    # No slots: the notebook is a page, not a sidebar card. Analysis is a
    # different activity from looking at one image -- it spans projects, and it
    # needs the width -- so it has its own URL, the way Figure Builder's canvas
    # does.
    panels={},
    # The whole client, in load order for reading only: every cross-file
    # reference is inside a function that runs after all of them have arrived.
    scripts=(
        "scimapIcons.js",
        "scimapApi.js",
        # The shared helpers: counts and pixel sizes, refusals, the loader.
        "scimapFormat.js",
        "scimapError.js",
        "scimapLoad.js",
        "scimapPlots.js",
        "scimapFigures.js",
        "scimapAdvanced.js",
        "scimapHistory.js",
        # Prepare's Tissue pieces question, on its "Here is your data" card.
        "scimapPieces.js",
        "scimapPrepare.js",
        # The continuous colour maps, shared by the scatter, the ROIs sheet and the plot sidebar.
        "scimapColormaps.js",
        "scimapPicker.js",
        "scimapPolar.js",
        "scimapScatterGL.js",
        "scimapTissue.js",
        "scimapChannels.js",
        "scimapImageNav.js",
        "scimapSideCol.js",
        # A map's download as a figure: PNG, SVG, or a PDF with every overlay editable.
        "scimapFigureFile.js",
        # Where two cell types meet, on the tissue map.
        "scimapPlaces.js",
        "scimapEmbed.js",
        "scimapUi.js",
        # A spatial step's "Set pixel size", set in place.
        "scimapPixel.js",
        "scimapImagePick.js",
        "scimapProgress.js",
        # The bins of a plot by distance.
        "scimapBins.js",
        "scimapViews.js",
        # How to read this (C7), drawn in the plot sidebar.
        "scimapReading.js",
        # Which step the plot sidebar follows as the notebook scrolls, its summary's parts, the rail of steps.
        "scimapFollow.js",
        # What stands out on the page, and the sidebars folding while the assistant works.
        "scimapFocus.js",
        # The notebook's settings, from its cog menu.
        "scimapNotebookSettings.js",
        # Where to click next: a shimmer, in a pause.
        "scimapCue.js",
        "scimapInspector.js",
        "scimapGate.js",
        "scimapRegions.js",
        "scimapSubset.js",
        "scimapGuideStore.js",
        "scimapGuide.js",
        # Find markers' Top markers: dots, bars or a heatmap of the stored ranking, drawn by the page.
        "scimapMarkers.js",
        # Clustering's Related clusters: the tree of the clusters, the groups a cut proposes, merging by naming.
        "scimapRelated.js",
        "scimapCells.js",
        "scimapKit.js",
        # Prepare's checks and Edit data settings (ScimapChecks, ScimapSettings);
        # View data, a virtualised table over the AnnData's blocks.
        "scimapChecks.js",
        "scimapTable.js",
        # The sheet over the notebook (View data, the Cell Type Builder).
        "scimapSheet.js",
        # Regions on the sheet: every region of every image, drawn, imported or chosen.
        "scimapRegionGeom.js",
        "scimapRegionSheet.js",
        # The Cell Type Builder: the Cell types step's body and the builder on the sheet.
        "scimapBuilder.js",
        # Subsets: the tree of subsets on the sheet, its filters and the floating tissue map.
        "scimapSubsetFilter.js",
        "scimapSubsetMap.js",
        "scimapSubsetBrowser.js",
        "scimapSubsetSheet.js",
        "scimapQcModel.js",
        "scimapQc.js",
        # The review's zoomable tissue map (the GPU scatter, loaded above with the embedding).
        "scimapQcMap.js",
        # The cycles page's decision and evidence (scimapQcFinding.js builds the page around them).
        "scimapQcCycles.js",
        "scimapQcFinding.js",
        "scimapQcSummary.js",
        "scimapData.js",
        # View data's other tabs (scimapData.js opens them): what the data holds, the tissue, the values.
        "scimapDataOverview.js",
        "scimapDataSpatial.js",
        "scimapDataDist.js",
        "scimapDataAbundance.js",
        "scimapColumns.js",
        "scimapSetup.js",
        "scimapArrange.js",
        "scimapStart.js",
        # Every saved notebook (the Samples page's tab, drawn in place) and the delete dialog.
        "scimapLibrary.js",
        # Guided or Custom analysis, and each step's intro.
        "scimapIntro.js",
        "scimapWorkflow.js",
        # The Advanced analysis library: its diagrams, and the cards over the notebook.
        "scimapDiagrams.js",
        "scimapAnalysisLibrary.js",
        # The message box and the conversation between the steps, the questions the notebook asks and their map,
        # and the settings of a SCIMAP Pro function run as a step.
        "scimapTalk.js",
        "scimapLive.js",
        "scimapAssistant.js",
        "scimapQuestions.js",
        # The study's home, one of the same views.
        "scimapStudy.js",
        "scimapRun.js",
        "scimapTasks.js",
        "scimapJobs.js",
        "scimapFunction.js",
        "scimapWorkspace.js",
    ),
    styles=("scimap.css", "scimapEmbed.css", "scimapBuilder.css", "scimapRegions.css", "scimapSubsets.css", "scimapQc.css",
            "scimapAssistant.css", "scimapFocus.css"),
    # On every viewer page: re-applies the overlay a step put on the image
    # (it persists across the projects of a dataset) and offers the way back
    # to the notebook. Asks the server nothing until a step has been viewed.
    # And the floating embedding (scimapEmbedWindow.js): a notebook's UMAP in
    # a window over the tissue, opened from Cell Explorer or a UMAP step.
    # And the guide's provider (scimapGuideStore.js), so a guided analysis
    # that sends the user to the tissue carries on there and back.
    # And the notice on an image split into tissue pieces (scimapSplitNotice.js).
    # None on the website: the notebook is desktop-only there, and every route these call answers 409
    # desktop_only (server/routes.py `_desktop_only`). PLEXORA_BACKEND is set before plugins import (browser/boot.py).
    viewer_scripts=() if os.environ.get("PLEXORA_BACKEND") == "browser" else (
        "scimapViewerReturn.js", "scimapSplitNotice.js", "scimapColormaps.js", "scimapPicker.js", "scimapPolar.js", "scimapScatterGL.js",
        "scimapFigureFile.js", "scimapEmbed.js", "scimapEmbedWindow.js", "scimapGuideStore.js"),
    # SCIMAP Pro's licence card on Plexora's Settings, beside Plexora's own
    # (core leaves #settings_license_products to it). None on the website,
    # which runs no SCIMAP Pro.
    settings_scripts=() if os.environ.get("PLEXORA_BACKEND") == "browser" else ("scimapSettingsLicence.js",),
    requires=Requires(),
    icon="chart-simple",
    order=60,
    # The Tools row opens the notebook page for the open project, not a panel.
    page="/notebook",
    # A for Analyze. mod+a is select-all and alt changes the key on a Mac.
    shortcut="mod+shift+a",
    # Tools carries it in the navbar; a File row as well was the same entry
    # twice. With no project open, Tools still lists it ("tools" nav item): a
    # notebook starts from a cell table with no project (renderNoContext).
    nav_items=(
        # The Samples page's tab: every saved notebook (owner, 2026-12-05), not the analysis page itself.
        NavItem(menu="open_project", label="Single-cell analysis", path="/notebooks", panel="notebooks", order=20),
        NavItem(menu="tools", label="Single-cell analysis", path="/notebook", icon="chart-simple",
                shortcut="mod+shift+a"),
    ),
    capabilities_factory=_capabilities,
    # The step the user is viewing in the image viewer, as a categorical
    # annotation of the loaded project's cells (server/overlay.py). Cell
    # Explorer colours by it; it never writes the user's table.
    cell_annotations_factory=_annotations,
    # The home page's Recent list: the notebooks worked on last, beside the projects (server/recent.py).
    recent_factory=_recent,
    owns_cell_layer=False,
    # Guided Tutorials (Help > Guided Tutorials): tutorials/analyze.yaml.
    tutorials=(str(Path(__file__).parent / "tutorials"),),
)
