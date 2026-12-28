"""Turning a proposal into a registered sample.

`import_proposal` says what these files are; this writes them down. The split is
deliberate: "what would this be" is answerable without a data root, which is
what makes detection testable and what lets the import screen show a proposal
that is then thrown away for nothing.

**Everything here composes functions that already existed.** The reference image
goes through `register_image_datasource`, the mask through
`attach_segmentation`, the table through `replace_project_data`, a node-backed
resource through `nodes.attach_*` -- the same four the edit page and the
requirements modal call. That is the whole answer to "does this introduce a
second import workflow": there is one set of per-resource writers, and this is a
caller of them rather than a rival to them. A mask attached here and a mask
attached from the Cells control leave an identical record and start an identical
job, which `tests/test_import_entry_points.py` asserts rather than assumes.

Order matters and is fixed:

1. the dataset is validated BEFORE anything is written, because a project is
   filed after it exists and a dataset that vanished in between would leave the
   user with a registered sample in the wrong place and an error page;
2. the reference frame, because every other piece is expressed against it;
3. the mask, then the table, then the registered layers;
4. the builds;
5. the filing, which never fails.

A failure anywhere in 2-4 deletes the half-written project, unless this was a
re-import of one that already existed -- in which case the old one is still
better than nothing.
"""

from __future__ import annotations

import time

from dataclasses import replace as _replace
from pathlib import Path

from plexora import _work
from plexora.server.models import import_proposal, layer_jobs
from plexora.server.models.project import LayerSpec, Project
from plexora.server.utils import boundary_mask, segmentation_pyramid

#: What a flat picture is converted to when it has to be the reference of a
#: multi-layer sample. See `_tiled_picture`.
TILED_PICTURE_SUFFIX = "_tiled.ome.tif"


class ImportError_(Exception):
    """An import that cannot proceed, with something worth showing the user."""


class FolderOfSamples(ImportError_):
    """What was picked is a folder of samples: a dataset to build, not one
    sample to import. `path` is the folder, for the caller to hand on
    (`plexora.create_dataset_from_directory`, the viewer's New Dataset)."""

    def __init__(self, message, path):
        super().__init__(message)
        self.path = path


def _raise_if_cohort(proposal):
    """`FolderOfSamples` when the one thing picked is a folder of samples."""
    cohort = next((entry for entry in proposal.unrecognised if entry.get("dataset")), None)
    if cohort is not None:
        raise FolderOfSamples(cohort["reason"], cohort["path"])


class NameTaken(ImportError_):
    """The name is already registered and the caller did not ask to replace it."""

    def __init__(self, name, suggestion):
        super().__init__(f"A sample called {name!r} already exists.")
        self.name = name
        self.suggestion = suggestion


def _channel_src(project_name, layer_id, channel_name):
    """Where a registered layer's tiles come from.

    `/generated/layer/<sample>/<layer>/<channel>/`, ending in a slash because
    the client's tile source appends `level/x_y.png` to it -- the identical
    shape `imageData[].src` has for the reference image, so one tile source
    serves both.
    """
    return f"/generated/layer/{project_name}/{layer_id}/{channel_name}/"


def _tiled_picture(name, source):
    """A flat PNG/JPEG rewritten as a tiled RGB OME-TIFF in the project.

    Only for a picture that has to be the REFERENCE of a sample with other
    layers -- a Visium hires image with spots over it, a photograph with a mask
    beside it. `image_kind == "rgb"` boots `RgbImageViewer`, which has no layer
    stack, no plugin surface and no way to draw anything on top; a sample
    registered that way could not show its own spots. So the picture is
    converted once, at import, into the format the ordinary viewer reads.

    A lone picture is NOT converted: quick-view of a screenshot is a real use
    and it should stay instant.
    """
    import numpy as np
    import tifffile
    from PIL import Image

    from plexora import paths
    from plexora.server.providers.base import is_remote_locator

    if is_remote_locator(source):
        # A picture at a web address: fetched whole through the chunk cache,
        # converted here like any other.
        import io

        from plexora.server.utils import remote_store

        stem = Path(remote_store.url_name(source)).stem
        opened = Image.open(io.BytesIO(remote_store.read_bytes(source)))
    else:
        source = Path(source)
        stem = source.stem
        opened = Image.open(source)
    target = paths.derived_root(name) / (stem + TILED_PICTURE_SUFFIX)
    target.parent.mkdir(parents=True, exist_ok=True)
    with opened as handle:
        array = np.asarray(handle.convert("RGB"))

    tilesize = 512
    levels = _halvings(array.shape[1], array.shape[0], tilesize)
    with tifffile.TiffWriter(target) as writer:
        # `photometric="rgb"` is what `brightfield.is_rgb_layout` reads to know
        # these three samples are one colour picture rather than a 3-plex
        # panel, which is the difference between an H&E and three grey
        # channels the user has to colour by hand.
        writer.write(array, photometric="rgb", tile=(tilesize, tilesize),
                     compression="zlib", subifds=levels or None)
        # The levels the viewer zooms out through. Derived here rather than
        # later because the source has none at all and a picture this size --
        # a Visium hires image is about 2,000 px -- costs milliseconds to
        # halve. `subfiletype=1` is what marks them as reduced-resolution
        # pages of the one above rather than separate images.
        current = array
        for _ in range(levels):
            current = np.ascontiguousarray(current[::2, ::2])
            writer.write(current, photometric="rgb", tile=(tilesize, tilesize),
                         compression="zlib", subfiletype=1)
    return target


#: What a false-colour composite's three planes are called once split. The
#: file says nothing about which stain went into which plane.
COMPOSITE_CHANNELS = ("Red", "Green", "Blue")
COMPOSITE_COLOURS = ((255, 0, 0), (0, 255, 0), (0, 0, 255))


