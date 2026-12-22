"""Cell Explorer: colour every cell on the image by one metadata column.

The whole plugin follows from one boundary: **it owns the mapping from metadata
to colour, and core owns the geometry**. Cell Explorer never learns how a
segmentation tile is drawn, never renders a centroid, and never decides whether
cells appear as points, outlines or filled shapes -- it hands core a colour per
cell id and core draws it whichever way the Cells control is set to. That is
what keeps this plugin small, and what means the next plugin that wants to
colour cells gets all three representations for free.

Deliberately NOT here: marker expression. `.X` and its layers are what
Thresholding reads, and they are a different question with a different scale
problem (see TableHandle.log_transformed). This reads annotations -- phenotype,
cluster, neighbourhood, confidence, area -- and only through the format-agnostic
`table.metadata_values`, so a CSV column and an AnnData `.obs` column are the
same thing here.

It also never writes. Colours, hidden categories and ranges are display
preferences and live in the plugin store; the table is the source of truth and
is opened read-only.

Kept import-light, like every descriptor module: this is imported whenever the
plugin is activated, and building the Blueprint (which pulls in numpy-heavy
encoding and the repository) is left to the factory.
"""

from pathlib import Path

from plexora.api.plugin import Plugin, Requires

VERSION = "20261221_figure_colours"


def _blueprint():
    from plexora.plugins.cell_explorer.server.routes import cell_explorer_bp

    return cell_explorer_bp


def _figure_colours():
    # Figure Builder's export asks for this by name (`api.plugin.
    # cell_colours_for`); imported only when an export draws this layer.
    from plexora.plugins.cell_explorer.server.figure import colours

    return colours


PLUGIN = Plugin(
    name="cell_explorer",
    label="Cell Explorer",
    version=VERSION,
    blueprint_factory=_blueprint,
    icon="table-cells",
    order=40,
    # E for Explorer, not C: the figure canvas binds mod+C to Copy, and a
    # shortcut that opens a tool from anywhere in the app cannot also mean
    # something else on one of its pages.
    shortcut="mod+e",
    # Templates are namespaced by plugin name, so two plugins can both ship a
    # "panel.html" without colliding in Flask's shared template lookup.
    panels={"tool_panel_slot": "cell_explorer/panel.html"},
    # Listed in dependency order for reading, not because the browser needs it:
    # every cross-file reference is inside a method or a constructor, and
    # toolLoader awaits every one before anything is activated, so the bindings
    # resolve whatever sequence they arrive in. What DOES matter is that all
    # of them are here -- one omitted is a plugin that loads and does nothing,
    # which is what tests/test_cell_explorer_boot.py exists to catch.
    scripts=(
        "cellExplorerColors.js",
        "cellExplorerApi.js",
        "cellExplorerState.js",
        "cellExplorerLegend.js",
        "cellExplorerContinuous.js",
        "cellExplorerRoiBridge.js",
        # Answers Figure Builder's two capture/restore events, the same way
        # the ROI bridge above answers ROI's -- events both ways, no import
        # either way.
        "cellExplorerFigureBridge.js",
        # "Colour by this column", asked by an agent (`viewer_set_color_by`),
        # an analysis application's panel or a launch link -- and the table
        # changing underneath (`core`/`dataset.changed`).
        "cellExplorerAnalysisBridge.js",
        # The app-wide selection (core services/cellSelection.js) on the tissue.
        "cellExplorerSelection.js",
        # A plugin annotation's own layers (SCIMAP's pair: links, density), drawn while it is the column shown.
        "cellExplorerAnnotationLayers.js",
        "cellExplorerSidebarController.js",
    ),
    styles=("cell_explorer.css",),
    # A table and a cell id are the floor: without them there is nothing to
    # colour and no way to say which cell a value belongs to.
    #
    # Segmentation and the coordinates are OPTIONAL, and that is the important
    # part. Either one is enough to draw cells -- a mask gives outlines and
    # filled shapes, x/y gives centroids -- so requiring the mask would rule out
    # every project that has coordinates and no segmentation, which is a large
    # share of them. `Requires` has no way to express "segmentation OR (x AND
    # y)", so all three are offered and the panel checks for itself that at
    # least one arrived (see `intro`, and the empty state in panel.html).
    #
    # `role:x`/`role:y` rather than `coordinates`: a plugin names the roles it
    # reads, and core decides which question answers them. On a CSV that is
    # two column selects; on AnnData and SpatialData it is the one coordinate
    # question, which can name an obsm array as well as two obs columns, and
    # which coordinates already resolved at import count as answering. See
    # plugin.py's _asked_as -- the panel's own "add what's missing" button
    # names the same two roles and goes through it too.
    requires=Requires(
        table=True,
        roles=("cell_id",),
        optional=("segmentation", "role:x", "role:y"),
    ),
    # Shown instead of core's generic subtitle, which says Plexora filled these
    # in from the data -- true of a form full of guesses to confirm, and wrong
    # for one that is asking for the thing without which this tool has nothing
    # to draw on.
    intro=("Colouring cells needs a way to draw them: a segmentation mask, or "
           "X/Y coordinates for centroids. Either one is enough."),
    # This is the plugin's whole purpose. It gets a LAYER of its own -- see
    # ImageViewer.registerCellLayer -- with its own colours, mode and opacity,
    # which survive another tool being opened over it. Opening Thresholding
    # switches this layer off; its card's eye turns it back on, and the two then
    # stack: gated cells over the phenotype map.
    owns_cell_layer=True,
    # The colour per cell a figure panel was captured with, so an export can
    # draw this layer at print resolution (server/figure.py).
    cell_colours_factory=_figure_colours,
    # Guided Tutorials (docs/internal/TUTORIALS.md): cell_explorer.explore.
    tutorials=(str(Path(__file__).parent / "tutorials"),),
)
