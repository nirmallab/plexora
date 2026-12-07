"""Plexora's plugin API -- the only surface a plugin may import.

    from plexora import api

    data = api.project_data("my_project")
    data.image.channel_names
    data.table.markers
    data.schema.x

`api.dataset(...)` is the same function under its old name, kept as an alias:
a Dataset in Plexora is now the folder a cohort of projects lives in
(`plexora.create_dataset`), and one word could not be both.

Anything not re-exported here is an implementation detail and will change
without notice. In particular `plexora.server.models.data_model` is off limits:
it carries mutable module-level globals under a load lock and two adjacent
loaders whose names differ by one underscore. The handles in `dataset` call the
correct one on a plugin's behalf.

First-party plugins (gating today) import from here and nowhere else. That is
deliberate -- it is what keeps this file honest, since a gap in the API becomes
a gap in the shipped product rather than something only outside authors hit.
"""

from plexora.api.dataset import (
    # The compatibility aliases, exported beside the names they alias so a
    # plugin written against either reads the same. See api/dataset.py.
    Dataset,
    DatasetSchema,
    ImageHandle,
    ImageSource,
    MetadataColumn,
    ProjectData,
    SegHandle,
    TableHandle,
    TableSource,
    dataset,
    project_data,
)
from plexora.api.http import json_response
# The descriptor a plugin declares itself with. Re-exported so a plugin's
# whole import surface is `plexora.api`; `plexora.api.plugin` stays importable
# because the bundled plugins (and plugins in the wild) import from it.
from plexora.api.plugin import (
    LAYER_SECTION_SLOT,
    NavItem,
    Plugin,
    Requirement,
    Requires,
    layer_requirement,
    normalize_shortcut,
    requirement,
)
from plexora.api.store import PluginStore, store
# Projects and datasets as records -- read and edited without loading one.
from plexora.api.records import (
    TableSpansImages,
    create_dataset,
    create_table_project,
    delete_dataset,
    delete_project,
    list_datasets,
    list_projects,
    preview_table,
    project_info,
    records_stamp,
    update_dataset,
    update_project,
)
from plexora.server.models import manifest
from plexora.server.models.adapters.anndata_adapter import _deduplicate_names
from plexora.server.providers.base import (
    ResourceLocator,
    ResourceNotLocal,
    ResourceUnavailable,
)
from plexora.server.providers.operations import table_operation, table_stream
from plexora.server.providers.browser import WindowPending as AskAgain

#: Multiplexed panels routinely re-stain the same marker across cycles, so
#: duplicate names are ordinary rather than exceptional. Suffixes them the way
#: anndata's own var_names_make_unique() does.
deduplicate_names = _deduplicate_names

def notify_viewers(project, plugin, kind, payload=None) -> int:
    """Tell every open viewer tab on a project to redraw.

    Call this from a plugin route that changed a project's state some other
    way than the tab that is asking for it -- an import finishing, a batch
    operation -- so every other open tab on that project picks up the change
    too, instead of showing stale state until its next reload.

    Args:
        project (str): The project's name.
        plugin (str): This plugin's own name, so a tab's listener can tell
            which plugin the event belongs to.
        kind (str): The event's type, in whatever vocabulary this plugin
            uses for its own events.
        payload (dict, optional): Data to deliver with the event. Must
            survive `json.dumps`. `{}` if omitted.

    Returns:
        int: How many open tabs were told.
    """
    # The tab-side listener is the browser's `plexora:agent-state-changed`
    # custom event, dispatched by its event-polling loop; a plugin's own JS
    # registers for it to know when to re-fetch and redraw.
    from plexora.server.models import dataset_events, viewer_sessions

    # `core`/`dataset.changed`: the table changed underneath -- refresh this
    # server's caches before any tab re-fetches on hearing of it.
    dataset_events.before_publish(project, plugin, kind, payload or {})
    return viewer_sessions.publish(project, plugin, kind, payload or {}, origin="server")


def register_drop_sniffer(fn) -> None:
    """Recognise a file kind of this plugin's own when it is dropped on the window.

    The desktop app asks the server what dropped files are before doing
    anything with them. Core knows images, masks, cell tables and channel
    lists; a sheet that belongs to a plugin -- gating's gates CSV, say --
    would otherwise be read as a table of cells. A sniffer sees every local
    file first and claims the ones that are its own.

    Args:
        fn (callable): `fn(path, context) -> dict | None`. `context` is
            `{"open": <the open sample, or None>, "target": <the drop zone>}`.
            Return None for anything that is not this plugin's (cheaply: it
            is asked about every dropped file), or
            `{"kind", "label", "detail"?, "action": {"kind", "status",
            "reason"?, "message"}}`. `status` is `"auto"`, `"needs_confirm"`
            or `"blocked"`; the action's `kind` names an executor this
            plugin's own JS registers with `PlexoraDropRouter.registerExecutor`.

    Returns:
        None
    """
    from plexora.server.models import drop_plan

    drop_plan.register_sniffer(fn)


