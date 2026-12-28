"""Marker-threshold gating: Plexora's first plugin.

Everything gating owns lives under this directory -- server code, client
assets, templates and tests -- so the whole feature can be read, moved or
removed as one unit.

Kept deliberately light: this module is imported whenever gating is activated,
and its only job is to describe the plugin. The Blueprint is built by a factory
at install time so that reading the descriptor does not drag in
scipy/sklearn/anndata/h5py.
"""

from pathlib import Path

from plexora.api.plugin import Plugin, Requires

VERSION = "20261226_telemetry"


def _blueprint():
    from plexora.plugins.gating.server.routes import gating_bp

    return gating_bp



def _capabilities():
    from plexora.plugins.gating.capabilities import capabilities
    from plexora.plugins.gating.usage import TABLE
    from plexora.telemetry.counted import counted

    return counted(capabilities(), TABLE)


def _expression_change():
    from plexora.plugins.gating.server.rescale import on_expression_change

    return on_expression_change


def _markers_renamed():
    from plexora.plugins.gating.server.renames import on_markers_renamed

    return on_markers_renamed


PLUGIN = Plugin(
    name="gating",
    label="Thresholding",
    version=VERSION,
    blueprint_factory=_blueprint,
    icon="sliders",
    order=20,
    # Not mod+T: the browser opens a tab on that one and will not give it up.
    # B is what is left that no browser and no plugin has claimed.
    shortcut="mod+b",
    # Templates are namespaced by plugin name, so two plugins can both ship a
    # "panel.html" without colliding in Flask's shared template lookup.
    panels={
        "tool_panel_slot": "gating/panel.html",
        "tool_panel_legacy_slot": "gating/legacy.html",
    },
    # Filenames within this plugin's own static/ directory. Core turns them
    # into base-URL-safe, version-stamped URLs -- a plugin never writes a path
    # that assumes where the app is mounted.
    # gatingApi.js first: the other two construct GatingApi at init.
    # gatingAgentBridge.js answers core's viewer control plane (agentBridge.js)
    # through window events; nothing else references it. gatingAgentShow.js
    # plays an agent's look for it (window.PlexoraGatingShow).
    # gatingPlanes.js before the controller, which builds its plane control.
    # gatingClassifier.js before the controller too: setup() builds its
    # GateClassifierControl when the class is defined. So do
    # gatingReviewChannels.js and gatingReviewNotes.js: an automatic gate's
    # channels and notes under review (GateReviewChannels, GateReviewNotes).
    scripts=("gatingApi.js", "csvGatingList.js", "gatingPlanes.js", "gatingClassifier.js",
             "gatingReviewChannels.js", "gatingReviewNotes.js",
             "gatingSidebarController.js", "gatingAgentShow.js", "gatingAgentBridge.js"),
    styles=("gating.css",),
    # Gating thresholds feature-table columns, so a project without one has
    # nothing to gate; it needs the marker/metadata split to know WHICH columns
    # to offer, and the three roles it resolves through dataset.schema (cell id
    # to report selections, x/y to keep coordinates out of the marker list).
    #
    # How cells are drawn is deliberately NOT declared here. Gating paints
    # per-cell results over the image, but the project answers that itself --
    # the mask if there is one, centroids otherwise (see project.cell_layer).
    #
    # Which matrix holds those values IS declared, because a threshold is a
    # number on an axis: set against raw counts it means nothing on a
    # log-transformed copy of the same data, and nothing about the values says
    # which of the two the file handed over.
    #
    # Segmentation is offered, not demanded: gating still works with centroids
    # alone. Listing it as optional is what lets core ask at the right moment
    # instead of this plugin growing its own file-path box.
    #
    # image_id is demanded, and used to be optional. It is only safely optional
    # when the table covers a single image, and nothing establishes that:
    # deciding it needs to know which column is the image id, which is the
    # question itself. The import-time guard only fires when a column-name
    # heuristic recognises the name, so a table keyed on "roi" or "core" gets
    # imported whole and draws several images' cells over one image. Asking is
    # the only honest form -- and "this data has only one image" is one of the
    # answers, so a genuinely single-image project is not made to invent a
    # column it does not have.
    requires=Requires(
        table=True,
        markers=True,
        features=True,
        roles=("cell_id", "x", "y", "image_id"),
        optional=("segmentation",),
    ),
    owns_cell_layer=True,
    # What an external agent may ask of this plugin -- see capabilities.py.
    capabilities_factory=_capabilities,
    # The log1p switch moves every gate with it (server/rescale.py).
    expression_change_factory=_expression_change,
    # A rename of the table's markers moves every gate with it (server/renames.py).
    markers_renamed_factory=_markers_renamed,
    # Guided Tutorials: Thresholding, and the Single Cell Classifier.
    tutorials=(str(Path(__file__).parent / "tutorials"),),
)