def _seed_composite_channels(name):
    """Open a composite as it was drawn: every plane on, in its own colour.

    Without this the channel panel's slot defaults apply -- one channel on,
    and in blue, because slot one is blue -- so the plane called Red opened
    blue and the other two not at all. Written as the saved channel list the
    panel reads on boot; the user's first change replaces it.
    """
    import pickle

    from plexora.server.models import database_model

    rows = [{"channel": channel, "start": 0, "end": 255,
             "r": r, "g": g, "b": b, "opacity": 1, "channel_active": True,
             "source": "default"}
            for channel, (r, g, b) in zip(COMPOSITE_CHANNELS, COMPOSITE_COLOURS)]
    database_model.save_list(database_model.ChannelList, datasource=name,
                             cells=pickle.dumps(rows, protocol=4))


def _tiled_layer(name, layer):
    """A flat picture that is a LAYER, rewritten tiled like the reference.

    The layer tile route reads pyramids, and a JPEG is not one. Its geometry
    is re-read from the tiled copy, whose tile size and level count are the
    ones that will be served.
    """
    from plexora.server.models.import_proposal import _geometry_of

    tiled = _tiled_picture(name, layer.src)
    layer.src = str(tiled)
    layer.geometry = _geometry_of(tiled, rgb=True) or layer.geometry
    return layer


def _is_flat_picture(src) -> bool:
    from plexora.server.utils import remote_image

    if not src:
        return False
    return remote_image.suffix_of(str(src)) in remote_image.PICTURE_SUFFIXES