def layers(project, *, kind=None, modality=None) -> list:
    """Every layer of one sample's spatial scene, optionally filtered.

    The server-side counterpart of the browser's `ctx.layers.find`, and the
    same vocabulary: `kind` is the rendering strategy core owns (one of
    `"image"`, `"labels"`, `"points"`, `"shapes"`); `modality` is what the
    data MEANS, which a plugin declares for itself -- a transcripts tool asks
    for `modality="transcripts"` and does not care that it happens to be
    drawn as points.

    Includes the synthesized layers -- the reference image, the segmentation
    mask, the cell centroids -- alongside any registered ones, since "what is
    in this sample" means all of it.

    Args:
        project (Project): The project record to read layers from, e.g.
            `api.project_data(name).project`.
        kind (str, optional): Keep only layers rendered this way. None (the
            default) keeps every kind.
        modality (str, optional): Keep only layers of this modality. None
            (the default) keeps every modality.

    Returns:
        list: The matching layers, bottom of the stack first.
    """
    found = list(project.all_layers)
    if kind:
        found = [layer for layer in found if layer.kind == kind]
    if modality:
        found = [layer for layer in found if layer.modality == modality]
    return found


def layer(project, layer_id):
    """Look up one layer by id.

    Args:
        project (Project): The project record to read the layer from.
        layer_id (str): The layer's id, synthesized ids (the reference image,
            the mask, the centroids) included.

    Returns:
        The matching layer, in the same shape `layers()` returns, or None if
        this project has no layer with that id.
    """
    return project.layer(layer_id)


def sample(project) -> dict:
    """Summarize what this sample is, for a header or a panel title.

    Deliberately small and derived: a plugin that wants the layer objects
    themselves calls `layers()` instead.

    Args:
        project (Project): The project record to summarize.

    Returns:
        dict: `name`, the sorted `modalities` present across its layers,
        `bundles` (where groups of layers came from), the `reference` layer's
        id, and whether the sample is `blank` (no image file at all).
    """
    return {
        "name": project.name,
        "modalities": sorted({layer.modality for layer in project.all_layers
                              if layer.modality}),
        "bundles": [dict(bundle) for bundle in project.bundles],
        "reference": project.reference_layer.id,
        "blank": project.image.is_blank,
    }


def fit_mixture(values, components=3):
    """Fit a Gaussian mixture to one column of values, as Plexora fits it.

    `components` Gaussians over `values` (1-D), seeded, in the values' own
    floating type. Within `page_fits()` on the website the fit may be made by
    one of the page's helper Pythons -- the same code and build, so the same
    numbers -- and `AskAgain` is raised while it is being made.

    Args:
        values (numpy.ndarray): The values, 1-D.
        components (int, optional): How many Gaussians. Defaults to 3.

    Returns:
        numpy.ndarray: The means, then the variances, then the weights, each of
        `components`, in the order the fit found them.
    """
    from plexora.server.models import data_model

    return data_model.fitted(values, components)


def page_fits():
    """A `with` block in which a route's mixture fits (`fit_mixture`) are made
    by the website's helper Pythons, when the page has one and the request can
    be asked again; anywhere else the block changes nothing.

    A fit handed to a helper raises `AskAgain`; the route answers it with
    `ask_again(exc)`, and the website's worker asks the same request again a
    moment later, the one Python thread free meanwhile.

    Example:
        ```python
        from plexora import api

        try:
            with api.page_fits():
                answer = compute_the_fit()
        except api.AskAgain as exc:
            return api.ask_again(exc)
        ```
    """
    from plexora.server.routes import data_routes

    return data_routes.page_fits()


def ask_again(pending):
    """The answer to a request that is to be asked again (`AskAgain`): on the
    website the worker puts it back in its queue for `pending.retry_ms`.

    Args:
        pending (AskAgain): What was raised.

    Returns:
        flask.Response: A 503 saying when to ask again.
    """
    from plexora.server.routes import data_routes

    return data_routes._retry_later(pending)


__all__ = [
    "AskAgain",
    "Dataset",
    "DatasetSchema",
    "ImageHandle",
    "ImageSource",
    "LAYER_SECTION_SLOT",
    "MetadataColumn",
    "NavItem",
    "Plugin",
    "PluginStore",
    "ProjectData",
    "Requirement",
    "Requires",
    "ResourceLocator",
    "ResourceNotLocal",
    "ResourceUnavailable",
    "SegHandle",
    "TableHandle",
    "TableSource",
    "TableSpansImages",
    "ask_again",
    "create_dataset",
    "dataset",
    "deduplicate_names",
    "create_table_project",
    "delete_dataset",
    "delete_project",
    "fit_mixture",
    "json_response",
    "layer",
    "layer_requirement",
    "layers",
    "list_datasets",
    "list_projects",
    "manifest",
    "normalize_shortcut",
    "notify_viewers",
    "page_fits",
    "preview_table",
    "project_data",
    "project_info",
    "records_stamp",
    "register_drop_sniffer",
    "requirement",
    "sample",
    "store",
    "table_operation",
    "table_stream",
    "update_dataset",
    "update_project",
]
