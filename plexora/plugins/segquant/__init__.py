"""Segment & Quantify: SCIMAP Pro's sm.im, run from the viewer.

A raw multiplexed image goes in; a cell mask, a nuclei mask and a cell table
come out, saved beside the image and named after it, ready to be this
project's own. All computation is SCIMAP Pro's (`sm.im.segment`,
`exportMask`, `quantify`), run in a separate Python that has torch
(`server/runtime.py`); Plexora supplies the viewer, the previews, the run and
the wiring.

The tool is a card in the sidebar that lists four steps -- Model, Preview,
Run, Review -- and the current step's page floats on the right of the image
(owner, 2026-12-12). It needs nothing but an image: `Requires()`.

Not `segmentation` (the removed Cellpose plugin's name, still counted in
telemetry) and not `segment` (core's magic select owns `/segment/v1`).
"""

from pathlib import Path

from plexora.api.plugin import Plugin, Requires

VERSION = "20261222_segquant30"


def _blueprint():
    from plexora.plugins.segquant.server import edit, jobs
    from plexora.plugins.segquant.server.routes import segquant_bp

    # What the last server left: runs still going, finished unwatched, or queued.
    jobs.adopt()
    # Uncorrected masks kept for "Undo all corrections" go after a week (owner, 2026-12-13).
    edit.start_sweeping()
    return segquant_bp


def _project_deleted():
    from plexora.plugins.segquant.server.cleanup import on_project_deleted

    return on_project_deleted


PLUGIN = Plugin(
    name="segquant",
    label="Segment & Quantify",
    version=VERSION,
    blueprint_factory=_blueprint,
    icon="shapes",
    order=5,
    panels={"tool_panel_slot": "segquant/panel.html"},
    scripts=(
        "segquantApi.js",
        "segquantModels.js",
        "segquantGrid.js",
        "segquantPages.js",
        "segquantLicence.js",
        "segquantEdit.js",
        "segquantTrain.js",
        "segquantSidebarController.js",
    ),
    styles=("segquant.css", "segquantEdit.css"),
    requires=Requires(),
    # Review draws the run's cells through its own colour table (segquantEdit.js).
    owns_cell_layer=True,
    # Deleting a project removes the masks and tables its runs wrote (server/cleanup.py).
    project_deleted_factory=_project_deleted,
    # Guided Tutorials: the tool's video (tutorials/segment.yaml).
    tutorials=(str(Path(__file__).parent / "tutorials"),),
)