def _halvings(width, height, target):
    levels, longest = 0, max(int(width), int(height))
    while longest > target:
        longest = -(-longest // 2)
        levels += 1
    return levels


#: How often registration asks a node how its pyramid build is going, and
#: how many unanswered asks in a row mean the node has gone.
NODE_PYRAMID_POLL_S = 1.0
NODE_PYRAMID_MISSES = 30


def _pyramidize_answer(said):
    """`register_image_datasource`'s `pyramidize` for the dialog's answer to
    "build a pyramidized copy": None when nothing was said, False for "no",
    the kind of copy for "compressed" / "exact" (the dialog's switch,
    data_model.PYRAMIDIZE_KINDS), True for any other yes."""
    if said is None:
        return None
    value = str(said).strip().lower()
    if value in ("no", "false"):
        return False
    return value if value in ("compressed", "exact") else True


def _pyramidize_on_node(node, resource_id, answers, address):
    """Have the node build a flat image's pyramidized copy, and wait for it.

    Before `attach_image`, because that records the image's geometry -- the
    copy's level count is the whole point. The node's own progress is fed to
    the import rail stage by stage, so the dialog shows the same six steps it
    shows for a local build. A "no" in `answers`, or an image the node does
    not offer to pyramidize (small, already pyramidal, an older node), costs
    one status request. "compressed" / "exact" is passed on as the kind of
    copy; an older node builds its own kind.
    """
    from plexora import nodes as node_api
    from plexora.server.models.import_proposal import _said

    choice = _pyramidize_answer(_said(answers or {}, "pyramidize:", address))
    if choice is False:
        return
    described = node_api.resource_status(node, resource_id)
    if not described.get("pyramid") and described.get("state") != "preparing":
        return
    node_api.pyramidize_on_node(node, resource_id,
                                kind=choice if isinstance(choice, str) else None)
    misses = 0
    while True:
        _work.pause(NODE_PYRAMID_POLL_S)
        try:
            described = node_api.resource_status(node, resource_id)
        except Exception as error:  # noqa: BLE001 -- counted, then said
            misses += 1
            if misses >= NODE_PYRAMID_MISSES:
                raise ValueError(
                    f"{node} stopped answering while it built the pyramidized "
                    f"copy ({error}). It may still finish there; import again "
                    "to pick it up.") from error
            continue
        misses = 0
        state = described.get("state")
        if state == "error":
            raise ValueError(described.get("error")
                             or f"{node} could not build the pyramidized copy.")
        progress = described.get("progress") or {}
        if state != "preparing":
            break
        layer_jobs.registration_progress(
            progress.get("percent") or 0, 100, label=progress.get("label"),
            stage=progress.get("stage"))
    layer_jobs.registration_progress(96, 100, label="Registering the image",
                                     stage="registering")


def _share_image_on_node(node, reference, index):
    """Have the node serve image `index` of the file `reference` was picked
    as, and return its resource id. The file's path is the pick's own
    (`node://<node>/<path>`): a row offered for one image of a browsed file
    carries the id that image will be served under, not yet served."""
    from plexora import nodes as node_api
    from plexora.server.models.import_proposal import _looks_like_a_path
    from plexora.server.routes.import_routes import _node_locator

    said = str(reference.said or "").strip()
    # A `node://<node>/<path>` pick, or a bare path picked with `node=`.
    located = _node_locator(said) if said.startswith("node://") else (node, said)
    if not located or not located[1] or not _looks_like_a_path(located[1]):
        raise ImportError_(
            f"Image {index + 1} of {reference.filename or reference.label} can only be "
            "opened from the file itself on the node: pick the file there.")
    described = node_api.share_path(node, "image", located[1], index=index)
    return str(described.get("id"))


def _register_reference(name, reference, frame, layers, answers=None):
    """Write the sample's coordinate system. Returns the project entry.

    `answers["pyramidize:<pick>"]` is the dialog's answer to "build a
    pyramidized copy of this flat image": "no" opens the original as it is,
    "compressed" / "exact" builds that kind, anything else -- including no
    answer, which is what the API sends -- lets the conversion build the copy
    when the image needs one, of the kind the setting names.
    """
    from plexora.datasource import (register_blank_datasource,
                                    register_image_datasource)

    if reference is None:
        frame = dict(frame or {})
        return register_blank_datasource(
            name, width=frame.get("width") or 1024,
            height=frame.get("height") or 1024,
            pixel_size=frame.get("pixel_size"),
            modality="blank")

    if str(reference.src or "").startswith("node://"):
        from plexora import nodes as node_api
        from plexora.server.models.project import ImageSpec
        from plexora.server.routes.import_routes import _node_locator

        node, resource_id = _node_locator(reference.src)
        index = int(reference.image_index or 0)
        if index:
            # Another image of a file holding several, which inspection did
            # not share (it shares the file, which is its first image): served
            # now as a resource of its own, under the id the row carries.
            resource_id = _share_image_on_node(node, reference, index)
        # An empty record first, then the node fills it in. `attach_image`
        # points an EXISTING project's image at a node -- the geometry, the
        # channel names and the pyramid depth all come back from the machine
        # that can open the file -- so there has to be a project for it to
        # point at.
        _pyramidize_on_node(node, resource_id, answers, reference.src)
        # Which image of a file holding several it is, kept through the attach
        # (the node's resource is that image; the record says so too).
        Project(name=name, image=ImageSpec(
            image_index=index if reference.images else None)).save()
        node_api.attach_image(name, node=node, resource_id=resource_id)
        return Project.load(name).to_entry()

    from plexora.server.providers.base import is_remote_locator

    # A web address stays the string it is: `Path` would fold `https://`
    # into `https:/`. Every branch below takes one -- a picture is fetched
    # through the chunk cache, and the rest stream.
    source = str(reference.src) if is_remote_locator(reference.src) \
        else Path(reference.src)
    flat = _is_flat_picture(reference.src)
    if flat and len(layers) > 1:
        source = _tiled_picture(name, source)
        if reference.modality == "multiplex":
            # A false-colour composite -- a Visium IF run's hires picture.
            # Its three planes are three stains, so they are three channels
            # the user can switch and window, not one colour photograph.
            entry = register_image_datasource(
                name=name, image=source, image_type="fluorescence",
                channel_names=list(COMPOSITE_CHANNELS))
            _seed_composite_channels(name)
            return entry
        return register_image_datasource(name=name, image=source,
                                         image_type="brightfield")
    if flat:
        from plexora.datasource import register_rgb_datasource

        return register_rgb_datasource(name=name, image=source)
    from plexora.server.models.import_proposal import _said

    image_type = "brightfield" if (reference.render or {}).get("rgb") else None
    pyramidize = _pyramidize_answer(_said(answers or {}, "pyramidize:", reference.src))
    # Which image of a microscope file holding several this sample is
    # (`import_proposal._each_image_a_sample`); 0 for every other file.
    return register_image_datasource(name=name, image=source,
                                     image_type=image_type,
                                     pyramidize=pyramidize,
                                     image_index=reference.image_index or 0)


def _name_reference_channels(name, reference):
    """Rename the image's channels to the channel list picked with it.

    After registration and through `rename_channels` -- what the viewer's
    channel-names upload calls -- rather than as `channel_names=` to the
    registration: the conversion counts the channels itself, and a count that
    disagrees with the header detection read (a focus stack kept as one plane)
    would refuse the whole import over a list of names. Here it only leaves
    the image with the names it carries.
    """
    from plexora.datasource import rename_channels

    try:
        rename_channels(name, list(reference.channel_names))
    except ValueError:
        pass


#: What a registered greyscale image layer is drawn in until somebody says
#: otherwise. A neutral blue-grey, chosen the way a channel's first colour is:
#: legible on the dark ground a fluorescence composite is drawn on, and not one
#: of the saturated primaries a user is likely to have given a channel.
#:
#: It matters because a registered layer composites with `lighter`, the same
#: blend a fluorescence channel uses. Served grey it adds equally to all three
#: components and washes whatever is under it toward white; served in a colour
#: it reads as a second signal, which is what it is.
DEFAULT_LAYER_COLOR = "#8ea2b8"

#: Keys the proposal puts in `render` for the import screen's benefit and the
#: record has no use for.
_PROPOSAL_ONLY = ("detail", "frameScale")


def _layer_spec(project_name, proposal, unresolved):
    """One `LayerProposal` as the `LayerSpec` that gets stored.

    The channel addresses are filled in HERE and not by detection, because they
    name the sample the layer ended up in -- which detection does not know and
    must not have to.
    """
    geometry = proposal.geometry or {}
    channels = tuple(
        {**dict(channel),
         "src": _channel_src(project_name, proposal.id, channel["name"])}
        for channel in (proposal.channels or ()))

    # `detail` is the import screen's sentence about this row, not something
    # the viewer draws. It rode along in `render` because that is the bag the
    # proposal had; storing it would put "40k molecules" in every /config on
    # every viewer boot for nothing.
    render = {key: value for key, value in (proposal.render or {}).items()
              if key not in _PROPOSAL_ONLY}
    # Only a greyscale layer. A brightfield one's tiles ARE the picture --
    # three real colour samples, drawn `source-over` -- and tinting those would
    # be colouring an H&E.
    if proposal.kind == "image" and not render.get("rgb") and "color" not in render:
        render["color"] = DEFAULT_LAYER_COLOR
    return LayerSpec(
        id=proposal.id,
        kind=proposal.kind,
        label=proposal.label or proposal.id,
        src=proposal.src,
        modality=proposal.modality,
        channels=channels,
        width=geometry.get("width"),
        height=geometry.get("height"),
        max_level=geometry.get("maxLevel"),
        tile_width=geometry.get("tileWidth"),
        tile_height=geometry.get("tileHeight"),
        transform=proposal.transform,
        transform_source=proposal.transform_source,
        pixel_size=({"value": proposal.pixel_size, "unit": "µm",
                     "source": "metadata"} if proposal.pixel_size else None),
        render=render,
        source=dict(proposal.bundle) if proposal.bundle else None,
        # A layer whose drawable form has to be built is `pending` from the
        # moment it is written, so the viewer never asks for tiles that do not
        # exist yet and the card says what it is waiting for.
        status="pending" if _needs_build(proposal) else "ready",
        unresolved=tuple(unresolved),
    )


def _needs_build(proposal) -> bool:
    """Whether this layer has to be prepared before anything can be drawn.

    A points layer does: what is drawn is a tile cache derived from a vendor
    file, and the file itself is not servable. An image layer does not -- its
    pixels are already in a format the tile route reads.
    """
    # Visium spots are the exception: what is drawn is the sample's table,
    # converted on the way in, and the panel that draws it reads that whole.
    return (proposal.kind == "points"
            and (proposal.render or {}).get("pointKind") != "spot")


#: Bundle formats whose tables arrive in a frame Plexora cannot read as it
#: stands. Everything in one of these runs is in MICRONS and its cell ids are
#: vendor strings; see `server/utils/xenium_cells.py` for what that breaks.
_SPATIAL_FORMATS = ("xenium", "visium_hd", "visium")


def _spatial_context(table, *, frame_scale=None, pixel_size=None):
    """`{"pixel_size", "root"}` for a table that needs correcting, else None.

    Keyed on the BUNDLE's format rather than on the table's shape: a CSV that
    happens to have `cell_id` and `x_centroid` columns is somebody's own
    quantification in whatever frame they chose, and rescaling it by a pixel
    size would move every cell for no reason anybody could find.

    @param frame_scale - what the reference is of a Visium run's full-res
        frame: the reference's own on a fresh import, the one recorded on the
        run's bundle when a table is added to an existing sample.
    @param pixel_size - microns per reference pixel, for a Xenium run.
    """
    bundle = dict(table.bundle or {})
    if bundle.get("format") not in _SPATIAL_FORMATS:
        return None
    if bundle.get("format") in ("visium_hd", "visium"):
        # The matrix is converted on the way in (import_routes._tenx_context);
        # what it needs from here is what the reference is of the run's
        # full-res frame, which is where Space Ranger states every position.
        return {"format": bundle["format"], "root": bundle.get("root"),
                "frame_scale": frame_scale or 1.0}
    return {
        "pixel_size": pixel_size,
        "root": bundle.get("root"),
    }


def _preferred_mask(layers):
    """Which of the proposal's mask candidates becomes the segmentation.

    A raster mask the user brought wins over a run's own boundary polygons,
    always. Somebody who hands Plexora a mask has segmented this slide
    themselves -- with their model, their parameters, their corrections --
    and quietly drawing the vendor's outlines over it because they happened
    to import the run folder too would replace their answer with one they did
    not ask for.

    The loser is not discarded: it goes back to being an ordinary registered
    layer, so the run still records what it shipped.
    """
    candidates = [l for l in layers if l.role == "mask"]
    if not candidates:
        return None
    chosen = next(
        (l for l in candidates
         if not boundary_mask.is_boundary_source(l.src or "")),
        candidates[0])
    for layer in candidates:
        if layer is not chosen:
            layer.role = "layer"
    return chosen


def register_sample(proposal, *, name=None, dataset=None, answers=None,
                    replace=None, data_dir=None, token=None):
    """Write one `SampleProposal` down as a project. See `_register_sample`.

    This wrapper only times it for optional telemetry (`import.summary`: the
    kind of import and how it ended, never a name or a path).
    """
    from time import perf_counter

    started = perf_counter()
    outcome, failure = "error", "other"
    try:
        result = _register_sample(proposal, name=name, dataset=dataset, answers=answers,
                                  replace=replace, data_dir=data_dir, token=token)
        outcome, failure = "registered", "none"
        return result
    except NameTaken:
        outcome, failure = "name_taken", "none"
        raise
    except BaseException as error:
        # Refused with a reason (the files cannot be imported as picked)
        # against anything unexpected.
        from plexora.telemetry.dataset import failure_of

        if isinstance(error, (ImportError_, ValueError)):
            outcome = "declined"
        failure = failure_of(error)
        raise
    finally:
        _report_import(proposal, outcome, (perf_counter() - started) * 1000.0,
                       replaced=bool(replace), failure=failure)


def _report_import(proposal, outcome, ms, *, replaced, failure="none"):
    try:
        from plexora.telemetry import dataset, schema
        from plexora.telemetry.client import telemetry

        if not telemetry.enabled:
            return
        formats = [b.get("format") for b in (proposal.bundles or ())
                   if isinstance(b, dict)]
        kind = next((f for f in formats if f in schema.IMPORT_KINDS), None)
        fmt = dataset.format_of(proposal)
        reference = next((l for l in proposal.layers if getattr(l, "reference", False)), None)
        platform = dataset.platform_of(formats, getattr(reference, "modality", None))
        if kind is None:
            roles = {getattr(layer, "role", None) for layer in proposal.layers}
            has_image = any(getattr(layer, "reference", False) for layer in proposal.layers)
            kind = "image" if has_image else ("table" if "table" in roles else "other")
        record = {
            "kind": kind, "outcome": outcome, "replaced": replaced,
            "layers": min(64, sum(1 for l in proposal.layers
                                  if getattr(l, "role", None) == "layer")),
            "register_ms": schema.band_ms(ms),
            "failure": failure,
        }
        if fmt:
            record["format"] = fmt
        if platform:
            record["platform"] = platform
        telemetry.emit("import.summary", record)
        telemetry.run("data.import.register",
                      {"registered": "ok", "name_taken": "refused",
                       "declined": "refused"}.get(outcome,
                                                  "cancelled" if failure == "cancelled" else "failed"),
                      ms / 1000.0, format=fmt)
    except Exception:
        pass


def _report_refused(failure):
    """An import refused before there was a sample to register."""
    try:
        from plexora.telemetry.client import telemetry

        telemetry.emit("import.summary", {"kind": "other", "outcome": "declined",
                                          "failure": failure})
    except Exception:
        pass


def _register_sample(proposal, *, name=None, dataset=None, answers=None,
                     replace=None, data_dir=None, token=None):
    """Write one `SampleProposal` down as a project.

    @param name - overrides the proposed name. A collision raises `NameTaken`
        with a free suggestion rather than silently renaming: somebody who
        typed a name meant it, and quietly filing their import under
        `melanoma_2` is how two copies of one slide happen.
    @param replace - the name of an existing sample this is a re-import of.
        Its layers are replaced in place (`with_layer` keeps a layer's
        position), so correcting a pixel size does not restack somebody's
        scene.
    @returns `{"name", "layers": [{"id", "status"}], "pending", "reload"}`
    """
    from plexora import get_config_names
    from plexora.datasource import _dedupe_dataset_name
    from plexora.server.routes.import_routes import _dataset_request

    answers = dict(answers or {})
    # FIRST, before a byte is written. Filing happens after the project exists,
    # so a dataset that has since been deleted would otherwise be reported
    # against a sample that is already registered -- the user ends up with the
    # thing they asked for in a place they did not ask for and an error page.
    #
    # `_dataset_request` is the import form's own validator, reused verbatim:
    # it resolves a new name that turns out to be an existing folder, and it
    # refuses a deleted id. Its input is a form mapping, so a caller's
    # `{"id": ...}` / `{"new": ...}` (or a bare id string) is translated here
    # rather than the validator growing a second calling convention.
    dataset_id, new_dataset = _dataset_request(_dataset_form(dataset))

    existing = set(get_config_names())
    # A name somebody TYPED and a name detection derived are different things.
    # A typed one is an instruction: filing their import under `melanoma_2`
    # because a folder of that name already exists is how two copies of one
    # slide happen, so that collides loudly with a free name offered. A derived
    # one nobody chose, so it deduplicates in silence -- which is what makes
    # importing two slides from one folder work without a dialog per slide.
    wanted = (name or proposal.name or "sample").strip()
    if name and wanted in existing and replace != wanted:
        raise NameTaken(wanted, _dedupe_dataset_name(wanted, existing))
    final = wanted if replace == wanted else _dedupe_dataset_name(wanted, existing)

    layers = list(proposal.layers)
    reference = next((l for l in layers if l.reference), None)
    mask = _preferred_mask(layers)
    table = next((l for l in layers if l.role == "table"), None)
    # After `_preferred_mask`, which demotes a mask candidate that lost.
    registered = [l for l in layers if l.role == "layer"]

    created = replace != final
    with layer_jobs.registering(
            token, [l.id for l in layers if l.role != "note"]):
        return _register(final, created, proposal, answers, layers, reference,
                         mask, table, registered, dataset_id, new_dataset)


def _register(final, created, proposal, answers, layers, reference, mask,
              table, registered, dataset_id, new_dataset):
    """`register_sample`'s writes, reporting each step as it starts and ends."""
    from plexora.server.routes.import_routes import (_file_under,
                                                     attach_segmentation,
                                                     replace_project_data)

    from plexora.server.models import data_model

    step = layer_jobs.registration_step
    if created:
        # A new sample's name is free in the registry, so a project loaded
        # under it is one deleted since (by another process, say): the next
        # open must read this sample's files, not serve that one's.
        data_model.unload(final)
    try:
        if reference is not None:
            step(reference.id, "Preparing the image")
        _register_reference(final, reference, proposal.frame, layers,
                            answers=answers)
        if reference is not None and reference.channel_names:
            _name_reference_channels(final, reference)
        if reference is not None:
            step(reference.id, status="ready")

        if table is not None:
            step(table.id, "Reading the table")
            replace_project_data(final, table.src, {
                "table": table.table, **_subset_of(table, answers),
            }, spatial=_spatial_context(
                table,
                frame_scale=((reference.render or {}).get("frameScale")
                             if reference is not None else None),
                pixel_size=(reference.pixel_size
                            if reference is not None else None)))
            step(table.id, status="ready")

        def _apply(project):
            if reference is not None and reference.modality:
                project = project.patch(
                    image=_replace(project.image, modality=reference.modality))
            if reference is not None and reference.pixel_size \
                    and not project.image.pixel_size:
                # The run states it and the registration already uses it --
                # every layer's transform is built from this number -- so a
                # project whose ImageSpec did not carry it was one where the
                # scale bar said "px" while every transform in the file was in
                # microns. Only when nothing else has said: a value the user
                # typed outranks one read off a manifest.
                project = project.patch(image=_replace(
                    project.image,
                    pixel_size={"value": float(reference.pixel_size),
                                "unit": "µm", "source": "metadata"}))
            for bundle in proposal.bundles:
                if (reference is not None
                        and bundle.get("format") in ("visium_hd", "visium")
                        and (reference.render or {}).get("frameScale")):
                    # Recorded for "+ Add Layer": what the reference is of
                    # this run's full-res frame. See `_scoped_sample`.
                    bundle = {**bundle,
                              "frameScale": reference.render["frameScale"]}
                project = project.with_bundle(bundle)
            for layer in registered:
                project = project.with_layer(
                    _layer_spec(final, layer, _outstanding(layer, answers)))
            return project

        for layer in registered:
            if layer.kind == "image" and _is_flat_picture(layer.src):
                step(layer.id, "Preparing the image")
                _tiled_layer(final, layer)
        Project.mutate(final, _apply)
        for layer in registered:
            if _needs_build(layer):
                # Its build starts once the record exists; the rail hands
                # over to `/import/status?sample=` for that part.
                step(layer.id, status="waiting",
                     message="builds once the sample opens")
            else:
                step(layer.id, "Recorded", status="ready")

        # LAST, and not where it reads most naturally. A mask stated as
        # boundary polygons is drawn into the reference frame by a job that
        # reads the pixel size off the project -- and the patch above is
        # where the pixel size arrives. Attaching before it ran drew every
        # Xenium cell at one pixel per micron: a fifth-scale mask in the
        # corner of its own slide.
        if mask is not None:
            attach_segmentation(
                final, mask.src,
                transform=(mask.transform
                           if boundary_mask.is_boundary_geojson(mask.src or "")
                           else None))
            step(mask.id, "Queued", status="ready")
    except Exception:
        # A half-written sample is worse than none: it appears in the library,
        # opens onto an error and gives the user nothing to act on. A
        # RE-import is different -- what was there before this attempt is still
        # a working sample, and deleting it would turn a failed correction into
        # data loss.
        if created:
            found = Project.find(final)
            if found is not None:
                # Let go first: a viewer may have opened the half-written
                # sample, and Windows will not delete a file held open.
                data_model.unload(final)
                found.delete()
        raise

    if created:
        # Again, now the name is in the registry: before, `loaded_scope` had
        # no root to put to it, so on a shared root the deleted project's
        # (root, name) was never matched above. Also lets go of a sample a
        # viewer opened while it was half registered.
        data_model.unload(final)
    project = Project.load(final)
    started = []
    for layer in project.spatial_layers:
        if layer.pending:
            layer_jobs.start_builder(project, layer)
        started.append({"id": layer.id, "status": layer.status})

    # Never raises: every caller is past the point of no return, so a dataset
    # that vanished costs the filing and not the import.
    _file_under(final, dataset_id, new_dataset)

    return {
        "name": final,
        "layers": started,
        "pending": any(entry["status"] == "pending" for entry in started),
    }


def _dataset_form(dataset):
    """A caller's dataset argument as the form mapping `_dataset_request` takes."""
    if not dataset:
        return {}
    if isinstance(dataset, str):
        return {"dataset": dataset}
    return {"dataset": str(dataset.get("id") or ""),
            "dataset_new": str(dataset.get("new") or dataset.get("name") or "")}


def _outstanding(layer, answers):
    """Which of this layer's questions the user did not answer.

    Recorded on the layer rather than blocking the import -- the same move
    `DataSpec.unresolved` makes. Whatever needs the answer asks for it later,
    with the file already registered and the sample already open.
    """
    from plexora.server.models.import_proposal import plain_question_id

    # Recorded under the plain id -- `table`, not `table@<pick>` -- because
    # that is what the tool that asks later looks for.
    return tuple(plain_question_id(key) for key in (layer.needs or ())
                 if not answers.get(key)
                 and not answers.get(plain_question_id(key)))


def _subset_of(table, answers):
    """Which image of a multi-image table this sample reads, as
    `replace_project_data` takes it: what detection chose for the row
    (`import_proposal._choose_subsets` -- answered, or matched by name), else
    what a script passed as `subset_column`/`subset_value`. Nothing chosen is
    nothing passed, and the table is recorded unresolved as before."""
    chosen = table.subset or {}
    if chosen.get("column") and chosen.get("value") is not None:
        return {"subset_column": chosen["column"],
                "subset_value": str(chosen["value"])}
    return {"subset_column": answers.get("subset_column"),
            "subset_value": answers.get("subset_value")}


def _reload_if_open(project_name, previous):
    """Re-read the sample a viewer has open, now that its table changed.

    The record alone is not enough: the loaded project keeps serving the table
    -- or the absence of one -- it was opened with, so the cells the page asks
    for next would be the old ones, or none. A large table is read behind the
    viewer and the page follows it in (views/loadProgress.js `track`); one
    that will not read puts `previous` back, as the requirements form does.
    """
    from plexora.server.models import data_model
    from plexora.server.routes.tool_routes import _reload_or_restore

    if previous is None or not data_model.is_loaded(project_name):
        return
    error = _reload_or_restore(project_name, previous, wait_for_table=False)
    if error:
        raise ImportError_(error)


def register_layers(project_name, proposal, *, answers=None):
    """Add a proposal's layers to a sample that already exists.

    "+ Add Layer", the requirements modal's layer row, and the edit page's
    Layers section all end here. It goes through the SAME per-resource writers
    as a fresh import -- a mask added here is `attach_segmentation`, a table is
    `replace_project_data` -- which is what makes "add a mask from the Layers
    panel" and "add a mask from the Cells control" one code path rather than
    two that drift.

    @returns `{"layers", "reload", "table", "pending"}`. `table` says a cell
        table was attached, which the page takes on in place. `reload` is true
        only when a MASK was
        attached: that inserts the "Area" placeholder into `imageData`, and
        every channel index on the open page is wired into the GL pass, so the
        page has to be rebuilt. Everything else is adopted in place.
    """
    from plexora.server.routes.import_routes import (attach_segmentation,
                                                     replace_project_data)

    answers = dict(answers or {})
    mask = _preferred_mask(proposal.layers)
    table = next((l for l in proposal.layers if l.role == "table"), None)
    registered = [l for l in proposal.layers if l.role == "layer"]
    # Each step said as it starts and ends, as a fresh import says them
    # (`_register`): a cell table in a bucket is copied here first, minutes
    # of download whose progress the dialog shows (`add_layers`' token).
    step = layer_jobs.registration_step

    before = Project.find(project_name)
    if mask is not None:
        # Polygons stated in a run's full-res frame carry the transform
        # `_scoped_sample` composed with the recorded frame scale, as a fresh
        # import's do (`_register`); without it they are drawn in full-res
        # pixels over a hires picture.
        attach_segmentation(
            project_name, mask.src,
            transform=(mask.transform
                       if boundary_mask.is_boundary_geojson(mask.src or "")
                       else None))
        step(mask.id, "Queued", status="ready")
    if table is not None:
        previous = Project.find(project_name)
        step(table.id, "Reading the table")
        # What a fresh import reads off its reference, read off the sample
        # instead: the frame scale recorded on the run's bundle, and the
        # reference's pixel size. Without them a run's table is attached as
        # the vendor wrote it -- Visium positions in full-res pixels, Xenium
        # centroids in microns beside a string cell id.
        recorded = list(previous.bundles if previous is not None else ())
        own = (table.bundle or {}).get("id")
        frame_scale = next(
            (b.get("frameScale") for b in recorded
             if b.get("id") == own and b.get("frameScale")),
            next((b.get("frameScale") for b in recorded
                  if b.get("frameScale")), None))
        pixel_size = (((previous.image.pixel_size or {}).get("value"))
                      if previous is not None else None)
        try:
            replace_project_data(project_name, table.src, {
                "table": table.table, **_subset_of(table, answers),
            }, spatial=_spatial_context(table, frame_scale=frame_scale,
                                        pixel_size=pixel_size))
        except Exception:
            # Not half done: the mask this call attached goes back to what was
            # there, so a refused table never leaves a sample with a new mask
            # and its old cells (the `reclassify` rule).
            if mask is not None and before is not None:
                _restore_mask(project_name, before.segmentation)
            raise
        _reload_if_open(project_name, previous)
        step(table.id, status="ready")

    def _apply(project):
        for bundle in proposal.bundles:
            recorded = project.bundle(str(bundle.get("id") or "")) or {}
            if recorded.get("frameScale") and not bundle.get("frameScale"):
                # The run again, with no reference among the picks to say
                # what it is of the full-res frame: the fresh import's answer
                # stays, or the next layer added from it lands unscaled.
                bundle = {**bundle, "frameScale": recorded["frameScale"]}
            project = project.with_bundle(bundle)
        for layer in registered:
            project = project.with_layer(
                _layer_spec(project_name, layer, _outstanding(layer, answers)))
        return project

    Project.mutate(project_name, _apply)

    project = Project.load(project_name)
    added = {layer.id for layer in registered}
    started = []
    for layer in project.spatial_layers:
        if layer.id not in added:
            continue
        if layer.pending:
            layer_jobs.start_builder(project, layer)
        started.append({"id": layer.id, "status": layer.status})

    return {"layers": started, "reload": mask is not None,
            # A table is taken on in place: the page re-reads the record's
            # read spec rather than reloading (importSample.finishScoped).
            "table": table is not None,
            "pending": any(entry["status"] == "pending" for entry in started)}


def import_sample(paths, *, answers=None, name=None, dataset=None, node=None,
                  replace=None, index=0, key=None, token=None):
    """Inspect these paths and register the sample they make.

    The one function every entry point reaches -- the modal's route, the Python
    API, the CLI. Inspection is re-run here rather than trusting a proposal
    handed back by a client, so the record is always written from what the
    files actually say.

    @param index - which of the samples these paths make. A bulk import posts
        once per sample, and `index` is how it says which.
    @param key - that sample's `SampleProposal.key`, when the caller has one.
        `index` alone is a position in a list this call has just rebuilt, and
        the clamp below will happily register SOMETHING for an index that no
        longer exists -- so a caller that knows what it was looking at says
        so, and a mismatch is refused rather than quietly importing its
        neighbour. Optional: the Python API and the CLI pass paths and nothing
        else, and there is nothing for them to disagree with.
    @param token - names this request for `/import/status?registration=`, so the
        dialog can draw progress before the sample exists.
    """
    # What the inspect a moment ago found, when these are the same unchanged
    # files (`import_proposal.inspected`: keyed by each file's size and
    # modification time, so still what the files say); otherwise read now.
    proposal = (import_proposal.inspected(paths, node=node, answers=answers)
                or import_proposal.inspect_paths(paths, node=node, answers=answers))
    if not proposal.samples:
        reasons = [entry["reason"] for entry in proposal.unrecognised]
        _raise_if_cohort(proposal)
        _report_refused("unsupported")
        raise ImportError_(
            reasons[0] if reasons else "Nothing Plexora can read here.")
    sample = proposal.samples[min(index, len(proposal.samples) - 1)]
    if key and sample.key != key:
        _report_refused("mismatch")
        raise ImportError_(
            "These files have changed since they were looked at. Look again, "
            "then import.")
    if sample.existing and not name and not replace:
        # This data is already registered. Reopening rather than making a
        # second copy of it -- the rule quick view has always followed, and the
        # reason is that two projects over one slide diverge: each collects its
        # own ROIs, gates and figures, and nothing afterwards can tell you that
        # the other one exists. A caller who genuinely wants a second copy says
        # so by naming it.
        return {"name": sample.existing, "layers": [], "pending": False,
                "existing": True}
    try:
        result = register_sample(sample, name=name, dataset=dataset,
                                 answers=answers, replace=replace, token=token)
        # The example folder a tutorial opens (plexora/samples.py): its tools' column questions are
        # answered here, so a tool tutorial on it opens straight into the tool.
        if node is None and isinstance(result, dict) and result.get("name") and not result.get("pending"):
            from plexora import samples

            example = samples.example_of(paths)
            if example:
                samples.prepare(result["name"], example)
        return result
    finally:
        # Registered (or not): what any remembered inspect said about
        # `existing` may be out of date now.
        import_proposal.forget_inspected()


def reclassify(project_name, layer_id, target):
    """Read one of a sample's files as the other thing: its segmentation mask
    as an image layer, or an image layer as its mask. In place -- the sample,
    its other layers, its table and everything done on them stay.

    Detection can be wrong in either direction, and before this the only way
    to correct it after import was to delete the file's registration and add
    it again, which re-ran the same detection and usually reached the same
    conclusion. This is the import dialog's role menu, after the fact: the
    file is detached from where it is and added again through `add_layers`
    with its `mask-or-image` question already answered, so the record it
    ends up as is exactly the one a fresh import with that answer writes.

    Undone if the second half fails, so a refused file never leaves the
    sample short of something it had.

    @param layer_id - the mask's reserved id (`__mask__`) to make it an image,
        or a registered image layer's id to make it the mask.
    @param target - "image" or "mask".
    @returns `add_layers`' answer, with `reload` true -- either direction
        changes the mask, which shifts every channel index on the page.
    """
    from plexora.server.models import import_proposal
    from plexora.server.models.project import MASK_LAYER_ID
    from plexora.server.routes.import_routes import (_node_locator,
                                                     attach_segmentation)

    project = Project.find(project_name)
    if project is None:
        raise ImportError_(f"Unknown sample: {project_name!r}")
    if target not in ("image", "mask"):
        raise ImportError_("A file can be read as an image or as a mask.")

    if target == "image":
        if layer_id != MASK_LAYER_ID:
            raise ImportError_("Only the segmentation mask can be read as an "
                               "image layer from here.")
        source = project.segmentation.source
        if not source:
            raise ImportError_(f"{project_name} has no segmentation mask.")
        if project.resource("segmentation") is not None or _node_locator(source):
            raise ImportError_(
                "This mask is served by a data node. Remove it, then add the "
                "file again from the import dialog as an image.")
        if (boundary_mask.is_boundary_source(source)
                or segmentation_pyramid.is_polygon_source(source)):
            # Detection never doubted these: they are outlines, and as an
            # image layer they would draw nothing at all.
            raise ImportError_(
                "This mask is cell outlines (polygons), not pixels, so there is "
                "no image to draw from it.")
        answers = {f"mask-or-image:{source}": "image"}
        attach_segmentation(project_name, None)
        try:
            result = add_layers(project_name, [source], answers=answers)
        except Exception:
            _restore_mask(project_name, project.segmentation)
            raise
        return {**result, "reload": True, "now": "image"}

    layer = project.layer(layer_id)
    if layer is None or layer.kind != "image" or not layer.src:
        raise ImportError_("Only an image layer read from a file can become "
                           "the segmentation mask.")
    if _node_locator(layer.src):
        raise ImportError_(
            "This layer is served by a data node. Remove it, then add the "
            "file again from the import dialog as a segmentation mask.")
    geometry = import_proposal._geometry_of(layer.src) or {}
    if not import_proposal._single_plane(geometry):
        raise ImportError_(
            f"{layer.label or layer.id} has {geometry.get('numChannels')} "
            "channels. A segmentation mask is one plane of cell ids.")
    stack = project.spatial_layers
    Project.mutate(project_name, lambda current: current.without_layer(layer_id))
    try:
        result = add_layers(project_name, [layer.src],
                            answers={f"mask-or-image:{layer.src}": "mask"})
        if not result.get("reload"):
            raise ImportError_(f"{layer.label or layer.id} could not be read "
                               "as a segmentation mask.")
    except Exception:
        # The layer back where it was in the stack, and the mask it would have
        # replaced back too if it got that far.
        Project.mutate(project_name,
                       lambda current: current.patch(spatial_layers=stack))
        _restore_mask(project_name, project.segmentation)
        raise
    return {**result, "now": "mask"}


def _restore_mask(project_name, segmentation):
    """Put a sample's mask back as `segmentation` recorded it -- its file, how
    it is drawn and where its polygons land -- if it is no longer that."""
    from plexora.server.routes.import_routes import attach_segmentation

    current = Project.find(project_name)
    if current is None or str(current.segmentation.source or "") == str(
            segmentation.source or ""):
        return
    attach_segmentation(project_name, segmentation.source or None,
                        mode=segmentation.mode,
                        transform=(list(segmentation.transform)
                                   if segmentation.transform else None))


def add_layers(project_name, paths, *, answers=None, node=None, token=None):
    """Inspect these paths and add them to an existing sample.

    @param token - names this request for `/import/status?registration=`, as
        `import_sample`'s does, so the dialog can draw each step's progress
        while the POST runs.
    """
    proposal = import_proposal.inspect_paths(
        paths, node=node, answers=answers, sample=project_name)
    if not proposal.samples:
        reasons = [entry["reason"] for entry in proposal.unrecognised]
        _raise_if_cohort(proposal)
        raise ImportError_(
            reasons[0] if reasons else "Nothing Plexora can read here.")
    sample = proposal.samples[0]
    with layer_jobs.registering(
            token, [l.id for l in sample.layers if l.role != "note"]):
        return register_layers(project_name, sample, answers=answers)
