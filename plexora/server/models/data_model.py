import numpy as np
import polars as pl
import os
import io
from pathlib import Path
from plexora import _work, paths, get_config
from plexora.server.utils import brightfield
from plexora.server.utils import fast_png
from plexora.server.utils import safe_pickle
from plexora.server.utils import image_pyramid
from plexora.server.utils import segmentation_pyramid
from plexora.server.models.adapters import MetadataColumn, get_adapter
from plexora.server.models import consistency, database_model, centroid_tiles, mixture_fit
from plexora.server.models.project import (
    IMAGE_TYPE_BRIGHTFIELD, Project, config_transaction, read_config,
    write_config,
)
from plexora.server import providers
from plexora.server.utils import smallestenclosingcircle
# Stdlib-only and allocation-free when no tile request armed it: a `mark` on a
# thread that is not timing a tile is one getattr. See the tile path below.
from plexora.telemetry import performance as _perf
from PIL import Image
from itertools import chain
import time
import json
import pickle
import tifffile as tf
import re
import collections
import dataclasses
import contextlib
import contextvars
import heapq
import itertools
import sys
import threading
import zarr
# scikit-learn and scipy are imported where a fit is made (`channel_gmm_of`,
# `prime_hot_code`), not here: on the website they are stages of their own
# (`scipy` and `fit`, plexora/browser/stages.py) that arrive when first used
# instead of costing every visit ~2 s before the app can answer anything. The
# desktop still pays them before serving, on one thread: prime_hot_code's
# mixture fit imports both, and every CLI entry runs it before its first request.
import logging

# `_log`, not `log`: prime_hot_code takes a `log` callback of its own.
_log = logging.getLogger(__name__)

#: The loaded project's cell index (server/utils/spatial_index.SpatialIndex),
#: or None: no table, no coordinates, or not built since the last load.
ball_tree = None
source = None
config = None
seg = None
zarray = None
channels = None
metadata = None
#: The loaded image's `VolumeSource` (plexora/server/volume) when it is a
#: z-stack or time series, else None. `channels` is then its default plane;
#: every other plane, projection and section is reached through
#: server/models/views.py.
volume_source = None
load_lock = threading.RLock()
# Name of the datasource whose load_datasource() body has run to completion.
# This is the ONLY correct "is it loaded?" signal: `datasource` and `seg` are
# legitimately None for image-only projects (no feature table, no
# segmentation), so guards that infer loadedness from them can never
# short-circuit -- they re-run the whole load (reopening the OME-TIFF, wiping
# the derived caches, bumping load_generation) on every single tile request.
_loaded_source = None

# What serves each of the loaded project's three scientific resources -- see
# plexora/server/providers. Set under `load_lock` alongside every other global
# here, and never read outside a dispatch guard.
_providers = providers.EMPTY
#: (provider, spec, Fingerprint) of the last table read started, taken just
#: before the read: what `viewer_table` compares an agent session's own
#: identity of the project against, so a session can take the table the
#: viewer already holds instead of reading the file a second time.
_table_read_as = None
# True only while a project with at least one node-backed resource is loaded.
#
# Every dispatch guard below tests this global FIRST, and it is False for every
# project that has no `resources` block in its config entry -- which is every
# project that existed before multi-source support. That is what makes this
# whole mechanism free when it is not used: the single-server path pays one
# module-global read and one branch, never a dict lookup, an attribute chain or
# a method call. In particular the warm-tile path (0.005 s, and the hottest
# path in the app) is untouched, because its cache key does not change here.
_remote = False
# kind -> why that resource could not be read, for the resources whose node was
# unreachable at load time. Empty for a project that loaded completely, which
# is every single-server project. Read through `resource_unavailable()` so a
# control can say WHICH node is not answering rather than only that something
# is missing -- "Segmentation lives on node 'hpc-a', which is unreachable" is
# something a user can act on; a greyed-out checkbox is not.
_resource_errors = {}

# scope (loaded_scope()) -> why the IMAGE could not be opened, classified.
#
# The image is exempt from `attempt`'s swallowing and stays loud -- see the
# comment above it -- so a project whose image has moved raises out of
# load_datasource and reaches the browser as a 500 per tile. That is still the
# behaviour; what this adds is a RECORD of which of the three it was, so
# something can say "the file is missing" rather than "500". Keyed by scope
# rather than by name for the same reason `_loaded_source` is: a shadowed
# project is a different image under the same name.
#
# Deliberately NOT `_resource_errors`: that dict is "this resource's node is
# unreachable, the rest of the project still works", which is a different
# situation with a different fix and a different surface (a banner offering to
# connect). Keeping them apart is what lets each say only what it knows.
_image_failures = {}

#: How long a recorded image failure answers for before the file is consulted
#: again. A burst of failing tiles asks once per tile; without this, each ask
#: would be another attempt to open a file that is not there.
IMAGE_STATUS_TTL_S = 10

#: The statuses `image_status` reports. `ok` is the fourth answer.
IMAGE_FAILURE_STATUSES = ("missing", "inaccessible", "corrupt", "unavailable",
                          "offline")


def classify_image_error(exc):
    """Which of the three ways an image can fail to open this was.

    Pure, so it can be tested without a file. The order matters and the
    fall-through is deliberate: `tifffile.TiffFileError` subclasses
    `ValueError`, and so does most of what a truncated or malformed file
    raises out of a reader, so "anything else" IS the corrupt case rather
    than an unknown one. A reader that raises `OSError` for a short read is
    caught by the `errno` test rather than by its class, since `OSError` is
    also `FileNotFoundError`'s and `PermissionError`'s base.

    @returns (status, detail) -- status is one of IMAGE_FAILURE_STATUSES,
             detail is one line fit to show somebody.
    """
    detail = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
    # Before ResourceUnavailable, which it subclasses: a web address that does
    # not answer has no node to reconnect, and what was cached still draws.
    if isinstance(exc, providers.RemoteUnreachable):
        return "offline", detail
    if isinstance(exc, providers.ResourceUnavailable):
        return "unavailable", detail
    if getattr(type(exc), "INSTALL", None) and isinstance(exc, ImportError):
        return "inaccessible", detail
    # A node that turns this server away: the image is fine, the access is not.
    if isinstance(exc, (providers.NodeRefused, providers.NodeVersionMismatch)):
        return "inaccessible", detail
    if isinstance(exc, FileNotFoundError):
        return "missing", detail
    if isinstance(exc, PermissionError):
        return "inaccessible", detail
    return "corrupt", detail


def _record_image_failure(datasource_name, status, detail, src=None):
    """Remember why this project's image would not open. Under load_lock."""
    _image_failures[loaded_scope(datasource_name)] = {
        "status": status,
        "detail": detail,
        "src": str(src) if src else "",
        "at": time.time(),
    }


def _clear_image_failure(datasource_name):
    _image_failures.pop(loaded_scope(datasource_name), None)

# Cache of derived, expensive-to-recompute results, keyed off the currently
# loaded datasource. Cleared whenever load_datasource actually (re)loads data,
# since these caches were only ever valid for the previously loaded content.
_gmm_cache = {}
# Per-key locks making an uncached get_channel_gmm() single-flight: the compute
# is ~0.7 s and is triggered from the tile path, so concurrent requests for the
# same channel must wait for one computation rather than each doing their own.
_gmm_compute_locks = {}
_gmm_compute_locks_guard = threading.Lock()


def _gmm_compute_lock(cache_key):
    with _gmm_compute_locks_guard:
        lock = _gmm_compute_locks.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _gmm_compute_locks[cache_key] = lock
        return lock


_image_stats_cache = {}
# A slab projection's mean-pooled overview, keyed (datasource, stats_key) --
# the `zarray` of a view, which the slab's histogram and mixture fit are
# computed over (see _view_overview). Bounded, oldest first: each entry is
# every channel of an overview, and scrubbing a slab's range mints a new key
# per range.
_view_overview_cache = collections.OrderedDict()
_VIEW_OVERVIEW_CACHE_MAX = 8
#: The same bound on the website, whose tab holds every entry in its 4 GiB
#: (server/utils/tab_room.py): a 70-channel stack's entry is ~130 MB.
_VIEW_OVERVIEW_CACHE_MAX_WEBSITE = 2


def _overview_cache_max() -> int:
    """How many views' overviews each overview cache keeps."""
    from plexora.server.utils import tab_room

    return _VIEW_OVERVIEW_CACHE_MAX_WEBSITE if tab_room.on_website() else _VIEW_OVERVIEW_CACHE_MAX
_description_cache = {}
_gate_filter_cache = {}
_consistency_cache = {}
# One entry per (datasource, annotation column) -- see get_metadata_column.
# Bounded rather than unbounded like the caches above: those hold one small
# summary per datasource, while each entry here is a full-length array, and a
# table can carry hundreds of annotation columns. Oldest-first eviction is
# enough -- the access pattern is a user picking columns one at a time, and
# what matters is that going back to the previous one is free.
_metadata_column_cache = {}
_METADATA_COLUMN_CACHE_MAX = 8
# Incremented each time load_datasource actually (re)loads data, so other
# modules can key a cache off "which load is this" without importing this
# module's internal cache dicts directly.
load_generation = 0


def _zarr_level(group, level):
    if isinstance(group, zarr.Array):
        return group
    return group[str(level)]


#: A label mask's tile at `level`, even when the mask has no such level. Lives
#: in server/utils/label_overlay.py now, beside the other label arithmetic an
#: agent's rendered evidence shares with the tile route.
from plexora.server.utils.label_overlay import label_region as _label_region  # noqa: E402


def _served_directly_as_outlines(segmentation_path):
    """True when a mask can be handed to the viewer as-is.

    That covers both a mask this app generated and a user's own outline export
    -- in either case there is no filled-label interior to strip, so deriving
    anything would be wasted work.
    """
    if segmentation_pyramid.is_generated_outline_mask(segmentation_path):
        return True
    try:
        return segmentation_pyramid.looks_like_outline_mask(segmentation_path)
    except Exception:
        return False


def describe_segmentation_work(segmentation_path, mode):
    """What the conversion is about to do, and why, for the import page's
    progress panel.

    Worth spelling out: a user who supplies a mask that is already filled
    labels (or already pyramidal) reasonably expects it to be served untouched,
    and a panel that just says "preparing" for two minutes gives them no way to
    tell a missing requirement from a hang.
    """
    from plexora.server.utils import boundary_mask

    # Asked first, because every check below opens the path as a raster.
    if boundary_mask.is_boundary_source(segmentation_path):
        return boundary_mask.describe(segmentation_path)
    if providers.is_remote_locator(segmentation_path):
        return "Fetching the mask from the web and building a label pyramid here"
    if mode == segmentation_pyramid.MODE_FILLED:
        gaps = segmentation_pyramid.label_pyramid_gaps(segmentation_path)
        if gaps:
            return f"Building a tiled label pyramid, because {' and '.join(gaps)}"
        return "Preparing label pyramid"
    return "Generating cell outlines"


def _servable_as_is(segmentation_path, mode):
    """True when `segmentation_path` can go straight to the viewer unconverted.

    In outline mode that means it already contains outlines; in filled mode it
    means it is a tiled label pyramid the tile route can serve at every zoom
    level -- which is the "user brought their own pyramidised mask" case, the
    one situation where importing costs no conversion at all.
    """
    if providers.is_remote_locator(segmentation_path):
        # A label pyramid at a web address is read where it is, like the image
        # beside it: a tile at a time through the chunk cache, which keeps each
        # tile after its first fetch -- so a bucket of samples is never copied
        # down to be looked at. Anything else there (one level, untiled, a PNG,
        # outlines) is converted into the project, once its sample is opened.
        return (mode == segmentation_pyramid.MODE_FILLED
                and segmentation_pyramid.is_servable_label_pyramid(segmentation_path))
    if not segmentation_pyramid.can_serve_in_place(segmentation_path):
        # A PNG, which the tile route cannot open at all -- however
        # outline-like it looks.
        return False
    if mode == segmentation_pyramid.MODE_FILLED:
        return segmentation_pyramid.is_servable_label_pyramid(segmentation_path)
    return _served_directly_as_outlines(segmentation_path)


def resolve_outline_segmentation(segmentation_path, dataDirectory=None, progress_callback=None,
                                 mode=segmentation_pyramid.DEFAULT_MODE, stage_callback=None,
                                 image_levels=None):
    """Return the mask to serve for `segmentation_path`, converting it in one
    pass when it is not already servable.

    `mode` selects what gets written: a filled label pyramid (the default,
    where renderLabelTile derives boundaries at tile-load time), or an outline
    pyramid with the boundaries baked in.

    In the default mode a source that is already a tiled label pyramid is
    returned untouched -- the case this is built around. Outline mode has no
    such shortcut: it always reads the source's highest-resolution level and
    derives its own pyramid, so "already tiled" and "flat" input cost the same.

    A pyramid somebody already derived from this mask is adopted rather than
    rebuilt. That is worth doing here, and not only in
    `refresh_segmentation_mapping`, because this is the path a *fresh* import
    takes -- and importing a second project from a mask a first project already
    converted is an ordinary thing to do, which used to cost the full
    conversion a second time.
    """
    # Announced before the check, not after: in outline mode `_servable_as_is`
    # reads sampled pixel windows off the mask, which on a whole-slide file
    # over a network share is real time spent with nothing said.
    if stage_callback is not None:
        stage_callback("inspecting")
    # A 3-D label volume: stored as one, plane by plane, whatever the mode --
    # outlines are derived per tile from the filled labels (renderLabelTile).
    label_volume = _resolve_label_volume(segmentation_path, dataDirectory,
                                         progress_callback, stage_callback,
                                         image_levels=image_levels)
    if label_volume is not None:
        return label_volume
    if _servable_as_is(segmentation_path, mode):
        return str(segmentation_path)
    # A pyramid already beside the mask or in the project is adopted before
    # the website's page is asked to build one: a pyramid the desktop app
    # made beside a mask the user picked as a folder, or one Python built
    # into the project, is the mask's pyramid there too. Off the website the
    # page builds nothing, so the order changes nothing.
    location = segmentation_pyramid.resolve_derived_mask(
        segmentation_path, dataDirectory, mode=mode
    )
    if location.existing is not None:
        return str(location.existing)
    if mode == segmentation_pyramid.MODE_FILLED:
        built = _page_label_pyramid(segmentation_path, progress_callback, stage_callback)
        if built is not None:
            return built
    # A rebuild lands at the same path as the pyramid it replaces, which the
    # agent may still hold open between renders: Windows will not replace a
    # file held open. Not imported when no agent has rendered anything.
    agent_render = sys.modules.get("plexora.agent.render")
    if agent_render is not None:
        agent_render.forget_mask_path(location.target)
    return segmentation_pyramid.pyramidize_segmentation_mask(
        segmentation_path,
        location.target,
        overwrite=True,
        outline=mode != segmentation_pyramid.MODE_FILLED,
        progress_callback=progress_callback,
        stage_callback=stage_callback,
    )


#: False inside a mask's conversion job on the website: there the page's build
#: is looked at once per run of the job and never waited for, and the job is
#: queued again while it lasts (providers/browser.py `PageBuilding`). Per
#: task: each queued task runs in a context of its own.
_page_holds = contextvars.ContextVar("plexora_page_holds", default=True)


def _page_label_pyramid(segmentation_path, progress_callback=None, stage_callback=None):
    """On the website, a picked flat mask's filled label pyramid built by the
    page with its own workers, into the browser's storage or Plexora's folder
    (providers/browser.py `page_pyramid`): the file
    `pyramidize_segmentation_mask` writes, which Python in the page would
    otherwise write into /data, held in memory. None anywhere else, and for
    anything the page would not read as Python does: Python converts it.
    Raises `PageBuilding` in a conversion job while the page is at it."""
    from plexora.server.providers import browser as browser_provider

    return browser_provider.page_pyramid(
        segmentation_path,
        name=segmentation_pyramid.derived_output_path(
            segmentation_path, None, mode=segmentation_pyramid.MODE_FILLED).name,
        spec=lambda: segmentation_pyramid.page_build(segmentation_path),
        progress=progress_callback,
        # A mask's stages take the key alone (pyramidize_segmentation_mask).
        stage=(lambda key, _detail=None: stage_callback(key)) if stage_callback else None,
        adoptable=lambda found: segmentation_pyramid.is_adoptable_mask(
            found, segmentation_path, segmentation_pyramid.MODE_FILLED),
        hold=_page_holds.get(),
    )


def _resolve_label_volume(segmentation_path, dataDirectory=None, progress_callback=None,
                          stage_callback=None, image_levels=None):
    """The label-volume store for a (Z, Y, X) mask, built or adopted; None for
    anything else (every 2-D mask takes the path below, unchanged).

    `image_levels` (the reference image's level count) makes a new build go
    as coarse as the image does. A store adopted from an earlier build keeps
    its levels: past its coarsest the tile route strides a finer one.

    Written beside the project's other derived files (or beside the mask when
    there is no project directory), named after the mask, and adopted when
    one built from the same file -- same fingerprint -- is already there.
    """
    from plexora.server.volume import labels as volume_labels
    from plexora.server.volume.sources import ims as _ims

    remote = providers.is_remote_locator(segmentation_path)
    # At a web address an .ims or an OME-Zarr label image is streamed into a
    # label volume, and only into the project's own folder: there is no
    # writing beside a URL.
    if remote and not (dataDirectory and (
            _ims.is_remote_ims(segmentation_path)
            or volume_labels._ngff_label_array(segmentation_path) is not None)):
        return None
    if not remote and volume_labels.is_label_volume(segmentation_path):
        return str(segmentation_path)
    if volume_labels.label_volume_shape(segmentation_path) is None:
        return None
    source = segmentation_path if remote else Path(segmentation_path)
    folder = Path(dataDirectory) if dataDirectory else source.parent
    # The rule a data node follows too (volume_labels.resolve_label_volume),
    # so a mask converted by either is adopted by both.
    return volume_labels.resolve_label_volume(
        source, [folder], progress=progress_callback, stage=stage_callback,
        min_levels=image_levels)


def segmentation_mode(entry):
    """Which kind of mask this datasource serves.

    MODE_FILLED (the default for anything imported now) serves filled labels
    and has renderLabelTile derive boundaries at tile-load time. MODE_OUTLINES
    bakes them into the file instead; imports no longer choose it, but
    datasources built that way keep working.

    An entry written before the mode was recorded gets it read back off its own
    derived file rather than assuming the current default: those were all
    outlines, and calling them filled would make every pre-existing project
    look stale and rebuild its mask on the next load.
    """
    entry = entry or {}
    mode = entry.get('segmentationMode')
    if mode in (segmentation_pyramid.MODE_FILLED, segmentation_pyramid.MODE_OUTLINES):
        return mode
    derived = entry.get('segmentation')
    if derived and segmentation_pyramid.generated_mask_kind(derived) == segmentation_pyramid.MODE_OUTLINES:
        return segmentation_pyramid.MODE_OUTLINES
    return segmentation_pyramid.DEFAULT_MODE


def _segmentation_mapping_is_current(entry):
    """True when `entry`'s recorded derived mask still matches its source.

    Stat-only, so this can gate every datasource load. Before this mapping
    existed each load re-sampled the mask's pixels to guess whether outlines
    were still needed.
    """
    derived = entry.get('segmentation')
    source = entry.get('segmentationSource')
    recorded_key = entry.get('segmentationSourceKey')
    if not derived or not source or not recorded_key:
        return False
    if providers.is_remote_locator(derived):
        # Read in place at its web address (`_servable_as_is`): current for as
        # long as the source it is has not changed, which the key says below.
        if derived != source:
            return False
    elif not Path(derived).exists():
        # On the website a pyramid kept in a folder the browser opens again
        # only after a click (client services/derivedIndex.js) is not gone:
        # it is current while its source is unchanged, and one click brings
        # it back -- never a rebuild for want of a permission.
        if _derived_waiting(derived):
            current = segmentation_pyramid.source_fingerprint(source)
            return current is None or segmentation_pyramid.same_fingerprint(recorded_key, current)
        return False
    # A datasource switched between outline and filled mode still has the other
    # kind's file recorded here; that has to be re-derived rather than served.
    # None means the user's own mask is being served as-is, which no mode owns.
    kind = segmentation_pyramid.generated_mask_kind(derived)
    if kind is not None and kind != segmentation_mode(entry):
        return False
    # Polygons drawn before the mask's grid was chosen per run: at the image's
    # own pixels, which on a Visium HD run is nothing but outline. Redrawn
    # once -- see segmentation_pyramid._is_adoptable.
    if (kind is not None
            and segmentation_pyramid.generated_mask_scale(derived) is None
            and segmentation_pyramid.is_polygon_source(source)):
        return False
    current = segmentation_pyramid.source_fingerprint(source)
    if current is None and providers.is_remote_locator(source):
        # The host cannot be asked right now. The pyramid already converted
        # from it is the mask; rebuilding would need the very host that is
        # not answering.
        return True
    # To the millisecond: the website reads a file's time in whole ones.
    return segmentation_pyramid.same_fingerprint(recorded_key, current)


def _derived_waiting(path) -> bool:
    """Whether `path` is a copy the website's page made that waits on a
    folder the browser has not opened again this visit. Never asks anything
    off the website (providers/browser.py `derived_status`)."""
    from plexora.server.providers import browser as browser_provider

    return browser_provider.derived_status(path) == "waiting"


def refresh_segmentation_mapping(entry, datasource_name):
    """Bring `entry`'s segmentation mapping up to date in place.

    Returns (changed, source_needing_generation). A returned source means the
    caller should hand it to start_segmentation_job() once it has finished
    writing config -- generation takes tens of seconds on a large mask, far too
    long to do inline on a load that a tile request is waiting behind.
    """
    # Record the mode explicitly on entries that predate the key, so this is the
    # last load that has to infer it by reading the derived file's OME header.
    backfilled = False
    if not entry.get('segmentationMode') and entry.get('segmentation'):
        entry['segmentationMode'] = segmentation_mode(entry)
        backfilled = True

    if _segmentation_mapping_is_current(entry):
        # The grid is read off the file, not trusted from the entry: a pyramid
        # redrawn beside its source (by another project, or a node) is current
        # here without this entry ever having been patched.
        scale = entry.get('segmentationScale')
        _record_mask_scale(entry, entry.get('segmentation'))
        return backfilled or entry.get('segmentationScale') != scale, None

    source = entry.get('segmentationSource') or entry.get('segmentation')
    if not source:
        return False, None
    if not providers.is_remote_locator(source) and not Path(source).exists():
        # The user's mask has been moved, renamed or deleted. Leave the entry
        # exactly as it stands and derive nothing.
        #
        # What this replaces is worse than an error. Every branch below assumes
        # the source is readable, so a missing one fell through to "no servable
        # mask yet": the project was rewritten to have no mask at all -- an
        # answer about its own cells, discarded silently -- and a conversion job
        # was queued against a file that is not there.
        #
        # Doing nothing is right in both of the cases that get here. If the
        # derived pyramid is still beside it, that pyramid IS the mask and the
        # project keeps working, which is what somebody who tidied up their
        # inputs would expect. If it is gone too, opening it raises and
        # `load_datasource` reports the mask unavailable, with the Edit page
        # named as the place to point it somewhere new.
        return backfilled, None
    # A legacy entry predates this mapping, so a fingerprint mismatch tells us
    # nothing about whether its derived file is stale -- only a mismatch
    # against a key we actually recorded means the user's mask has changed.
    had_mapping = bool(entry.get('segmentationSource') and entry.get('segmentationSourceKey'))
    source_changed = had_mapping and not segmentation_pyramid.same_fingerprint(
        entry.get('segmentationSourceKey'), segmentation_pyramid.source_fingerprint(source))

    mode = segmentation_mode(entry)
    # Not asked of a web address: the sniff reads the mask's pixels, over the
    # network, on a load a page is waiting on.
    if (mode == segmentation_pyramid.MODE_FILLED
            and not providers.is_remote_locator(source)
            and _served_directly_as_outlines(source)):
        # Asked for shader outlining, but handed a mask that already *is*
        # outlines -- the shader would then trace the boundary of each outline
        # stroke, hollowing it out. Nothing to derive from this input in either
        # mode, so fall back to serving it as outline mode would.
        mode = segmentation_pyramid.MODE_OUTLINES
        entry['segmentationMode'] = mode

    pending_source = None
    # Polygons say nothing of the picture they are drawn into, so a mask
    # drawn from them is adopted only for this project's frame: the one
    # beside the run may be another sample's drawing, registered elsewhere.
    # No frame to compare (the image has no geometry yet) adopts nothing,
    # and the job that draws one reports why.
    frame = None
    polygons = segmentation_pyramid.is_polygon_source(source)
    if polygons:
        from plexora.server.utils import boundary_mask

        geometry = _label_geometry_for(datasource_name, source)
        if geometry:
            frame = boundary_mask.frame_key(
                width=geometry["width"], height=geometry["height"],
                transform=geometry.get("transform"),
                pixel_size=geometry.get("pixel_size"))
    location = segmentation_pyramid.resolve_derived_mask(
        source, paths.derived_root(datasource_name), mode=mode, frame=frame
    )
    if (not source_changed and location.existing is not None
            and (frame is not None or not polygons)):
        # Backfilling a legacy entry: its derived file is one of ours, of the
        # kind this datasource wants, and nothing says the source moved on --
        # so adopt it rather than spending a minute reproducing it. Checked
        # before the content sniff below because this reads metadata only,
        # where the sniff has to pull pixels out of the user's own mask -- and
        # this runs on a load a page is waiting on.
        #
        # Both locations are searched, beside the source first. A project
        # imported before masks were written beside their source finds its
        # pyramid in this project's derived root exactly as it always did;
        # nothing rebuilds because the convention changed.
        entry['segmentation'] = str(location.existing)
        entry['segmentation_status'] = 'ready'
    elif _servable_as_is(source, mode):
        entry['segmentation'] = str(source)
        entry['segmentation_status'] = 'ready'
    else:
        entry['segmentation'] = None
        entry['segmentation_status'] = 'pending'
        pending_source = str(source)

    entry['segmentationSource'] = str(source)
    entry['segmentationSourceKey'] = segmentation_pyramid.source_fingerprint(source)
    _record_mask_scale(entry, entry.get('segmentation'))
    return True, pending_source


def _record_mask_scale(entry, derived):
    """Write the derived mask's grid, relative to the image's, onto `entry`.

    Only when finer than the image: a mask at the image's own pixels is what
    every project had before, and the key's absence keeps meaning exactly
    that. Read from the file's stamp rather than passed along, so whichever
    path adopted the file -- a fresh draw, a pyramid another project drew, a
    load backfilling a legacy entry -- records the same answer.
    """
    scale = segmentation_pyramid.generated_mask_scale(derived) if derived else None
    if scale and scale > 1:
        entry['segmentationScale'] = int(scale)
    else:
        entry.pop('segmentationScale', None)


def init(datasource_name):
    # The viewer's boot waits on this. A table still loading behind it builds
    # its own index before it lands; one read in place is indexed here, as it
    # always was, so the first picks do not each start a build.
    ensure_loaded(datasource_name)
    if not table_preparing(datasource_name):
        if _work.threaded():
            load_ball_tree(datasource_name)
        else:
            _index_later(datasource_name)


# Read-only accessors onto this module's currently-loaded-datasource state.
# Plugins (plexora/plugins/*, reaching core only via plexora.api) should go
# through these rather than reading data_model.datasource/.config/etc.
# directly -- same values today, but it keeps module code from depending on
# this module's private global names surviving a future rewrite (see
# SKILL.md's "Known Performance Hot Spots" for why that rewrite is a
# deliberately deferred, separate task, not something to block on here).
def get_current_datasource_name():
    return source


def get_datasource_df():
    """The loaded cell table. Waits for one still loading behind the viewer:
    a caller asking for the table wants the cells, not their absence."""
    if _loaded_source is not None:
        _await_table(_loaded_source if isinstance(_loaded_source, str)
                     else _loaded_source[1])
    return datasource


def loaded_frame_for(datasource_name, spec):
    """The loaded table, if it is `datasource_name`'s and was read with `spec`.

    For a reader that would otherwise load the same file again through the
    adapter (centroid_tiles). Never loads anything itself: None means "not
    loaded, or loaded from something else", and the caller reads as before.
    """
    # Read through globals(): the name is only bound once a project loads.
    frame = globals().get("datasource")
    if frame is None or not is_loaded(datasource_name):
        return None
    try:
        current = _project(datasource_name).dataset
    except Exception:  # noqa: BLE001 -- unknown here means read it yourself
        return None
    return frame if current == spec else None


def _note_table_read(provider, spec):
    """Record what `provider` is about to read (see `_table_read_as`)."""
    global _table_read_as
    from plexora.server.providers.base import Fingerprint

    src = getattr(spec, "src", None)
    try:
        fingerprint = Fingerprint.of_path(src) if src else None
    except OSError:
        fingerprint = None
    _table_read_as = (provider, spec, fingerprint)


def viewer_table(datasource_name, spec, fingerprint):
    """The viewer's table provider, if it holds `datasource_name`'s table, read
    from `spec` while the file was at `fingerprint`; else None.

    For an agent session (agent/session.py), which otherwise reads the file
    into a copy of its own: on the website that is a second parse of a CSV the
    page already parsed once (1.5 s for LSP11385), and on the desktop a second
    read of the file. The provider is only read from after this -- a session
    never calls its `load` -- and a reload of the viewer's project replaces
    `_providers` wholesale, so the session keeps the table it took.

    Never loads anything, and never waits: None means "not this project, not
    read from this file as it is now, not finished, or not a file this process
    reads", and the caller reads the table itself, as before. A store directory
    (zarr) is never shared: its directory's stat does not change when a key
    inside it is rewritten.
    """
    from plexora.server.providers.local import LocalTableProvider

    if fingerprint is None or not getattr(spec, "src", None) or not os.path.isfile(spec.src):
        return None
    with load_lock:
        provider = getattr(_providers, "table", None)
        read = _table_read_as
        if (not isinstance(provider, LocalTableProvider) or read is None
                or read[0] is not provider or not is_loaded(datasource_name)
                or table_pending(datasource_name) or "table" in _resource_errors):
            return None
        frame = provider.frame
        if frame is None or frame is not globals().get("datasource"):
            return None
        if read[1] != spec or read[2] is None or read[2].to_dict() != fingerprint.to_dict():
            return None
        try:
            if _project(datasource_name).dataset != spec:
                return None
        except Exception:  # noqa: BLE001 -- unknown here means read it yourself
            return None
        if provider.lazy_features and _work.threaded():
            # A wide table's features are read through the adapter on demand,
            # and two threads reading one adapter at once is not something
            # it promises to survive.
            return None
        return provider


def get_current_config():
    return config


def get_current_ball_tree():
    return ball_tree


def get_current_zarray():
    return zarray


def get_current_channels():
    return channels


def resource_unavailable(datasource_name, kind):
    """Why one of this project's resources could not be read, or None.

    None is the answer for every ordinary project and for every resource that
    loaded, so a caller can use it directly as "is there a problem to report".
    Scoped to the loaded project: asking about one that is not loaded returns
    None rather than loading it, because this is consulted while WORDING a
    control and must not itself be the thing that opens a file.
    """
    if source != datasource_name:
        return None
    return _resource_errors.get(kind)


def get_current_providers():
    """What serves the loaded project's three scientific resources.

    Read-only, like the accessors above. Feature modules that need to know
    whether a resource is here or on a node -- to word an error, or to decide
    whether to offer a control -- ask this rather than the private global.
    """
    return _providers


def held_node_addresses() -> dict:
    """`{node name: endpoint}` the loaded project's providers are addressing.

    What a health check needs in order to be about the same machine the viewer
    is reading from. The registry answers "where is this node now"; this
    answers "where is the open project still sending its requests", and the two
    part company for exactly as long as it takes a reconnect to go unnoticed by
    an already-loaded project.

    Resolves nothing and contacts nothing -- see `ProviderSet.held_addresses`.
    """
    return _providers.held_addresses


# -- dispatch ------------------------------------------------------------
#
# The three helpers below are the entire multi-source mechanism as far as this
# module is concerned. Each public function that reads scientific data starts
# by asking whether its resource is somewhere else; every one of them answers
# "no" in one global read for a single-server project, and the function then
# runs the body it has always run.
#
# `None` therefore means "this is local, carry on" rather than "not found",
# which is why the guards read `if remote is not None:` rather than testing
# truthiness -- a provider object is not something to evaluate for truth.


def _remote_table():
    """The node-backed table provider for the loaded project, or None."""
    if not _remote:
        return None
    table = _providers.table
    return table if table is not None and not table.is_local else None


def _has_cells(datasource_name) -> bool:
    """Whether the loaded project has cells to read: a table recorded, and
    either in memory or on the node that serves it. False for one that did
    not load -- a file moved since, a read that failed behind the viewer --
    which every reader answers as it would a project with no table, rather
    than dereferencing the table that is not there."""
    # Through globals(): `datasource` is only bound once a project loads.
    return (_project(datasource_name).has_table
            and (globals().get("datasource") is not None
                 or _remote_table() is not None))


def _remote_image():
    """The node-backed image provider for the loaded project, or None."""
    if not _remote:
        return None
    image = _providers.image
    return image if image is not None and not image.is_local else None


def _remote_segmentation():
    """The node-backed mask provider for the loaded project, or None."""
    if not _remote:
        return None
    seg_provider = _providers.segmentation
    return seg_provider if seg_provider is not None and not seg_provider.is_local else None


def _of_the_image(key) -> bool:
    """A `_gmm_cache` entry measured from the image, not the table: a
    channel's window `('qwindow', project, channel)` or its contrast fit
    `(project, channel[, slab])`. A plugin's (`Dataset.cached`) are
    `(project, (its key...))`, derived from the table, and go with it."""
    return isinstance(key, tuple) and len(key) in (2, 3) and isinstance(key[1], str)


def _image_identity(provider):
    """What `open()` of a local image is a function of: the provider's reading
    of it and its files as they are on disk. None for any other provider (an
    image on a node is never kept: `_kept_image`)."""
    from plexora.server.providers.local import LocalImageProvider

    if type(provider) is not LocalImageProvider:
        return None

    def stamp(path):
        if not path:
            return None
        try:
            found = os.stat(path)
        except OSError:
            return None
        return found.st_size, found.st_mtime_ns

    return (provider.path, stamp(provider.path), provider._pyramid, stamp(provider._pyramid),
            provider._rgb, provider._z_semantics, provider._t_semantics,
            provider.image_index)


#: `_image_identity` of the image the loaded project opened, taken as it was
#: opened (`load_datasource`): what a reload compares the record with now.
_image_opened_as = None


def _kept_image(datasource_name, resolved):
    """The image provider already open for `datasource_name`, when a reload
    may keep it (`load_datasource` `keep_image`): the same project loaded,
    its image opened without a failure, and the record naming the same image
    read the same way, unchanged on disk since it was opened. None
    otherwise: it is opened again."""
    if _providers is None or _loaded_source != loaded_scope(datasource_name):
        return None
    if channels is None or "image" in _resource_errors or _image_opened_as is None:
        return None
    if _image_identity(resolved.image) != _image_opened_as:
        return None
    return _providers.image


def gmm_cache_get_or_set(key, compute_fn):
    """Shared entry point into this module's _gmm_cache for feature modules
    (e.g. gating's per-selection GMM) that want the same warm/invalidate-on-
    reload behavior as this module's own GMM caching, without reaching into
    _gmm_cache directly -- this module keeps sole invalidation authority
    (load_datasource() clears it on every reload)."""
    if key in _gmm_cache:
        return _gmm_cache[key]
    state = _table_state()
    value = compute_fn()
    with load_lock:
        if _still_current(state):
            _gmm_cache[key] = value
    return value


def _table_state():
    """What an answer derived from the loaded table is computed from: the load
    in force and its frame. Taken before computing; `_still_current` says,
    under `load_lock`, whether the answer may still be cached. A reload (or a
    table landing behind the viewer) clears the caches once, so an answer
    computed from the old table and stored after that clear would be served
    as the new table's until the next reload. Read in this order on purpose:
    a load sets the frame before it moves the generation."""
    return load_generation, globals().get("datasource")


def _still_current(state) -> bool:
    generation, frame = state
    return generation == load_generation and frame is globals().get("datasource")



def _project(datasource_name):
    """This module's `config` global, as a typed record.

    Reads the in-memory dict rather than re-reading config.json: load_config()
    has already normalized paths in it, and a fresh read would drop those
    fixups. Everything here that asks what a project's columns mean goes
    through this, so the on-disk shape is known in exactly one place
    (server/models/project.py).
    """
    return Project.from_entry(datasource_name, (config or {}).get(datasource_name) or {})


def loaded_scope(datasource_name):
    """What "this datasource is already loaded" has to match on.

    The name alone when there is one root, which is every single-user install.
    With shared roots in play the name is not enough: a project can be shadowed
    -- a user who imports their own `sample1` while the shared `sample1` is the
    one loaded resolves to a different project under the same name, and every
    guard keyed on the name would report it as already loaded and go on serving
    the other one's table.

    Short-circuited on `shared_roots()` because this is consulted from the tile
    path, and resolving the root means reading a config.json per root.
    """
    if not paths.shared_roots():
        return datasource_name
    return (str(Project.root_for(datasource_name) or ""), datasource_name)


def is_loaded(datasource_name) -> bool:
    """Whether `datasource_name` is the datasource this process has loaded."""
    return _loaded_source is not None and _loaded_source == loaded_scope(datasource_name)


def _close_mask_provider(provider):
    """Let go of the mask file a provider the viewer no longer reads holds.

    Dropping it is not enough: tifffile's objects refer to each other, so the
    file stays open until the cycle collector happens to run, and a re-segmented
    mask's pyramid is rebuilt at the same path -- which Windows refuses to
    replace while it is open. A node's provider holds no file."""
    close = getattr(provider, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001 -- a release, never a reason to fail
            _log.debug("closing the previous mask failed", exc_info=True)


def unload(datasource_name):
    """Let go of `datasource_name` if it is the project loaded, so the next
    request for that name loads whatever the registry holds under it then.

    For a project that is going away (deleted) or getting different files
    behind the same name (a fresh import, a bundle's update). "Loaded" is
    decided on the name (`loaded_scope`), so without this a project
    re-created under a deleted one's name opened onto the deleted one's
    image, channels and cells. Back to the state before anything was loaded:
    the files are let go (Windows will not delete a file held open), a table
    still being read behind the viewer is superseded, and `load_generation`
    moves on so no tile cached for the old project is served again.
    """
    global datasource
    global ball_tree
    global source
    global seg
    global zarray
    global channels
    global metadata
    global load_generation
    global _loaded_source
    global _providers
    global _table_read_as
    global _remote
    global volume_source
    global _table_epoch
    global _image_opened_as
    with load_lock:
        if not is_loaded(datasource_name):
            return
        scope = _loaded_source
        _loaded_source = None
        datasource = ball_tree = seg = zarray = channels = None
        metadata = volume_source = _image_opened_as = None
        source = None
        _close_mask_provider(_providers.segmentation)
        _providers = providers.EMPTY
        _table_read_as = None
        _remote = False
        _resource_errors.clear()
        _image_failures.pop(scope, None)
        _table_epoch += 1
        stale = list(_table_pending.values())
        _table_pending.clear()
        _table_failed.clear()
        _gmm_cache.clear()
        _quantization_store_cache.clear()
        _image_stats_cache.clear()
        _view_overview_cache.clear()
        _clear_table_caches()
        load_generation += 1
        for event in stale:
            event.set()


#: A local cell table at least this large loads BEHIND the viewer: the image
#: and the mask open, the request that asked returns, and the table finishes
#: on a thread of its own (`_load_table_behind`). A 3M-cell table held the
#: canvas blank for its whole read -- the image tiles wait on `load_lock`, and
#: the table used to be read inside it, first. What needs the cells waits for
#: them (`_ensure_loaded`); what draws the picture does not.
#:
#: A size rather than "always": a small table is read in well under a second,
#: and opening it in place keeps every caller that reads `datasource` straight
#: after a load -- a script, a test -- exactly as it was. Reloads go behind
#: too (a mask that finished converting, a pixel size, a renamed channel: none
#: of them is a reason to freeze the canvas), except one that VALIDATES -- a
#: route restoring the previous project when the table will not read asks
#: with `wait_for_table=True` (tool_routes._reload_or_restore).
BACKGROUND_TABLE_BYTES = 256 * 1024 * 1024

#: `loaded_scope -> Event` for a table still loading behind the viewer, set
#: once it and its cell index are in place, or it failed, or a later load
#: superseded it. Read by `table_pending` and waited on by `_await_table`.
_table_pending = {}
#: `loaded_scope -> message` for a table that failed behind the viewer, so
#: the page that was waiting for its cells can say so (`_with_table_behind`).
#: Cleared by the next load.
_table_failed = {}
#: Bumped by every load that completes. A table that lands after a different
#: project (or a reload of this one) was loaded is dropped rather than
#: adopted, and stops reading at its next progress report (`_Superseded`).
_table_epoch = 0


class _Superseded(Exception):
    """A table read behind the viewer that a later load has replaced."""


def _table_bytes(project) -> int:
    """How big a project's table file is on this disk, or 0 when that cannot
    be said cheaply (a directory store, a web address, a node's file)."""
    spec = project.dataset
    if spec is None or project.resource("table") is not None:
        return 0
    src = str(spec.src or "")
    if not src or providers.is_remote_locator(src):
        return 0
    try:
        return os.path.getsize(src) if os.path.isfile(src) else 0
    except OSError:
        return 0


def _loads_behind(project, wait_for_table) -> bool:
    return (not wait_for_table and project.has_table
            and _table_bytes(project) >= BACKGROUND_TABLE_BYTES)


def table_pending(datasource_name) -> bool:
    """Whether this project's cells are still being read behind the viewer."""
    event = _table_pending.get(loaded_scope(datasource_name))
    return event is not None and not event.is_set()


def table_preparing(datasource_name) -> bool:
    """Whether anything of this project's table is still being prepared behind
    the viewer -- its cells, or the index over them that comes right after."""
    return loaded_scope(datasource_name) in _table_pending


def _await_table(datasource_name):
    """Wait for a table still loading behind the viewer, if there is one.

    Never waits holding `load_lock`: the load being waited for takes it to
    hand its table over, so that wait could only end in a deadlock. Whoever
    holds the lock is a load in its own right, which has already superseded
    any table still loading behind an earlier one.
    """
    owned = getattr(load_lock, "_is_owned", None)
    if owned is not None and owned():
        return
    scope = loaded_scope(datasource_name)
    while True:
        event = _table_pending.get(scope)
        if event is None:
            return
        # Queued (the website's one thread): only the queued read can set
        # it, so run it here rather than block the thread that must run it.
        # Still unset after that, nothing else will set it.
        if not _work.wait_event(event):
            return
        # Still registered once set is a read that never handed over, and
        # nothing more will come of it. Anything else registered by now is
        # a later load's own read -- a reload behind this one -- and the
        # cells are that one's.
        if _table_pending.get(scope) is event:
            return


def _load_table_behind(datasource_name, resolved, project, reload, epoch, event):
    """Read a project's table and build its cell index off the request path,
    then hand both over at once.

    The read holds nothing: tiles, channel lists and contrast all go on while
    it runs. Only the hand-over takes `load_lock`, and only if this is still
    the load in force -- a project switched to meanwhile, or reloaded, has its
    own, and this read stops at its next progress report rather than finishing
    a copy nobody will adopt. What reads the cells waits on `event`
    (`_await_table`), which is set once the index is in place too: anything
    that picked a cell before then would build an index of its own. The
    browser follows `table_progress` and takes the cells on when they land
    (views/loadProgress.js).
    """
    global datasource
    global ball_tree
    scope = loaded_scope(datasource_name)
    progress_stage, progress_report = table_progress(datasource_name)

    def current():
        return _table_epoch == epoch

    def checked(step):
        def call(*args, **kwargs):
            if not current():
                raise _Superseded(datasource_name)
            return step(*args, **kwargs)
        return call

    stage, report = checked(progress_stage), checked(progress_report)
    frame, index, error = None, None, None
    try:
        stage("opening")
        _note_table_read(resolved.table, project.dataset)
        loaded = resolved.table.load(reload=reload, stage=stage, report=report)
        frame = loaded.table if loaded is not None else None
        if frame is not None and project.roles.x and project.roles.y and _work.threaded():
            # The cell index, off the request path too: picking a cell is the
            # next thing anybody does with one. (On the website the table
            # lands without it, and it is built in a background task of its
            # own once the table is in: `_index_later`.)
            stage("loading")
            try:
                index = _index_over(datasource_name, project, frame, reload=reload)
            except _Superseded:
                raise
            except Exception as exc:  # noqa: BLE001 -- the cells still open
                _log.warning("%s: no spatial index -- %s", datasource_name, exc)
        stage("finalizing")
    except Exception as exc:  # noqa: BLE001 -- reported, never raised on a thread
        error = exc
        if current():
            _log.warning("%s: the table could not be loaded -- %s",
                         datasource_name, exc)
    try:
        with load_lock:
            if current() and _loaded_source == scope:
                if error is None:
                    datasource = frame
                    ball_tree = index
                    _clear_table_caches()
                    if index is None and frame is not None and not _work.threaded():
                        _index_later(datasource_name)
                else:
                    _resource_errors["table"] = str(error)
                    _table_failed[scope] = str(error)
            if _table_pending.get(scope) is event:
                # The job record too, and only while it is this thread's: a
                # later load of the same project writes its own.
                del _table_pending[scope]
                finish_table_job(datasource_name, error)
            elif (scope not in _table_pending
                  and (_table_jobs.get(datasource_name) or {}).get("status") == "pending"):
                # Superseded, with nothing of this project's loading now: the
                # half-way record is this thread's (a load that read the table
                # in place finished its own before letting go of the lock).
                _table_jobs.pop(datasource_name, None)
    finally:
        event.set()


def _clear_table_caches():
    """Everything this module derives from the loaded table, dropped."""
    _description_cache.clear()
    _consistency_cache.clear()
    _gate_filter_cache.clear()
    # The centroid layer's copy of the gated columns, which answers before it
    # would ever ask this module again.
    centroid_tiles._filter_tables.clear()
    _feature_column_cache.clear()
    _metadata_column_cache.clear()


def load_datasource(datasource_name, reload=False, wait_for_table=False, keep_image=False):
    """Make `datasource_name` the loaded project: its table, mask and image.

    A table at least `BACKGROUND_TABLE_BYTES` large is read behind the viewer
    (`_load_table_behind`) unless `wait_for_table` -- a caller that has to know
    the table reads before it answers, such as a route that restores the
    previous project when it does not.

    `keep_image`: a reload of the project already loaded because how its
    TABLE is read changed -- a column's role, the coordinates -- which the
    caller knows (tool_routes.satisfy_requirements). The image already open
    is kept (`_kept_image`), with what was measured of it: its overview,
    stats, windows and contrast fits. Re-opening it re-parsed a 66 GB
    OME-TIFF's 570 pages and re-read its overview (1.1 s on the website,
    where every read is a slice of a picked file), and the warm-up then
    measured every channel again. Everything the table feeds is dropped as on
    any reload, and the mask is opened again (its cells are the table's).
    """
    global datasource
    global ball_tree
    global source
    global config
    global seg
    global zarray
    global channels
    global metadata
    global load_generation
    global _loaded_source
    global _providers
    global _remote
    global volume_source
    global _table_epoch
    global _image_opened_as
    behind = None
    with load_lock:
        if _loaded_source == loaded_scope(datasource_name) and reload is False:
            return
        if getattr(_ahead_lane, "active", False):
            raise NotLoaded(f"{datasource_name} is not the project loaded; a read ahead "
                            "never loads one")
        # What the viewer shows while this runs (get_load_status). Begun
        # once the project is known, finished however this ends.
        progress = LoadProgress(datasource_name)
        try:
            load_config(datasource_name)
            project = _project(datasource_name)
            # Resolved before anything is opened, because it decides WHO opens it.
            # Reads the project record only -- no file, no network -- so a node
            # that is asleep cannot hold this lock, and every tile request behind
            # it, while a probe times out. Unreachability surfaces on the first
            # real call instead, where the caller can degrade.
            resolved = providers.resolve_providers(project)
            kept_image = _kept_image(datasource_name, resolved) if reload and keep_image else None
            if kept_image is not None:
                resolved = dataclasses.replace(resolved, image=kept_image)
            behind = _loads_behind(project, wait_for_table)
            progress.begin(project, table=not behind)
            # A node that cannot be reached must not stop the project opening. It
            # is the ordinary state of a laptop that closed its lid, and the work
            # the user came for -- their ROIs, their figures, their gates -- is all
            # on this machine and all still there. So each resource is attempted on
            # its own and a failure is recorded rather than raised: the layer that
            # needed it reports itself unusable and names the node, which is
            # something a user can act on, and every other layer carries on.
            #
            # ResourceUnavailable, and -- for the mask and the table only -- a file
            # that is no longer where the project says it is.
            #
            # A node that answers with a REFUSAL is deliberately not caught: that is
            # a different situation with a different fix, and swallowing it would
            # turn a broken project into a quietly empty one. A missing local file
            # used to be in the same category and should not have been: a mask or a
            # table moved on disk is the same shape of problem as a laptop that
            # closed its lid -- one layer is gone, everything else still works, and
            # the fix is to repoint the field on the Edit page. Raising there meant
            # a raw 500 on open, which loses the ROIs and figures too.
            #
            # The IMAGE is exempt and stays loud. A project whose image has moved
            # has nothing to draw, no coordinate space to put anything in, and no
            # useful degraded state to offer -- opening it onto an empty viewer
            # would be a worse answer than saying so.
            failures = {}
            offline = set()

            def attempt(kind, read, fallback=None, missing_ok=False):
                catch = ((providers.ResourceUnavailable, FileNotFoundError)
                         if missing_ok else providers.ResourceUnavailable)
                try:
                    return read()
                except catch as exc:
                    if isinstance(exc, providers.RemoteUnreachable):
                        offline.add(kind)
                    failures[kind] = (
                        str(exc) if isinstance(exc, providers.ResourceUnavailable)
                        else f"{exc}. Point this project at it again on the Edit page.")
                    _log.warning("%s: %s is unavailable -- %s", datasource_name, kind, exc)
                    return fallback

            if project.has_table and not behind:
                progress.stage("table")
                _log.debug("%s: loading the table", datasource_name)
                # Somewhere for the load to say where it has got to, polled by the
                # browser while the request doing the work is still outstanding.
                stage, report = table_progress(datasource_name)
                stage("opening")
                table_error = None
                _note_table_read(resolved.table, project.dataset)
                try:
                    loaded = attempt(
                        "table",
                        lambda: resolved.table.load(reload=reload, stage=stage, report=report),
                        missing_ok=True)
                except Exception as exc:
                    table_error = exc
                    raise
                finally:
                    finish_table_job(datasource_name, table_error)
                loaded_datasource = loaded.table if loaded is not None else None
            else:
                loaded_datasource = None
            progress.stage("segmentation")
            _log.debug("%s: loading the segmentation", datasource_name)
            loaded_seg = attempt("segmentation", resolved.segmentation.open,
                                 missing_ok=True)
            progress.stage("image")
            _log.debug("%s: loading the image", datasource_name)
            # Classified on the way past, then re-raised unchanged. The image is
            # the one resource `attempt` does not swallow (see above), so this is
            # the only place that ever sees WHY it would not open -- by the time
            # the exception has reached the tile route it is one 500 of hundreds.
            # Nothing about the loud path changes: the same exception, with the
            # same traceback, carries on out of here.
            if kept_image is not None:
                loaded_channels, loaded_zarray, loaded_metadata = channels, zarray, metadata
                opened_as = _image_opened_as
            else:
                # Before the open: a file written while it is read is not
                # the file that was read.
                opened_as = _image_identity(resolved.image)
                try:
                    loaded_channels, loaded_zarray, loaded_metadata = attempt(
                        "image", resolved.image.open, (None, None, {}))
                except Exception as exc:
                    status, detail = classify_image_error(exc)
                    _record_image_failure(datasource_name, status, detail,
                                          getattr(project.image, "src", None))
                    raise
            if kept_image is not None:
                # Opened, recorded and wrapped (spacing, bricks) by the load
                # that opened it.
                loaded_volume = volume_source
            else:
                if failures.get("image"):
                    # An unreachable node, which `attempt` caught and turned into a
                    # degraded load rather than a raise. Recorded too, so one probe
                    # answers for every way an image can be absent -- though the
                    # BANNER for this case stays resourceStatus's, which can offer to
                    # reconnect.
                    _record_image_failure(datasource_name,
                                          "offline" if "image" in offline else "unavailable",
                                          failures["image"],
                                          getattr(project.image, "src", None))
                else:
                    _clear_image_failure(datasource_name)

                loaded_volume = getattr(resolved.image, "volume_source", None)
                if loaded_volume is not None:
                    _apply_project_spacing(loaded_volume, project)
                    if not _with_volume_extension(datasource_name, loaded_volume):
                        loaded_volume = _with_bricks(datasource_name, loaded_volume)

            # Named first: a tile read meanwhile for the project before this one
            # finds, once it is done, that the pixels may not be its own
            # (`data_routes._get_tile_png_bytes`).
            source = datasource_name
            datasource = loaded_datasource
            # An index never outlives the table it was built from: the callers
            # that load a project directly (not through load_ball_tree) would
            # otherwise pick against the previous project's cells.
            ball_tree = None
            seg = loaded_seg
            channels = loaded_channels
            volume_source = loaded_volume
            zarray = loaded_zarray
            metadata = loaded_metadata
            _image_opened_as = opened_as if not failures.get("image") else None
            outgoing_mask = _providers.segmentation
            _providers = resolved
            if outgoing_mask is not resolved.segmentation:
                _close_mask_provider(outgoing_mask)
            _resource_errors.clear()
            _resource_errors.update(failures)
            # The one boolean every dispatch guard tests. Set with the rest of the
            # globals rather than at resolve time so a load that raises leaves the
            # previous project's routing intact instead of half-adopting the new
            # one's.
            _remote = resolved.has_remote
            if reload:
                # After the table, not before it. load_ball_tree indexes this
                # module's `datasource` global, and a reload of the project that is
                # already loaded skips its own refresh (`source` matches), so
                # building the tree first indexed the table from before the change.
                # Every path that changes what a project reads is a same-name
                # reload, and that is exactly when the coordinate columns can stop
                # existing -- swapping a CSV for an .h5ad renames them
                # X_centroid -> X, and the build then raised ColumnNotFound against
                # the very table it was replacing.
                # On the website the index waits (`_index_later`): it needs
                # scipy, a second of WebAssembly before the viewer's first
                # requests, and nothing on the first screen picks a cell.
                # Built over the table just read rather than through
                # load_ball_tree: `_loaded_source` is not this project's yet, so
                # that would run a whole second load inside this one -- whose
                # table, read behind the viewer, this load then superseded,
                # leaving the project loaded with no cells.
                if (_work.threaded() and loaded_datasource is not None
                        and project.has_table and project.roles.x and project.roles.y):
                    ball_tree = _index_over(datasource_name, project, loaded_datasource,
                                            reload=True)
            # Data on disk just changed underneath us (first load or explicit
            # reload) -- any cached GMM/description results are now stale.
            # Unless the image was kept: then what was measured of it stays.
            if kept_image is None:
                _gmm_cache.clear()
                # The persisted quantization windows are keyed on the image file's
                # fingerprint, so they survive a reload that did not change the image
                # -- which is the common case (a segmentation regenerated, a column
                # remapped). Only this process's memo of them is dropped, so the next
                # read re-fingerprints and finds out for itself.
                _quantization_store_cache.clear()
                _image_stats_cache.clear()
                _view_overview_cache.clear()
            else:
                for key in [key for key in _gmm_cache if not _of_the_image(key)]:
                    _gmm_cache.pop(key, None)
            _description_cache.clear()
            _consistency_cache.clear()
            _gate_filter_cache.clear()
            centroid_tiles._filter_tables.clear()
            _feature_column_cache.clear()
            _metadata_column_cache.clear()
            # Bumped so downstream tile-byte caches (keyed on this) know to
            # treat previously cached tiles as stale without needing a direct
            # reference back into this module's caches.
            load_generation += 1
            # Set last, after every global above is in place, so a concurrent
            # reader never sees _loaded_source set against a half-built state.
            _loaded_source = loaded_scope(datasource_name)
            # A table still loading behind an earlier load -- of this project
            # or another -- is superseded here, and only here: a load that
            # raised above leaves the project it would have replaced loaded,
            # and that project's table still has to land. What was waiting on
            # one goes on now, reading what this load put in place; the
            # thread stops at its next progress report (`_Superseded`).
            _table_epoch += 1
            stale = list(_table_pending.values())
            _table_pending.clear()
            _table_failed.clear()
            if behind:
                # Registered before the lock is let go, so nothing that reads
                # the table can slip in between and find it simply absent.
                behind = (resolved, project, reload, _table_epoch, threading.Event())
                _table_pending[_loaded_source] = behind[-1]
                table_progress(datasource_name)[0]("opening")
            # Woken last, so a reader waiting on the old read finds this
            # load's own already registered and waits on that instead.
            for event in stale:
                event.set()
            _log.debug("%s: loaded", datasource_name)
        except BaseException as exc:
            progress.finish(exc)
            raise
        progress.finish()

    if behind:
        _work.spawn(_load_table_behind, datasource_name, *behind,
                    name=f"table-{datasource_name}")

    # Warm the description/GMM caches in the background so the first real
    # request after this load doesn't pay for them synchronously.
    _work.spawn(_warm_datasource_caches, datasource_name, background=True)
    _warm_remote_image(datasource_name)


#: Stages of the background copy of a stack into bricks (volume/bricks.py).
BRICK_STAGES = {"copying": (0, 100, "Copying the stack in 3-D")}
BRICK_TASK = "volume-bricks"

EXTENSION_STAGES = {"deriving": (0, 100, "Deriving zoomed-out levels of every plane")}
EXTENSION_TASK = "volume-levels"


def _with_volume_extension(datasource_name, source) -> bool:
    """Derive a large OME-Zarr stack's missing coarse levels in the background
    (sources/ngff.py `plan_extension`); True while that is pending.

    The source serves them as subsamples meanwhile, and takes up the real ones
    the moment they are written: the default plane the tile route holds is
    rebuilt from them. Its 3-D copy waits for the next load, which finds the
    levels there -- copying before them would copy levels about to change.
    """
    from plexora.server.models import layer_jobs
    from plexora.server.volume.sources.ngff import build_volume_extension

    dest = getattr(source, "pending_extension", None)
    if not dest:
        return False

    def work(stage, report, cancel):
        stage("deriving")
        built = build_volume_extension(source, dest, progress_callback=report, cancel=cancel)
        if built and not cancel.is_set() and source.adopt_extension(built):
            _adopted_extension(datasource_name, source)

    layer_jobs.start_task(datasource_name, EXTENSION_TASK, work, stages=EXTENSION_STAGES,
                          message="Deriving zoomed-out levels of every plane")
    return True


def _adopted_extension(datasource_name, adopted):
    """Point the loaded project's default plane at `adopted`'s new levels, if
    it is still the stack on screen."""
    global channels

    if source != datasource_name or volume_source is not adopted:
        return
    view = adopted.volume.default_view
    channels = adopted.plane_pyramid(view.t, view.z)
    _log.info("Zoomed-out levels of every plane derived for %s", datasource_name)


def _with_bricks(datasource_name, source):
    """The loaded stack, reading across planes from its z-chunked copy where
    that holds the part asked for (plexora/server/volume/bricks.py). A large
    stack read plane by plane gets the copy's coarse levels built in the
    background the first time it is opened; until then, and for anything the
    copy lacks, reads go to the stack itself."""
    from pathlib import Path

    from plexora.server.models import layer_jobs
    from plexora.server.volume import bricks

    try:
        path = getattr(source, "path", None)
        # A stack chunked across z needs no copy, but its pooled levels still
        # spare the 3-D view a read of every plane (bricks.worth_pooling).
        copies = bricks.worth_it(source)
        if not (copies or bricks.worth_pooling(source)) or not path \
                or not Path(str(path)).exists():
            return source
        store = bricks.store_for(datasource_name, source)
        if store.key is None:
            return source
        store.reset_if_stale()
        if (copies and not store.coarse_complete()) or not store.pooled_complete():
            def work(stage, report, cancel):
                stage("copying")
                bricks.build_coarse(store, source,
                                    report=lambda percent, _text: report(percent, 100),
                                    cancel=cancel, copy=copies)

            layer_jobs.start_task(datasource_name, BRICK_TASK, work, stages=BRICK_STAGES,
                                  message="Copying the stack in 3-D")
        return bricks.adopt(source, store, copies=copies)
    except Exception as exc:  # the copy is an optimisation, never a reason to fail a load
        _log.warning("Could not set up the 3-D copy of %s: %s", datasource_name, exc,
                     exc_info=True)
        return source


def _apply_project_spacing(source, project):
    """Lay the project's typed calibrations over what the file states.

    The same rule `_with_pixel_size` applies for the scale bar -- typing a
    value is what overriding means -- applied to the volume, so a section
    pane's proportions and every 3-D measurement use the number the user gave.
    """
    from dataclasses import replace

    image = project.image
    spacing = source.volume.spacing
    overlaid = spacing.overlaid(pixel_size=image.pixel_size,
                                pixel_size_z=image.pixel_size_z,
                                frame_interval=image.frame_interval,
                                frames=source.volume.frames)
    if overlaid is spacing:
        return
    source.volume = replace(source.volume, spacing=overlaid)


def _warm_remote_image(datasource_name):
    """Start fetching a remote image's coarse levels, if it has one.

    Also stops the previous project's warm job: its bytes are no longer the
    ones the viewer is about to ask for.
    """
    global _warming_remote
    try:
        project = _project(datasource_name)
    except Exception:  # noqa: BLE001 -- nothing to warm
        return
    src = str(getattr(project.image, "src", "") or "")
    from plexora.server.models import remote_sources

    previous = _warming_remote
    if previous and previous != datasource_name:
        _work.spawn(remote_sources.stop_warm, previous)
    if not providers.is_remote_locator(src):
        _warming_remote = None
        return
    _warming_remote = datasource_name
    try:
        remote_sources.start_warm(project)
    except Exception as exc:  # noqa: BLE001 -- warming is an optimisation
        _log.warning("%s: could not start warming the remote image -- %s",
                     datasource_name, exc)


#: The project whose remote image is being warmed, if any.
_warming_remote = None


def image_status(datasource_name):
    """Whether this project's image can be read, and if not, which way it fails.

    The question a blank canvas cannot answer for itself. A missing, unreadable
    or corrupt image is a 500 per tile today and every one of them looks the
    same from the browser; this is the one place that tells them apart.

    **The file is consulted BEFORE the loader, and that ordering is the whole
    point.** `load_datasource` returns immediately when the project asked about
    is already `_loaded_source` -- so a probe that went through it would answer
    "ok" for a file deleted, moved or truncated since the load, which is
    exactly the case a mid-session probe exists to catch. A stat is also far
    cheaper than an open, and it settles two of the three answers on its own.

    Corruption is the one that cannot be settled by a stat: the bytes have to
    be read. For an already-loaded project that is not worth doing here --
    everything that was going to fail already failed at load time and was
    recorded -- so the recorded answer is what stands.

    @returns {"status": "ok"|"missing"|"inaccessible"|"corrupt"|"unavailable",
              "detail": str, "src": str}. `unavailable` is a node that is not
             answering; it keeps its own banner (services/resourceStatus.js)
             and is reported here only so one probe covers every absence.
    """
    try:
        # Project.load rather than _project: that one reads this module's own
        # loaded-project state, so for the very case this function exists to
        # answer -- a project that cannot be loaded -- it hands back an empty
        # record with no image path in it. The record on disk is the only thing
        # that can name the file somebody has to go and find.
        project = Project.load(datasource_name)
    except Exception as exc:  # noqa: BLE001 -- an unreadable record is its own answer
        return {"status": "corrupt", "detail": str(exc), "src": ""}

    src = str(getattr(project.image, "src", "") or "")

    # A blank frame has no file anywhere and a node-backed image has none on
    # THIS machine, so there is nothing here to stat. Both fall through to the
    # recorded answer, which for a node is what `attempt` already wrote.
    if providers.is_remote_locator(src) and not project.image.is_blank:
        return _remote_image_status(datasource_name, src)

    local = bool(src) and not project.image.is_blank and not _image_is_node_backed(project)
    if local:
        verdict = _stat_image(src)
        if verdict is not None:
            with load_lock:
                _record_image_failure(datasource_name, verdict[0], verdict[1], src)
            return {"status": verdict[0], "detail": verdict[1], "src": src}

    with load_lock:
        remembered = _image_failures.get(loaded_scope(datasource_name))
        if remembered and (time.time() - remembered["at"]) < IMAGE_STATUS_TTL_S:
            return {"status": remembered["status"],
                    "detail": remembered["detail"],
                    "src": remembered["src"] or src}
        already_loaded = _loaded_source == loaded_scope(datasource_name)

    if already_loaded:
        # It opened, and the file is still where it was. Anything wrong with it
        # now would have to be wrong INSIDE it, which the load would have found.
        return {"status": "ok", "detail": "", "src": src}

    try:
        load_datasource(datasource_name)
    except Exception as exc:  # noqa: BLE001 -- classifying it IS the job here
        status, detail = classify_image_error(exc)
        with load_lock:
            _record_image_failure(datasource_name, status, detail, src)
        return {"status": status, "detail": detail, "src": src}

    with load_lock:
        remembered = _image_failures.get(loaded_scope(datasource_name))
    if remembered:
        return {"status": remembered["status"],
                "detail": remembered["detail"],
                "src": remembered["src"] or src}
    return {"status": "ok", "detail": "", "src": src}


def _nothing_cached(src):
    """True only when the cache certainly holds no bytes of this store."""
    from plexora.server.models import remote_sources

    try:
        return remote_sources.cached_bytes(src) == 0
    except Exception:  # noqa: BLE001 -- unsure means try the cache after all
        return False


def _remote_image_status(datasource_name, src):
    """`image_status` for an image at a web address.

    A two-second probe of its metadata stands in for the stat. When the host
    does not answer, the project may still open from the cache -- its metadata
    and whatever was viewed or warmed are on this disk -- so an unreachable
    host is `ok` with `offline: True` when the image opens, and the `offline`
    status only when it cannot.
    """
    from plexora.server.models import remote_sources
    from plexora.server.utils import remote_store

    def payload(status, detail="", offline=False):
        try:
            remote = {"url": src, "cached_bytes": remote_sources.cached_bytes(src),
                      "pinned": remote_sources.is_pinned(src)}
        except Exception:  # noqa: BLE001 -- the status matters more
            remote = {"url": src, "cached_bytes": 0, "pinned": False}
        return {"status": status, "detail": detail, "src": src,
                "offline": offline, "remote": remote,
                "pinnable": not remote["pinned"]}

    result = remote_store.probe(src)
    if result.status in ("missing", "inaccessible"):
        with load_lock:
            _record_image_failure(datasource_name, result.status, result.detail, src)
        return payload(result.status, result.detail)
    offline = result.status == "offline"

    with load_lock:
        remembered = _image_failures.get(loaded_scope(datasource_name))
        already_loaded = _loaded_source == loaded_scope(datasource_name)
    if remembered and (time.time() - remembered["at"]) < IMAGE_STATUS_TTL_S \
            and not (remembered["status"] == "offline" and not offline):
        return payload(remembered["status"], remembered["detail"], offline)
    if already_loaded and channels is not None:
        return payload("ok", result.detail if offline else "", offline)
    if offline and not already_loaded and _nothing_cached(src):
        # Opening from the cache is the only way an unreachable image can
        # still open, and there is nothing in the cache to open it from. The
        # attempt would only repeat the network timeouts the probe has just
        # paid -- seconds per status check on Windows, where even a refused
        # loopback connect takes two -- to arrive at the same answer.
        with load_lock:
            _record_image_failure(datasource_name, "offline", result.detail, src)
        return payload("offline", result.detail, offline)
    try:
        load_datasource(datasource_name, reload=already_loaded)
    except Exception as exc:  # noqa: BLE001 -- classifying it IS the job here
        status, detail = classify_image_error(exc)
        with load_lock:
            _record_image_failure(datasource_name, status, detail, src)
        return payload(status, detail, offline)
    with load_lock:
        remembered = _image_failures.get(loaded_scope(datasource_name))
    if remembered:
        return payload(remembered["status"], remembered["detail"], offline)
    return payload("ok", result.detail if offline else "", offline)


def _image_is_node_backed(project):
    """Whether this project's image is read off a data node rather than a disk.

    Read off the project record the same way `providers.resolve` decides it, so
    the two cannot disagree about which machine holds the file.
    """
    binding = (getattr(project, "resources", None) or {}).get("image")
    return bool(binding is not None and getattr(binding, "is_node", False))


def _stat_image(src):
    """(status, detail) when a local image path cannot be read, else None.

    Only the two questions a stat can answer. A path that exists and opens is
    not declared healthy here -- whether the BYTES are an image is a different
    question, and answering it costs a real open.

    A directory is a legitimate image here (OME-Zarr stores, Xenium
    morphology_focus), so the readability test forks on what the path is: a
    listing for a directory, one byte for a file.
    """
    path = Path(src)
    try:
        if not path.exists():
            return "missing", f"No such file or directory: {src}"
        if path.is_dir():
            os.listdir(path)
        else:
            with open(path, "rb") as handle:
                handle.read(1)
    except PermissionError as exc:
        return "inaccessible", str(exc)
    except OSError as exc:
        return "corrupt", str(exc)
    return None


def _waits_for_open(entry, datasource_name):
    """Whether `entry`'s mask is still waiting for a conversion nothing is
    running -- which starts now.

    A mask at a web address is left unconverted until its sample is opened
    (`datasource._segmentation_config_fields`). A local one's job starts at
    registration, but on a daemon thread: a script or `plexora project create`
    that ends before it finishes takes the job with it and leaves the record
    pending for good, so it is picked up here as well.

    Not while a conversion for it is already running: its record is the job's
    to write.
    """
    source = entry.get('segmentationSource')
    return (not entry.get('segmentation')
            and entry.get('segmentation_status') == 'pending'
            and bool(source) and not providers.is_node_locator(source)
            and not _segmentation_job_lock_for(datasource_name).locked())


def _merge_fixups(stored, before, after):
    """`stored` (the entry as the file holds it now) with the keys `load_config`
    changed from `before` to `after`, one level into a nested dict (the
    `dataset` spec), and nothing else."""
    merged = dict(stored or {})
    for key in set(before) | set(after):
        old, new = before.get(key), after.get(key)
        if old == new and (key in before) == (key in after):
            continue
        if key not in after:
            merged.pop(key, None)
        elif isinstance(old, dict) and isinstance(new, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_fixups(merged[key], old, new)
        else:
            merged[key] = new
    return merged


def load_config(datasource_name):
    global config

    # The migration below only ever rewrites this datasource's own entry, so the
    # read happens outside the lock (refresh_segmentation_mapping can stat and
    # sample files, which is too slow to hold every other writer behind) and
    # only the write re-takes it, against a fresh copy of the file.
    config = Project.load_all()
    entry = config[datasource_name]
    # A project the website made names its files the way a web page knows
    # them: found on this computer before anything is opened, and recorded, so
    # the entry is read again with this app's paths (server/utils/relink.py).
    if (entry or {}).get("sources"):
        try:
            from plexora.server.utils import relink

            if relink.ensure(datasource_name):
                config = Project.load_all()
                entry = config[datasource_name]
        except Exception:  # noqa: BLE001 -- a file not found is reported as missing, as ever
            _log.exception("Could not look for %s's files on this computer", datasource_name)
    # What the entry held before the fixups below, so the write sends back
    # only what they changed: an edit to the entry made while this load ran
    # outside the lock must survive it.
    read_entry = json.loads(json.dumps(entry or {}))
    updated = False
    # Update the feature-table path -- skipped entirely for an image-only
    # datasource, which has no source file to fix up.
    spec = (entry or {}).get('dataset')
    # Skipped for a table on a node: everything below is a filesystem fixup,
    # and `Path("node://hpc/cells")` is a valid relative path that exists
    # nowhere -- so the migration would rewrite the locator into a broken one.
    if spec and spec.get('src') and not providers.is_addressed(spec['src']):
        original = spec['src']
        resolved = original.replace('static/data', 'plexora/data')
        if Path(resolved).exists() is False and Path('.' + resolved).exists():
            resolved = '.' + resolved
        spec['src'] = str(Path(resolved))
        if original != spec['src']:
            updated = True

    pending_segmentation_source = None
    segmentation_path = entry.get('segmentation')
    # Likewise for a mask on a node: there is nothing here to fingerprint, and
    # nothing to convert -- a node serves a pyramid that is already servable.
    if providers.is_node_locator(segmentation_path):
        segmentation_path = None
        # The one part of the refresh below that a node-backed mask still
        # needs. `segmentationMode` missing is not read as "unknown" anywhere
        # downstream: `canDrawFilled` and `renderLabelTile` both test it
        # against "filled", so absent means outlines -- Filled greyed out with
        # "this mask is stored as outlines", and a filled label pyramid painted
        # as solid blobs with Outlines selected. Projects attached against a
        # node that reported no `mask_mode` carry exactly that gap, so it is
        # closed on load rather than only at attach time.
        if not entry.get('segmentationMode'):
            entry['segmentationMode'] = segmentation_mode(entry)
            updated = True
    if segmentation_path:
        migrated_path = segmentation_path.replace('static/data', 'plexora/data')
        if migrated_path != segmentation_path:
            entry['segmentation'] = migrated_path
            updated = True
    if segmentation_path or _waits_for_open(entry, datasource_name):
        mapping_changed, pending_segmentation_source = refresh_segmentation_mapping(
            entry, datasource_name
        )
        updated = updated or mapping_changed

    if updated:
        # Skipped rather than attempted for a project on a read-only shared
        # root. Everything above is a path fixup applied to the in-memory
        # entry, so this load works either way; what would not work is letting
        # write_config spend its two-second Windows retry budget discovering
        # that somebody else's root is not ours to rewrite, on every load.
        config_file = Project.config_path_for(datasource_name)
        if paths.is_writable(config_file.parent):
            with config_transaction():
                stored = read_config(config_file)
                # Gone means deleted while this load was in flight; re-adding
                # it here would resurrect a project the user just removed.
                if datasource_name in stored:
                    stored[datasource_name] = _merge_fixups(
                        stored[datasource_name], read_entry, entry)
                    write_config(config_file, stored)

    # Started only after the write above has landed, since the job patches the
    # same file when it finishes.
    if pending_segmentation_source:
        start_segmentation_job(
            datasource_name,
            pending_segmentation_source,
            paths.derived_root(datasource_name),
            segmentation_mode(config[datasource_name]),
        )


def _ball_tree_source_signature(csv_path):
    stat = csv_path.stat()
    return {
        "csv_size": stat.st_size,
        "csv_mtime_ns": stat.st_mtime_ns,
    }


def _ball_tree_signature(project):
    """What the cached spatial index was built from.

    For a local table that is the file's size and mtime. For a node-backed one
    there is no file here to stat, so it is the node's own generation and the
    fingerprint it reported -- which is strictly better information, since the
    node bumps the generation on every reload and a stat cannot see a change
    made on another machine at all.
    """
    remote = _remote_table()
    if remote is not None:
        binding = remote.binding
        return {
            "node": binding.node,
            "resource": binding.resource_id,
            "generation": remote.generation,
            "fingerprint": dict(binding.fingerprint or {}),
        }
    if providers.is_remote_locator(project.dataset.src):
        from plexora.server.utils import remote_store

        return {key: value for key, value in
                remote_store.source_signature(project.dataset.src).items()
                if key != "csv_path"}
    return _ball_tree_source_signature(Path(project.dataset.src))


#: Where the cell index's cache lives under a project's derived directory.
#: Versioned by name: a change to what is cached gets a new directory rather
#: than a misread of the old one.
SPATIAL_INDEX_DIR = "spatial_index_v1"
#: The pickled sklearn BallTree the index replaced; removed when seen.
_LEGACY_BALL_TREE = "ball_tree.pickle"


def _spatial_index_manifest(project, signature, frame):
    """What a cached index over `frame` must have been built from to be read
    back."""
    import scipy

    from plexora.server.utils import spatial_index

    roles = project.roles
    raw = {
        "version": spatial_index.STATE_VERSION,
        "source": signature,
        "id_column": roles.cell_id,
        "x_column": roles.x,
        "y_column": roles.y,
        "z_column": roles.get("z"),
        "t_column": roles.get("t"),
        "columns": sorted(c for c in frame.columns
                          if c in spatial_index.EXTENT_COLUMNS + spatial_index.SIZE_COLUMNS
                          or c == spatial_index.DEPTH_COLUMN),
        "rows": int(frame.height),
        "library": "scipy.cKDTree",
        "scipy": scipy.__version__,
    }
    from plexora.server.models import table_correction

    # Only when there is one, so every index built before corrections existed
    # still reads back: a correction moves every cell without changing the file
    # the `source` signature describes.
    correction = table_correction.signature(getattr(project.dataset, "correction", None))
    if correction:
        raw["correction"] = correction
    # How the file is read places and selects the cells: an AnnData table's
    # 'X'/'Y' are synthesized from whichever obsm array `coordinates` names, so
    # a corrected obsm key, scale or subset leaves the file and the role names
    # as they were. Only when there is one, as for the correction above.
    dataset = project.dataset
    read = {key: value for key, value in (
        ("table", dataset.table),
        ("coordinates", dict(dataset.coordinates or {})),
        ("subset", dict(dataset.subset or {})),
        ("obs_id_field", getattr(dataset, "obs_id_field", None)),
    ) if value}
    if read:
        raw["read"] = read
    # Through JSON once, so it compares equal to what a manifest file reads back.
    return json.loads(json.dumps(raw, default=str))


def _read_cached_index(directory, expected):
    from plexora.server.utils.spatial_index import SpatialIndex

    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if manifest != expected:
            _log.debug("Spatial index cache is stale: %s",
                       sorted(k for k in expected if manifest.get(k) != expected[k]))
            return None
        with open(directory / "index.pickle", "rb") as handle:
            return SpatialIndex.from_state(safe_pickle.load(handle))
    except FileNotFoundError:
        return None
    except Exception as exc:
        _log.warning("Could not read the cached spatial index, rebuilding: %s", exc)
        return None


def _write_cached_index(directory, expected, index):
    # The index is built and usable already; the files are only a cache of it.
    # A project directory that does not exist yet is an ordinary state for a
    # project registered without any data attached, and losing the index over
    # a cache write is much worse than rebuilding it next time.
    try:
        directory.mkdir(parents=True, exist_ok=True)
        tmp = directory / "index.pickle.tmp"
        with open(tmp, "wb") as handle:
            pickle.dump(index.state(), handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, directory / "index.pickle")
        # The manifest last: a reader that finds it finds the index it names.
        (directory / "manifest.json").write_text(json.dumps(expected), encoding="utf-8")
    except (OSError, pickle.PicklingError) as exc:
        _log.warning("Could not cache the spatial index (%s); it will be rebuilt next load.",
                     exc)


def load_ball_tree(datasource_name_name, reload=False):
    """Build (or read back) the loaded project's cell index into `ball_tree`.

    The name is historical: it held an sklearn BallTree over (x, y). It now
    holds a `SpatialIndex` (server/utils/spatial_index.py): a cKDTree over
    (x, y) plus each row's frame and plane extent, so a pick on a z-stack or a
    time series keeps to what is on screen. Cached under the project's derived
    directory with a manifest of what it was built from.
    """
    global ball_tree
    global datasource
    global config
    if loaded_scope(datasource_name_name) != _loaded_source:
        load_datasource(datasource_name_name)
    _await_table(datasource_name_name)

    project = _project(datasource_name_name)
    frame = datasource
    # `datasource is None` is a third way to have nothing to index, alongside
    # the two below: the project HAS a table and its coordinate columns are
    # named, but the node holding it was unreachable when this loaded. Same
    # answer -- no index -- because the alternative is indexing a table that is
    # not there.
    if frame is None or not project.has_table or not (project.roles.x and project.roles.y):
        # Nothing to index: either there is no feature table at all
        # (image-only project), or one was imported whose coordinate columns
        # nobody has identified yet -- a spatial index over columns we cannot
        # name is not something to guess at. Every direct consumer of
        # ball_tree/datasource checks for None rather than dereferencing an
        # index that was never built.
        ball_tree = None
        return

    index = _index_over(datasource_name_name, project, frame, reload=reload)
    # Only over the table it was built from: a project loaded meanwhile has
    # its own, and an index of these cells would answer its picks.
    if datasource is frame:
        ball_tree = index


def _index_later(datasource_name):
    """The website's cell index: built in a background task once requests
    have been quiet (plexora/browser/cooperative.py `step`), not on the
    viewer's boot or with its table. Building it needs scipy (a stage of its
    own, ~1 s of WebAssembly to load) and, on a large table, seconds of tree
    building; the first screen picks no cell. A pick before it is built builds
    it then (`_spatial_index`), as it always could."""
    _work.spawn(_index_in_background, datasource_name, load_generation, background=True,
                name=f"spatial-index-{datasource_name}")


def _index_in_background(datasource_name, generation):
    if generation != load_generation or not is_loaded(datasource_name):
        return
    if ball_tree is not None or datasource is None or table_preparing(datasource_name):
        return
    try:
        _spatial_index(datasource_name)
    except Exception as exc:  # noqa: BLE001 -- a pick builds it again, and says why
        _log.info("Spatial index for %s not built in the background: %s", datasource_name, exc)


def _index_over(datasource_name, project, frame, reload=False):
    """The cell index over `frame`: read back from the project's cache when
    that is current, else built and cached. None when no cell has a position.

    Assigns nothing, so the thread that reads a table behind the viewer can
    build one without making it the loaded project's (`_load_table_behind`).
    """
    from plexora.server.utils.spatial_index import SpatialIndex

    derived = paths.derived_root(datasource_name)
    try:
        (derived / _LEGACY_BALL_TREE).unlink()
    except OSError:
        pass
    directory = derived / SPATIAL_INDEX_DIR
    expected = _spatial_index_manifest(project, _ball_tree_signature(project), frame)
    if not reload:
        cached = _read_cached_index(directory, expected)
        if cached is not None:
            _log.info("Spatial index for %s: read from cache (%d cells)",
                      datasource_name, len(cached))
            return cached

    started = time.perf_counter()
    roles = project.roles
    columns = set(frame.columns)
    # Reuse the feature table load_datasource already parsed instead of
    # re-reading the (potentially multi-million-row) CSV from disk again.
    index = SpatialIndex.build(
        frame, x=roles.x, y=roles.y,
        z=roles.get("z") if roles.get("z") in columns else None,
        t=roles.get("t") if roles.get("t") in columns else None)
    if index is None:
        _log.warning("%s: no cell has a finite position in %s/%s; nothing to pick",
                     datasource_name, roles.x, roles.y)
        return None
    _log.info("Spatial index for %s: built over %d cells%s in %.2f s",
              datasource_name, len(index),
              f" (planes from {index.extent_from})" if index.extent_from else "",
              time.perf_counter() - started)
    _write_cached_index(directory, expected, index)
    return index


def _spatial_index(datasource_name):
    """The cell index of `datasource_name`, loading the project and building
    the index when either is not current; None without positions."""
    _ensure_loaded(datasource_name)
    if ball_tree is None and datasource is not None:
        load_ball_tree(datasource_name)
    return ball_tree


def spatial_index(datasource_name):
    """Public twin of `_spatial_index`, for callers outside this module."""
    return _spatial_index(datasource_name)


def _ensure_loaded(datasource_name):
    """Ensure the table and cell index of datasource_name are the loaded ones.

    Waits for a table still loading behind the viewer (`_load_table_behind`):
    everything that calls this reads cells. What only draws the image calls
    `ensure_loaded`, which does not wait.
    """
    if loaded_scope(datasource_name) != _loaded_source:
        load_ball_tree(datasource_name)
        return
    _await_table(datasource_name)
    if loaded_scope(datasource_name) != _loaded_source:
        # Another project was loaded while this waited, which is what let
        # the wait end: its table is not the one asked for.
        load_ball_tree(datasource_name)


class UnknownChannelError(LookupError):
    """A name that is not one of this project's image channels.

    Has one real cause worth naming: renaming a project's channels (see
    plexora.datasource.rename_channels) leaves every name a page, a saved
    channel list or an in-flight warm-up pass is already holding pointing at
    nothing. Raised rather than letting the lookup below fall off the end of a
    generator with StopIteration, which carries no message, names neither the
    channel nor the project, and reaches the client as a 500.
    """


def real_channels(datasource_name):
    """This project's actual image channels, in `zarray` order.

    'Area' is a Plexora-side placeholder inserted when a segmentation mask is
    attached -- it is never part of the physical image -- so it is excluded
    here, and a position in this list IS the zarray index. Not the raw
    imageData index minus one, which was only ever correct while segmentation
    happened to put Area at position 0.
    """
    return [d for d in config[datasource_name]['imageData'] if d['fullname'] != 'Area']


def real_channel_index(channel_name, datasource_name):
    """Where `channel_name` sits in `zarray`, or UnknownChannelError."""
    for index, channel in enumerate(real_channels(datasource_name)):
        if channel['fullname'] == channel_name:
            return index
    raise UnknownChannelError(
        f"{channel_name!r} is not a channel of {datasource_name!r}. "
        "Its channels may have been renamed since this page was opened."
    )


_warmup_locks = {}
_warmup_locks_guard = threading.Lock()


def _warmup_lock_for(datasource_name):
    with _warmup_locks_guard:
        if datasource_name not in _warmup_locks:
            _warmup_locks[datasource_name] = threading.Lock()
        return _warmup_locks[datasource_name]


def _saved_channels_first(datasource_name, fullnames):
    """Reorder `fullnames` so the channels the project last had switched on come
    first.

    Warming is not free even in pass 1: the quantization window needs one
    full-resolution read per channel, and all tile I/O is globally serialized
    (zarr funnels through a single io thread, tifffile takes a per-file read
    lock). Warming in config order therefore puts up to 18 channels the user has
    not asked for ahead of the ones the page is about to request, and the page
    waits behind them. Best-effort: any failure here just leaves the original
    order, which is what this did before.
    """
    active = _saved_active_channels(datasource_name, fullnames)
    if not active:
        return fullnames
    return [n for n in fullnames if n in active] + [n for n in fullnames if n not in active]


def _saved_active_channels(datasource_name, fullnames):
    """Of `fullnames`, the channels the project last had switched on (a
    set); empty when nothing was saved, or on any failure (best-effort)."""
    try:
        saved = get_saved_channel_list(datasource_name)
        if not saved:
            return set()
        # save_channel_list writes whatever map_channels supplied, which the
        # client builds from imageChannelsIdx -- i.e. fullnames. Also match the
        # config's short `name` so this keeps working for a datasource where
        # the two differ.
        active = {row['channel'] for row in saved if row.get('channel_active')}
        if not active:
            return set()
        short_of = {c['fullname']: c.get('name') for c in config[datasource_name]['imageData']}
        return {n for n in fullnames if n in active or short_of.get(n) in active}
    except Exception:
        return set()


def _warm_datasource_caches(datasource_name):
    """Pre-populate description/GMM caches in the background so the first
    real request after a datasource load doesn't pay for them synchronously.
    Best-effort only, and of the project loaded when it starts: once the user
    has switched to another, it stops. A reload of this same project (a
    channel rename, say) does not stop it: the reload's own warm-up returns at
    once while this one holds the lock, so this one carries on for both. On
    threads its channel steps run in
    `reading_ahead`, so none loads this project back over the one opened
    since -- which reloaded each over the other, step after step, until both
    warm-ups ran out of channels. The website's (`_warm_on_page`) checks the
    same.

    Two passes, not one pass per channel. The client blocks on
    get_image_channel_stats (histogram, quantization window, provisional
    auto-level) before it can display anything, and that is ~0.13 s per
    channel; get_channel_gmm only refines contrast afterwards and costs
    0.2-1.9 s per channel (17 s for all 19 here). Interleaving them meant a
    channel the user activated early queued behind GMM fits for channels they
    had not asked for -- measured 2.44 s for a single on-demand GMM against
    ~0.95 s in isolation. Same total work either way; this just finishes
    everything the UI actually waits on ~7x sooner.

    Speculative throughout, in the sense `http.speculative()` means: a project
    on a data node warms over the tunnel, and nobody is waiting for any of it.
    So no call retries, and the node going away ends the warm-up quietly
    instead of reporting a failure -- from in here, disconnecting a node and
    losing one are indistinguishable, and one of the two is something the user
    just did on purpose.
    """
    from plexora.server.providers import http as node_http

    lock = _warmup_lock_for(datasource_name)
    if not lock.acquire(blocking=False):
        return
    try:
        # Nobody is waiting for any of this, so none of it retries -- see
        # http.speculative(). A node-backed project warms over a tunnel, and
        # that tunnel going away mid-warm is not a network fault to ride out,
        # it is the user having clicked Disconnect.
        with node_http.speculative():
            get_datasource_description(datasource_name)
            to_warm = [c['fullname'] for c in config[datasource_name]['imageData']
                       if c['name'] != 'Area']
            to_warm = _saved_channels_first(datasource_name, to_warm)
            # A channel that vanished mid-pass is skipped, not fatal. `to_warm`
            # is a snapshot, and a rename landing while this runs
            # (upload_channels reloads the datasource, which starts a second
            # warm-up) would otherwise abandon every channel after the first
            # stale name.
            def warm(step, fullname):
                _work.checkpoint()
                if not is_loaded(datasource_name):
                    raise NotLoaded(f"{datasource_name} is no longer the project loaded")
                try:
                    # A switch landing mid-step raises NotLoaded rather than
                    # loading this project back.
                    with reading_ahead():
                        step(fullname, datasource_name)
                except UnknownChannelError:
                    pass
                except (providers.ResourceUnavailable, NotLoaded):
                    # The machine went away, or the user left the project.
                    # Not this channel's problem: the pass ends.
                    raise
                except Exception as exc:
                    # One channel that cannot be measured is one channel, not
                    # the end of the pass. A CODEX panel routinely carries
                    # blank cycles with no positive pixels, and every
                    # reduction in channel_stats_of is undefined on those --
                    # which used to abandon the warm-up at the first one and
                    # leave the other ninety-one to be computed on click.
                    _log.debug("Skipped warming %s in %s: %s", fullname, datasource_name, exc)
            if not _work.threaded():
                # The website: one short task at a time (`_warm_on_page`), so
                # the page's requests are answered between them rather than
                # after the whole pass, and never one waiting on a window scan
                # (its one thread would otherwise be held for seconds a channel
                # by work nobody is waiting on). The contrast fits only for the
                # channels last switched on: a fit is 1-7 s of WebAssembly that
                # no request can interrupt, and one for each of 59 channels
                # nobody had turned on kept every click waiting seconds for
                # minutes. A channel turned on later is drawn at once from its
                # provisional stats (of the overview, cheap) and its fit made
                # ahead below (`_fit_ahead`).
                # The exact windows too only for the channels switched on (the
                # first, for a project never opened): each is the page's scan
                # of a whole full-resolution plane (1.9 GB a channel on a
                # 40-channel, 106 GB slide), and one for every channel kept
                # the file busy for minutes after an open -- from a file share,
                # every tile a zoom asked for waited behind them. A channel
                # switched on later is drawn at once with its provisional
                # window and scanned then.
                shown = _saved_active_channels(datasource_name, to_warm) or set(to_warm[:1])
                plan = ([(get_image_channel_stats, fullname) for fullname in to_warm if fullname in shown]
                        + [(get_channel_gmm, fullname) for fullname in to_warm if fullname in shown])
                if plan:
                    _work.spawn(_warm_on_page, datasource_name, load_generation, plan, 0,
                                background=True, name=f"warm-{plan[0][0].__name__}-{plan[0][1]}")
                # Beside it, every channel's contrast fit ahead of its click,
                # the shown ones first: a fit is of the overview alone (0.4-
                # 0.6 s of WebAssembly on a 40-channel slide, whatever the
                # slide's size), so it waits on no scan -- with the window
                # still provisional (`_fit_ahead`) -- and a channel switched on
                # later has its fit at once, as the desktop's threads give it.
                # One fit a task: a click waits for one at most.
                ahead = [(_fit_ahead, fullname) for fullname in to_warm]
                if ahead:
                    _work.spawn(_warm_on_page, datasource_name, load_generation, ahead, 0,
                                background=True, name=f"warm-fit-{ahead[0][1]}")
                return
            planar = volume_source is None or volume_source.volume.is_planar
            # A planar image's exact windows (every full-resolution pixel of
            # a channel: 2.6 s a channel of a 106 GB slide on a local disk,
            # 18.7 s from a file share) only for the channels switched on
            # (the first, for a project never opened): a pass over all of
            # them kept the disk or the share busy for minutes after an open,
            # under every tile a zoom asked for. The rest get their fit of the
            # overview (`_provisional_gmm`, no plane read), so one switched on
            # is drawn at once and made exact then (`_window_behind`).
            shown = (_saved_active_channels(datasource_name, to_warm) or set(to_warm[:1])
                     if planar else set(to_warm))
            exact = [fullname for fullname in to_warm if fullname in shown]
            # Pass 1 -- everything the first paint blocks on.
            for fullname in exact:
                warm(get_image_channel_stats, fullname)
            # A volume's exact windows, in the same order, on their own
            # worker (a channel the viewer asks for jumps the line).
            if not planar and not _WINDOW_SCANS_INLINE:
                for fullname in to_warm:
                    queue_exact_window(fullname, datasource_name)
            # Pass 2 -- the expensive refinement nothing blocks on.
            for fullname in exact:
                warm(get_channel_gmm, fullname)
            for fullname in to_warm:
                if fullname not in shown:
                    warm(_provisional_gmm, fullname)
    except providers.ResourceUnavailable as exc:
        # Not a failure, and it must not read like one. The machine this
        # project reads from is gone -- usually because the user just
        # disconnected it -- so there is nothing here to repair and nothing
        # waiting on the work. Stop at the channel we reached and say so once,
        # plainly, instead of filing a bug report about a deliberate action.
        _log.info("Stopped warming %s: %s", datasource_name, exc)
    except NotLoaded:
        # The user opened another project meanwhile.
        _log.debug("Stopped warming %s: no longer the project loaded", datasource_name)
    except Exception as exc:
        _log.exception("Background cache warmup failed for %s: %s", datasource_name, exc)
    finally:
        lock.release()


#: How long the website's warm-up looks at the page's scan of a channel's
#: plane before giving the worker back (`_warm_on_page`): the longest a
#: request arriving meanwhile waits for it.
_PAGE_WINDOW_LOOK_MS = 100
#: How long a request for a channel the page is still scanning looks at the
#: scan before it is put back in the worker's queue (`_page_window_or_retry`).
_PAGE_WINDOW_REQUEST_LOOK_MS = 100


#: How often a warm-up step whose fit a helper Python is making comes back
#: for it (`_warm_on_page`): a question to the page each time, nothing more.
_FIT_LOOK_AGAIN_S = 0.1


def _warm_on_page(datasource_name, generation, plan, at, waiting=None):
    """The website's warm-up (`_warm_datasource_caches`): `plan[at]`, then
    itself queued again for the rest -- one short background task at a time,
    each run only once requests have been quiet (plexora/browser/
    cooperative.py `step`).

    A step that needs a window the page is still scanning does not wait for
    it: it looks for `_PAGE_WINDOW_LOOK_MS` and is queued again, the scan
    going on in the page's workers meanwhile (services/browserNode.js
    `windowOf`, the next channel's queued behind it). Waiting is what held
    the worker for 7-9 s a channel on a 40-channel slide, every request of
    the page behind it, for minutes after the project opened. Stops when
    the project is unloaded or loaded again (a new load starts its own).

    A fit is made by one of the page's helper Pythons when it has one
    (`fits_elsewhere`; services/fitHelpers.js): the step hands it over and
    comes back every `_FIT_LOOK_AGAIN_S` (`waiting`: the fit's key), asking
    only whether it is back until it is. One fit at a time, so a helper is
    left for the fits someone is waiting on."""
    from plexora.server.providers import browser as page

    if at >= len(plan) or generation != load_generation or not is_loaded(datasource_name):
        return
    step, fullname = plan[at]
    if waiting is not None and not page.page_fit_done(waiting):
        _work.spawn(_warm_on_page, datasource_name, generation, plan, at, waiting,
                    background=True, after_s=_FIT_LOOK_AGAIN_S, name=f"warm-fit-wait-{fullname}")
        return
    fits = step is _fit_ahead or step is get_channel_gmm
    try:
        if step is not _fit_ahead:
            upcoming = [name for kind, name in plan[at + 1:] if kind is get_image_channel_stats][:1]
            found = _page_window_look(fullname, datasource_name, wait_ms=_PAGE_WINDOW_LOOK_MS,
                                      urgent=False, ahead=upcoming)
            if found is page.WINDOW_PENDING:
                _work.spawn(_warm_on_page, datasource_name, generation, plan, at, background=True,
                            name=f"warm-window-{fullname}")
                return
        with fits_elsewhere(page.page_fit if fits and page.page_fits_ready() else None):
            step(fullname, datasource_name)
    except page.FitPending as pending:
        _work.spawn(_warm_on_page, datasource_name, generation, plan, at, str(pending),
                    background=True, after_s=_FIT_LOOK_AGAIN_S, name=f"warm-fit-wait-{fullname}")
        return
    except UnknownChannelError:
        pass
    except providers.ResourceUnavailable as exc:
        _log.info("Stopped warming %s: %s", datasource_name, exc)
        return
    except Exception as exc:  # noqa: BLE001 -- one channel is one channel (see `warm`)
        _log.debug("Skipped warming %s in %s: %s", fullname, datasource_name, exc)
    if at + 1 < len(plan):
        following, name = plan[at + 1]
        label = "fit" if following is _fit_ahead else following.__name__
        _work.spawn(_warm_on_page, datasource_name, generation, plan, at + 1, background=True,
                    name=f"warm-{label}-{name}")


def _fit_ahead(channel_name, datasource_name):
    """The website's warm-up: a channel's contrast fit before anyone asks --
    the exact one when its window is known already (stored, or scanned), else
    the fit with the provisional window (`_provisional_gmm`), which the exact
    packet takes over unfitted once the window is in."""
    if (datasource_name, channel_name) in _gmm_cache:
        return
    known = _gmm_cache.get(('qwindow', datasource_name, channel_name))
    if known is None:
        known = _quantization_windows(datasource_name).get(channel_name)
    if known is not None:
        get_channel_gmm(channel_name, datasource_name)
    else:
        _provisional_gmm(channel_name, datasource_name)


def _page_window_look(channel_name, datasource_name, *, wait_ms, urgent, ahead=()):
    """On the website, a planar channel's quantization window without Python
    waiting for the page to scan for it: the window when it is known (in
    memory, stored, or the page's answer), `providers.browser.WINDOW_PENDING`
    while the page is still reading the plane, and None when the window is
    not the page's to make (not the website, a volume, an image on a node or
    one the page does not read) -- `get_channel_quantization_window` then
    makes it as it always did. `ahead` (channel names) are scanned next."""
    from plexora.server.providers import browser as page

    if _work.threaded() or _window_class(None) is not None:
        return None
    known = _gmm_cache.get(('qwindow', datasource_name, channel_name))
    if known is None:
        known = _quantization_windows(datasource_name).get(channel_name)
    if known is not None:
        return known
    if _remote_image() is not None or getattr(_providers.image, "quantization_window", None) is not None:
        return None
    index = real_channel_index(channel_name, datasource_name)
    others = []
    for name in ahead:
        try:
            others.append(real_channel_index(name, datasource_name))
        except UnknownChannelError:
            continue
    looked = page.page_window(_providers.image, channels, index, wait_ms=wait_ms,
                              urgent=urgent, ahead=others)
    if looked is None and os.environ.get("PLEXORA_BACKEND") == "browser":
        # Not a file the page's workers read (JPEG 2000, JPEG, a format the
        # page has no exact codec for): Python scans it itself, a block at a
        # time between requests, rather than every pixel inside one.
        return _stepped_window(channel_name, datasource_name, index)
    return looked


#: (datasource, load_generation, channel) -> Python's own scan of a channel's
#: plane on the website, a block a task (`_stepped_window`):
#: {blocks, at, ceiling, failed}.
_stepped_windows: dict = {}
#: Samples' bytes a step of that scan reads at most (whole chunks, at least
#: one): a JPEG 2000 tile of 1024 x 1024 16-bit samples is 2 MB.
_STEPPED_WINDOW_BYTES = 4 * 2**20


def _stepped_window(channel_name, datasource_name, index):
    """On the website, a channel's window from a plane the page cannot scan:
    the window once Python has read every block of it, `WINDOW_PENDING`
    while it reads, a chunk-aligned block a queued task (`_step_window`) --
    so the worker answers requests between blocks, and nothing is ever
    waited for inside one. Without it, `get_channel_quantization_window` read
    the whole plane inside the request that asked: 102 s for a 1.2-gigapixel
    JPEG 2000 Xenium plane, the page frozen throughout (the mini-map black,
    blur QC not starting). None where the inline read is the right one (an
    8-bit plane on the website has its window at once; an unusual shape) or
    the scan failed: the caller then reads as it always did."""
    from plexora.server.providers import browser as page

    known = _gmm_cache.get(('qwindow', datasource_name, channel_name))
    if known is not None:
        return known
    key = (datasource_name, load_generation, channel_name)
    state = _stepped_windows.get(key)
    if state is None:
        try:
            plane = _zarr_level(channels, 0)
        except Exception:  # noqa: BLE001 -- not a level group: the inline read
            return None
        if _eight_bit_on_the_website(plane) or getattr(plane, "ndim", 0) != 3:
            return None
        for old in [k for k in _stepped_windows if k[:2] != key[:2]]:
            _stepped_windows.pop(old, None)
        state = {"blocks": _scan_blocks(plane), "at": 0, "ceiling": 0.0, "failed": False}
        _stepped_windows[key] = state
        _work.spawn(_step_window, datasource_name, load_generation, channel_name, index,
                    name=f"window-scan-{channel_name}")
    if state["failed"]:
        return None
    return page.WINDOW_PENDING


def _scan_blocks(plane):
    """(y0, y1, x0, x1) blocks covering a (channels, height, width) plane,
    whole chunks each, about `_STEPPED_WINDOW_BYTES` a block."""
    height, width = int(plane.shape[-2]), int(plane.shape[-1])
    chunks = getattr(plane, "chunks", None) or (1, min(height, 1024), min(width, 1024))
    rows, cols = max(1, int(chunks[-2])), max(1, int(chunks[-1]))
    itemsize = max(1, getattr(getattr(plane, "dtype", None), "itemsize", 2))
    across = max(1, _STEPPED_WINDOW_BYTES // max(1, rows * cols * itemsize))
    span = cols * across
    return [(y, min(y + rows, height), x, min(x + span, width))
            for y in range(0, height, rows) for x in range(0, width, span)]


def _step_window(datasource_name, generation, channel_name, index):
    """One block of `_stepped_window`'s scan, then the next one queued; the
    window kept once the last is read."""
    key = (datasource_name, generation, channel_name)
    state = _stepped_windows.get(key)
    if state is None:
        return
    if generation != load_generation or not is_loaded(datasource_name):
        _stepped_windows.pop(key, None)
        return
    try:
        y0, y1, x0, x1 = state["blocks"][state["at"]]
        block = np.asarray(_zarr_level(channels, 0)[index, y0:y1, x0:x1])
    except Exception as exc:  # noqa: BLE001 -- the inline read reports it
        _log.debug("Stepped window of %s in %s failed: %s", channel_name, datasource_name, exc)
        state["failed"] = True
        return
    if block.size:
        state["ceiling"] = max(state["ceiling"], float(block.max()))
    state["at"] += 1
    if state["at"] < len(state["blocks"]):
        _work.spawn(_step_window, datasource_name, generation, channel_name, index,
                    name=f"window-scan-{channel_name}")
        return
    window = (0.0, max(state["ceiling"], 1.0))
    _gmm_cache[('qwindow', datasource_name, channel_name)] = window
    _remember_quantization_window(datasource_name, channel_name, window)
    _stepped_windows.pop(key, None)


def _page_window_or_retry(channel_name, datasource_name, wait_ms=None):
    """A request for a channel's stats or fit on the website, whose window
    the page is still scanning: raises `providers.browser.WindowPending`
    after a short look, and the worker asks again later with the page's
    other requests answered first -- rather than Python waiting for the scan
    inside `get_channel_quantization_window`, holding the worker for seconds
    a channel on a large slide and every other request with it. Python never
    waits inside the request itself: a request answered while it was
    suspended could need a lock it holds, or suspend in its turn, and the
    worker froze (plexora/_work.py `checkpoint`). Only from the two routes
    (`patient=True`), which answer the exception with a retry. `wait_ms` 0:
    an ask that takes a provisional window instead, which only says the scan
    is wanted and does not wait for it -- so not urgent: the channel is drawn
    with its provisional window, and a whole full-resolution plane's scan
    (1.9 GB a channel of a 106 GB slide) read ahead of the tiles the person is
    zooming into made the zoom wait for it; the page's scans give way to the
    reads somebody waits on (services/browserNode.js `inForeground`)."""
    from plexora.server.providers import browser as page

    if _work.threaded():
        return
    wait = _PAGE_WINDOW_REQUEST_LOOK_MS if wait_ms is None else wait_ms
    if _page_window_look(channel_name, datasource_name, wait_ms=wait,
                         urgent=wait != 0) is page.WINDOW_PENDING:
        raise page.WindowPending(channel_name)


def _frame_rows(datasource_name, t):
    """For a time series' object table (a `t` role) and a frame: a boolean
    row mask over the loaded table, True on that frame's rows. None when
    there is no frame to keep to."""
    if t is None or datasource is None:
        return None
    column = _project(datasource_name).roles.get("t")
    if not column or column not in datasource.columns:
        return None
    return datasource[column].to_numpy() == int(t)


def query_for_closest_cell(x, y, datasource_name, t=None, planes=None):
    """The table row of the cell nearest (x, y), as a dict; {} for none.

    `t` keeps to one frame of a time series' object table and `planes`
    (first, last; inclusive) to the cells whose plane extent overlaps those
    planes -- what is on screen of a z-stack. Either one also bounds the
    search at a few cell diameters (`SpatialIndex.nearest`): a click on empty
    tissue on this plane is not a click on a cell forty planes away. Neither:
    the nearest cell anywhere, as a 2-D project has always had it.
    """
    index = _spatial_index(datasource_name)
    if index is None:
        return {}
    found = index.nearest(x, y, t=t, planes=planes)
    if found is None:
        return {}
    row, _distance = found
    try:
        remote = _remote_table()
        if remote is not None:
            # The index, and the compact (id, x, y) copy it was built from,
            # are here; the row's other columns are not. One id goes out and
            # one row comes back, which is the whole reason the primary does
            # not need the table itself to answer a hover.
            obj = dict(_first_row(remote.rows(datasource['id'][[row]].to_list())))
        else:
            obj = datasource[[row]].to_dicts()[0]
        if 'celltype' not in obj:
            obj['celltype'] = ''
        return obj
    except Exception:
        _log.debug("Nearest cell to (%s, %s) in %s: row %s could not be read",
                   x, y, datasource_name, row, exc_info=True)
        return {}


def _first_row(rows):
    return rows[0] if rows else {}


def _rows_by_id(frame, ids):
    """Whole rows for the given cell ids, in the order asked for.

    Missing ids are dropped rather than reported: the only caller is a hover
    tooltip, and a cell that has gone out of the table between the tree being
    built and the pointer moving is a stale question, not an error.
    """
    wanted = [int(value) for value in ids]
    subset = frame.filter(pl.col('id').is_in(wanted))
    by_id = {int(row['id']): row for row in subset.to_dicts()}
    return [by_id[value] for value in wanted if value in by_id]


def get_channel_names(datasource_name, shortnames=True):
    global datasource
    global source
    ensure_loaded(datasource_name)
    key = 'name' if shortnames else 'fullname'
    return [channel[key] for channel in real_channels(datasource_name)]


def get_filter_columns(datasource_name, columns):
    """Numeric numpy views of the requested columns pulled from the
    already-loaded datasource, cached (one entry at a time, like
    centroid_tiles._load_filter_table) so repeated range-filter queries on
    the same columns reuse the same arrays instead of re-deriving them per
    request. Shared core primitive -- used directly by get_channel_cells
    below, and by the gating plugin's own queries (plexora/plugins/gating/
    server/model.py) via this same function, not a private copy.
    """
    state = _table_state()
    remote = _remote_table()
    if remote is None and datasource is None:
        # Defensive backstop -- callers into this shared primitive
        # (get_channel_cells above, the gating module) should already
        # short-circuit on project.has_table before reaching here.
        return {}
    key = (datasource_name, tuple(sorted(set(columns))))
    cached = _gate_filter_cache.get(key)
    if cached is not None:
        return cached
    # Cached on THIS server even when the table is on a node, and deliberately.
    # Gating moves a slider and asks for a mask per tick; going back to the
    # node for the same marker columns each time would put a network round trip
    # under an interaction that is currently instant. The columns are pulled
    # once and every subsequent tick is local arithmetic -- see
    # apply_range_mask, which never leaves this process.
    if remote is not None:
        cols = remote.filter_columns(columns)
    else:
        cols = _filter_columns_from_frame(datasource, columns,
                                          _feature_reader())
    with load_lock:
        if _still_current(state):
            _gate_filter_cache.clear()
            _gate_filter_cache[key] = cols
    return cols


def _feature_reader():
    """The loaded table's on-demand feature reader, or None.

    Only a WIDE table has one (see `NormalizedDatasource.lazy_features`): its
    frame holds ids and coordinates, and every gene is read when something
    asks for it.
    """
    table = getattr(_providers, "table", None) if _providers is not None else None
    if table is None or not getattr(table, "lazy_features", False):
        return None
    return _cached_feature_reader(table)


#: Wide-table feature columns already read, newest last, bounded in bytes.
#: A gate moves a slider on one or two genes and asks per tick; the read is
#: tens of milliseconds, and it is the same column every time.
_feature_column_cache = collections.OrderedDict()
_FEATURE_CACHE_BYTES = int(os.environ.get("PLEXORA_FEATURE_CACHE_MB", "512")) << 20


def _cached_feature_reader(table):
    def read(name):
        key = (id(table), name)
        hit = _feature_column_cache.get(key)
        if hit is not None:
            _feature_column_cache.move_to_end(key)
            return hit
        values = table.read_feature_column(name)
        _feature_column_cache[key] = values
        while (sum(v.nbytes for v in _feature_column_cache.values())
               > _FEATURE_CACHE_BYTES and len(_feature_column_cache) > 1):
            _feature_column_cache.popitem(last=False)
        return values
    return read


def _filter_columns_from_frame(frame, columns, read_missing=None):
    """Numeric columns as float32 arrays, from the frame or -- for a wide
    table's features, which the frame does not hold -- from `read_missing`."""
    out = {}
    for c in columns:
        if c in frame.columns or read_missing is None:
            out[c] = frame[c].cast(pl.Float32, strict=False).fill_null(
                float('nan')).to_numpy()
        else:
            out[c] = np.asarray(read_missing(c), dtype=np.float32)
    return out


def _frame_metadata_column(name, series):
    """A polars column as a MetadataColumn, keeping a declared level order."""
    categories = None
    dtype = series.dtype
    if dtype in (pl.Categorical, pl.Enum):
        # Polars states the level order for these two dtypes the same way
        # pandas does for a Categorical, and for the same reason -- so honour it
        # here rather than letting the legend fall back to sorting.
        categories = tuple(str(v) for v in series.cat.get_categories().to_list())
        series = series.cast(pl.Utf8)
    return MetadataColumn(name=name, values=series.to_numpy(), categories=categories)


def get_metadata_column(datasource_name, column):
    """One annotation column's values, aligned row-for-row with the table.

    Two sources, one answer. A CSV's loaded frame holds every column of the
    file, so the frame is it. AnnData and SpatialData are the reason this
    function exists: their adapters materialize only id/X/Y/the id field/the
    markers/the celltype column, so an arbitrary `.obs` column is listed by
    `TableHandle.metadata_columns` and is nowhere in `frame()`. Asking the
    adapter to read that one column keeps the alignment (it applies the same
    subset) without re-importing the file.

    Raises KeyError for a column neither place has -- which is the honest answer
    for a stale saved preference naming a column the data no longer carries.
    """
    _ensure_loaded(datasource_name)
    key = (datasource_name, column)
    cached = _metadata_column_cache.get(key)
    if cached is not None:
        return cached

    state = _table_state()
    remote = _remote_table()
    frame = get_datasource_df()
    if remote is not None:
        # The node applies the same two-place lookup and the same length check
        # against ITS loaded frame, which is the only copy that can answer the
        # obs half at all -- the file is not on this machine.
        result = remote.metadata_column(column)
    elif frame is not None and column in frame.columns:
        result = _frame_metadata_column(column, frame[column])
    else:
        result = _read_metadata_column(datasource_name, column)
        if frame is not None and len(result.values) != frame.height:
            # Loud on purpose. A length mismatch means the obs read and the
            # loaded table disagree about which cells they describe, and the
            # values would then be attached to whichever cells happen to sit at
            # those row numbers -- a picture that looks entirely plausible and
            # is wrong. Better no overlay than a convincing one.
            raise ValueError(
                f"metadata column {column!r} has {len(result.values)} values but "
                f"the loaded table has {frame.height} rows"
            )

    with load_lock:
        if _still_current(state):
            if len(_metadata_column_cache) >= _METADATA_COLUMN_CACHE_MAX:
                _metadata_column_cache.pop(next(iter(_metadata_column_cache)))
            _metadata_column_cache[key] = result
    return result


#: The parts of a table's `dataset` entry another process may have rewritten
#: when the file gained columns (datasource.refresh_described_spec): the file's
#: own vocabularies, never how it is read.
_DESCRIBED_KEYS = ("obsColumns", "layers", "obsm")


def forget_metadata(datasource_name) -> dict:
    """Drop what this process remembers about a project's annotation columns.

    For a write to the table's `obs`/`uns` made by something other than this
    process -- SCIMAP Pro adding a `phenotype` column, through the bridge or
    by hand. The matrix, the geometry and every fit stay: none of them read
    `obs`. What goes is the one-column cache (`get_metadata_column`), the
    description, Cell Explorer's variable list, and -- when this project is
    the one loaded -- the in-memory record's list of `obs` names, re-read from
    the config `refresh_described_spec` just rewrote, so the new column is
    offered without a reload.

    Returns what was dropped, by kind. Safe to call for a project that is not
    loaded (it then drops nothing but cache entries keyed on the name).
    """
    with load_lock:
        dropped = {"metadata_columns": 0, "description": False, "plugin_entries": 0,
                   "record": False}
        for key in [k for k in _metadata_column_cache if k[0] == datasource_name]:
            _metadata_column_cache.pop(key, None)
            dropped["metadata_columns"] += 1
        dropped["description"] = _description_cache.pop(datasource_name, None) is not None
        # `Dataset.cached` entries keyed on this project whose value is derived
        # from the annotation columns: Cell Explorer's variable descriptors.
        for key in [k for k in _gmm_cache
                    if isinstance(k, tuple) and len(k) == 2 and k[0] == datasource_name
                    and isinstance(k[1], tuple) and k[1][:1] == ("cell_explorer",)]:
            _gmm_cache.pop(key, None)
            dropped["plugin_entries"] += 1
        if is_loaded(datasource_name) and isinstance(config, dict) \
                and datasource_name in config:
            fresh = (Project.load_all().get(datasource_name) or {}).get("dataset") or {}
            held = (config[datasource_name] or {}).get("dataset")
            if isinstance(held, dict) and fresh:
                for key in _DESCRIBED_KEYS:
                    if key in fresh:
                        held[key] = fresh[key]
                dropped["record"] = True
        return dropped


def _read_metadata_column(datasource_name, column):
    project = _project(datasource_name)
    if not project.has_table:
        raise KeyError(column)
    adapter = get_adapter(project.dataset.type)(project.dataset)
    read = getattr(adapter, "read_obs_column", None)
    result = read(column) if read is not None else None
    if result is None:
        # Either the format has no second place to look (CSV), or it is an
        # adapter written before this method existed. Both mean the loaded
        # frame was the whole answer, and it did not have the column.
        raise KeyError(column)
    return result


def apply_range_mask(columns, gates, mode='and'):
    n = len(next(iter(columns.values()))) if columns else 0
    keep = np.ones(n, dtype=bool) if mode == 'and' else np.zeros(n, dtype=bool)
    for key, value in gates.items():
        if key not in columns:
            continue
        low, high = float(value[0]), float(value[1])
        match = (columns[key] > low) & (columns[key] <= high)
        if mode == 'and':
            keep &= match
        else:
            keep |= match
    return keep


def get_channel_cells(datasource_name, channels):
    global datasource

    _ensure_loaded(datasource_name)
    if not _has_cells(datasource_name):
        return []

    if not channels:
        return []

    gate_range = (0, 65536)
    columns = get_filter_columns(datasource_name, channels)
    keep = apply_range_mask(columns, {c: gate_range for c in channels}, mode='and')
    ids = datasource['id'].to_numpy()[keep].tolist()
    return [{'id': v} for v in ids]


def get_phenotype_description(datasource):
    try:
        data = ''
        csvPath = _project(datasource).dataset.celltype_data
        if Path(csvPath).is_file():
        #old os.path usage: if os.path.isfile(csvPath):
            data = pl.read_csv(csvPath)
            data = data.to_numpy().tolist()
            # data = data.to_json(orient='records', lines=True)
        return data;
    except (KeyError, IndexError):
        return ''
    except TypeError:
        return ''


def get_phenotype_column_name(datasource):
    return _project(datasource).roles.celltype or ''


def _all_cells_from_frame(frame, start_keys, data_type, read_missing=None):
    """Whole columns as one flat numpy array, in the wire dtype.

    Pure over the frame for the same reason `_describe_frame` is -- a node
    computes this over its own loaded copy, and a node has several.
    """
    if read_missing is not None and any(k not in frame.columns
                                        for k in start_keys):
        columns = _filter_columns_from_frame(frame, start_keys, read_missing)
        query = np.column_stack([columns[k] for k in start_keys]).flatten()
    else:
        query = frame.select(start_keys).to_numpy().flatten()
    if np.issubdtype(data_type, int):
        return query.astype(np.uint32)
    return query.astype(np.float32)


def get_all_cells(datasource_name, start_keys, data_type=float, t=None):
    global datasource
    global source

    # Load if not loaded
    _ensure_loaded(datasource_name)
    if not _has_cells(datasource_name):
        return np.array([], dtype=np.uint32 if np.issubdtype(data_type, int) else np.float32)

    remote = _remote_table()
    if remote is not None:
        # The node takes no frame, but the compact copy here holds the `t`
        # column in the node's row order, so the same mask applies to its rows.
        values = remote.all_cells(start_keys, data_type)
    else:
        values = _all_cells_from_frame(datasource, start_keys, data_type,
                                       _feature_reader())
    keep = _frame_rows(datasource_name, t)
    if keep is not None and keep.size * len(start_keys) == values.size:
        # One frame's rows of a time series' table, in table order: the ids
        # in them are unique, which is what the viewer's id-keyed tables need.
        values = values.reshape(-1, len(start_keys))[keep].reshape(-1)
    return values


def get_centroid_manifest(datasource_name):
    global config
    if config is None or datasource_name not in config:
        load_config(datasource_name)
    return centroid_tiles.get_manifest(config, datasource_name, build=True)


def get_centroid_tiles(datasource_name, level, tiles, gates=None, max_points=None):
    global config
    if config is None or datasource_name not in config:
        load_config(datasource_name)
    return centroid_tiles.get_tiles(config, datasource_name, level, tiles, gates or {}, max_points)


#: Who set a saved channel row's window (`list_meta`'s `source`): the user's
#: hand or an explicit Auto click, the viewer's own auto-levelling, a gating
#: calibration, or a default the project was seeded with. A row without one
#: was saved before rows said, and counts as the user's.
CHANNEL_ROW_SOURCES = ("user", "auto", "gating", "default")


def _row_meta(meta):
    """The optional per-row fields of a saved channel row, validated: `source`
    (CHANNEL_ROW_SOURCES), `curve` (linear or asinh), `cofactor` (raw units,
    asinh only), `display_rev` (the gating calibration it came from) and
    `position` (the row's place in the sidebar, so a reorder survives)."""
    out = {}
    if not isinstance(meta, dict):
        return out
    if meta.get("source") in CHANNEL_ROW_SOURCES:
        out["source"] = meta["source"]
    curve = meta.get("curve")
    try:
        cofactor = float(meta.get("cofactor"))
    except (TypeError, ValueError):
        cofactor = None
    if curve == "asinh" and cofactor is not None and cofactor > 0 and cofactor == cofactor:
        out["curve"], out["cofactor"] = "asinh", cofactor
    elif curve == "linear":
        out["curve"] = "linear"
    if isinstance(meta.get("display_rev"), str):
        out["display_rev"] = meta["display_rev"][:64]
    position = meta.get("position")
    if isinstance(position, int) and not isinstance(position, bool) and 0 <= position < 1000:
        out["position"] = position
    return out


def save_channel_list(datasource_name, map_channels, active_channels, list_colors, list_ranges,
                      list_channels, list_meta=None):
    """Write a project's channel list. `list_meta` {channel name: {source,
    curve, cofactor, display_rev}} adds those fields to the rows it names
    (`_row_meta`); rows it does not name have none."""
    global datasource
    global source
    global ball_tree

    # Load if not loaded
    ensure_loaded(datasource_name)
    rows = []
    for channel in map_channels:
        channel_name = map_channels[channel]
        rows.append([channel_name, list_channels[channel_name][0], list_channels[channel_name][1], 255, 255, 255, 1, False])
    csv = pl.DataFrame(rows, schema=['channel', 'start', 'end', 'r', 'g', 'b', 'opacity', 'channel_active'], orient='row')

    schema = csv.schema
    for channel in list_colors:
        is_channel = pl.col('channel') == map_channels[channel]
        color = list_colors[channel]['color']
        csv = csv.with_columns([
            pl.when(is_channel).then(pl.lit(color['r']).cast(schema['r'])).otherwise(pl.col('r')).alias('r'),
            pl.when(is_channel).then(pl.lit(color['g']).cast(schema['g'])).otherwise(pl.col('g')).alias('g'),
            pl.when(is_channel).then(pl.lit(color['b']).cast(schema['b'])).otherwise(pl.col('b')).alias('b'),
            pl.when(is_channel).then(pl.lit(color['opacity']).cast(schema['opacity'])).otherwise(pl.col('opacity')).alias('opacity'),
        ])
    for channel in active_channels:
        is_channel = pl.col('channel') == map_channels[channel]
        csv = csv.with_columns(
            pl.when(is_channel).then(pl.lit(True)).otherwise(pl.col('channel_active')).alias('channel_active')
        )

    temp = csv.to_dicts()
    for row in temp:
        row.update(_row_meta((list_meta or {}).get(row['channel'])))
    f = pickle.dumps(temp, protocol=4)
    database_model.save_list(database_model.ChannelList, datasource=datasource_name, cells=f)




def get_saved_channel_list(datasource_name):
    channel_list = database_model.get(database_model.ChannelList, datasource=datasource_name)
    if channel_list is None:
        return None
    return safe_pickle.loads(channel_list.cells)


def rename_saved_channels(datasource_name, renames):
    """Point the project's saved channel list at the new names.

    The other half of plexora.datasource.rename_channels, and the half that is
    easy to forget: the saved list holds channel NAMES, and it is what the
    sidebar restores its channel slots from on every page load. Renaming the
    image's channels without it left the next load rebuilding a slot for a
    channel that no longer exists -- it reads as an extra marker that matches
    nothing, and the stats request that slot then makes is exactly the one that
    used to come back as a StopIteration out of get_image_channel_stats.

    @param renames every OLD spelling -> the new name. Short name and fullname
                   both, since a project registered before a rename can have
                   the two differ; a row naming a channel that was not renamed
                   is left alone.
    @returns whether anything was written.
    """
    saved = get_saved_channel_list(datasource_name)
    if not saved:
        return False
    changed = False
    for row in saved:
        renamed = renames.get(row.get('channel'))
        if renamed is not None and renamed != row.get('channel'):
            row['channel'] = renamed
            changed = True
    if not changed:
        return False
    database_model.save_list(database_model.ChannelList, datasource=datasource_name,
                             cells=pickle.dumps(saved, protocol=4))
    from plexora import decisions

    decisions.rename(datasource_name, renames, ("contrast",))
    return True


def _describe_column(values):
    """Stats plus a 50-bin histogram for one column's values.

    One `values` array in, one dict out, and nothing of the column survives the
    return -- which is the whole point. This used to be two passes over the
    WHOLE table: `df.select(cs.numeric()).cast(pl.Float64).to_numpy()` built a
    single dense N x C float64 array (1.9 GB at 6M cells x 40 markers, and
    `np.nanpercentile` partitions a copy of it on top), and then a second
    per-column pass computed the histograms. Peak is now N x 1 instead of
    N x C, which is what lets a table larger than memory be described at all.

    The finite mask is taken once and reused by both halves. `nan`-aware
    reductions would each re-scan for nulls, and the histogram needs the
    filtered array anyway -- so filtering up front is both cheaper and the only
    way the two halves are guaranteed to describe the same rows.
    """
    values = np.asarray(values)
    # One filter, reused by both halves. The `np.nan*` family looks like the
    # obvious tool and is the wrong one: each call re-scans for nulls AND
    # allocates a copy of the column, so six of them cost six copies -- measured
    # at +461 MB for a single 183 MB column. Filtering once costs one.
    #
    # `isfinite` rather than `~isnan` is a deliberate change: the old
    # whole-table `np.nanmin`/`np.nanpercentile` ignored NaN but PROPAGATED
    # +/-inf, so one infinite value made `std`/`max` infinite and collapsed the
    # 50-bin histogram into a single bin. A column carrying an infinity is
    # pathological data, and a usable summary of the finite rest beats a
    # summary that is all infinities.
    finite = values[np.isfinite(values)]
    count = int(finite.size)
    if count == 0:
        # Every reduction below is undefined on an empty array and numpy says
        # so with a warning and a nan. A column that is entirely null is an
        # ordinary thing for a table to carry, so it gets zeros and an empty
        # histogram rather than a log full of RuntimeWarnings.
        return {'count': 0, 'mean': 0.0, 'std': 0.0, 'min': 0.0,
                '25%': 0.0, '50%': 0.0, '75%': 0.0, 'max': 0.0,
                'histogram': []}

    q25, q50, q75 = np.percentile(finite, [25, 50, 75])
    hist, bin_edges = np.histogram(finite, bins=50, density=True)
    midpoints = (bin_edges[1:] + bin_edges[:-1]) / 2
    return {
        'count': count,
        # `dtype=np.float64` is not optional once the stored column is float32:
        # summing six million float32 values in a float32 accumulator loses
        # several significant digits. This is the one thing the old
        # whole-table `cast(pl.Float64)` was buying, bought back one column at
        # a time instead of for the entire table at once.
        'mean': float(np.mean(finite, dtype=np.float64)),
        # ddof=1 on a single finite value is a divide-by-zero; numpy returns
        # nan, which does not survive JSON. Matches what the old whole-table
        # `np.nanstd(..., ddof=1)` produced for such a column, minus the nan.
        'std': float(np.std(finite, dtype=np.float64, ddof=1)) if count > 1 else 0.0,
        'min': float(np.min(finite)),
        '25%': float(q25),
        '50%': float(q50),
        '75%': float(q75),
        'max': float(np.max(finite)),
        'histogram': [{'x': midpoints[i], 'y': hist[i]} for i in range(len(hist))],
    }


def _describe_frame(frame):
    """The `dd` payload for one table: per-column stats plus a 50-bin histogram.

    A pure function of the frame, deliberately. It is called with this module's
    `datasource` global on the primary and with a node's own loaded copy on a
    node -- and a node serves several tables at once, so nothing that computes
    a table's contents may reach for the single-loaded-datasource globals.
    Every frame computation shared with the node side has this shape.

    One column at a time, and never the whole frame at once: `frame` is
    memory-mapped, so pulling a column touches only that column's pages and
    they are droppable again the moment a worker moves on.

    A few columns at a time, on threads: the percentile partition and the
    histogram release the GIL, and this is on the path the viewer waits on
    before its channel list and every tool can start -- 4.8 s serially for
    70 columns of 3M cells, 1.4 s on a handful of threads, with the same
    answers. Peak memory is one filtered column per worker, so the workers
    are few (`_DESCRIBE_WORKERS`).
    """
    # Read off the schema rather than `frame.select(cs.numeric())`: the names
    # are all this needs, and asking the schema cannot touch a single page.
    numeric = [name for name, dtype in frame.schema.items() if dtype.is_numeric()]
    if len(numeric) < 4 or frame.height < 50_000:
        return {column: _describe_column(frame[column].to_numpy()) for column in numeric}
    with _work.executor(_DESCRIBE_WORKERS, thread_name_prefix="describe") as pool:
        described = pool.map(lambda column: _describe_column(frame[column].to_numpy()),
                             numeric)
        return dict(zip(numeric, described))


#: How many columns `_describe_frame` describes at once. Bounded, not the core
#: count: each worker holds one filtered copy of its column.
_DESCRIBE_WORKERS = max(1, min(8, (os.cpu_count() or 2) // 2))


def get_datasource_description(datasource_name, wait=True):
    """The `dd` payload: per-column stats and histograms of the cell table.

    `wait=False` is the viewer's boot: while the table is still loading behind
    the viewer it answers None -- the route sends an image-only project's
    nothing, and says why -- rather than holding the channel list and every
    tool until the cells are read. The page asks again when the table lands
    (views/loadProgress.js -> refreshDataset).
    """
    global datasource
    global source
    global ball_tree
    global config

    if not wait:
        ensure_loaded(datasource_name)
        if table_pending(datasource_name):
            return None

    # Load if not loaded
    _ensure_loaded(datasource_name)

    if datasource_name in _description_cache:
        return _description_cache[datasource_name]

    state = _table_state()
    if not _project(datasource_name).has_table:
        with load_lock:
            if _still_current(state):
                _description_cache[datasource_name] = {}
        return {}
    if not _has_cells(datasource_name):
        # A table that did not load -- a file that moved, a read that failed
        # behind the viewer. Not cached: the next load may well read it.
        return {}

    remote = _remote_table()
    if remote is not None:
        description = remote.describe()
    elif _feature_reader() is not None:
        # A wide table: the frame is ids and coordinates, and the genes are
        # described from what the adapter can say without reading them.
        description = _providers.table.describe()
    else:
        description = _describe_frame(datasource)

    with load_lock:
        if _still_current(state):
            _description_cache[datasource_name] = description
    return description


def get_consistency_report(datasource_name):
    """Whether this project's table, mask and image describe the same sample.

    The findings are computed by `models/consistency.py`, which is pure; this
    is the half that gathers what it reads -- the project record, the per-column
    summary, and the mask's own pixel dimensions, the one input that costs a
    file open.

    Cached beside the description it is derived from, and dropped by the same
    reload: none of its three inputs can change without the data being loaded
    again, and it is asked for every time a panel that shows it is opened.
    """
    _ensure_loaded(datasource_name)
    if datasource_name in _consistency_cache:
        return _consistency_cache[datasource_name]

    project = _project(datasource_name)
    mask_size = None
    # Not for a mask on a data node: there is no file at any path here, and
    # "cannot say" must not be reported as "they differ".
    if project.segmentation.available and "segmentation" not in project.resources:
        mask_size = segmentation_pyramid.plane_size(project.segmentation.derived)
    rows, unplaced = _unplaced_cells(project)
    report = consistency.report(
        project, get_datasource_description(datasource_name), mask_size,
        unplaced=unplaced, rows=rows)
    report = _with_table_fixes(project, report)
    _consistency_cache[datasource_name] = report
    return report


def _with_table_fixes(project, findings):
    """`findings`, with the ones a table correction can answer marked so
    (`fix: "table"`, or `fix_blocked` saying why it cannot be offered here),
    and a note of the correction in force, if there is one, with its undo.

    Kept out of consistency.py, which is pure: whether a fix can be offered
    depends on the machine that holds the table, and asking it is a request.
    """
    from plexora.server.models import table_correction

    blocked = None
    out = []
    for finding in findings:
        entry = dict(finding)
        if entry.get("code") in table_correction.FIXABLE and (
                entry["code"] != "cells_outside_image" or project.segmentation.available):
            if blocked is None:
                blocked = table_correction_blocked(project) or ""
            if blocked:
                entry["fix_blocked"] = blocked
            else:
                entry["fix"] = "table"
        out.append(entry)
    correction = project.dataset.correction if project.dataset else None
    if table_correction.is_active(correction):
        out.append(table_correction.applied_finding(correction))
    return out


def table_correction_blocked(project):
    """None when this project's table can be read with a correction, else the
    sentence saying why not.

    A local table always can. A node's can only when the node applies it as it
    reads (operations.TABLE_CORRECTION): one from before corrections would
    ignore the record and serve the file's values, which is worse than no
    button. Asked of the node itself rather than of the capabilities recorded
    when the table was attached, so updating the node is enough.
    """
    if not project.has_table:
        return "This project has no table to correct."
    binding = project.resource("table")
    if binding is None:
        return None
    from plexora.server.providers import http
    from plexora.server.providers.node import node_for
    from plexora.server.providers.operations import TABLE_CORRECTION

    try:
        capabilities = (http.hello(node_for(binding), timeout=10.0) or {}).get(
            "capabilities") or []
    except Exception:
        return f"Data node {binding.node!r} could not be reached to apply a fix."
    if TABLE_CORRECTION in capabilities:
        return None
    return (f"Update Plexora on data node {binding.node!r} to fix this here: "
            "the node reads this table, and its version cannot apply a correction.")


def propose_table_fix(datasource_name):
    """The correction that puts this project's cells on its mask and image.

    `{"correction": dict | None, "message": str}` -- table_correction.propose
    run against the table as loaded, the mask as served (here, or read over the
    wire from its node) and the image's stated pixel size and z step. Nothing
    is changed: the caller records the correction and reloads.
    """
    from plexora.server.models import table_correction
    from plexora.server.utils.pixel_scale import to_microns

    _ensure_loaded(datasource_name)
    project = _project(datasource_name)
    blocked = table_correction_blocked(project)
    if blocked:
        return {"correction": None, "message": blocked}
    if datasource is None:
        return {"correction": None, "message": "The table is not loaded."}
    meta = get_ome_metadata(datasource_name) or {}
    image = project.image
    read_window, workers = table_correction.mask_window_reader(project, _providers)
    reasons = [entry["code"] for entry in get_consistency_report(datasource_name)
               if entry.get("fix")]
    return table_correction.propose(
        datasource, project.roles, width=int(image.width or 0), height=int(image.height or 0),
        depth=image.depth,
        pixel_size=to_microns(meta.get("physical_size_x"), meta.get("physical_size_x_unit")),
        z_step=to_microns(meta.get("physical_size_z"), meta.get("physical_size_z_unit")),
        read_window=read_window, current=project.dataset.correction, reasons=reasons,
        workers=workers)


def _unplaced_cells(project):
    """(rows, how many of them have a non-finite x or y) for the loaded table.

    (0, 0) when there is nothing to count. Read off the loaded frame, which is
    the compact (id, x, y) copy for a table on a node -- the same rows.
    """
    x, y = project.roles.x, project.roles.y
    if datasource is None or not (x and y) or not {x, y} <= set(datasource.columns):
        return 0, 0
    points = datasource.select([x, y]).to_numpy().astype(np.float64, copy=False)
    return int(points.shape[0]), int((~np.isfinite(points).all(axis=1)).sum())


def gmm_cached(channel_name, datasource_name) -> bool:
    """Whether the plain fit of `channel_name` is in hand (answered at once)."""
    return _gmm_cache.get((datasource_name, channel_name)) is not None


def get_channel_gmm(channel_name, datasource_name, view="", *, patient=False, provisional=False):
    """The contrast mixture fit for one channel.

    `view` names a view of a volume; only a slab projection has a fit of its
    own (see `_slab_view`), cached beside the channel's under its stats key.
    Every other request -- a planar image, a plane, a section, no view -- is
    the unchanged path with the unchanged cache key.

    `patient` (the route's call): on the website, a window the page is still
    scanning raises `providers.browser.WindowPending` before the lock below
    is taken, and the request is asked again later (`_page_window_or_retry`).
    """
    ensure_loaded(datasource_name)
    slab = _slab_view(datasource_name, view)
    cache_key = ((datasource_name, channel_name) if slab is None
                 else (datasource_name, channel_name, slab.stats_key()))
    cached = _gmm_cache.get(cache_key)
    if cached is not None:
        return cached
    if patient and slab is None and not _work.threaded():
        from plexora.server.providers import browser as page

        try:
            _page_window_or_retry(channel_name, datasource_name, 0 if provisional else None)
        except page.WindowPending:
            # As get_image_channel_stats': the fit, now, with the window
            # still provisional (`_provisional_gmm`).
            if not provisional:
                raise
            return _provisional_gmm(channel_name, datasource_name)
        cached = _gmm_cache.get(cache_key)
        if cached is not None:
            return cached
    if provisional and slab is None and _window_behind(channel_name, datasource_name):
        return _provisional_gmm(channel_name, datasource_name)
    if (provisional and slab is None and _remote_image() is None
            and volume_source is not None and not volume_source.volume.is_planar):
        # A volume's fit answers at once, as its statistics do: with the
        # provisional window while the exact one is made behind
        # (`volume_window_state`). Made here, the exact window was a scan of
        # the stack inside this request -- on the website, a 91-plane stack
        # read over the web held its one Python thread for minutes, every
        # tile queued behind it until the tab gave up.
        window, exact = volume_window_state(channel_name, datasource_name)
        if not exact:
            return _provisional_gmm(channel_name, datasource_name, window)
    # Single-flight. encode_tile() calls this for every default-quality tile,
    # and a cold entry costs ~0.7 s: a GaussianMixture(3) fit plus a .max()
    # over the entire full-resolution channel plane (~218 MB, see the comment
    # on qmax below for why a downsampled source is not valid here). Without
    # this lock, the burst of concurrent tile requests that opening a project
    # produces would each redo that same work for the same channel.
    with _gmm_compute_lock(cache_key):
        cached = _gmm_cache.get(cache_key)
        if cached is not None:
            return cached
        remote = _remote_image()
        if remote is not None:
            # Fitted on the node, over pixels that never leave it. Cached here
            # anyway: the packet is a few hundred floats and the single-flight
            # lock above is worth just as much against a network call as
            # against a local one -- more, since a burst of tile requests would
            # otherwise open a burst of connections for the same answer.
            packet_gmm = (remote.gmm(channel_name) if slab is None
                          else remote.gmm(channel_name, view=slab.token()))
            if slab is None and "window_exact" not in packet_gmm and not _node_window_exact(
                    remote, channel_name, datasource_name, packet_gmm):
                # As `_provisional_gmm`'s: not kept, and said, so the viewer
                # moves the fit to the exact window when it lands.
                return {**packet_gmm, "window_exact": False}
            _gmm_cache[cache_key] = packet_gmm
            return packet_gmm
        return _compute_channel_gmm(channel_name, datasource_name, cache_key, slab)


def _node_window_exact(remote, channel_name, datasource_name, packet):
    """Whether a node's planar stats packet or fit was made with the channel's
    exact window, not the provisional one the node answers with while it
    scans (its planar /stats and /gmm do not say which; /quantization does).
    Neither may be kept for the load past the scan: the viewer converts saved
    raw ranges with its qmin/qmax. A volume's packets say for themselves, and
    a node too old to say is exact."""
    if remote.volume() is not None:
        return True
    made_with = ((float(packet["qmin"]), float(packet["qmax"]))
                 if packet.get("qmin") is not None and packet.get("qmax") is not None else None)
    key = ('qwindow', datasource_name, channel_name)
    known = _gmm_cache.get(key)
    if known is not None and made_with == (float(known[0]), float(known[1])):
        return True
    window, exact = remote.quantization_window_state(channel_name)
    if exact:
        _gmm_cache[key] = window
    return exact and (made_with is None or made_with == window)


def _slab_view(datasource_name, view):
    """The slab projection `view` names, or None when the request is answered
    exactly as it was before views existed.

    Only a slab has display statistics of its own (`ViewSpec.stats_key`):
    every plane of a volume shares one contrast default per channel, and a
    section borrows the planes'. So an empty token, a plane, a section, and
    every request for a planar image fall through to the unchanged path --
    same cache keys, same payload. A token that does not parse, names planes
    the image does not have, or names a view of a single-plane image raises
    BadView, which the routes answer with a 400.
    """
    if not view:
        return None
    from plexora.server.models import views
    from plexora.server.volume.viewspec import BadView

    spec = views.resolve(datasource_name, view)
    if spec is None or spec.kind != "slab":
        return None
    if not spec.served:
        raise BadView("a sum projection is exported, not displayed, so it has no "
                      "display statistics")
    return spec


def _view_overview(datasource_name, spec):
    """The mean-pooled overview of a slab projection -- `zarray` for a view.

    The same heuristic `zarray` is built with (`providers.local.
    volume_overview`), over the projection's own pyramid, so a slab's
    histogram and mixture fit are of the picture the slab shows rather than of
    the default plane. Cached per (datasource, stats key), single-flight like
    the fits that read it: a cold overview reads the slab's planes at the
    coarsest level of at least 200 px.
    """
    from plexora.server.models import views
    from plexora.server.providers.local import volume_overview

    key = (datasource_name, spec.stats_key())
    cached = _view_overview_cache.get(key)
    if cached is not None:
        return cached
    with _gmm_compute_lock(("overview",) + key):
        cached = _view_overview_cache.get(key)
        if cached is not None:
            return cached
        overview = volume_overview(views.plane_pyramid_for(datasource_name, spec.token()))
        _view_overview_cache[key] = overview
        while len(_view_overview_cache) > _overview_cache_max():
            _view_overview_cache.popitem(last=False)
        return overview


# Quantization windows survive a restart, unlike everything else in
# _gmm_cache. Keyed per datasource as (fingerprint, {channel: (qmin, qmax)}),
# memoized here so reading one channel's window is not one sqlite open per
# channel. Cleared alongside _gmm_cache when a datasource actually reloads.
_quantization_store_cache = {}
_quantization_store_lock = threading.Lock()


def _image_fingerprint(datasource_name):
    """Identity of the image file a window was derived from, or None.

    Size and mtime rather than a content hash: the file is routinely gigabytes
    and often on a network filesystem, so hashing it would cost strictly more
    than the full-resolution read this whole cache exists to avoid. Any rewrite
    that could change a channel's maximum changes at least one of the two.

    None means "cannot be established", and every caller treats that as a cache
    miss rather than as a match -- serving a stale ceiling would saturate a
    channel to a solid colour, which is far worse than re-reading it.
    """
    entry = (config or {}).get(datasource_name) or {}
    channel_file = entry.get('channelFile')
    if not channel_file:
        return None
    if providers.is_remote_locator(channel_file):
        # The metadata document's ETag or Last-Modified: the only change signal
        # a web host offers, and the one it sends for free.
        from plexora.server.utils import remote_store

        return remote_store.fingerprint_key(channel_file)
    try:
        stat = os.stat(channel_file)
    except OSError:
        return None
    # Another image of a file holding several is another image: a project
    # re-registered on scene 3 of the CZI it read scene 1 of has new windows.
    index = entry.get('imageIndex')
    image = f":image{int(index)}" if isinstance(index, int) and index > 0 else ""
    return f"{stat.st_size}:{stat.st_mtime_ns}{image}"


def _quantization_windows(datasource_name):
    """Every persisted window for this datasource, or {} if none are usable.

    Best-effort throughout: a missing table, an unreadable row or a blob written
    by a future version all read as "nothing cached", because the only cost of
    being wrong here is recomputing something.
    """
    fingerprint = _image_fingerprint(datasource_name)
    if fingerprint is None:
        return {}
    with _quantization_store_lock:
        cached = _quantization_store_cache.get(datasource_name)
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
    try:
        row = database_model.get(database_model.ChannelQuantization,
                                 datasource=datasource_name)
        stored = json.loads(row.cells) if row is not None else {}
    except Exception:
        stored = {}
    # A fingerprint mismatch is the image having changed under a cache written
    # for the previous one; drop the lot rather than trying to tell which
    # channels are still valid.
    windows = {}
    if isinstance(stored, dict) and stored.get('fingerprint') == fingerprint:
        for name, pair in (stored.get('windows') or {}).items():
            try:
                windows[name] = (float(pair[0]), float(pair[1]))
            except (TypeError, ValueError, IndexError):
                continue
    with _quantization_store_lock:
        _quantization_store_cache[datasource_name] = (fingerprint, windows)
    return windows


def _remember_quantization_window(datasource_name, channel_name, window):
    """Add one channel's window to the persisted set.

    Read-modify-write under a lock, because several channels can finish their
    reads at once and a last-writer-wins race would silently drop every window
    but one -- turning a cache that fills up over one session into one that
    never holds more than a single channel.

    JSON rather than the pickle the channel list uses: this is a handful of
    floats, and a format that cannot execute anything is the better default for
    new data even in a file the user owns.
    """
    fingerprint = _image_fingerprint(datasource_name)
    if fingerprint is None:
        return
    with _quantization_store_lock:
        cached = _quantization_store_cache.get(datasource_name)
        windows = dict(cached[1]) if cached is not None and cached[0] == fingerprint else {}
        windows[channel_name] = (float(window[0]), float(window[1]))
        _quantization_store_cache[datasource_name] = (fingerprint, windows)
        payload = json.dumps({
            'fingerprint': fingerprint,
            'windows': {name: list(pair) for name, pair in windows.items()},
        }).encode('utf-8')
        try:
            database_model.save_list(database_model.ChannelQuantization,
                                     datasource=datasource_name, cells=payload)
        except Exception as exc:
            # Never fatal: the window is already in memory and correct, and a
            # project on a read-only or full filesystem must still open.
            _log.warning("Could not persist quantization window for %s/%s: %s",
                         datasource_name, channel_name, exc)


def rename_quantization_windows(datasource_name, renames):
    """Move the persisted windows to the channels' new names.

    The windows are keyed by channel NAME under the image file's fingerprint,
    and a rename rewrites only the project record, so the fingerprint still
    matches afterwards. A rename that moves a name to another plane (a panel
    list fixed after it was read in the wrong order) would otherwise quantize
    that plane with the ceiling measured for the plane that used to carry the
    name: a bright plane saturates, a dim one collapses to a few grey levels.

    @param renames every OLD spelling -> the new name, as rename_saved_channels.
                   Applied all at once, so a swap does not overwrite itself.
    """
    # This process's copies are keyed by name too.
    for key in [key for key in list(_gmm_cache)
                if isinstance(key, tuple) and key[:2] == ('qwindow', datasource_name)]:
        _gmm_cache.pop(key, None)
    fingerprint = _image_fingerprint(datasource_name)
    if fingerprint is None:
        return
    windows = _quantization_windows(datasource_name)
    with _quantization_store_lock:
        cached = _quantization_store_cache.get(datasource_name)
        if cached is not None and cached[0] == fingerprint:
            windows = cached[1]
        if not windows:
            return
        def channel_of(stored_name):
            # '<name>' or '<name>|volume': only that suffix is split off, so a
            # channel whose own name holds a '|' keeps it.
            if stored_name.endswith('|volume'):
                return stored_name[:-len('|volume')], '|volume'
            return stored_name, ''

        moved, kept = {}, {}
        for stored_name, pair in windows.items():
            name, suffix = channel_of(stored_name)
            if name in renames:
                moved[f"{renames[name]}{suffix}"] = pair
            else:
                kept[stored_name] = pair
        targets = set(renames.values())
        # A window kept under a name that is new to this image was measured for
        # some other plane; it must not stand in for the one renamed onto it.
        windows = {**{key: pair for key, pair in kept.items()
                      if channel_of(key)[0] not in targets}, **moved}
        _quantization_store_cache[datasource_name] = (fingerprint, windows)
        payload = json.dumps({
            'fingerprint': fingerprint,
            'windows': {name: list(pair) for name, pair in windows.items()},
        }).encode('utf-8')
        try:
            database_model.save_list(database_model.ChannelQuantization,
                                     datasource=datasource_name, cells=payload)
        except Exception as exc:
            _log.warning("Could not move quantization windows for %s: %s",
                         datasource_name, exc)



#: What an image that was never turned reads as.
VIEW_TRANSFORM_DEFAULT = {'degrees': 0, 'flipH': False, 'flipV': False}


def normalize_view_transform(value):
    """`{degrees, flipH, flipV}` with degrees in [0, 360), or ValueError.

    The one validator for both directions: the PUT route rejects what this
    rejects, and a stored row that no longer passes reads as the default
    instead of breaking the page that asked for it.
    """
    if not isinstance(value, dict):
        raise ValueError("expected an object with degrees, flipH and flipV")
    degrees = value.get('degrees', 0)
    if isinstance(degrees, bool) or not isinstance(degrees, (int, float)):
        raise ValueError("degrees has to be a number")
    degrees = float(degrees)
    if degrees != degrees or degrees in (float('inf'), float('-inf')):
        raise ValueError("degrees has to be a finite number")
    degrees = degrees % 360.0
    # A float modulo can land on 360 itself for a value a hair below zero.
    if degrees >= 360.0:
        degrees = 0.0
    if degrees == int(degrees):
        degrees = int(degrees)
    return {'degrees': degrees,
            'flipH': bool(value.get('flipH', False)),
            'flipV': bool(value.get('flipV', False))}


def get_view_transform(datasource_name):
    """The stored orientation for this image, or the default.

    Best-effort like the quantization cache: a missing table or an unreadable
    row reads as "never turned", because the cost of being wrong is one image
    shown upright.
    """
    try:
        row = database_model.get(database_model.ViewTransform, datasource=datasource_name)
        if row is None:
            return dict(VIEW_TRANSFORM_DEFAULT)
        return normalize_view_transform(json.loads(row.cells))
    except Exception:
        return dict(VIEW_TRANSFORM_DEFAULT)


def save_view_transform(datasource_name, value):
    """Validate and store; returns what was stored. ValueError if invalid."""
    stored = normalize_view_transform(value)
    database_model.save_list(database_model.ViewTransform, datasource=datasource_name,
                             cells=json.dumps(stored).encode('utf-8'))
    return stored


def _window_class(requested):
    """The window class a request resolves to: None for a planar image (its
    one per-channel window, unchanged), else `volume` or `std` -- see
    plexora/server/volume/windows.py."""
    if volume_source is None or volume_source.volume.is_planar:
        return None
    return requested if requested in ("volume", "std") else "volume"


def get_channel_quantization_window(channel_name, datasource_name, window_class=None):
    """(qmin, qmax) for the default (non-HD) WebP tile path.

    Deliberately separate from the GMM's vmin/vmax (the display/contrast-slider
    default) AND from get_channel_gmm() itself: encode_tile() needs only this
    window, while the surrounding GaussianMixture fit costs ~1 s per channel.
    Folding the two together made every first tile of a channel block on that
    fit -- with 7+ channels active that was several seconds of stall on the
    first pan after opening a project. The max below is ~8 ms by comparison.

    Straight linear (data/max)*255: no clipping anywhere, ever, at the cost of
    coarser uint8 steps through the bulk of the image whenever a channel has a
    single much-brighter-than-typical peak (verified against real slide data --
    see webp_compare_report.pdf for the tradeoff vs a percentile window).

    The `zarray` sample is NOT a valid source for this ceiling, even though
    it's already loaded: it's mean-pooled down from full resolution (a pyramid
    level plus an additional block_reduce, ~1000x area averaging in a typical
    whole-slide image here). Mean-pooling dilutes real single/few-pixel peaks
    far below what the full-resolution tiles served by encode_tile() contain --
    using it as a max-based ceiling under-clips real data. Verified live: it
    caused whole channels to saturate to a single solid color, since most
    full-res pixels legitimately exceeded that artificially low ceiling. The
    true max requires reading full-resolution data at least once.
    """
    ensure_loaded(datasource_name)
    window_class = _window_class(window_class)
    if window_class == "std":
        from plexora.server.volume.windows import std_window

        return std_window(get_channel_quantization_window(
            channel_name, datasource_name, "volume"))
    if window_class is not None:
        return _volume_quantization_window(channel_name, datasource_name)
    cache_key = ('qwindow', datasource_name, channel_name)
    cached = _gmm_cache.get(cache_key)
    if cached is not None:
        return cached
    with _gmm_compute_lock(cache_key):
        cached = _gmm_cache.get(cache_key)
        if cached is not None:
            return cached
        # Consulted inside the compute lock, not before it: the point is that
        # exactly one thread does the expensive thing, and a hit here is the
        # cheap path that makes a restart free. Persisted per project and keyed
        # on the image file's fingerprint -- see _quantization_windows.
        stored = _quantization_windows(datasource_name).get(channel_name)
        if stored is not None:
            _gmm_cache[cache_key] = stored
            return stored
        remote = _remote_image()
        if remote is not None:
            # The full-resolution read this needs is the one thing that must
            # not cross a network: the whole point of the window is that it
            # comes from every pixel of the channel plane. Kept only once the
            # node has scanned for it, not its provisional guess meanwhile.
            window, exact = remote.quantization_window_state(channel_name)
            if exact:
                _gmm_cache[cache_key] = window
            return window
        idx = real_channel_index(channel_name, datasource_name)
        estimate = getattr(_providers.image, "quantization_window", None)
        if estimate is not None:
            # A remote image: a sampled ceiling rather than a read of every
            # level-0 pixel over the network (see providers/remote.py).
            window = estimate(idx, channels)
        else:
            from plexora.server.providers import browser as page

            # On the website the page's workers read a picked file's plane.
            window = (page.page_window(_providers.image, channels, idx)
                      or quantization_window_of(channels, idx))
        _gmm_cache[cache_key] = window
        _remember_quantization_window(datasource_name, channel_name, window)
        return window


def _volume_quantization_window(channel_name, datasource_name):
    """`get_channel_quantization_window` for a volume: one window per channel
    over every plane and frame, persisted as `"<channel>|volume"` beside the
    planar windows under the same image fingerprint."""
    from plexora.server.volume.windows import volume_window

    cache_key = ('qwindow', datasource_name, channel_name, 'volume')
    cached = _gmm_cache.get(cache_key)
    if cached is not None:
        return cached
    with _gmm_compute_lock(cache_key):
        cached = _gmm_cache.get(cache_key)
        if cached is not None:
            return cached
        stored_name = f"{channel_name}|volume"
        stored = _quantization_windows(datasource_name).get(stored_name)
        if stored is not None:
            _gmm_cache[cache_key] = stored
            return stored
        remote = _remote_image()
        if remote is not None:
            # A volume on a data node: every plane is read over there, for the
            # same reason the planar window is -- and the node answers with
            # the identical function, so its tiles and this window agree.
            window = remote.quantization_window(channel_name, window_class="volume")
            _gmm_cache[cache_key] = window
            return window
        idx = real_channel_index(channel_name, datasource_name)
        # On the website a stack read over the web is sampled rather than
        # scanned (providers/remote.py `volume_window`): nothing else runs
        # while a scan reads, and a large stack's is gigabytes a channel.
        # The desktop scans it on a thread of its own, behind a provisional
        # window.
        sampled = None if _work.threaded() else getattr(_providers.image, "volume_window", None)
        if sampled is not None:
            window, _how = sampled(volume_source, idx, gate=_WINDOW_SCAN_GATE)
        else:
            window, _how = volume_window(volume_source, idx, gate=_WINDOW_SCAN_GATE)
        _gmm_cache[cache_key] = window
        _remember_quantization_window(datasource_name, stored_name, window)
        return window


# -- provisional windows (server/volume/windows.py) --------------------------

#: Exact volume windows are computed inline, as they always were, under pytest
#: (whose fixtures read a window right after registering) and with
#: PLEXORA_WINDOW_SCAN=inline; otherwise the viewer gets a provisional window at
#: once and the exact one is computed in the background.
_WINDOW_SCANS_INLINE = ("pytest" in sys.modules
                        or os.environ.get("PLEXORA_WINDOW_SCAN", "") == "inline")

#: (scope, channel) -> provisional window, until the exact one lands.
_provisional_windows: dict = {}
_exact_window_queue: list = []
_exact_window_cv = threading.Condition()
_exact_window_seq = itertools.count()
_exact_window_worker = None


def volume_window_state(channel_name, datasource_name):
    """`((qmin, qmax), exact)` for a volume's channel, never waiting for a scan.

    The exact window (stored or computed) when there is one; otherwise the
    provisional one (windows.provisional_window), with the exact scan queued
    at the front of the background worker's line. Only the viewer's routes
    ask this -- the tile, level and window routes and the stats packet, every
    one of which says which window its answer was made with. Everything else
    keeps `get_channel_quantization_window`, which waits for the exact one.
    """
    ensure_loaded(datasource_name)
    cache_key = ('qwindow', datasource_name, channel_name, 'volume')
    cached = _gmm_cache.get(cache_key)
    if cached is not None:
        return cached, True
    stored = _quantization_windows(datasource_name).get(f"{channel_name}|volume")
    if stored is not None:
        _gmm_cache[cache_key] = stored
        return stored, True
    remote = _remote_image()
    if remote is not None and not _WINDOW_SCANS_INLINE:
        # A volume on a data node: the node answers at once the same way --
        # provisional while it scans -- and only an exact answer is kept.
        window, exact = remote.volume_window_state(channel_name)
        if exact:
            _gmm_cache[cache_key] = window
        return window, exact
    if _WINDOW_SCANS_INLINE or remote is not None or volume_source is None:
        return _volume_quantization_window(channel_name, datasource_name), True
    scope = (loaded_scope(datasource_name), channel_name)
    window = _provisional_windows.get(scope)
    if window is None:
        from plexora.server.volume.windows import provisional_window, stated_window

        index = real_channel_index(channel_name, datasource_name)
        # A file that states its range (an Imaris file's saved histogram) is
        # exact now: no provisional window, no scan queued behind it.
        stated = stated_window(volume_source, index, gate=_WINDOW_SCAN_GATE)
        if stated is not None:
            window = stated[0]
            _gmm_cache[cache_key] = window
            _remember_quantization_window(datasource_name, f"{channel_name}|volume", window)
            return window, True
        window, _how = provisional_window(volume_source, index)
        _provisional_windows[scope] = window
    queue_exact_window(channel_name, datasource_name, urgent=True)
    return window, False


def queue_exact_window(channel_name, datasource_name, urgent=False):
    """Compute this channel's exact volume window in the background, soon
    (`urgent`: next) -- once, and only while its project is still loaded."""
    global _exact_window_worker
    with _exact_window_cv:
        for entry in _exact_window_queue:
            if entry[2] == datasource_name and entry[3] == channel_name:
                if urgent and entry[0] > 0:
                    entry[0] = 0
                    heapq.heapify(_exact_window_queue)
                return
        heapq.heappush(_exact_window_queue,
                       [0 if urgent else 1, next(_exact_window_seq), datasource_name,
                        channel_name])
        if _exact_window_worker is None or not _exact_window_worker.is_alive():
            _exact_window_worker = _work.spawn(_exact_window_loop, background=True,
                                               name="plexora-exact-windows")
        _exact_window_cv.notify()


def _exact_window_loop():
    global _exact_window_worker
    while True:
        with _exact_window_cv:
            if not _exact_window_queue:
                # Without threads nothing can arrive while this waits: the
                # next channel queued starts the loop again.
                if _work.threaded():
                    _exact_window_cv.wait(timeout=30)
                if not _exact_window_queue:
                    return
            _, _, datasource_name, channel_name = heapq.heappop(_exact_window_queue)
        # Never load a project for it: the job is for the project on screen,
        # and a different one loaded since has its own queue.
        if not is_loaded(datasource_name):
            continue
        from plexora.server.volume import chunk_cache

        try:
            # Behind every tile anybody is waiting on (chunk_cache.background).
            with chunk_cache.background():
                _volume_quantization_window(channel_name, datasource_name)
        except Exception as exc:  # noqa: BLE001 -- the provisional window stands
            _log.warning("%s: the exact window of %s failed -- %s",
                         datasource_name, channel_name, exc)
        finally:
            _provisional_windows.pop((loaded_scope(datasource_name), channel_name), None)
        if not _work.threaded():
            # The website: one channel a task, the next once requests are
            # quiet again -- every channel in one task held its one Python
            # thread for seconds a channel with tiles waiting behind it.
            with _exact_window_cv:
                if _exact_window_queue:
                    _exact_window_worker = _work.spawn(_exact_window_loop, background=True,
                                                       name="plexora-exact-windows")
            return


#: How much of a plane one slab of the window scan materializes. The scan
#: below used to be `np.asarray(plane[index]).max()` -- the WHOLE plane in one
#: slice, which for a wide slide is gigabytes in one numpy call. On a data
#: node that was not merely memory: six channels arriving at once (a browser
#: opens that many tile connections) each materialized a plane in parallel,
#: and a process grinding through back-to-back multi-gigabyte reads answers
#: nothing else -- not even /health -- for as long as the pile lasts. Slabs
#: keep the peak memory flat and give every other thread a turn between reads.
_WINDOW_SCAN_SLAB_BYTES = 128 * 2**20

#: At most this many full-resolution window scans at once, process-wide. The
#: single-flight in the node's `_cached` already stops two readers scanning the
#: SAME channel; this is about six readers scanning six DIFFERENT channels of
#: one file on a network filesystem, which turns six sequential-read minutes
#: into one seek-bound quarter of an hour. Two rather than one so a fast local
#: disk still overlaps a little; the win is bounding it at all.
_WINDOW_SCAN_GATE = threading.BoundedSemaphore(2)


def _eight_bit_on_the_website(plane) -> bool:
    """Whether a plane's window is (0, 255) without reading it: 8-bit samples
    on the website. That window is every value they can hold, so a tile
    encoded through it is the samples as stored, clipped nowhere -- and
    finding the brightest pixel of a large slide would hold up the website's
    one Python thread for minutes (a 77578 x 48502 VSI: 150 s). The desktop
    reads it on a thread of its own and keeps the exact window."""
    if os.environ.get("PLEXORA_BACKEND") != "browser":
        return False
    try:
        return np.dtype(getattr(plane, "dtype", None)) == np.uint8
    except TypeError:
        return False


def quantization_window_of(channel_pyramid, index):
    """(qmin, qmax) read off a channel's full-resolution plane.

    Pure over the pyramid, so a node computes it for its own image the same way
    -- see `get_channel_quantization_window` above for why the ceiling cannot
    come from the downsampled overview.

    Every pixel is still read -- that is the point of the window -- but in
    bounded slabs, at most two scans at a time. See the two constants above
    for what each bound is protecting.
    """
    plane = (channel_pyramid if isinstance(channel_pyramid, zarr.Array)
             else _zarr_level(channel_pyramid, 0))
    if _eight_bit_on_the_website(plane):
        return (0.0, 255.0)
    if getattr(plane, "ndim", 0) != 3:
        # The unusual shapes keep the old one-shot behaviour: they are the
        # small cases, and guessing which axis to slab on would be worse.
        return (0.0, max(float(np.asarray(plane[index]).max()), 1.0))
    height, width = plane.shape[-2], plane.shape[-1]
    itemsize = max(1, getattr(getattr(plane, "dtype", None), "itemsize", 2))
    rows = max(1, _WINDOW_SCAN_SLAB_BYTES // max(1, width * itemsize))
    ceiling = 0.0
    with _WINDOW_SCAN_GATE:
        for start in range(0, height, rows):
            slab = np.asarray(plane[index, start:start + rows])
            if slab.size:
                ceiling = max(ceiling, float(slab.max()))
    return (0.0, max(ceiling, 1.0))


#: (datasource, load_generation, channel) -> a fit made with a provisional
#: window (`_provisional_gmm`), taken by `_compute_channel_gmm` once the exact
#: one is known: only the packet's window differs.
_provisional_fits: dict = {}


def _provisional_gmm(channel_name, datasource_name, window=None):
    """A channel's contrast fit while its exact window is still being made --
    a planar channel on the website while the page reads its full-resolution
    plane, or a volume's channel (`window`: its provisional window): the fit
    (`channel_gmm_of`) over the overview, which is all it is made of -- the
    window is only carried in the packet -- with `window_exact` False (a
    planar channel carries `_provisional_stats`' window). Not in `_gmm_cache`
    or the project's stored fits, which hold exact packets; kept for this
    load so the exact packet is not fitted again."""
    key = (datasource_name, load_generation, channel_name)
    made = _provisional_fits.get(key)
    if made is None:
        index = real_channel_index(channel_name, datasource_name)
        plane = _require_overview(datasource_name)[index]
        top = float(np.max(plane)) if getattr(plane, "size", 0) else 0.0
        made = {**channel_gmm_of(plane, 0.0, max(top, 1.0)), "window_exact": False}
        for old in [k for k in _provisional_fits if k[:2] != key[:2]]:
            _provisional_fits.pop(old, None)
        _provisional_fits[key] = made
    if window is not None:
        return {**made, "qmin": float(window[0]), "qmax": float(window[1])}
    return made


def _compute_channel_gmm(channel_name, datasource_name, cache_key, slab=None):
    global datasource
    global source
    global ball_tree
    global config

    image_channelIdx = real_channel_index(channel_name, datasource_name)
    if slab is None:
        qmin, qmax = get_channel_quantization_window(channel_name, datasource_name)
        overview = _require_overview(datasource_name)
    else:
        qmin, qmax = get_channel_quantization_window(channel_name, datasource_name,
                                                     slab.window_class())
        overview = _view_overview(datasource_name, slab)
    plane = overview[image_channelIdx]
    # The channel's own fit, stored beside the project by an earlier session
    # (a slab's is its view's, and stays in memory): a reopened project's
    # windows at once on the desktop and the website alike.
    key = _fit_key(image_channelIdx, plane, qmin, qmax) if slab is None else None
    packet_gmm = _stored_fit(datasource_name, channel_name, key) if key else None
    if packet_gmm is None and slab is None:
        # Fitted already while the window was provisional: the same fit.
        made = _provisional_fits.get((datasource_name, load_generation, channel_name))
        if made is not None:
            packet_gmm = {k: v for k, v in made.items() if k != "window_exact"}
            packet_gmm.update({"qmin": qmin, "qmax": qmax})
    if packet_gmm is None:
        packet_gmm = channel_gmm_of(plane, qmin, qmax)
        if key:
            _remember_fit(datasource_name, channel_name, key, packet_gmm)
    _gmm_cache[cache_key] = packet_gmm
    return packet_gmm


def gmm_log_window(image_data, mean1, std1, top):
    """The wand's window for the Log (asinh) curve, from its own mixture fit
    (log intensities): black just under the background component (its mean
    less two sds), the background's top (mean plus two sds) drawn dim and
    the signal's top (`top`, the linear wand's white) drawn bright with room
    above it -- the levels the gating calibration draws a marker at
    (`calibration.NOISE_LEVEL`, `TITRE_LEVEL`). {window: [black, white],
    cofactor} in raw units, or None when the fit has no room between them."""
    from plexora.agent.evidence.calibration import NOISE_LEVEL, TITRE_LEVEL
    from plexora.server.utils import display_curve

    black = max(float(np.exp(mean1 - 2 * std1)), float(image_data.min()), 0.0)
    noise = float(np.exp(mean1 + 2 * std1))
    top = float(top)
    if not (top > noise > black):
        return None
    curve, white_gap = display_curve.solve(noise - black, top - black, NOISE_LEVEL, TITRE_LEVEL)
    # Already bright enough at the background on a straight line: asinh with
    # a cofactor the size of the window is that line, gently bent.
    cofactor = curve["cofactor"] if curve else float(white_gap)
    return {"window": [black, black + float(white_gap)], "cofactor": float(cofactor)}


#: The mixture fit's k-means start (mixture_fit.py, `channel_gmm_of`).
_FIT_SEED = mixture_fit.FIT_SEED
#: Who makes a mixture fit other than this thread, for the call in hand
#: (`fits_elsewhere`): `fit(values, components)` -> the floats `mixture_fit`
#: makes, None to fit here after all, or `providers.browser.FitPending` to be
#: asked again later. Unset everywhere but the website's fit routes.
_FIT_ELSEWHERE = contextvars.ContextVar("plexora_fit_elsewhere", default=None)


@contextlib.contextmanager
def fits_elsewhere(fit):
    """Within this block, a mixture fit (`fitted`: a channel's contrast fit,
    the gating plugin's auto gate) is `fit`'s to make (`_FIT_ELSEWHERE`): the
    website's fit routes hand it to a helper Python (providers/browser.py
    `page_fit`), so the one Python thread there never spends seconds on a fit
    while a click waits behind it. `fit` None: made here, as everywhere."""
    token = _FIT_ELSEWHERE.set(fit)
    try:
        yield
    finally:
        _FIT_ELSEWHERE.reset(token)


def fitted(values, components=3):
    """`mixture_fit.fit_mixture(values, components)`, made elsewhere when this
    call may (`fits_elsewhere`) and it can be had there; `plexora.api.fit_mixture`
    for plugins."""
    elsewhere = _FIT_ELSEWHERE.get()
    if elsewhere is not None:
        params = elsewhere(values, components)
        if params is not None:
            return params
    return mixture_fit.fit_mixture(values, components)
#: What a stored fit (`_stored_fit`) was made by. Bumped whenever
#: `channel_gmm_of` or `gmm_log_window` would return something else for the
#: same plane and window, so a fit stored by an earlier version is a miss.
#: The overview itself is in the key as a digest, so how it is made
#: (`_require_overview`, a provider's level choice) needs no bump.
_FIT_VERSION = 1


def _fit_code():
    """The fitting code's identity: `_FIT_VERSION`, the seed, sklearn's
    version and the Log window's two levels."""
    import sklearn

    from plexora.agent.evidence.calibration import NOISE_LEVEL, TITRE_LEVEL

    return f"{_FIT_VERSION}:{_FIT_SEED}:{sklearn.__version__}:{NOISE_LEVEL}:{TITRE_LEVEL}"


def _fit_key(index, plane, qmin, qmax):
    """What a channel's fit is a pure function of: the overview plane (a
    digest of its bytes, shape and type), the window and the code. Equal keys,
    equal fits -- whatever changed the file, a setting or the overview's
    making."""
    import hashlib

    data = np.ascontiguousarray(plane)
    digest = hashlib.blake2b(data.view(np.uint8).reshape(-1), digest_size=16)
    digest.update(f"{data.dtype.str}{data.shape}".encode())
    return f"{_fit_code()}|{int(index)}|{float(qmin)!r}|{float(qmax)!r}|{digest.hexdigest()}"


_fit_store_lock = threading.Lock()


def _plain(value):
    """A fit packet as JSON writes it: numpy scalars as floats."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    return value


def _stored_fits(datasource_name):
    """{channel: {key, packet}} as stored beside the project, or {}. Best
    effort: an unreadable row reads as nothing stored."""
    try:
        row = database_model.get(database_model.ChannelFit, datasource=datasource_name)
        stored = json.loads(row.cells) if row is not None else {}
    except Exception:
        return {}
    fits = stored.get("fits") if isinstance(stored, dict) else None
    return fits if isinstance(fits, dict) else {}


def _stored_fit(datasource_name, channel_name, key):
    """The stored packet for `channel_name` made from exactly `key`, or None."""
    entry = _stored_fits(datasource_name).get(channel_name)
    if isinstance(entry, dict) and entry.get("key") == key and isinstance(entry.get("packet"), dict):
        return entry["packet"]
    return None


def _remember_fit(datasource_name, channel_name, key, packet):
    """Store one channel's fit beside the project, replacing the channel's
    previous one (one entry per channel: a changed key is a new fit, not a
    second one). Never fatal -- the fit is in memory either way."""
    with _fit_store_lock:
        fits = _stored_fits(datasource_name)
        fits[channel_name] = {"key": key, "packet": _plain(packet)}
        try:
            database_model.save_list(database_model.ChannelFit, datasource=datasource_name,
                                     cells=json.dumps({"fits": fits}).encode("utf-8"))
        except Exception as exc:
            _log.warning("Could not store the contrast fit of %s/%s: %s",
                         datasource_name, channel_name, exc)


def channel_gmm_of(image_data, qmin, qmax):
    """The GMM packet for one channel's overview plane.

    Pure over the array and the window, so a node fits its own image with the
    identical code. `image_data` is the mean-pooled overview -- the same domain
    the histogram below is plotted in -- while the window comes from
    full-resolution data; see `get_image_channel_stats` for why mixing those up
    saturates whole channels.
    """
    # Here rather than at module level (see the imports at the top).
    from scipy.stats import norm

    packet_gmm = {}

    nonzero = image_data[image_data > 0]
    if nonzero.size < 3:
        # Nothing to fit three components to (a blank cycle, a plane not
        # acquired): the window is the plane's whole range, no Log window, and
        # flat curves in the packet's usual shape -- where the fit raised, and
        # the channel's auto-level with it.
        flat = [{'x': (i + 0.5) / 50, 'y': 0.0} for i in range(50)]
        return {
            'vmin': 0.0,
            'vmax': float(np.rint(max(float(image_data.max()) if image_data.size else 0.0, 1.0))),
            'log_window': None,
            'qmin': qmin,
            'qmax': qmax,
            'image_gmm_1': flat,
            'image_gmm_2': list(flat),
            'image_gmm_3': list(flat),
        }
    # In float64 whatever the overview's type. A mean-pooled overview is
    # float64 already; one that is the image itself (a small image, a
    # z-stack's) is integer, and the log of uint16 is float32 -- in which the
    # fit stops where float32 can no longer see its tolerance, a point that
    # differs between builds: Pyodide's after 52 iterations at a window of
    # 267.6, CPython's after 72 at 267.2, so the website and the desktop
    # rounded one stack's DNA to 268 and 267. In float64 both take the same
    # 120 iterations to the same 266.39.
    img_log = np.log(nonzero.astype(np.float64, copy=False))
    # The fit itself (seeded: see mixture_fit.FIT_SEED) -- on the website
    # perhaps in a helper Python (`fits_elsewhere`), the same file there.
    means, covars, weights = mixture_fit.mixture_parts(fitted(img_log))

    i0, i1, i2 = np.argsort(means)
    mean1, mean2 = means[[i1, i2]]
    std1, std2 = covars[[i1, i2]] ** 0.5

    x = np.linspace(mean1, mean2, 50)
    y1 = norm(mean1, std1).pdf(x) * weights[i1]
    y2 = norm(mean2, std2).pdf(x) * weights[i2]

    lmax = mean2 + 2 * std2
    lmin = x[np.argmin(np.abs(y1 - y2))]
    if lmin >= mean2:
        lmin = mean2 - 2 * std2
    vmin = max(np.exp(lmin), image_data.min(), 0)
    vmax = min(np.exp(lmax), image_data.max())
    packet_gmm['vmin'] = np.rint(vmin)
    packet_gmm['vmax'] = np.rint(vmax)
    # The same fit for the Log curve (the viewer's "Log brightness").
    packet_gmm['log_window'] = gmm_log_window(image_data, mean1, std1, vmax)

    # Quantization window for the default (non-HD) WebP tile path. Computed by
    # get_channel_quantization_window() so the tile path can reach it without
    # paying for the GaussianMixture fit above; see that function for why the
    # ceiling has to come from full-resolution data.
    packet_gmm['qmin'] = qmin
    packet_gmm['qmax'] = qmax


    [hist, bin_edges] = np.histogram(img_log.flatten(), bins=50, density=True)
    midpoints = (bin_edges[1:] + bin_edges[:-1]) / 2

    pdf_gmm1 = weights[i0] * norm.pdf(midpoints, means[i0], np.sqrt(covars[i0]))
    pdf_gmm2 = weights[i1] * norm.pdf(midpoints, means[i1], np.sqrt(covars[i1]))
    pdf_gmm3 = weights[i2] * norm.pdf(midpoints, means[i2], np.sqrt(covars[i2]))

    dat_gmm1 = []
    dat_gmm2 = []
    dat_gmm3 = []
    for i in range(len(hist)):
        obj1 = {}
        obj1['x'] = midpoints[i]
        obj1['y'] = pdf_gmm1[i]
        dat_gmm1.append(obj1)

        obj2 = {}
        obj2['x'] = midpoints[i]
        obj2['y'] = pdf_gmm2[i]
        dat_gmm2.append(obj2)

        obj3 = {}
        obj3['x'] = midpoints[i]
        obj3['y'] = pdf_gmm3[i]
        dat_gmm3.append(obj3)

    packet_gmm['image_gmm_1'] = dat_gmm1
    packet_gmm['image_gmm_2'] = dat_gmm2
    packet_gmm['image_gmm_3'] = dat_gmm3

    return packet_gmm



# Percentiles of the log-intensity distribution used for vmin_hint/vmax_hint
# below. Chosen by measurement, not taste: swept 7 vmin x 5 vmax candidates
# against the real GMM auto-level for all 19 channels of the reference slide,
# scoring the error in the BYTE domain (what the shader actually applies, and
# where a big raw-unit error high up the range can be worth only a byte or
# two). p50/p99.5 won on worst case -- 15 byte-levels of combined error, mean
# 6.6. For comparison the [0, 255] default this replaces is ~234 off for a
# typical channel, which is why a newly enabled channel looks black today.
_HINT_PERCENTILES = (50.0, 99.5)


def get_image_channel_stats(channel_name, datasource_name, view="", *, patient=False,
                            provisional=False):
    """Per-channel image_min/image_max/image_histogram, split out of
    get_datasource_description so a page load only pays for the channels the
    user actually activates instead of every channel up front.

    Also carries two things the client needs *before* it can show a channel,
    both far cheaper than the GaussianMixture fit in get_channel_gmm():

    - qmin/qmax, the server's quantization window. The client stores channel
      ranges in raw 16-bit units but its slider and shader work in the [0, 255]
      byte domain, so it cannot even display a *saved* range without these.
      They used to be reachable only as two extra fields on the GMM packet,
      which meant restoring saved channels ran a ~1 s fit per channel purely to
      read them -- serialized, so 3 saved channels cost 5.8 s on a cold server.
    - vmin_hint/vmax_hint, a provisional auto-level so a newly enabled channel
      is visible immediately instead of near-black until the fit lands.

    The GMM stays authoritative: the client applies the hint on arrival and
    replaces it with the real vmin/vmax once the fit completes.

    NOTE ON DOMAINS: image_min/image_max/image_histogram (and the hints) are
    all computed from `zarray`, the mean-pooled overview -- they are a matched
    set, and image_histogram is only meaningful plotted against image_min/
    image_max. They are NOT full-resolution statistics: pooling dilutes real
    single/few-pixel peaks, so image_max sits well below the brightest pixel
    encode_tile() actually serves (see get_channel_quantization_window for the
    same trap saturating whole channels). Anything that needs the channel's
    true ceiling -- the HD slider's domain, for one -- must use qmax, which is
    computed from full-resolution data. Do not "fix" image_max to be the real
    max: that silently desynchronizes it from image_histogram.

    VIEWS: `view` names a view of a volume. A slab projection is its own
    distribution, so its packet is computed over the slab's overview with the
    slab's window class (a standard deviation's is half the planes'); a plane
    or a section shares the channel's packet, which is this function with no
    view at all -- see `_slab_view`.

    `patient`: as get_channel_gmm's. `provisional` (the website, a viewer
    drawing HD tiles): while the page still reads the channel's plane, the
    packet made with a provisional window at once (`_provisional_stats`)
    rather than "again later" -- an HD tile is windowed on the GPU in raw
    units, so the exact window only bounds the slider there, and the channel
    is drawn now instead of after a full-resolution scan. Never on the
    desktop, whose threads read the plane itself.
    """
    global zarray
    global config

    ensure_loaded(datasource_name)
    slab = _slab_view(datasource_name, view)
    if slab is not None:
        return _slab_channel_stats(channel_name, datasource_name, slab)

    cache_key = (datasource_name, channel_name)
    if cache_key in _image_stats_cache:
        return _image_stats_cache[cache_key]
    if patient and not _work.threaded():
        from plexora.server.providers import browser as page

        try:
            _page_window_or_retry(channel_name, datasource_name, 0 if provisional else None)
        except page.WindowPending:
            if not provisional:
                raise
            return _provisional_stats(channel_name, datasource_name)
        if cache_key in _image_stats_cache:
            return _image_stats_cache[cache_key]
    if provisional and _window_behind(channel_name, datasource_name):
        return _provisional_stats(channel_name, datasource_name)

    remote = _remote_image()
    if remote is not None:
        # A volume's packet comes back at once, made with the provisional
        # window while the node scans (window_exact False): not kept, so the
        # next ask after the exact window lands gets the exact packet.
        is_volume = remote.volume() is not None and not _WINDOW_SCANS_INLINE
        stats = remote.channel_stats(channel_name, provisional=is_volume)
        if "window_exact" not in stats and not _node_window_exact(
                remote, channel_name, datasource_name, stats):
            # A planar packet says nothing of its window: made with the
            # node's guess, it says so here, and the viewer asks again.
            stats = {**stats, "window_exact": False}
        if stats.get("window_exact", True):
            _image_stats_cache[cache_key] = stats
        return stats

    image_channelIdx = real_channel_index(channel_name, datasource_name)
    exact = True
    if volume_source is not None and not volume_source.volume.is_planar:
        # A volume answers at once, with the provisional window while the
        # exact one is being computed -- and says which it is (window_exact):
        # the client levels with it now and again when the exact one lands.
        (qmin, qmax), exact = volume_window_state(channel_name, datasource_name)
    else:
        qmin, qmax = get_channel_quantization_window(channel_name, datasource_name)
    stats = channel_stats_of(
        _require_overview(datasource_name)[image_channelIdx], qmin, qmax)
    if volume_source is not None and not volume_source.volume.is_planar:
        stats = {**stats, "window_exact": bool(exact)}
    if exact:
        _image_stats_cache[cache_key] = stats
    return stats


#: Exact windows the desktop is making on a thread of their own behind a
#: provisional answer (`_window_behind`), and those that failed there (asked
#: again inline, where the failure is the request's to report).
_windows_behind: set = set()
_windows_behind_failed: set = set()
_windows_behind_lock = threading.Lock()


def _window_behind(channel_name, datasource_name):
    """On the desktop: whether a viewer's provisional ask for a planar
    channel's stats or fit is answered now with the provisional packet
    (`_provisional_stats`, `_provisional_gmm`: of the overview, `window_exact`
    False), the exact window -- every full-resolution pixel read
    (`get_channel_quantization_window`: 2.6 s for a 40-channel slide on a
    local disk, 18.7 s from a file share) -- made meanwhile on a thread of its
    own. The viewer draws the channel at once and asks again until the window
    is exact (views/channelList.js `awaitExactWindow`), as on the website, so
    a channel no longer waits dark for its scan. True when that is how this
    ask is answered; False when the window is known, or not this path's to
    make (a remote image, a volume), or failed behind once: the request then
    makes it as it always did."""
    if not _work.threaded():
        return False
    key = ('qwindow', datasource_name, channel_name)
    if _gmm_cache.get(key) is not None:
        return False
    if _remote_image() is not None or getattr(_providers.image, "quantization_window", None) is not None:
        return False
    if volume_source is not None and not volume_source.volume.is_planar:
        return False
    if _quantization_windows(datasource_name).get(channel_name) is not None:
        return False
    with _windows_behind_lock:
        if key in _windows_behind_failed:
            return False
        if key in _windows_behind:
            return True
        _windows_behind.add(key)

    def make():
        try:
            # Never loads the project back if the user has left it meanwhile.
            with reading_ahead():
                get_channel_quantization_window(channel_name, datasource_name)
        except NotLoaded:
            pass
        except Exception as exc:  # noqa: BLE001 -- the next ask makes it inline and reports it
            _log.debug("Exact window of %s in %s failed behind: %s", channel_name, datasource_name, exc)
            with _windows_behind_lock:
                _windows_behind_failed.add(key)
        finally:
            with _windows_behind_lock:
                _windows_behind.discard(key)

    threading.Thread(target=make, name=f"window-{channel_name}", daemon=True).start()
    return True


def _provisional_stats(channel_name, datasource_name):
    """A planar channel's stats packet on the website while the page still
    reads its full-resolution plane for the exact window: made with
    (0, the overview plane's largest value) and `window_exact` False, and
    not kept -- the next ask once the scan is done is answered exactly (the
    viewer asks again: views/channelList.js `awaitExactWindow`). Every value
    the packet is made of -- the histogram, image_min/image_max, the hints --
    is of the overview, so it lies inside that window, and so does the fit's
    vmin/vmax that follows (`channel_gmm_of` clips to the overview's max):
    the channel is drawn at the contrast the exact packet gives it."""
    index = real_channel_index(channel_name, datasource_name)
    plane = _require_overview(datasource_name)[index]
    top = float(np.max(plane)) if getattr(plane, "size", 0) else 0.0
    return {**channel_stats_of(plane, 0.0, max(top, 1.0)), "window_exact": False}


def _slab_channel_stats(channel_name, datasource_name, slab):
    """`get_image_channel_stats` for a slab projection (see its VIEWS note).

    The histogram and the hints are of the slab's overview; qmin/qmax are the
    window its tiles are encoded with, so the client's byte-domain slider
    lines up with the projection's own pixels.
    """
    cache_key = (datasource_name, channel_name, slab.stats_key())
    if cache_key in _image_stats_cache:
        return _image_stats_cache[cache_key]
    remote = _remote_image()
    if remote is not None:
        stats = remote.channel_stats(channel_name, view=slab.token())
    else:
        index = real_channel_index(channel_name, datasource_name)
        qmin, qmax = get_channel_quantization_window(channel_name, datasource_name,
                                                     slab.window_class())
        stats = channel_stats_of(_view_overview(datasource_name, slab)[index], qmin, qmax)
    _image_stats_cache[cache_key] = stats
    return stats


def _require_overview(datasource_name):
    """The mean-pooled overview array, or a sentence saying why there isn't one.

    `zarray` is None in exactly one situation a caller can do something about:
    the image is on a node that was unreachable when this project loaded. Every
    function that indexes it goes through here, because the alternative is a
    TypeError from inside numpy that names neither the project nor the node.
    """
    if zarray is not None:
        return zarray
    why = _resource_errors.get("image")
    if why:
        raise providers.ResourceUnavailable(
            f"{datasource_name}'s image could not be read: {why}")
    raise providers.ResourceError(
        f"{datasource_name} has no image loaded, so there is nothing to "
        f"measure. Reopen the project.")


def channel_stats_of(image_data, qmin, qmax):
    """One channel's stats packet, pure over the overview plane and the window.

    Shared with the node side unchanged. See `get_image_channel_stats` for the
    note on domains -- the histogram and the min/max are of `image_data`, the
    window is not, and they must not be reconciled.
    """
    img_log = np.log(image_data[image_data > 0])
    if not img_log.size:
        # A channel with no positive pixel (a blank cycle of a CODEX panel, a
        # plane not acquired): every reduction below is undefined, and a 500
        # here left the viewer's channel list without stats. An empty
        # histogram over [0, 1] in the log domain, nothing above zero, and a
        # hint spanning the window.
        dat = [{'x': (i + 0.5) / 50, 'y': 0.0} for i in range(50)]
        return {
            'image_histogram': dat,
            'image_min': 0.0,
            'image_max': 0.0,
            'qmin': qmin,
            'qmax': qmax,
            'vmin_hint': float(qmin),
            'vmax_hint': float(qmax),
        }
    [hist, bin_edges] = np.histogram(img_log.flatten(), bins=50, density=True)
    midpoints = (bin_edges[1:] + bin_edges[:-1]) / 2

    dat = []
    for i in range(len(hist)):
        obj = {}
        obj['x'] = midpoints[i]
        obj['y'] = hist[i]
        dat.append(obj)

    pmin, pmax = _HINT_PERCENTILES

    return {
        'image_histogram': dat,
        'image_min': np.ceil(np.exp(np.min(img_log))),
        'image_max': np.ceil(np.exp(np.max(img_log))),
        'qmin': qmin,
        'qmax': qmax,
        'vmin_hint': float(np.rint(np.exp(np.percentile(img_log, pmin)))),
        'vmax_hint': float(np.rint(np.exp(np.percentile(img_log, pmax)))),
    }


def ensure_loaded(datasource_name):
    """Load `datasource_name` if it isn't already the loaded one, and return the
    resulting load_generation.

    Callers that key a cache on load_generation must call this BEFORE reading
    the generation: loading is what bumps it, so a generation sampled first
    would key the entry under the pre-load value and be missed by every
    subsequent request.
    """
    if _loaded_source != loaded_scope(datasource_name):
        load_datasource(datasource_name)
    return load_generation


def generate_zarr_png(datasource_name, channel, level, tile, view=""):
    global channels
    global seg
    ensure_loaded(datasource_name)
    channel_num, segmentation = _parse_channel(channel)
    pyramid = seg if segmentation else channels
    if view and not segmentation:
        # A plane, projection or section of a volume (server/models/views.py).
        from plexora.server.models import views

        opened = time.perf_counter()
        pyramid = views.plane_pyramid_for(datasource_name, view)
        # Finding the view's pyramid -- a TIFF plane's pages walked, a store's
        # level views built -- is the read's `open` part (Server-Timing).
        _perf.part("open", (time.perf_counter() - opened) * 1000.0)
    elif view and segmentation and hasattr(seg, "plane"):
        # A 3-D label volume: the labels of the plane the view names (a slab's
        # middle plane). A 2-D mask is one plane drawn on every view and
        # ignores the view entirely.
        from plexora.server.models import views

        spec = views.resolve(datasource_name, view)
        if spec is not None:
            # A label volume per frame: the view's frame's (frame(t) is the
            # one volume when the mask has a single frame).
            labels = seg.frame(spec.t) if hasattr(seg, "frame") else seg
            if spec.kind == "plane":
                pyramid = labels.plane(spec.z)
            elif spec.kind == "slab":
                pyramid = labels.plane((spec.z0 + spec.z1) // 2)
    array = read_tile(
        pyramid, channel_num, level, tile,
        config[datasource_name]['tileWidth'],
        config[datasource_name]['tileHeight'],
    )
    if view and not segmentation:
        _read_ahead(datasource_name, channel_num, level, tile, view)
    return array


def _read_ahead(datasource_name, channel_num, level, tile, view):
    """Queue the block of planes ahead of a plane tile just read
    (server/volume/prefetch.py), as a node does for its own: the same tile,
    read in the background, so stepping across a block's edge is a hit.

    A block is what one of the source's reads decodes (`bricks.z_decode`),
    since that is what the decoded-chunk cache holds: a sharded store's inner
    chunk, not its shard. Planes decoded one at a time have their next tiles
    encoded ahead instead (`tiles_ahead_of`)."""
    from plexora.server.models import views
    from plexora.server.volume.bricks import z_decode
    from plexora.server.volume.prefetch import PREFETCHER

    source = volume_source
    try:
        spec = views.resolve(datasource_name, view)
        if source is None or spec is None or spec.kind != "plane" or spec.default:
            return
        block = z_decode(source)
        depth = int(source.volume.depth)
    except Exception:  # noqa: BLE001 -- nothing to read ahead of
        return
    generation = load_generation
    width = config[datasource_name]['tileWidth']
    height = config[datasource_name]['tileHeight']
    t = int(spec.t)

    def read(z):
        # Never for a project loaded since: its source has been closed.
        if load_generation != generation or volume_source is not source:
            return
        read_tile(source.plane_pyramid(t, z), channel_num, level, tile, width, height)

    region = (generation, datasource_name, t, channel_num, str(level), str(tile))
    PREFETCHER.after_tile(region, int(spec.z), depth, block, read)


def tiles_ahead_of(datasource_name, channel, view, level=None):
    """`(spec, depth, ahead, frames, frame_ahead)` when the tiles of `view`
    at `level` should be encoded ahead of the hand -- at the next `ahead`
    planes along z (None: not along z) or the next `frame_ahead` frames along
    T (`prefetch.TILE_PREFETCHER`, fed by the tile route) -- else None.

    A frame of a time series is decoded on its own in every format, so its
    tiles are made ahead at every level (`prefetch.FRAME_AHEAD`).

    A plane of a local stack whose reads decode one plane at a time -- a TIFF
    stored plane by plane, a zarr store chunked one plane deep: nothing a
    plane's read decodes holds the next plane, so the block read-ahead
    (`_read_ahead`) has nothing to warm, and the next plane's tile itself is
    what is made ahead, at every level. Any other stack has only its coarse
    levels' tiles made ahead (`prefetch.planes_ahead`): cheap on every
    format, and the preview the browser shows first. Not a mask's tile, and
    not a node's image: its node encodes ahead into its own cache (node/api.py
    `_tiles_ahead`), and asking from here would send every tile across the
    link twice."""
    from plexora.server.models import views
    from plexora.server.volume.bricks import z_decode
    from plexora.server.volume.prefetch import FRAME_AHEAD, levels_pending, planes_ahead

    if not view or _parse_channel(channel)[1] or _remote_image() is not None:
        return None
    source = volume_source
    try:
        spec = views.resolve(datasource_name, view)
        if source is None or spec is None or spec.kind != "plane" or spec.default:
            return None
        ahead = planes_ahead(z_decode(source), len(source.volume.levels), level,
                             levels_pending(source))
        frames = int(getattr(source.volume, "frames", 1) or 1)
        frame_ahead = FRAME_AHEAD if frames > 1 else 0
        if ahead is None and not frame_ahead:
            return None
        return spec, int(source.volume.depth), ahead, frames, frame_ahead
    except Exception:  # noqa: BLE001 -- nothing to encode ahead of
        return None


class NotLoaded(RuntimeError):
    """A read ahead found its project no longer loaded (`reading_ahead`)."""


_ahead_lane = threading.local()


@contextlib.contextmanager
def reading_ahead():
    """Run a read ahead of the viewer: it reads the project loaded now or
    nothing. `load_datasource` raises `NotLoaded` on this thread rather than
    load a project -- one switched away from while the read waited in a
    queue must not be loaded back over the one on screen."""
    previous = getattr(_ahead_lane, "active", False)
    _ahead_lane.active = True
    try:
        yield
    finally:
        _ahead_lane.active = previous


def read_tile(pyramid, channel_num, level, tile, tile_width, tile_height):
    """One tile's raw pixels, pure over the pyramid it comes from.

    `channel_num` is None for a label mask, which is also what says the array
    is 2-D rather than (channel, y, x) -- the same signal `_parse_channel`
    produces, carried through so a node reading a mask and a node reading an
    image share this one function. It is the `rgb` sentinel for a brightfield
    image, whose one layer is all three samples at once.
    """
    [tx, ty] = str(tile).replace('.png', '').split('_')
    tx = int(tx)
    ty = int(ty)
    level = int(level)
    ix = tx * tile_width
    iy = ty * tile_height
    if channel_num == brightfield.RGB_CHANNEL_KEY:
        # (y, x, 3) uint8, straight from the file's own colour samples. No
        # promotion to uint16 and no quantization window: these bytes ARE the
        # picture, and the browser draws them without a GL pass (see
        # imageViewer.js's tileFormat 24 early-returns).
        return brightfield.rgb_region(
            _zarr_level(pyramid, level),
            slice(iy, iy + tile_height), slice(ix, ix + tile_width))
    if channel_num is None:
        tile = _label_region(pyramid, level, iy, ix, tile_height, tile_width)
        if not tile.size:
            # Wholly past the mask's edge, which a viewer asks for when the
            # mask is smaller than the image it is drawn on. No cells there:
            # one background pixel, which the browser draws as nothing over
            # the whole tile, where packing an empty array would raise.
            return np.zeros((1, 1, 4), dtype=np.uint8)
        # Each id's four little-endian bytes as RGBA: alpha is the high byte,
        # 0 below 2^24. It was dropped until 2026-11, so an id from 2^24 up
        # was drawn as id - 2^24 (16,777,216 as background, 16,777,217 as
        # cell 1), though the client has always read all four.
        tile = np.ascontiguousarray(tile.astype('<u4', copy=False))
        tile = tile.view('uint8').reshape(tile.shape + (4,))
    else:
        if isinstance(pyramid, zarr.Array):
            tile = pyramid[channel_num, iy:iy + tile_height, ix:ix + tile_width]
        else:
            tile = _zarr_level(pyramid, level)[channel_num, iy:iy + tile_height, ix:ix + tile_width]
            tile = tile.astype('uint16')

    return tile


def _parse_channel(channel):
    """Returns (channel_num, is_segmentation) for a channel identifier like
    "<file>_<N>" (channel_num=N), or a segmentation/label channel name with
    no trailing "_<N>" (is_segmentation=True).

    A brightfield image names no index -- its one layer carries all three
    samples -- so its key is the bare sentinel `rgb`, returned as-is. That
    case has to be tested FIRST: "rgb" does not match the `_<N>` pattern, so
    the fallback below would classify an H&E tile request as a label mask and
    read it through the segmentation pyramid."""
    if channel == brightfield.RGB_CHANNEL_KEY:
        return brightfield.RGB_CHANNEL_KEY, False
    try:
        return int(re.match(r".*_(\d*)$", channel).groups()[0]), False
    except AttributeError:
        return None, True


def _channel_num_to_name(datasource_name, channel_num):
    return real_channels(datasource_name)[channel_num]['fullname']

# Cache of 65536-entry uint16 -> uint8 quantization tables, keyed by the
# (qmin, span) window they encode. Applying one is a single gather over the
# tile; the arithmetic form it replaces promoted each 1024x1024 tile to float64
# (an 8 MB temporary) and made four passes over it for the rint/clip/astype.
# Bounded, most recently used kept: every contrast-slider position is a window
# of its own, and 64 KiB each for the life of the server adds up.
_quantize_lut_cache = collections.OrderedDict()
_quantize_lut_lock = threading.Lock()
_QUANTIZE_LUT_LIMIT = 64


def _quantize_to_uint8(array, qmin, span):
    """Linearly quantize `array` from [qmin, qmin + span] into [0, 255]."""
    if array.dtype != np.uint16:
        # Non-uint16 sources (a non-pyramidal zarr keeps its native dtype) can't
        # index a 65536-entry table -- fall back to the arithmetic form.
        return np.clip(np.rint((array.astype(np.float32) - qmin) / span * 255), 0, 255).astype(np.uint8)
    key = (float(qmin), float(span))
    with _quantize_lut_lock:
        lut = _quantize_lut_cache.get(key)
        if lut is not None:
            _quantize_lut_cache.move_to_end(key)
    if lut is None:
        levels = np.arange(65536, dtype=np.float32)
        lut = np.clip(np.rint((levels - qmin) / span * 255), 0, 255).astype(np.uint8)
        with _quantize_lut_lock:
            _quantize_lut_cache[key] = lut
            while len(_quantize_lut_cache) > _QUANTIZE_LUT_LIMIT:
                _quantize_lut_cache.popitem(last=False)
    return lut[array]



def encode_tile(datasource_name, channel, level, tile, quality, view="", window=None):
    """Returns (encoded_bytes, mimetype) for one tile request. `quality` is
    'hd' for full-precision 16-bit, 'legacy' for the original uncompressed
    PNG behavior, anything else selects the fast/default 8-bit-quantized
    WebP path for channel tiles. Segmentation tiles ignore `quality`
    entirely -- they always need byte-exact label IDs, and always use the
    fast libdeflate PNG encoder (never WebP: verified that WebP lossless,
    even with exact=True at encode time, gets its RGB corrupted by the
    browser's own decoder wherever alpha=0 -- which is every pixel here --
    regardless of decode API used; PNG has no such decode-side risk since
    the frontend parses PNG bytes directly via UPNG.js, not a canvas)."""
    ensure_loaded(datasource_name)
    channel_num, is_segmentation = _parse_channel(channel)

    if _remote:
        # Encoded on the node and forwarded verbatim, never decoded and
        # re-encoded here. The wire format is identical at both ends -- same
        # quantization window, same encoder settings -- so a re-encode would
        # cost a WebP round trip per tile and degrade the bytes for nothing.
        # The caller's tile LRU caches what comes back either way.
        node = _remote_segmentation() if is_segmentation else _remote_image()
        if node is not None:
            # The view travels with the request for a volume -- the provider
            # spells the default as its own plane and adds the project's z/t
            # reading -- and not at all for a planar image, whose URL is the
            # one it has always been.
            forwarded = (node.tile(level, tile, view=view) if is_segmentation
                         else node.tile(channel, level, tile, quality, view=view,
                                        window=window))
            _perf.mark("node")
            return forwarded

    # Loading, when this request had to, is not a phase of the tile.
    _perf.skip()
    array = generate_zarr_png(datasource_name, channel, level, tile, view)
    _perf.mark("read")

    if (is_segmentation or quality in ('hd', 'legacy')
            or channel_num == brightfield.RGB_CHANNEL_KEY):
        # A brightfield tile skips both steps below: there is no channel name
        # to look up (the sentinel names no index) and no window to quantize
        # with (the samples are already the 8-bit colour the file recorded).
        encoded = encode_tile_array(array, is_segmentation, quality)
        _perf.mark("enc")
        return encoded

    # Default: quantize linearly into [0, channel_max] (see
    # get_channel_quantization_window) -- deliberately NOT vmin/vmax, which is
    # the narrower GMM display/contrast-slider window applied separately
    # client-side. This window never clips, at the cost of a coarser uint8 step
    # size across the image whenever one pixel is much brighter than the rest
    # (see webp_compare_report.pdf for the measured tradeoff).
    #
    # Note this asks for the window only, NOT the full get_channel_gmm packet:
    # the GaussianMixture fit in there costs ~1 s per channel and nothing on
    # the tile path needs its output.
    channel_name = _channel_num_to_name(datasource_name, channel_num)
    window_class = None
    if volume_source is not None:
        from plexora.server.models import views

        window_class = views.window_class_for(datasource_name, view)
    if window is not None and volume_source is not None and window_class is not None:
        # The window the request names (`w=`, a volume's): the bytes are then
        # fixed by the address, whatever the server's window is meanwhile.
        from plexora.server.volume.windows import std_window

        qmin, qmax = std_window(window) if window_class == "std" else window
    else:
        qmin, qmax = get_channel_quantization_window(channel_name, datasource_name,
                                                     window_class)
    encoded = encode_tile_array(array, is_segmentation, quality, qmin, qmax)
    _perf.mark("enc")
    return encoded


def encode_tile_array(array, is_segmentation, quality, qmin=None, qmax=None,
                      lossless=False):
    """(bytes, mimetype) for one tile's pixels.

    Pure over the array and the window, so a node produces byte-identical tiles
    for the identical inputs -- which is what lets the primary forward a node's
    tile verbatim instead of decoding and re-encoding it.

    `lossless` forces an RGBA tile to exact PNG whatever `quality` says: a
    picture of hard-edged flat colours (a bin layer's composition glyphs),
    where WebP's approximation would invent colours between them.
    """
    if is_segmentation or (lossless and array.ndim == 3
                           and array.shape[-1] == 4):
        return fast_png.encode_rgba8_png(array), 'image/png'

    if array.ndim == 3 and array.shape[-1] in (3, 4):
        # A brightfield tile: three interleaved samples, already 8-bit, drawn
        # by the browser as-is. Lossy WebP is safe here in a way it is not for
        # a channel tile -- nothing multiplies these bytes afterwards, because
        # there is no contrast window and no colorize pass on top, so a JPEG-
        # scale error stays a JPEG-scale error instead of being amplified.
        # `q=hd` and `q=legacy` still get PNG, so "give me the exact pixels"
        # means the same thing on this path as on every other.
        #
        # A fourth sample is a picture that is not everywhere: the transcript
        # density ramp, whose alpha channel is the grid of gaps between its
        # bins (`transcript_tiles._gutter`). Lossy WebP carries it safely,
        # because libwebp codes alpha losslessly -- the colour inside a box
        # may be approximated, but the EDGE of the box is exact, which is the
        # half that would be visible as a ragged gap if it were not.
        mode = 'RGB' if array.shape[-1] == 3 else 'RGBA'
        file_object = io.BytesIO()
        if quality in ('hd', 'legacy'):
            Image.fromarray(array, mode=mode).save(
                file_object, 'PNG', compress_level=0)
            return file_object.getvalue(), 'image/png'
        Image.fromarray(array, mode=mode).save(
            file_object, 'WEBP', quality=85, method=0)
        return file_object.getvalue(), 'image/webp'

    if quality == 'hd':
        # Stored (uncompressed) deflate, not level 6. The client decodes 16-bit
        # PNG with UPNG.js/pako in JavaScript, and a CPU profile of a 7-channel
        # HD pan put 81% of ALL time in pako's inflate (inflate_fast alone was
        # 71%). Storing the data uncompressed leaves nothing to inflate: the
        # stream is copied rather than Huffman-decoded. Costs ~15% more bytes
        # over what is normally a loopback connection, and also drops the
        # server-side encode from ~37 ms to a few ms.
        return fast_png.encode_gray16_png(array, compress_level=0), 'image/png'

    if quality == 'legacy':
        file_object = io.BytesIO()
        Image.fromarray(array).save(file_object, 'PNG', compress_level=0)
        return file_object.getvalue(), 'image/png'

    span = qmax - qmin  # qmax is guarded >= 1 and qmin is 0, so span >= 1
    quantized = _quantize_to_uint8(array, qmin, span)
    _perf.mark("lut")
    file_object = io.BytesIO()
    # method=0, not libwebp's default-ish method=6. Measured on a real
    # 1024x1024 tile from this dataset (encode time / output bytes):
    #   method=0  21.2 ms  64410      method=4  58.3 ms  59876
    #   method=1  26.0 ms  64288      method=6  97.0 ms  58884
    #   method=2  28.7 ms  61698
    # Encoding is ~70% of the remaining per-tile cost (zarr read is 7.9 ms,
    # LUT quantization 1.1 ms), and these tiles are generated on demand while
    # the user pans. 9% more bytes to localhost is far cheaper than 76 ms of
    # extra latency per tile per channel.
    Image.fromarray(quantized, mode='L').save(file_object, 'WEBP', quality=90, method=0)
    return file_object.getvalue(), 'image/webp'


#: The widest level the mini-map's overview of a view reads (a z-stack's plane
#: or projection on screen); past it the default plane's overview stands in.
OVERVIEW_VIEW_MAX_SIDE = 2048
_minimap_overviews: collections.OrderedDict = collections.OrderedDict()
_minimap_overviews_lock = threading.Lock()


def _minimap_overview(datasource_name, view):
    """`zarray` for a view: every channel's mean-pooled overview of a plane or
    projection of a z-stack (`providers.local.volume_overview`), held per load
    and view; None when its pyramid has no level small enough to read for a
    thumbnail (a single-level stack)."""
    from plexora.server.models import views
    from plexora.server.providers.local import volume_overview
    from plexora.server.volume.model import is_single_array

    key = (load_generation, datasource_name, view)
    with _minimap_overviews_lock:
        held = _minimap_overviews.get(key)
        if held is not None:
            _minimap_overviews.move_to_end(key)
            return held
    pyramid = views.plane_pyramid_for(datasource_name, view)
    levels = [pyramid] if is_single_array(pyramid) else [
        pyramid[key_] for key_ in sorted(list(pyramid), key=int)]
    if min(max(level.shape[-2:]) for level in levels) > OVERVIEW_VIEW_MAX_SIDE:
        return None
    overview = np.asarray(volume_overview(pyramid))
    with _minimap_overviews_lock:
        _minimap_overviews[key] = overview
        while len(_minimap_overviews) > _overview_cache_max():
            _minimap_overviews.popitem(last=False)
    return overview


def generate_channel_overview(datasource_name, channel_name, view=None):
    """One channel's whole-tissue overview, for the viewer's mini-map.

    Returns WebP bytes, or None if `channel_name` is not one of this
    datasource's image channels. `view` (a z-stack's plane or projection,
    canonical) is the one on screen: its coarsest level, so the map shows the
    plane being looked at; the default view's overview otherwise.

    Two properties make this the right source, and both are easy to lose:

    - It is `zarray`, the downsampled array load_datasource() already holds
      (~200-400 px per side, every channel, resident for the loaded project).
      So this costs a quantize and an encode, with no zarr read at all. The
      tile route cannot substitute: `tileWidth` is fixed at 1024 while pyramid
      depth is whatever the source file happened to be written with, so "the
      coarsest level" is a 1x1 tile grid for some files and 4x4 for others,
      and there is no level that is reliably one whole-image tile.
    - It is quantized with get_channel_quantization_window() -- the SAME window
      encode_tile() uses -- so the bytes land in the same [0, 255] domain the
      contrast slider works in, and the mini-map needs no colour conversion of
      its own to match what the main viewer draws.

    Note the window comes from full-resolution data even though the pixels
    here do not. That split is deliberate: get_channel_quantization_window()'s
    docstring records that deriving the ceiling FROM `zarray` saturates whole
    channels, because mean-pooling dilutes the real peaks. Pooled pixels
    against a full-res ceiling is correct; a pooled ceiling is not.
    """
    ensure_loaded(datasource_name)

    remote = _remote_image()
    if remote is not None:
        return remote.overview(channel_name, view)

    if config[datasource_name].get('image_kind') == brightfield.BRIGHTFIELD:
        # One layer, three samples, no window -- the same asymmetry the tile
        # path has. `channel_name` is not consulted at all: a brightfield
        # project has exactly one image layer to be asking about.
        return encode_rgb_overview(_require_overview(datasource_name))

    try:
        image_channelIdx = real_channel_index(channel_name, datasource_name)
    except UnknownChannelError:
        # No image rather than an error: the mini-map is decoration, and a
        # missing thumbnail is a better answer here than a failed request.
        return None

    qmin, qmax = get_channel_quantization_window(channel_name, datasource_name)
    if view and volume_source is not None:
        try:
            overview = _minimap_overview(datasource_name, view)
        except Exception:  # noqa: BLE001 -- decoration: the default plane stands in
            _log.debug("Overview of %s at %s failed", datasource_name, view, exc_info=True)
            overview = None
        if overview is not None:
            return encode_overview(overview[image_channelIdx], qmin, qmax)
    return encode_overview(
        _require_overview(datasource_name)[image_channelIdx], qmin, qmax)


def provisional_channel_overview(datasource_name, channel_name):
    """On the website, a planar channel's overview while the page still reads
    its full-resolution plane for the exact window: quantized with the
    provisional window its stats packet carries meanwhile (`_provisional_stats`:
    0 to the overview's largest value), so the mini-map's bytes line up with
    the window the sidebar holds, and drawn at once. None when the window is
    known or not the page's to make: `generate_channel_overview` then answers
    as it always did. The scan is asked for, not waited on (`wait_ms` 0).

    Without it the overview route made the exact window inside the request --
    Python's one thread held for the whole scan (103 s on a 1.2-gigapixel
    Xenium plane), the mini-map black throughout and every request queued
    behind it. The viewer asks again once the exact window lands
    (views/miniMap.js, `plexora:channel-window`)."""
    from plexora.server.providers import browser as page

    if _work.threaded():
        return None
    ensure_loaded(datasource_name)
    if config[datasource_name].get('image_kind') == brightfield.BRIGHTFIELD:
        return None
    try:
        index = real_channel_index(channel_name, datasource_name)
        looked = _page_window_look(channel_name, datasource_name, wait_ms=0, urgent=False)
    except UnknownChannelError:
        return None
    if looked is not page.WINDOW_PENDING:
        return None
    plane = _require_overview(datasource_name)[index]
    top = float(np.max(plane)) if getattr(plane, "size", 0) else 0.0
    return encode_overview(plane, 0.0, max(top, 1.0))


def encode_overview(image_data, qmin, qmax):
    """One channel's overview as WebP bytes, pure over the plane and window."""
    span = qmax - qmin  # qmax is guarded >= 1 and qmin is 0, so span >= 1
    quantized = _quantize_to_uint8(np.asarray(image_data), qmin, span)

    file_object = io.BytesIO()
    # Fully opaque mode 'L', so the browser-side WebP alpha corruption that
    # rules WebP out for label tiles cannot apply here.
    #
    # Lossless, unlike the tile path. Measured on this array (298x357):
    # lossless is 50408 B / 3.0 ms and byte-exact, quality=90 is 23514 B /
    # 3.4 ms with a max error of 11 grey levels. Tiles can afford that error
    # because they are viewed at their own scale; the mini-map cannot, because
    # the client applies the contrast window ON TOP of these bytes, and a
    # narrow window multiplies a small byte error into a large visible one.
    # 27 KB once per channel is not worth an artefact the slider amplifies.
    Image.fromarray(quantized, mode='L').save(file_object, 'WEBP', lossless=True, method=0)
    return file_object.getvalue()


def encode_rgb_overview(image_data):
    """A brightfield overview as WebP bytes, pure over the (3, y, x) plane.

    Lossless for the same reason `encode_overview` is -- the mini-map is small
    and drawn once -- but with no window to apply, because the samples are
    already the colour the file recorded.
    """
    array = np.asarray(image_data)
    if array.ndim == 3 and array.shape[0] == 3:
        array = np.moveaxis(array, 0, -1)
    if array.dtype != np.uint8:
        array = np.clip(array, 0, 255).astype(np.uint8)
    file_object = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(array), mode='RGB').save(
        file_object, 'WEBP', lossless=True, method=0)
    return file_object.getvalue()


def prime_encoders(log=None):
    """The first of `prime_hot_code`'s steps, on their own: PIL's format
    plugins and the tile encoders' first use. The website's Python pays just
    these, as background work once the first page has been answered
    (plexora/browser/boot.py `start`): the rest are not for it -- the mixture
    fit would load the `fit` stage and shapely the `qc` stage at every visit
    (plexora/browser/stages.py), and there are no native codecs, compiled
    kernels or ONNX Runtime to open there. Never raises."""
    def step(name, run):
        try:
            run()
        except Exception as exc:
            if log:
                log(f"  could not pre-load {name}: {exc}")

    step("PIL's format plugins", Image.init)

    def encoders():
        tiny = np.arange(16, dtype=np.uint16).reshape(4, 4)
        encode_tile_array(tiny, False, 'webp', qmin=0.0, qmax=15.0)
        encode_tile_array(tiny, False, 'hd')
        encode_tile_array(np.zeros((4, 4), dtype=np.uint8), False, 'legacy')
        encode_tile_array(np.zeros((4, 4, 4), dtype=np.uint8), True, 'webp')
        encode_overview(tiny, 0.0, 15.0)
    step("the tile encoders", encoders)


def prime_hot_code(log=None):
    """Every lazy import and first-use initializer on the tile and contrast
    paths, paid once, here, on one thread, before any request exists.

    A cold process otherwise pays these inside its first requests: the first
    `Image.save` runs `PIL.Image.init()`, which imports some twenty format
    plugins; the first `GaussianMixture.fit` has threadpoolctl walk the
    process's shared libraries; the first tile decode pulls in one imagecodecs
    extension per compression it meets. Slow -- but the reason this function
    exists is worse than slow. Importing a C extension runs dlopen() with the
    GIL held (CPython does not release it there) and dlopen takes glibc's
    loader lock; threadpoolctl's walk uses dl_iterate_phdr(), which takes the
    loader lock and then needs the GIL back for its ctypes callback. One
    thread doing each at the same moment deadlocks the whole interpreter --
    every thread frozen mid-line, /health included, forever. Watched live on
    a cluster node: a reconnected viewer's tile burst (first save, so PIL
    plugin imports) met its own contrast warm-up (first fits, so threadpoolctl
    walks), and py-spy read identical stacks twenty seconds apart from a
    process at 2.8% CPU with all 77 threads sleeping. macOS has no
    dl_iterate_phdr, which is why the identical project loaded locally on a
    laptop never once hung.

    Nothing here may raise: a codec or plugin this environment lacks is one no
    request served from this environment can need, so each step reports and
    moves on.
    """
    def step(name, run):
        try:
            run()
        except Exception as exc:
            if log:
                log(f"  could not pre-load {name}: {exc}")

    prime_encoders(log)

    def mixture():
        import warnings

        # The imports themselves are the first half of what this pays for: no
        # longer at the module's top (the website loads them later), so here.
        from scipy.stats import norm
        from sklearn.mixture import GaussianMixture

        # Three components over three decades, like a real channel; max_iter
        # is tiny because nothing reads the fit -- what matters is that
        # sklearn's k-means init, its OpenMP pool and threadpoolctl's library
        # walk all happen NOW, on this thread, with no import anywhere else.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            GaussianMixture(3, max_iter=5).fit(
                np.linspace(0.0, 6.0, 96).reshape(-1, 1))
        norm(0.0, 1.0).pdf(np.zeros(3))
    step("the mixture fit", mixture)

    def codecs():
        import importlib

        # The compressions OME-TIFFs actually arrive in. Each is its own
        # C extension that tifffile dlopens on first contact; an exotic one
        # missing from this list stays a (tiny) race, an exotic one missing
        # from the environment is skipped because nothing here can need it.
        for name in ("_zlib", "_deflate", "_lzw", "_zstd", "_webp", "_png",
                     "_jpeg8", "_jpeg2k", "_lerc"):
            try:
                importlib.import_module(f"imagecodecs.{name}")
            except Exception:
                continue
    step("the image codecs", codecs)

    def geometry():
        # shapely, which QC imports lazily in some thirty places. Its first
        # import, met by two threads at once (a QC session's bulk job and a
        # qc_next call), left the MCP server holding a partially initialized
        # module: every later geometry call failed with "partially
        # initialized module 'shapely' has no attribute 'lib'" until the
        # process restarted. These are the submodules the lazy imports name.
        import shapely  # noqa: F401
        import shapely.geometry  # noqa: F401
        import shapely.ops  # noqa: F401
    step("the geometry library", geometry)

    def kernels():
        # Compiled analysis kernels (plexora/server/utils/jit.py): an LLVM run
        # and a round of dlopen()s on first call, which is exactly the work
        # this function exists to take off the request threads. From the
        # on-disk cache after the first run, so a fraction of a second.
        from plexora.server.utils import jit

        jit.prime(log=log)
    step("the compiled kernels", kernels)

    def segmentation():
        # Magic select's ONNX Runtime: a native library dlopened on first
        # import, so it is imported here like every other one. The session
        # itself (seconds on a GPU) is built on a background thread, and only
        # when the weights are already on disk.
        from plexora.vision import sam

        sam.prime(log=log)
    step("the segmentation runtime", segmentation)

    def ome_model_core():
        # The one native library `ome_types` brings (pydantic's core, ~25 ms),
        # dlopened here like every other, so that `warm_after_ready` -- which
        # imports the rest of ome_types on a thread beside live requests --
        # loads only Python and never meets the loader lock. And urllib.request,
        # which its XML writer reaches through xml.sax.saxutils: on macOS it
        # dlopens _scproxy (about 10 ms).
        import pydantic_core  # noqa: F401
        import urllib.request  # noqa: F401
        # lxml, when installed (another package can bring it; ddgs does), is
        # picked up by xsdata_pydantic_basemodel and xsdata's lxml writer:
        # three more native modules the warm-up would otherwise dlopen beside
        # requests (seen on Windows, where this env has lxml). Optional, so a
        # missing lxml is not a failed step.
        try:
            import lxml.etree  # noqa: F401
            import lxml.sax  # noqa: F401
        except ImportError:
            pass
    step("the OME-XML model's native core", ome_model_core)


def warm_after_ready(busy=None, log=None, *, quiet=0.4, cap=10.0, poll=0.05):
    """Imports a project's first open needs, paid once the window has loaded.

    `ome_types` reads an OME-TIFF's metadata on the first open of any project
    (`pixel_scale._local_metadata`, `LocalImageProvider.open`), and its first
    import is 0.6-0.8 s of pure Python (some 270 modules: its generated
    model, xsdata, pydantic). Not in `prime_hot_code`: that runs before the
    announce, and there it held the desktop app's splash about 0.7 s longer
    (P6D.md). Here, on a background thread started after the announce.

    `busy`, when given, says whether the server is answering a request right
    now. The import then waits for the window's first page to have loaded --
    busy seen, then `quiet` seconds without (`_wait_for_quiet`) -- because
    started at the announce it shared the GIL with that page's requests and
    lengthened its load by about 60 ms. A project opened before the import
    starts imports ome_types itself, as it always did; one opened while it
    runs waits for it instead of starting its own. Its native part is
    already loaded (`prime_hot_code`'s last step), so nothing here dlopens
    beside a request.

    Returns the thread, or None when there is nothing left to import.
    """
    if "ome_types" in sys.modules:
        return None

    def run():
        if busy is not None:
            _wait_for_quiet(busy, quiet=quiet, cap=cap, poll=poll)
        try:
            from ome_types import from_xml  # noqa: F401
        except Exception as exc:  # noqa: BLE001 -- a warm-up never fails the server
            if log:
                log(f"  could not pre-load the OME-XML model: {exc}")

    thread = threading.Thread(target=run, name="plexora-warm-after-ready", daemon=True)
    thread.start()
    return thread


def _wait_for_quiet(busy, *, quiet, cap, poll):
    """Return once `busy()` has been true and then false for `quiet` seconds,
    or after `cap` seconds whatever it said (a window that never asks, a
    server that is never idle). A `busy` that raises ends the wait."""
    deadline = time.monotonic() + cap
    seen = False
    quiet_since = None
    while time.monotonic() < deadline:
        try:
            serving = bool(busy())
        except Exception:  # noqa: BLE001 -- the wait is advisory
            return
        if serving:
            seen, quiet_since = True, None
        elif seen:
            quiet_since = quiet_since or time.monotonic()
            if time.monotonic() - quiet_since >= quiet:
                return
        time.sleep(poll)


#: The largest coarse level a thumbnail will pull across a network, in pixels.
#:
#: Only the node path consults it. Locally the chosen level is a memory map of
#: a file already on this disk; over a tunnel it is bytes on a wire, and the
#: rule below can land on a big level -- a pyramid that stops early, or an
#: image written without one, where the coarsest level IS the picture. Four
#: megapixels is ~8 MB of uint16, which is a slow card; past that it is a card
#: that never arrives, and the placeholder icon is the better answer.
_NODE_THUMBNAIL_PIXELS = 4_000_000

#: How long a thumbnail may wait on a node.
#:
#: The Open Project grid asks for every card at once, so this is a hold on a
#: request thread as much as it is a wait: at the default read timeout, one
#: sleeping laptop would pin a Waitress thread per node-backed project on the
#: page. A thumbnail that does not arrive costs a grey rectangle.
_NODE_THUMBNAIL_TIMEOUT = 15.0


def generate_thumbnail(datasource_name, max_size=320):
    """Cheap preview image for the Open Project grid. Deliberately does NOT
    go through load_datasource/encode_tile -- those pull in the full feature
    table, ball tree and segmentation (see load_datasource above), which is
    far more than a thumbnail needs and would make browsing a page of many
    projects trigger a full data load per card. It reads one coarse pyramid
    level of the first channel, so it never touches the shared
    source/channels/seg globals other requests depend on.

    Where that level is read from is the only thing that differs between a
    local project and one whose image lives on a node. The stretch below is
    the same either way, deliberately: two normalizations would mean the same
    tissue looked like two different pictures depending on which machine it
    happened to be stored on.

    Returns (encoded_bytes, mimetype), or None if the project has no
    channel image yet or it can't be read.
    """
    project = Project.find(datasource_name)
    if project is None:
        return None
    # No picture, so no thumbnail. None rather than an exception, because that
    # is already this function's answer for "cannot be read" and every caller
    # -- the library card, the dataset folder -- has a placeholder for it.
    if project.image.is_blank:
        return None
    binding = project.resource('image')
    if binding is not None and binding.is_node:
        array = _node_thumbnail_plane(project, binding)
    else:
        array = _local_thumbnail_plane(
            project.image.src, project.image.pyramid,
            rgb=project.image.kind == IMAGE_TYPE_BRIGHTFIELD, index=project.image.index)
    if array is None:
        return None
    array = _crop_to_tissue(array, project)

    image = _thumbnail_image(array)
    image.thumbnail((max_size, max_size))
    file_object = io.BytesIO()
    image.save(file_object, 'WEBP', quality=85, method=6)
    return file_object.getvalue(), 'image/webp'


#: How much of a project's image its tissue box (`tissueBox`, recorded for a
#: split piece -- plugins/scimap/server/pieceprojects.py) may cover and still
#: be worth a crop, and the margin round it as a share of its larger side. The
#: viewer's own framing uses the same two (client services/tissueFrame.js), so
#: the card shows what the viewer opens on.
_TISSUE_MAX_COVER = 0.9
_TISSUE_MARGIN = 0.06


def _crop_to_tissue(array, project):
    """`array` (a coarse level of the whole image, `(y, x)` or `(y, x, 3)`)
    cut to the project's tissue box with a margin, or `array` unchanged when
    there is no box, no recorded image size, or the box is most of the image.
    A slice of what is already in hand: nothing more is read."""
    box = (project.extra or {}).get('tissueBox')
    width, height = project.image.width, project.image.height
    if not box or not width or not height or len(box) != 4:
        return array
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        return array
    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(float(width), x1), min(float(height), y1)
    if x1 <= x0 or y1 <= y0 or (x1 - x0) * (y1 - y0) >= _TISSUE_MAX_COVER * width * height:
        return array
    pad = _TISSUE_MARGIN * max(x1 - x0, y1 - y0)
    sx, sy = array.shape[1] / width, array.shape[0] / height
    left, right = int(max(0.0, x0 - pad) * sx), int(min(float(width), x1 + pad) * sx + 0.999)
    top, bottom = int(max(0.0, y0 - pad) * sy), int(min(float(height), y1 + pad) * sy + 0.999)
    if right - left < 2 or bottom - top < 2:
        return array
    return array[top:bottom, left:right]


#: The `imageData` key a blank frame's tiles are requested under. There is no
#: channel, and the client's tile source needs a src ending in a slash, so this
#: names the route rather than an entry -- see `blank_tile`.
BLANK_CHANNEL_KEY = "blank"

#: One transparent tile, encoded once. Every tile of every blank frame at every
#: level is the same bytes, so this is a module constant rather than a cache
#: with a key: the alternative is re-encoding an identical 1024x1024 PNG a few
#: hundred times per pan, for nothing.
_BLANK_TILE_CACHE = {}


def encode_blank_tile(width=1024, height=1024):
    """A fully transparent PNG of one tile, cached by size.

    PNG rather than WebP: it is a handful of bytes either way, and the client's
    `tileFormat: 24` path decodes it with the browser's own image decoder,
    which has no preference. Deliberately NOT routed through `encode_tile`: the
    channel-tile encoder is the hot path of the whole viewer and it must not
    grow a branch for a case that has no pixels to read.
    """
    key = (int(width), int(height))
    encoded = _BLANK_TILE_CACHE.get(key)
    if encoded is None:
        image = Image.new("RGBA", key, (0, 0, 0, 0))
        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        encoded = buffer.getvalue()
        _BLANK_TILE_CACHE[key] = encoded
    return encoded


def _thumbnail_image(array):
    """A plane -- or an RGB picture -- as a PIL image for a card.

    A `(y, x, 3)` array is a brightfield slide and stays in colour: an H&E
    card in grey is a different-looking tissue from the one the viewer opens.
    Eight-bit colour is used as it is -- it is already the picture -- and
    anything wider is stretched with ONE window over all three channels, so
    the stain's hue survives the stretch. A plane is stretched to its own 1st
    and 99th percentiles, as it always was.
    """
    if array.ndim == 3 and array.shape[-1] == 3:
        if array.dtype == np.uint8:
            return Image.fromarray(np.ascontiguousarray(array), mode='RGB')
        values = array.astype(np.float32)
        low, high = np.percentile(values, [1, 99])
        span = max(high - low, 1)
        rgb = np.clip((values - low) / span * 255, 0, 255).astype(np.uint8)
        return Image.fromarray(rgb, mode='RGB')
    array = array.astype(np.float32)
    low, high = np.percentile(array, [1, 99])
    span = max(high - low, 1)
    quantized = np.clip((array - low) / span * 255, 0, 255).astype(np.uint8)
    return Image.fromarray(quantized, mode='L')


def _local_thumbnail_plane(channel_file, pyramid=None, rgb=False, index=0):
    """The first channel of a coarse level, off this machine's own disk.

    The smallest pyramid level with both SPATIAL dims >= 200 -- the same
    level-selection heuristic load_datasource uses for its own overview array.
    Spatial, whatever the layout: an interleaved RGB slide is `(y, x, 3)`, and
    reading its level shape as `(channel, y, x)` once made every level fail
    the test on its "width" of 3, fell through to FULL resolution, and then
    took `array[0]` -- one row of pixels -- as the picture. That is what a
    Visium HD run's H&E looked like on the Samples page: a 56-byte strip.

    `rgb` (a brightfield project) returns `(y, x, 3)` for a three-channel
    image in either layout, so the card is in colour. Otherwise, and for
    anything that is not three channels, the first plane.

    `pyramid` is the project's derived coarse levels for an OME-Zarr image, so a
    store that arrived without any gets its thumbnail from the derived ones
    rather than by decoding a full-resolution plane for a card in a grid.
    """
    if not channel_file:
        return None
    if not providers.is_remote_locator(channel_file) and not Path(channel_file).exists():
        return None
    from plexora.server.utils import ome_zarr

    if ome_zarr.is_zarr_image_path(channel_file):
        try:
            array = ome_zarr.overview_plane(
                ome_zarr.open_image(channel_file, extension=pyramid))
        except Exception:
            return None
        return array[0] if array.ndim == 3 else array
    if providers.is_remote_locator(channel_file):
        return _remote_thumbnail_plane(channel_file, pyramid, rgb)
    from plexora.server.utils import formats

    if formats.handles(channel_file):
        try:
            # `index`: which image of a file holding several the project is.
            opened = formats.open_image(channel_file, extension=pyramid, index=index)
            try:
                array = formats.overview_plane(opened)
                colour = opened.is_color
            finally:
                opened.close()
        except Exception:
            return None
        if colour and rgb and array.ndim == 3 and array.shape[0] == 3:
            return np.ascontiguousarray(np.moveaxis(array, 0, -1))
        return array[0] if array.ndim == 3 else array
    from plexora.server.utils import tiff_series

    try:
        from plexora.server.utils.tiff_series import ImageTiff

        # Closed here rather than by a GC cycle: on Windows an open file
        # cannot be moved or deleted, and this runs for every card.
        with ImageTiff(channel_file) as channel_io:
            # Same axes-aware read and same `default=` fallback as
            # LocalImageProvider.open, so a card is drawn for exactly the
            # images the viewer can open. Failure here is still a placeholder
            # icon rather than an error -- this is a grid of cards, not a page.
            levels = tiff_series.channel_series(channel_io).levels
            axes = str(getattr(levels[0], "axes", "") or "")
            interleaved = (axes.endswith("S") and len(levels[0].shape) == 3
                           and levels[0].shape[-1] in (3, 4))

            def spatial(level):
                return level.shape[:2] if interleaved else level.shape[-2:]

            level_series = next(
                (level for level in reversed(levels)
                 if all(d >= 200 for d in spatial(level))),
                levels[0],
            )
            array = np.asarray(zarr.open(level_series.aszarr()))
    except Exception:
        return None
    if interleaved:
        # Alpha, when there is one, is not part of the picture.
        return array[..., :3] if rgb else array[..., 0]
    if rgb and array.ndim == 3 and array.shape[0] == 3:
        return np.moveaxis(array, 0, -1)
    return array[0] if array.ndim == 3 else array


def _remote_thumbnail_plane(url, pyramid=None, rgb=False):
    """`_local_thumbnail_plane` for a DICOM slide or TIFF at a web address.

    Through the same reader the viewer uses, so a card is drawn for exactly
    the images that open; its coarse level is cached like any tile. A picture
    has no plane to offer here -- its card is the picture.
    """
    from plexora.server.providers.remote import RemoteImageProvider, _close
    from plexora.server.utils import brightfield, dicom_wsi, remote_image, tiff_region

    provider = RemoteImageProvider(url, pyramid, rgb=rgb)
    try:
        kind = provider.kind()
        if kind not in (remote_image.DICOM, remote_image.TIFF):
            return None
        opened = provider._open_pyramid(pyramid)
    except Exception:
        return None
    try:
        if isinstance(opened, brightfield.RgbPyramid):
            array = brightfield.overview_plane(opened)
        elif kind == remote_image.DICOM:
            array = dicom_wsi.overview_plane(opened)
        else:
            array = tiff_region.overview_plane(opened)
    except Exception:
        return None
    finally:
        _close(opened)
    if rgb and array.ndim == 3 and array.shape[0] == 3:
        return np.moveaxis(array, 0, -1)
    return array[0] if array.ndim == 3 else array


def _node_thumbnail_plane(project, binding):
    """The same plane, read off the node that holds the image.

    A node-backed project has no `channelFile` on this machine, so the local
    read finds nothing -- which is why every such card in the Open Project grid
    fell back to the grey placeholder icon while the project itself opened and
    displayed perfectly well.

    Deliberately the region endpoint rather than `overview`, even though
    overview is one round trip instead of two and comes back already encoded.
    Overview bytes are quantized against the channel's own window -- (0, the
    full-resolution maximum) -- because the viewer applies the contrast slider
    ON TOP of them. As a finished picture that window is the wrong one: a
    single hot pixel anywhere in the plane makes the whole thumbnail black.
    Reading numbers and stretching them here is what makes a thumbnail look
    like the tissue, and it is the stretch the local path already used.

    It is also the cheaper ask. Computing that window costs the node a read of
    a full-resolution plane, which is not a thing to trigger from a grid of
    cards somebody is only browsing.
    """
    from plexora.server.providers import http as node_http
    from plexora.server.providers.node import NodeImageProvider

    provider = NodeImageProvider(binding).with_channels(
        project.image.channel_names)
    try:
        # Nobody is waiting on a thumbnail, so it does not retry -- see
        # http.speculative() -- and it does not wait long.
        with node_http.speculative():
            shapes = provider.geometry(
                timeout=_NODE_THUMBNAIL_TIMEOUT).get('level_shapes') or []
            level = _thumbnail_level(shapes)
            if level is None:
                return None
            height, width = shapes[level]
            array, _ = provider.read_region(
                level, (0, 0, width, height), [0],
                max_pixels=_NODE_THUMBNAIL_PIXELS,
                timeout=_NODE_THUMBNAIL_TIMEOUT)
    except Exception:
        # A card, not a page. A node that is down, forgotten, disconnected or
        # simply slow gets the placeholder a project with no image gets, and
        # the rest of the grid draws.
        return None
    return array[0] if array.ndim == 3 else array


def _thumbnail_level(level_shapes):
    """Which pyramid level to make a thumbnail from, or None.

    `level_shapes` is [[height, width], ...] finest first, as the node reports
    it -- every level's own dimensions rather than width >> level, because real
    pyramids are not all exact halvings.

    Coarsest first, so the answer is the smallest level that is still worth
    looking at: both dims >= 200, the same band the local path picks from. The
    budget is the part the local path does not need, and it is checked before
    the >= 200 rule rather than after -- a level too big to carry is not a
    candidate at all, however good it would look.
    """
    coarsest_first = range(len(level_shapes) - 1, -1, -1)
    affordable = [index for index in coarsest_first
                  if level_shapes[index][0] * level_shapes[index][1]
                  <= _NODE_THUMBNAIL_PIXELS]
    for index in affordable:
        if all(d >= 200 for d in level_shapes[index]):
            return index
    # Nothing in that band fits, so the coarsest level that does. Mushy beats
    # absent; only an image whose smallest level is itself over the budget --
    # a big one written with no pyramid at all -- gets no thumbnail.
    return affordable[0] if affordable else None


def get_ome_metadata(datasource_name):
    global metadata
    # `metadata` is {} (not None) when the OME-XML fails to parse, so it was
    # never a reliable loadedness signal either -- use _loaded_source.
    if _loaded_source != loaded_scope(datasource_name):
        load_datasource(datasource_name)
    return _with_pixel_size(metadata, datasource_name)


def _as_plain_metadata(raw):
    """The metadata payload as a dict, whatever the reader handed back.

    An OME-TIFF's is an `ome_types` Pixels model; every other format's is
    already the flat `{physical_size_x, physical_size_x_unit, ...}` dict. The
    route used to do this conversion on the way out, which meant nothing
    server-side could look at the values -- and the overlay below has to.
    """
    if raw is None:
        return {}
    if hasattr(raw, "model_dump"):
        return raw.model_dump(mode="json")
    if hasattr(raw, "dict"):
        return raw.dict()
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def _with_pixel_size(raw, datasource_name):
    """The metadata payload, with the project's own calibration laid over it.

    Three states reach the viewer, and it has to be able to tell them apart --
    the scale bar counts pixels in one, microns in the other two, and the
    calibration control only offers itself in one:

    - **manual** -- somebody typed it. Overwrites whatever the file said,
      because that is what typing it meant.
    - **metadata** -- the file states a physical size and nothing has
      overridden it.
    - neither key present -- there is no calibration at all, which is the
      state a pixel scale bar exists for.

    Read off the in-memory config rather than the project on disk: this runs on
    the metadata request of every page load, and it is the same entry
    `load_config` already put there.
    """
    from plexora.server.models.project import normalize_pixel_size

    payload = _as_plain_metadata(raw)
    entry = (config or {}).get(datasource_name) or {}
    manual_z = normalize_pixel_size(entry.get("pixelSizeZ"))
    if manual_z:
        # The z twin, for a volume: what somebody typed over what the file says.
        payload["physical_size_z"] = manual_z["value"]
        payload["physical_size_z_unit"] = manual_z["unit"]
        payload["pixel_size_z_source"] = manual_z.get("source") or "manual"
    elif payload.get("physical_size_z"):
        payload["pixel_size_z_source"] = "metadata"
    manual = normalize_pixel_size(entry.get("pixelSize"))
    if manual:
        payload["physical_size_x"] = manual["value"]
        payload["physical_size_x_unit"] = manual["unit"]
        payload["physical_size_y"] = manual["value"]
        payload["physical_size_y_unit"] = manual["unit"]
        # What the RECORD says it is, not "manual" because it was recorded.
        # The two are different evidence -- a value read out of a Xenium run's
        # own manifest is not a number somebody typed for an uncalibrated
        # import -- and the viewer's calibration control reads the difference.
        # `normalize_pixel_size` already defaults an unlabelled one to manual,
        # which is what every entry written before this said.
        payload["pixel_size_source"] = manual.get("source") or "manual"
        return payload
    try:
        stated = float(payload.get("physical_size_x"))
    except (TypeError, ValueError):
        stated = 0.0
    if stated > 0:
        payload["pixel_size_source"] = "metadata"
    return payload


def _image_channel_stem(filePath):
    """The base a generated channel key is built from, for any image format.

    `_parse_channel` reads the trailing "_<N>" off a channel key to get the
    channel index, so every format has to arrive at one of these -- the suffix
    vocabulary is the only part that differs.
    """
    return re.sub(
        r'\.ome\.tiff|\.ome\.tif|\.ome\.zarr|\.tiff|\.tif|\.zarr|\.png'
        r'|\.qptiff|\.svs|\.ndpis|\.ndpi|\.scn|\.mrxs|\.bif|\.svslide|\.jpeg|\.jpg'
        r'|\.dcm|\.dicom|\.ims'
        r'|\.czi|\.nd2|\.lif|\.lof|\.xlef|\.vsi|\.ets|\.oir|\.oib|\.oif'
        r'|\.dv|\.r3d|\.mcd|\.zvi|\.lsm|\.kfb|\.approx',
        '', Path(filePath).name, flags=re.IGNORECASE)


def _convert_focus_folder(filePath):
    """`convertOmeTiff`'s image branch for a Xenium morphology folder.

    The same facts, read off a `FocusPyramid` instead of a zarr group. Nothing
    is derived and nothing is written: the instrument writes each file
    pyramidal, so the levels that exist already reach one tile.
    """
    from plexora.server.utils import xenium_focus

    pyramid = xenium_focus.open_focus(filePath)
    found = xenium_focus.geometry(pyramid)
    stem = _image_channel_stem(filePath)
    return {
        'maxLevel': found['levels'],
        'tileHeight': found['tile_height'],
        'tileWidth': found['tile_width'],
        'height': found['height'],
        'width': found['width'],
        'num_channels': found['num_channels'],
        'channel_names': [f"{stem}_{i}" for i in range(found['num_channels'])],
        'image_kind': 'ome_tiff',
    }


def _convert_zarr_image(filePath, dataDirectory=None, progress_callback=None):
    """`convertOmeTiff`'s image branch for an OME-Zarr store.

    The same facts, read from NGFF metadata instead of TIFF tags -- plus the one
    thing a TIFF import never has to decide. A store may legally carry a single
    resolution level, and serving one means decoding the full-resolution plane
    for every zoomed-out tile; so when the levels that exist do not reach far
    enough out, the missing coarse ones are derived into the project directory
    once, here, and recorded for `LocalImageProvider` to open alongside the
    source. Only the missing ones: level 0 is never copied.

    `dataDirectory` is where they go. Without one (a caller that only wants the
    geometry) nothing is derived and the store is served as it stands.
    """
    from plexora.server.utils import ome_zarr

    pyramid = ome_zarr.open_image(filePath)
    extension = None
    if dataDirectory and ome_zarr.needs_extension(pyramid):
        extension = ome_zarr.build_extension(
            pyramid, ome_zarr.extension_path(dataDirectory),
            progress_callback=progress_callback)
        if extension:
            pyramid = ome_zarr.open_image(filePath, extension=extension)

    stem = _image_channel_stem(filePath)
    num_channels = int(pyramid[0].shape[0])
    channel_info = {
        'maxLevel': len(pyramid),
        # The virtual 1024 grid, exactly as the TIFF group branch below uses:
        # a tile request is a slice, and it does not have to land on a chunk.
        'tileHeight': 1024,
        'tileWidth': 1024,
        'height': int(pyramid[0].shape[-2]),
        'width': int(pyramid[0].shape[-1]),
        'num_channels': num_channels,
        'channel_names': [f"{stem}_{i}" for i in range(num_channels)],
        'image_kind': 'ome_zarr',
    }
    if extension:
        channel_info['imagePyramid'] = str(extension)
        channel_info['imagePyramidKey'] = ome_zarr._source_key(filePath)
    # A store with a z or t axis records it, as a TIFF, DICOM or Imaris stack
    # does: the edit page and the agent read a project's shape from here.
    from plexora.server.volume.sources.ngff import needs_volume_extension, open_ngff_volume

    try:
        source = open_ngff_volume(filePath)
    except Exception:
        source = None
    if source is not None:
        try:
            channel_info.update(_volume_fields(source.volume))
            # Small enough a plane to zoom out to, too large a stack for any
            # 3-D view: where its coarse levels go is recorded now, and they
            # are derived for every plane when it is first opened
            # (LocalImageProvider._open_volume).
            if dataDirectory and not extension and needs_volume_extension(source):
                channel_info['imagePyramid'] = str(ome_zarr.extension_path(dataDirectory))
                channel_info['imagePyramidKey'] = ome_zarr._source_key(filePath)
        finally:
            source.close()
    return channel_info


def _convert_brightfield_image(filePath, dataDirectory=None, progress_callback=None,
                               detection=None, as_fluorescence=False):
    """`convertOmeTiff`'s image branch for a file whose pixels are RGB.

    Two outcomes, one reader. Brightfield -- the normal one -- records
    `image_kind='brightfield'` and a single servable layer keyed `rgb`, which
    is what makes the viewer draw true colour instead of three additive
    channels on black. Fluorescence, reached only when the user has overridden
    the detector, records an ordinary `ome_tiff` project of three channels:
    the same pyramid, read through the same CYX views, by code that never
    learns the samples were interleaved. That is the honest reading of "this
    file is three markers that happen to be stored as RGB", and it is why the
    override needs no separate pipeline.

    `num_channels` is 3 in both cases -- it counts the planes the pyramid has,
    which is what a node's geometry check compares against. How many layers
    the *viewer* draws is `channel_names`, and for brightfield that is one.
    """
    # Every open here is closed before returning, as `_convert_format_image`
    # does: a slide's file left to the garbage collector stays locked on
    # Windows after the import has finished with it.
    pyramid = brightfield.open_rgb(filePath)
    try:
        extension = None
        if dataDirectory and brightfield.needs_extension(pyramid):
            # Only a slide written with no usable pyramid gets here: `open_rgb`
            # serves a virtual halving chain off whatever levels the file has, and
            # a scanner's own pyramid covers the whole zoom range. So importing a
            # 300 MB SVS writes nothing, and importing a flat 40000px RGB TIFF
            # derives the coarse levels once.
            extension = brightfield.build_extension(
                pyramid, brightfield.extension_path(dataDirectory),
                progress_callback=progress_callback)
            if extension:
                pyramid.close()
                pyramid = brightfield.open_rgb(filePath, extension=extension)

        stem = _image_channel_stem(filePath)
        channel_info = {
            'maxLevel': len(pyramid),
            'tileHeight': brightfield.TILE_SIZE,
            'tileWidth': brightfield.TILE_SIZE,
            'height': int(pyramid[0].shape[-2]),
            'width': int(pyramid[0].shape[-1]),
            'num_channels': int(pyramid[0].shape[0]),
        }
    finally:
        pyramid.close()
    if as_fluorescence:
        channel_info['channel_names'] = [f"{stem}_{i}" for i in range(3)]
        channel_info['image_kind'] = 'ome_tiff'
    else:
        channel_info['channel_names'] = [brightfield.RGB_CHANNEL_KEY]
        channel_info['image_kind'] = brightfield.BRIGHTFIELD
    if detection is not None:
        channel_info['imageTypeDetected'] = detection.verdict
        channel_info['imageTypeReason'] = detection.reason
        channel_info['imageTypeConfidence'] = detection.confidence
    if extension:
        channel_info['imagePyramid'] = str(extension)
        channel_info['imagePyramidKey'] = \
            segmentation_pyramid.source_fingerprint(filePath)
    return channel_info


def _convert_dicom_image(filePath, dataDirectory=None, progress_callback=None,
                         detection=None, as_brightfield=False):
    """`convertOmeTiff`'s image branch for a DICOM whole-slide image.

    Two outcomes and one reader, the same shape as `_convert_brightfield_image`
    -- but the choice is made further up, because a DICOM slide states how many
    samples its pixels have and that is not negotiable. A monochrome multiplex
    slide read "as brightfield" would have to borrow three of its markers and
    call them red, green and blue, so that combination is refused rather than
    served wrong; the override is still meaningful in the other direction and
    for a colour slide, which reads as three planes exactly as an RGB TIFF
    does.

    `num_channels` counts the planes the pyramid has -- 36 for a t-CyCIF slide,
    3 for H&E -- which is what a node's geometry check compares against. How
    many layers the *viewer* draws is `channel_names`, and for brightfield that
    is one.
    """
    from plexora.server.utils import dicom_wsi

    pyramid = dicom_wsi.open_image(filePath, rgb=as_brightfield)
    if as_brightfield and not pyramid.is_color:
        paths = int(pyramid[0].shape[0])
        raise ValueError(
            f"This DICOM slide is monochrome with {paths} optical "
            f"path{'s' if paths != 1 else ''}, so it cannot be read as one "
            "colour image -- an optical path is a marker, not the red, green "
            "or blue of a camera. Leave the image type on Auto or "
            "Fluorescence.")

    extension = None
    if dataDirectory and dicom_wsi.needs_extension(pyramid):
        # Rare for DICOM: the format exists to be tiled, and an exporter that
        # wrote a pyramid at all wrote the whole chain. This covers the slide
        # saved at a single resolution, where every zoomed-out tile would
        # otherwise resample the entire slide.
        extension = dicom_wsi.build_extension(
            pyramid, dicom_wsi.extension_path(dataDirectory),
            progress_callback=progress_callback)
        if extension:
            pyramid = dicom_wsi.open_image(filePath, extension=extension,
                                           rgb=as_brightfield)

    stem = _image_channel_stem(filePath)
    num_channels = int(pyramid[0].shape[0])
    channel_info = {
        'maxLevel': len(pyramid),
        'tileHeight': dicom_wsi.TILE_SIZE,
        'tileWidth': dicom_wsi.TILE_SIZE,
        'height': int(pyramid[0].shape[-2]),
        'width': int(pyramid[0].shape[-1]),
        'num_channels': num_channels,
    }
    if pyramid.is_color and as_brightfield:
        channel_info['channel_names'] = [brightfield.RGB_CHANNEL_KEY]
        channel_info['image_kind'] = brightfield.BRIGHTFIELD
    else:
        # Either a fluorescence slide (N optical paths, N layers) or a colour
        # one the user overrode to fluorescence -- the same three planes the
        # `.rgb` seam reads, presented through the same CYX views by code that
        # never learns the samples were interleaved.
        channel_info['channel_names'] = [f"{stem}_{i}" for i in range(num_channels)]
        channel_info['image_kind'] = dicom_wsi.IMAGE_KIND
    # Reported even when it is 1, alongside `imageTypeConfidence` and on the
    # same terms: what the conversion learned, for whoever asked it. `ImageSpec`
    # stores neither, so the fact a person needs -- that this slide has more
    # than one focal plane and they are seeing the middle one -- travels in the
    # detection reason, which the edit page shows. Z is pinned there (see
    # dicom_wsi.open_image) and never becomes channels.
    channel_info['focalPlanes'] = int(pyramid.focal_plane_count)
    if pyramid.focal_plane_count > 1:
        # A slide's focal planes are a z-stack: recorded as one
        # (plexora/server/volume/sources/dicom.py), its default plane the
        # middle one this pyramid already reads. A colour slide's too, whose
        # planes are then shown one at a time (`Volume.color`).
        from plexora.server.volume.sources.dicom import describe_volume

        try:
            volume = describe_volume(
                pyramid, color=channel_info['image_kind'] == brightfield.BRIGHTFIELD)
        except Exception:
            volume = None
        if volume is not None:
            channel_info.update(_volume_fields(volume))
    if detection is not None:
        channel_info['imageTypeDetected'] = detection.verdict
        channel_info['imageTypeReason'] = detection.reason
        channel_info['imageTypeConfidence'] = detection.confidence
    if extension:
        channel_info['imagePyramid'] = str(extension)
        channel_info['imagePyramidKey'] = \
            segmentation_pyramid.source_fingerprint(filePath)
    return channel_info


def _convert_format_image(filePath, dataDirectory=None, progress_callback=None,
                          detection=None, as_brightfield=False, index=0):
    """`convertOmeTiff`'s image branch for a microscope's or slide scanner's
    own format (Zeiss CZI, Nikon ND2, Leica LIF, Olympus VSI, ...).

    `_convert_dicom_image`'s shape and for the same reasons: the file says
    whether its samples are a colour picture, so a channel stack read "as
    brightfield" is refused rather than served as three borrowed markers, and a
    colour scan read as fluorescence is its three planes. A file written
    without a pyramid (ND2, LIF, OIR, DeltaVision) gets its coarse levels
    derived once into the project folder; a z-stack or time series is recorded
    as one when its planes can be served from the file
    (plexora/server/volume/sources/formats.py), and otherwise shows its middle
    plane.

    `index` is which image of a file holding several (`formats.describe(path)
    .images`); it is recorded as `imageIndex` only for such a file, so the
    record of a file holding one image is what it always was.
    """
    from plexora.server.utils import formats

    pyramid = formats.open_image(filePath, index=index)
    try:
        if as_brightfield and not pyramid.is_color:
            channels = int(pyramid[0].shape[0])
            raise ValueError(
                f"This {pyramid.format_name} image has {channels} channel"
                f"{'s' if channels != 1 else ''}, not a colour picture, so it cannot "
                "be read as one colour image. Leave the image type on Auto or "
                "Fluorescence.")
        extension = None
        if dataDirectory and formats.needs_extension(pyramid):
            extension = formats.build_extension(
                pyramid, formats.extension_path(dataDirectory),
                progress_callback=progress_callback)
            if extension:
                pyramid.close()
                pyramid = formats.open_image(filePath, extension=extension, index=index)
        stem = _image_channel_stem(filePath)
        several = len(pyramid.reader.images) > 1
        num_channels = int(pyramid[0].shape[0])
        channel_info = {
            'maxLevel': len(pyramid),
            'tileHeight': brightfield.TILE_SIZE,
            'tileWidth': brightfield.TILE_SIZE,
            'height': int(pyramid[0].shape[-2]),
            'width': int(pyramid[0].shape[-1]),
            'num_channels': num_channels,
        }
        if pyramid.is_color and as_brightfield:
            channel_info['channel_names'] = [brightfield.RGB_CHANNEL_KEY]
            channel_info['image_kind'] = brightfield.BRIGHTFIELD
        else:
            channel_info['channel_names'] = [f"{stem}_{i}" for i in range(num_channels)]
            channel_info['image_kind'] = formats.IMAGE_KIND
        channel_info['focalPlanes'] = int(pyramid.z_count)
        if pyramid.z_count > 1 or pyramid.t_count > 1:
            from plexora.server.volume.sources.formats import describe_volume

            try:
                volume = describe_volume(
                    pyramid, color=channel_info['image_kind'] == brightfield.BRIGHTFIELD)
            except Exception:
                volume = None
            if volume is not None:
                channel_info.update(_volume_fields(volume))
        if detection is not None:
            channel_info['imageTypeDetected'] = detection.verdict
            channel_info['imageTypeReason'] = detection.reason
            channel_info['imageTypeConfidence'] = detection.confidence
        if several:
            channel_info['imageIndex'] = int(pyramid.image_index)
        if extension:
            channel_info['imagePyramid'] = str(extension)
            key = segmentation_pyramid.source_fingerprint(filePath)
            # Another image of the same file is another pyramid.
            channel_info['imagePyramidKey'] = (f"{key}:image{pyramid.image_index}"
                                               if key and pyramid.image_index else key)
        return channel_info
    finally:
        pyramid.close()


def _convert_remote_tiff_image(filePath, dataDirectory=None, progress_callback=None,
                               detection=None, effective=None, z_semantics=None,
                               t_semantics=None):
    """`convertOmeTiff`'s channel-stack branch for a TIFF at a web address.

    The same record the local branch writes, with the one difference every
    streamed reader has: the levels are the virtual halving chain
    `tiff_region.open_image` serves (on a 1024 grid), so a file written flat
    gets its coarse levels derived into the project once, the way a flat
    brightfield slide does, rather than having every zoomed-out tile decode
    the whole plane over a network. A planar file called brightfield goes to
    `_convert_brightfield_image`, exactly as locally.
    """
    from plexora.server.utils import tiff_region

    # A z-stack or time series read as one (volume/sources/tiff.py), its
    # planes served by rectangle over the same halving chain -- recorded the
    # way the local branch records one. None for a planar file and for a
    # stack whose z holds imaging cycles, which keep the reading below.
    if effective != brightfield.BRIGHTFIELD:
        from plexora.server.volume.sources import tiff as tiff_volume

        try:
            source = tiff_volume.open_tiff_volume(
                filePath, z_choice=z_semantics, t_choice=t_semantics, new_import=True)
        except Exception:
            source = None
        if source is not None:
            try:
                channel_info = _describe_volume_plane(source, filePath)
            finally:
                source.close()
            channel_info['image_kind'] = 'ome_tiff'
            if detection is not None:
                channel_info['imageTypeDetected'] = detection.verdict
                channel_info['imageTypeReason'] = detection.reason
                channel_info['imageTypeConfidence'] = detection.confidence
            return channel_info

    pyramid = tiff_region.open_image(filePath)
    try:
        planes = int(pyramid[0].shape[0])
        if effective == brightfield.BRIGHTFIELD and planes >= 3:
            pyramid.close()
            return _convert_brightfield_image(
                filePath, dataDirectory, progress_callback, detection=detection)
        extension = None
        if dataDirectory and tiff_region.needs_extension(pyramid):
            extension = _build_tiff_extension(
                pyramid, Path(dataDirectory) / "tiff_pyramid.zarr", progress_callback)
            if extension:
                pyramid.close()
                pyramid = tiff_region.open_image(filePath, extension=extension)
        stem = _image_channel_stem(filePath)
        channel_info = {
            'maxLevel': len(pyramid),
            'tileHeight': brightfield.TILE_SIZE,
            'tileWidth': brightfield.TILE_SIZE,
            'height': int(pyramid[0].shape[-2]),
            'width': int(pyramid[0].shape[-1]),
            'num_channels': planes,
            'channel_names': [f"{stem}_{i}" for i in range(planes)],
            'image_kind': 'ome_tiff',
        }
    finally:
        pyramid.close()
    depth, middle = tiff_region.focal_planes(filePath)
    if depth > 1:
        channel_info['focalPlanes'] = int(depth)
        channel_info['focalPlane'] = int(middle)
    if detection is not None:
        channel_info['imageTypeDetected'] = detection.verdict
        channel_info['imageTypeReason'] = detection.reason
        channel_info['imageTypeConfidence'] = detection.confidence
    if extension:
        channel_info['imagePyramid'] = str(extension)
        channel_info['imagePyramidKey'] = \
            segmentation_pyramid.source_fingerprint(filePath)
    return channel_info


def _build_tiff_extension(pyramid, dest, progress_callback=None):
    from plexora.server.utils import ome_zarr

    return ome_zarr.build_extension(pyramid, dest, progress_callback=progress_callback)


def _describe_local_tiff(series, stem_source):
    """The geometry `convertOmeTiff` records for a local channel-stack TIFF.

    Channel keys are stemmed from `stem_source`, the file the user picked --
    describing a pyramidized copy must not turn `slide_0` into
    `slide.pyramid_0`.
    """
    from plexora.server.providers.local import flat_tile_grid

    channels = zarr.open(series.aszarr())
    if isinstance(channels, zarr.Array):
        max_level = 1
        shape = channels.shape
        chunks = flat_tile_grid(channels.chunks, shape)
    else:
        max_level = len(channels)
        shape = _zarr_level(channels, 0).shape
        chunks = (1, 1024, 1024)
    stem = _image_channel_stem(stem_source)
    return {
        'maxLevel': max_level,
        'tileHeight': chunks[-2],
        'tileWidth': chunks[-1],
        'height': shape[1],
        'width': shape[2],
        'num_channels': shape[0],
        'channel_names': [f"{stem}_{i}" for i in range(shape[0])],
        'image_kind': 'ome_tiff',
    }


def _describe_compressed_copy(copy, stem_source):
    """`_describe_local_tiff` for a compressed pyramidized copy
    (`image_pyramid.APPROX_SUFFIX`), read through its formats reader
    (server/utils/formats/approx.py) as everything after registration reads
    it: recorded as that kind, keys stemmed from `stem_source`."""
    from plexora.server.utils import approximate_image, formats

    pyramid = formats.open_image(copy)
    try:
        channels = int(pyramid[0].shape[0])
        stem = _image_channel_stem(stem_source)
        return {
            'maxLevel': len(pyramid),
            'tileHeight': approximate_image.TILE,
            'tileWidth': approximate_image.TILE,
            'height': int(pyramid[0].shape[-2]),
            'width': int(pyramid[0].shape[-1]),
            'num_channels': channels,
            'channel_names': [f"{stem}_{i}" for i in range(channels)],
            'image_kind': formats.IMAGE_KIND,
        }
    finally:
        pyramid.close()


def _describe_chained_tiff(filePath):
    """`_describe_local_tiff` for a file read through `tiff_region.open_image`
    (`tiff_series.needs_region_reader`): the geometry of the halving chain its
    tiles are served on."""
    from plexora.server.providers.local import image_geometry

    found = image_geometry(filePath)
    stem = _image_channel_stem(filePath)
    return {
        'maxLevel': found['levels'],
        'tileHeight': found['tile_height'],
        'tileWidth': found['tile_width'],
        'height': found['height'],
        'width': found['width'],
        'num_channels': found['num_channels'],
        'channel_names': [f"{stem}_{i}" for i in range(found['num_channels'])],
        'image_kind': 'ome_tiff',
    }


def _image_pyramid_reporter(stage_callback=None, progress_callback=None):
    """`(stage, report)` for converting one image, over IMAGE_PYRAMID_STAGES.

    Every move goes to the import rail (`layer_jobs.registration_progress`,
    a no-op outside a registration with a token) and to `stage_callback` /
    `progress_callback` when a caller passed them.
    """
    from plexora.server.models import layer_jobs

    def on_change(percent, key, message):
        layer_jobs.registration_progress(percent, 100, label=message, stage=key)
        if progress_callback is not None:
            try:
                progress_callback(percent, 100)
            except Exception:
                pass

    stage, report = _staged_reporter(IMAGE_PYRAMID_STAGES, on_change)

    def staged(key, detail=None):
        # A level counter ("level 2 of 6") stays on the bar for the tile
        # reports that follow it, rather than replacing one tick.
        stage(key, detail, sticky=detail is not None and key == "building")
        if stage_callback is not None:
            stage_callback(key)

    return staged, report


def _pyramidized_copy(filePath, dataDirectory, stage, report, volume_description=None,
                      compress=None):
    """The pyramidized copy of the flat image at `filePath`: adopted, or built.

    `compress` is the kind asked for: True the compressed copy
    (`image_pyramid.APPROX_SUFFIX`, where `image_pyramid.compressible`), False
    the exact one, None "whichever is there, else the setting's"
    (`image_pyramid.compress_default`). A copy of the kind asked for is
    adopted; asked for one kind with only the other there, it is built.

    Raises `PyramidError` (a ValueError, which the import routes turn into a
    400 sentence) when there is nowhere with room to write it or the build
    fails; nothing is left under the copy's name either way.
    """
    from plexora.datasource import _channel_names_from_image_metadata

    report_ = image_pyramid.flat_image_report(
        filePath, threshold=0, all_pages=bool(volume_description),
        planes=image_pyramid.stack_planes(volume_description)) or {}
    channels = int(report_.get("channels") or 0)
    names = None
    if channels and not volume_description:
        try:
            names = _channel_names_from_image_metadata(filePath, channels)
        except Exception:
            names = None
    physical = brightfield.physical_metadata(filePath)
    if not volume_description:
        # On the website the page builds a picked image's copy with its own
        # workers, into the browser's storage (providers/browser.py). A copy
        # already beside the original (a folder picked whole, where the
        # desktop app made one) or in the project is adopted first.
        from plexora.server.providers import browser as browser_provider

        if browser_provider.is_page_file(filePath):
            found = image_pyramid.find_derived_image(filePath, dataDirectory)
            if found is not None:
                return found
        built = browser_provider.page_pyramid(
            filePath, name=image_pyramid.derived_output_path(filePath).name,
            spec=lambda: image_pyramid.page_build(filePath, channel_names=names, physical=physical),
            progress=report, stage=stage)
        if built is not None:
            return built
    wanted = image_pyramid.compress_default() if compress is None else bool(compress)
    compressed = wanted and bool(report_.get("compressible"))
    output = report_.get("compressed_bytes_estimate") if compressed else report_.get("output_bytes_estimate")
    needed = int(output or 0) + int(report_.get("scratch_bytes_estimate", 0))
    # Built by Python on the website (the page took no part): written into the
    # tab's memory, so refused there when it cannot fit (server/utils/tab_room.py).
    from plexora.server.utils import tab_room

    tab_room.check_build(needed, "This image's pyramid")
    where = image_pyramid.resolve_derived_image(
        filePath, dataDirectory, needed_bytes=needed, compressed=compressed,
        either=compress is None)
    if where.existing is not None:
        return where.existing
    if not where.writable:
        raise image_pyramid.PyramidError(where.reason)
    _log.info("Building a %spyramid for %s (one-time) -> %s", "compressed " if compressed else "",
              Path(filePath).name, where.target)
    image_pyramid.pyramidize_image(
        filePath, where.target,
        channel_names=names,
        physical=physical,
        progress_callback=report,
        stage_callback=stage,
        volume_description=volume_description,
        compress=compressed,
    )
    return where.target


def _volume_fields(volume) -> dict:
    """What registering a volume records about it (ImageSpec's volume fields)."""
    return {
        'imageAxes': volume.axes.spelled,
        'imageShape': dict(volume.shape),
        'imageDefaultView': volume.default_view.token(),
        'imageZSemantics': volume.z_semantics if volume.depth > 1
        or 'z' in volume.stored_axes else None,
        'imageTSemantics': volume.t_semantics if volume.frames > 1
        or 't' in volume.stored_axes else None,
    }


def _describe_volume_plane(source, stem_source):
    """`_describe_local_tiff`'s fields for a volume, read off its default plane."""
    from plexora.server.providers.local import flat_tile_grid

    default = source.volume.default_view
    pyramid = source.plane_pyramid(default.t, default.z)
    if isinstance(pyramid, zarr.Array):
        max_level = 1
        chunks = flat_tile_grid(pyramid.chunks, pyramid.shape)
    else:
        max_level = len(list(pyramid))
        chunks = (1, 1024, 1024)
    stem = _image_channel_stem(stem_source)
    volume = source.volume
    info = {
        'maxLevel': max_level,
        'tileHeight': chunks[-2],
        'tileWidth': chunks[-1],
        'height': volume.height,
        'width': volume.width,
        'num_channels': volume.channels,
        'channel_names': [f"{stem}_{i}" for i in range(volume.channels)],
        'image_kind': 'ome_tiff' if volume.source_kind == 'ome_tiff' else volume.source_kind,
    }
    info.update(_volume_fields(volume))
    return info


def _convert_ims_image(filePath):
    """What registering an Imaris .ims file records (plexora/server/volume/sources/ims.py)."""
    from plexora.server.volume.sources.ims import open_ims_volume

    source = open_ims_volume(filePath)
    try:
        info = _describe_volume_plane(source, filePath)
        info['image_kind'] = 'ims'
        info['imageTypeDetected'] = brightfield.FLUORESCENCE
        info['imageTypeReason'] = "an Imaris file stores fluorescence channels"
        if source.volume.is_planar:
            for key in ('imageAxes', 'imageShape', 'imageDefaultView',
                        'imageZSemantics', 'imageTSemantics'):
                info.pop(key, None)
        return info
    finally:
        source.close()


#: `pyramidize` answers that name the kind of copy (the Import dialog's
#: switch): the compressed one, or the exact one. True and None leave the
#: kind to whatever copy is there, else to the setting.
PYRAMIDIZE_KINDS = {"compressed": True, "exact": False}


def convertOmeTiff(filePath, channelFilePath=None, dataDirectory=None, isLabelImg=False,
                   progress_callback=None, segmentation_mode_=segmentation_pyramid.DEFAULT_MODE,
                   image_type=None, stage_callback=None, label_geometry=None,
                   pyramidize=None, z_semantics=None, t_semantics=None,
                   image_levels=None, image_index=0):
    """What registering an image records about it.

    `image_index` is which image of a microscope file holding several
    (server/utils/formats: a CZI's scenes, a LIF's images, ...); every other
    format holds one and ignores it.

    `pyramidize` is for a large multiplex TIFF written with one resolution
    level (`image_pyramid.pyramid_gaps`). None and True write a pyramidized
    copy once -- beside the original, or under `dataDirectory` when that
    folder cannot take it -- and describe the COPY, adding `imageCopy` and
    `imageSourceKey`; a copy already there is adopted, and a new one is the
    kind the setting names (`image_pyramid.compress_default`).
    "compressed" and "exact" (PYRAMIDIZE_KINDS) ask for that kind of copy.
    False describes the original as it is. The original is never written to.
    Every other format ignores it.

    `image_type` is the user's override -- 'brightfield', 'fluorescence', or
    None for "decide". It changes how the file is READ, never what is in it:
    nothing here writes to `filePath`, and re-registering under the other
    answer produces the other reading of the same bytes.

    `label_geometry` is `{width, height, transform | pixel_size}` and is
    needed only when the mask source is a table of boundary polygons, which
    states where its cells are but not how big the picture they sit in is.
    `start_segmentation_job` resolves it from the project.

    `image_levels` is the reference image's level count, for a 3-D label
    volume's pyramid to go as coarse as the image's (a 2-D mask ignores it).

    `z_semantics`/`t_semantics` answer whether a TIFF's stored z/t axis is a
    depth stack / time series (`depth`/`time`) or imaging cycles to fold into
    channels (`cycle`); None applies the import rule in
    plexora/server/volume/sources/tiff.py. A volume records `imageAxes`,
    `imageShape`, `imageDefaultView` and the two semantics.
    """
    channel_info = {}
    channelNames = []

    # image is a normal channel?
    if isLabelImg == False:
        from plexora.server.utils import dicom_wsi, ome_zarr, xenium_focus

        # A Xenium `morphology_focus/` folder: several one-channel OME-TIFFs
        # that are one image. First, because every test below it reads a FILE
        # -- the zarr check, the brightfield detector and the TIFF open would
        # each fail differently on a directory.
        if xenium_focus.is_focus_dir(filePath):
            return _convert_focus_folder(filePath)

        if ome_zarr.is_zarr_image_path(filePath):
            return _convert_zarr_image(filePath, dataDirectory, progress_callback)

        # Before the TIFF detector, which would try to open a .dcm as a TIFF.
        # DICOM states its own acquisition mode in every instance header, so
        # detection here is a metadata read rather than the ladder of guesses
        # a TIFF needs -- but it produces the same Detection, flows through the
        # same override, and records the same three fields.
        from plexora.server.volume.sources import ims as _ims

        if _ims.is_ims_path(filePath):
            return _convert_ims_image(filePath)

        if dicom_wsi.is_dicom_path(filePath):
            detection = dicom_wsi.detect_image_type(filePath)
            effective = image_type or detection.verdict
            return _convert_dicom_image(
                filePath, dataDirectory, progress_callback, detection=detection,
                as_brightfield=(effective == brightfield.BRIGHTFIELD))

        # A microscope's or slide scanner's own format (server/utils/formats):
        # it states whether its samples are a colour picture, and the TIFF
        # detector below cannot open it.
        from plexora.server.utils import formats

        if formats.handles(filePath):
            detection = formats.detect_image_type(filePath, index=image_index)
            effective = image_type or detection.verdict
            return _convert_format_image(
                filePath, dataDirectory, progress_callback, detection=detection,
                as_brightfield=(effective == brightfield.BRIGHTFIELD), index=image_index)

        # Detected even when the user has already chosen, so the edit page can
        # show what the file looks like next to what was asked for -- and so a
        # project imported under an override still records why the override was
        # or was not the obvious answer.
        detection = brightfield.detect_image_type(filePath)
        effective = image_type or detection.verdict
        if brightfield.is_rgb_layout(filePath):
            # Interleaved samples cannot be read as (channel, y, x) by the
            # branch below -- it would record the image's height as its channel
            # count -- so this path is taken for the fluorescence override too.
            return _convert_brightfield_image(
                filePath, dataDirectory, progress_callback, detection=detection,
                as_fluorescence=(effective != brightfield.BRIGHTFIELD))
        from plexora.server.utils import tiff_region, tiff_series

        if providers.is_remote_locator(filePath):
            # A TIFF at a web address: the same decisions, read tile by tile
            # (tifffile's zarr view below cannot read a streamed file).
            return _convert_remote_tiff_image(
                filePath, dataDirectory, progress_callback, detection=detection,
                effective=effective, z_semantics=z_semantics, t_semantics=t_semantics)

        stage, report = _image_pyramid_reporter(stage_callback, progress_callback)
        stage("opening")
        # The website's shared open (`tiff_region.open_tiff`): the import's
        # inspection walked this file's directories already.
        channel_io = tiff_region.open_tiff(filePath)
        try:
            # Axes-aware, so an ImageJ hyperstack registers as the channel
            # stack it is rather than as `shape[0]` channels of height
            # `shape[1]`. Identity for a CYX series -- see
            # server/utils/tiff_series.py. Taken before the brightfield guard
            # below because the plane count that guard tests is the flattened
            # one.
            series = tiff_series.channel_series(channel_io)
            if (effective == brightfield.BRIGHTFIELD
                    and int(series.shape[0]) >= 3):
                # A planar file the user (or the OME metadata) calls
                # brightfield: three separate planes that mean red, green and
                # blue. Same reader, which handles planar sources as well as
                # interleaved ones. Guarded on the plane count because a
                # brightfield reading of a two-plane image has nothing to put
                # in the third sample.
                tiff_region.close_tiff(channel_io)
                return _convert_brightfield_image(
                    filePath, dataDirectory, progress_callback, detection=detection)

            stage("inspecting")
            # A single-channel Z-stack was collapsed to its middle plane by
            # `channel_series` above. Read off the ORIGINAL either way: a
            # pyramidized copy holds the plane that was kept, not the stack.
            depth, middle = tiff_series.focal_planes(channel_io)
            # A z-stack or time series read as one (plexora/server/volume):
            # channels are the panel, not panel x planes, and every plane is
            # kept. None for a planar file and for a stack whose z/t holds
            # imaging cycles, which keep the flattened reading below.
            from plexora.server.volume.sources import tiff as tiff_volume

            described = tiff_volume.describe(
                channel_io, channel_io.series[0], path=filePath,
                z_choice=z_semantics, t_choice=t_semantics, new_import=True)
            volume_description = None
            if described is not None:
                volume, layout = described
                source = tiff_volume.TiffVolumeSource(
                    filePath, channel_io, channel_io.series[0], layout, volume)
                channel_info = _describe_volume_plane(source, filePath)
                volume_description = {
                    "page_axes": [[name, size] for name, size in layout],
                    "physical": {k: v for k, v in tiff_volume.page_layout(
                        channel_io, channel_io.series[0])[2].items()},
                }
                gaps = image_pyramid.pyramid_gaps(
                    (len(channel_io.series[0].pages), volume.height, volume.width),
                    channel_info['maxLevel'], channel_io.series[0].dtype,
                    # One frame's stack: frames are read one at a time.
                    planes=volume.depth)
            elif tiff_series.needs_region_reader(series):
                # A pyramid that steps by 4, or channels stored as one page's
                # samples: described as the halving chain the provider serves
                # (`tiff_region.open_image`), and never copied -- the copy's
                # builder reads a page per channel.
                channel_info = _describe_chained_tiff(filePath)
                gaps = ()
            else:
                channel_info = _describe_local_tiff(series, filePath)
                gaps = image_pyramid.pyramid_gaps(
                    (channel_info['num_channels'], channel_info['height'],
                     channel_info['width']),
                    channel_info['maxLevel'], series.dtype)
                # A stack folded into channels: say so, so the project
                # remembers it was read as cycles and not as depth.
                found = tiff_volume.page_layout(channel_io, channel_io.series[0])
                if found is not None:
                    sizes = tiff_volume.sizes_of(found[0])
                    if sizes["z"] > 1:
                        channel_info['imageZSemantics'] = 'cycle'
                    if sizes["t"] > 1:
                        channel_info['imageTSemantics'] = 'cycle'
        finally:
            tiff_region.close_tiff(channel_io)

        if gaps and pyramidize is not False:
            copy = _pyramidized_copy(filePath, dataDirectory, stage, report,
                                     volume_description=volume_description,
                                     compress=PYRAMIDIZE_KINDS.get(pyramidize))
            if str(copy).lower().endswith(image_pyramid.APPROX_SUFFIX):
                channel_info = _describe_compressed_copy(copy, filePath)
            elif volume_description:
                from plexora.server.volume.sources.tiff import open_tiff_volume

                copied = open_tiff_volume(copy, z_choice=z_semantics, t_choice=t_semantics,
                                          new_import=True)
                try:
                    channel_info = _describe_volume_plane(copied, filePath)
                finally:
                    copied.close()
            else:
                with tf.TiffFile(str(copy), is_ome=False) as copy_io:
                    channel_info = _describe_local_tiff(
                        tiff_series.channel_series(copy_io), filePath)
            channel_info['imageCopy'] = str(copy)
            channel_info['imageSourceKey'] = \
                segmentation_pyramid.source_fingerprint(filePath)
            stage("registering")
        # Recorded on the same terms the DICOM path records it: `ImageSpec`
        # stores neither field, so this is what the conversion learned, for
        # whoever asked it -- and it is the difference between "this image has
        # one channel" and "this image has one channel because thirteen other
        # focal depths of it were set aside".
        if depth > 1:
            channel_info['focalPlanes'] = int(depth)
            channel_info['focalPlane'] = int(middle)
        return channel_info

    # segmentation mask. `channelFilePath` is accepted for call-site
    # compatibility but no longer read: the mask's own geometry is all the
    # conversion needs, and opening the (much larger) channel image here just
    # to discard it cost a file handle per import.
    else:
        from plexora.server.utils import boundary_mask

        # A segmentation stated as polygons rather than as pixels. First,
        # because every branch of `resolve_outline_segmentation` opens the
        # source as a raster and a parquet would fail somewhere inside the
        # TIFF reader with nothing useful to say.
        if boundary_mask.is_boundary_source(filePath):
            if not label_geometry:
                raise ValueError(
                    f"{Path(filePath).name} states cell boundaries, not "
                    "pixels. Drawing them needs the reference image's size "
                    "and the registration that puts them in it, and this "
                    "call supplied neither.")
            return {'segmentation': boundary_mask.resolve_mask(
                filePath, dataDirectory, geometry=label_geometry,
                progress_callback=progress_callback,
                stage_callback=stage_callback,
            )}

        write_path = resolve_outline_segmentation(
            filePath, dataDirectory, progress_callback=progress_callback,
            mode=segmentation_mode_, stage_callback=stage_callback,
            image_levels=image_levels,
        )
        return {'segmentation': write_path}


_segmentation_jobs = {}
_segmentation_job_locks = {}
_segmentation_job_locks_guard = threading.Lock()


def _segmentation_job_lock_for(datasource_name):
    with _segmentation_job_locks_guard:
        if datasource_name not in _segmentation_job_locks:
            _segmentation_job_locks[datasource_name] = threading.Lock()
        return _segmentation_job_locks[datasource_name]


def _patch_config_segmentation(datasource_name, segmentation_path, status,
                               segmentation_source=None, config_file=None):
    # The same lock every other writer takes -- this runs on the segmentation
    # job's thread, so it can land on top of a request saving an edit.
    #
    # `config_file` is captured when the job STARTS and passed in, never
    # re-resolved here. This runs minutes later on a background thread, and
    # `Project.config_path_for` answers "which registry holds this name right
    # now" -- which is a different question by then if the data directory has
    # moved, and in a test suite is a different directory entirely. A job
    # patches the registry it was started from or it patches nothing.
    config_file = config_file or Project.config_path_for(datasource_name)
    if not paths.is_writable(config_file.parent):
        # A shared project's registry entry is not ours to patch. The derived
        # mask still went to a root this user can write (see
        # paths.derived_root); what cannot be recorded is the pointer to it,
        # so the conversion is redone next time rather than silently half-done.
        return False
    with config_transaction():
        cfg = read_config(config_file)
        if datasource_name not in cfg:
            return False  # datasource was deleted while the job was running
        entry = cfg[datasource_name]
        if (segmentation_source is not None
                and str(entry.get('segmentationSource') or '') != str(segmentation_source)):
            # The mask was removed, replaced or read as an image while this
            # job was converting it. Writing it back would put a mask on a
            # sample whose user just took it off.
            return False
        entry['segmentation'] = segmentation_path
        entry['segmentation_status'] = status
        _record_mask_scale(entry, segmentation_path)
        if segmentation_source is not None:
            # Record which source this derived file came from, so a later load
            # can confirm it is still current with a stat rather than by
            # re-deriving or re-sampling pixels (see refresh_segmentation_mapping).
            entry['segmentationSource'] = str(segmentation_source)
            entry['segmentationSourceKey'] = segmentation_pyramid.source_fingerprint(
                segmentation_source
            )
        write_config(config_file, cfg)
    return True


def _attached_mask(datasource_name, config_file):
    """`(source, status, mode)` of the mask a project's registry names now,
    or None when it names none (or the project has gone)."""
    try:
        entry = read_config(config_file).get(datasource_name)
    except Exception:  # noqa: BLE001 -- an unreadable registry names nothing
        return None
    if not entry or not entry.get('segmentationSource'):
        return None
    return (str(entry['segmentationSource']), entry.get('segmentation_status'),
            entry.get('segmentationMode') or segmentation_pyramid.DEFAULT_MODE)



# --------------------------------------------------------------------------
# Staged progress
#
# A percentage on its own cannot describe this job honestly. The tile loop is
# the only part with a countable total, and everything before it -- deciding
# whether the supplied mask is servable as-is (which in outline mode reads
# sampled pixel windows), adopting a pyramid somebody already derived, probing
# shape and dtype, and above all the full-plane read, measured at 60 s for the
# Orion mask and 179 s streaming -- ran with the bar reading zero. Users read
# that as a hang, and said so.
#
# So each stage owns a BAND of the bar. A stage with a countable total maps its
# own fraction into its band; a stage without one still moves the bar to the
# foot of its band and names itself. The bar therefore leaves zero on the first
# tick and never sits at one number for minutes without saying what it is
# doing. Bands are ordered and contiguous, and the last one ends at 100.
# --------------------------------------------------------------------------

#: The steps of turning a flat multiplex image into a pyramidized copy and
#: registering it, as bands of one bar. `building` is nearly all of the time:
#: every tile of every level is produced and compressed in it, and it reports
#: per tile. The dialog shows each key as one step of the row's sub-rail.
IMAGE_PYRAMID_STAGES = {
    "opening": (0, 3, "Opening the source image"),
    "inspecting": (3, 6, "Checking the image's dimensions"),
    "preparing": (6, 10, "Preparing to read"),
    "building": (10, 90, "Building pyramid levels"),
    "writing": (90, 96, "Finalizing the file"),
    "registering": (96, 99, "Registering the image"),
}

#: stage key -> (start %, end %, what to tell the user)
SEGMENTATION_STAGES = {
    "loading": (0, 4, "Opening the segmentation mask"),
    "inspecting": (4, 10, "Checking the mask's dimensions"),
    "preparing": (10, 30, "Reading the mask"),
    "building": (30, 92, "Building the tiled pyramid"),
    "writing": (92, 99, "Writing the pyramid"),
}


def _staged_reporter(stages, on_change):
    """Turn stage names and per-stage fractions into one monotone percentage.

    `on_change(percent, stage, message)` is called only when the integer
    percent, the stage or the message actually changes -- the tile loop
    reports once per written tile, which is thousands of calls on a large
    pyramid.

    Returns `(stage, report)`: `stage(key, detail=None, sticky=False)` enters
    a stage, and `report(done, total)` moves within the current one. A
    `sticky` detail replaces the stage's label for the reports that follow it
    ("Building pyramid levels, level 2 of 6 (41%)") until the next `stage`.
    """
    state = {"key": None, "percent": -1, "message": None, "sticky": None}

    def emit(percent, key, detail=None):
        percent = max(0, min(99, int(percent)))
        # Monotone: a stage that reports fewer tiles than the last tick, or a
        # band entered late, must never walk the bar backwards.
        percent = max(percent, state["percent"])
        if detail is None:
            label = state["sticky"] or stages.get(key, (0, 0, key))[2]
            message = f"{label} ({percent}%)"
        else:
            message = detail
        if (percent == state["percent"] and key == state["key"]
                and message == state["message"]):
            return
        state["percent"], state["key"], state["message"] = percent, key, message
        on_change(percent, key, message)

    def stage(key, detail=None, sticky=False):
        state["sticky"] = detail if sticky else None
        start = stages.get(key, (0, 0, ""))[0]
        emit(start, key, None if sticky else detail)

    def report(done, total):
        key = state["key"] or next(iter(stages))
        start, end, _ = stages.get(key, (0, 100, ""))
        fraction = (done / total) if total else 0.0
        emit(start + (end - start) * max(0.0, min(1.0, fraction)), key)

    return stage, report



#: The phases of preparing a project's cell table, as bands of one bar. Same
#: shape and same reasoning as SEGMENTATION_STAGES: `metadata` walks a
#: multi-image table's obs and `preparing` reads the marker matrix a block at a
#: time, and neither used to say anything at all -- the form simply sat there,
#: which is what made "Still reading the data file" the only feedback a user
#: ever got out of this path.
TABLE_STAGES = {
    "opening": (0, 3, "Opening the data file"),
    "metadata": (3, 8, "Reading metadata"),
    "subset": (8, 15, "Mapping cells to images"),
    "coordinates": (15, 22, "Detecting coordinates"),
    "identifiers": (22, 30, "Reading cell identifiers"),
    "preparing": (30, 85, "Reading marker values"),
    "loading": (85, 97, "Building the spatial index"),
    "finalizing": (97, 99, "Finalizing workspace"),
}

_table_jobs = {}


#: The steps of opening a project, as bands of one bar, keyed by which parts
#: the project has. The table dominates when there is one -- a large .h5ad is
#: minutes -- and its own TABLE_STAGES reading fills its band.
LOAD_STAGES = {
    "table": "Loading the cell table",
    "segmentation": "Opening the segmentation mask",
    "image": "Opening the image",
}
_LOAD_WEIGHTS = {"table": 70, "segmentation": 5, "image": 25}

_load_jobs = {}


class LoadProgress:
    """Where one `load_datasource` has got to, for `get_load_status`.

    The load itself stays synchronous -- tiles wait on load_lock, and a route
    that reloads still validates inline. This only gives the viewer something
    to show while the request that triggered it is outstanding: before it,
    opening an image read from the web was ten seconds of an empty canvas
    with nothing on screen to say anything was happening.

    Remote reads add `downloaded_bytes`, the network traffic since the load
    began (remote_store.bytes_fetched), because a byte count that moves is the
    one honest progress signal an open with no known total has.
    """

    def __init__(self, datasource_name):
        self.name = datasource_name
        self.steps = []
        self.remote = False
        self.baseline = 0
        self.project = None
        self.timer = None

    def begin(self, project, table=True):
        from plexora.telemetry.dataset import LoadTimer

        self.project = project
        self.timer = LoadTimer()
        self.steps = (["table"] if project.has_table and table else []) + [
            "segmentation", "image"]
        sources = (getattr(project.image, "src", None),
                   getattr(project.dataset, "src", None) if project.has_table else None)
        self.remote = any(providers.is_remote_locator(src) for src in sources if src)
        if self.remote:
            from plexora.server.utils import remote_store

            self.baseline = remote_store.bytes_fetched()
        _load_jobs[self.name] = {
            "status": "pending", "stage": None, "stage_label": "Opening",
            "progress": 0, "band": (0, 0), "remote": self.remote,
            "baseline": self.baseline, "started_at": time.time(),
        }

    def stage(self, key):
        if self.timer is not None:
            self.timer.stage(key)
        record = _load_jobs.get(self.name)
        if record is None:
            return
        total = sum(_LOAD_WEIGHTS[s] for s in self.steps) or 1
        start = 0
        for step in self.steps:
            if step == key:
                break
            start += _LOAD_WEIGHTS[step]
        low = int(100 * start / total)
        high = int(100 * (start + _LOAD_WEIGHTS.get(key, 0)) / total)
        record.update(stage=key, stage_label=LOAD_STAGES.get(key, key),
                      progress=low, band=(low, high))

    def finish(self, error=None):
        self._report(error)
        if self.name not in _load_jobs:
            return
        # `remote` and `baseline` outlive the load: the first tiles of a web
        # image still come over the network after it, and the chip keeps
        # counting through them.
        _load_jobs[self.name] = {
            "status": "error" if error else "ready",
            "stage": "failed" if error else "ready",
            "stage_label": "Failed" if error else "Ready",
            "progress": 100,
            "error": str(error) if error else None,
            "remote": self.remote,
            "baseline": self.baseline,
        }


    def _report(self, error):
        """Optional telemetry: the load's outcome and stage bands, and on
        success a few O(1) facts for the dataset descriptor (plexora/telemetry/
        dataset.py). Never raises; a no-op when telemetry is off."""
        try:
            from plexora.telemetry import dataset as telemetry_dataset

            facts = {"remote": self.remote}
            if error is None:
                facts["node_backed"] = bool(_remote)
                # Only from an array already in memory: asking a lazy remote
                # overview for its dtype is what downloads it.
                lazy = getattr(zarray, "_array", True) is None
                facts["dtype"] = None if lazy else getattr(getattr(zarray, "dtype", None),
                                                           "name", None)
                facts["rows"] = len(datasource) if datasource is not None else None
            telemetry_dataset.on_load_finished(self.name, self.project, self.timer,
                                               error, facts)
        except Exception:
            pass


def get_load_status(datasource_name):
    """Where opening `datasource_name` has got to; "ready" when nothing is.

    "ready" for a project with no record, like get_table_job_status: the
    browser may ask before the request doing the work has begun.
    """
    record = _load_jobs.get(datasource_name)
    if record is None:
        answer = {"status": "ready", "progress": 100, "stage": "ready",
                  "stage_label": "Ready", "error": None}
        return _with_table_behind(datasource_name, answer)
    if record.get("status") != "pending":
        answer = {k: v for k, v in record.items() if k != "baseline"}
        if record.get("remote"):
            from plexora.server.utils import remote_store

            answer["downloaded_bytes"] = max(
                0, remote_store.bytes_fetched() - record.get("baseline", 0))
        return _with_table_behind(datasource_name, answer)
    low, high = record.get("band", (0, 0))
    progress = record.get("progress", 0)
    message = record.get("stage_label", "")
    if record.get("stage") == "table":
        table = _table_jobs.get(datasource_name) or {}
        if table.get("status") == "pending":
            fraction = (table.get("progress") or 0) / 100
            progress = int(low + (high - low) * fraction)
            message = table.get("stage_label") or message
    answer = {
        "status": "pending",
        "stage": record.get("stage"),
        "stage_label": record.get("stage_label"),
        "progress": progress,
        "message": message,
        "remote": record.get("remote", False),
        "elapsed_s": round(time.time() - record.get("started_at", time.time()), 1),
        "error": None,
    }
    if record.get("remote"):
        from plexora.server.utils import remote_store

        answer["downloaded_bytes"] = max(
            0, remote_store.bytes_fetched() - record.get("baseline", 0))
    # A reload of an open project is pending too, and a page following its
    # cells must not read their absence as their arrival.
    return _with_table_behind(datasource_name, answer)


def _with_table_behind(datasource_name, answer):
    """`answer` plus `table` -- the table's own reading -- while it is still
    loading behind an open viewer (the project is open, its cells are not),
    or why it never landed."""
    scope = loaded_scope(datasource_name)
    if scope in _table_pending:
        answer = dict(answer)
        answer["table"] = dict(get_table_job_status(datasource_name),
                               status="pending")
    elif scope in _table_failed and _loaded_source == scope:
        answer = dict(answer)
        answer["table"] = {"status": "error", "progress": 100, "stage": "failed",
                           "stage_label": "Failed", "error": _table_failed[scope]}
    return answer


def table_progress(datasource_name):
    """A (stage, report) pair that writes into `datasource_name`'s job record.

    The record is polled by the browser WHILE the request that is doing the
    work is still outstanding -- the load stays synchronous, so the routes keep
    validating a user's answer and restoring the previous project exactly as
    they did. All that is added is somewhere for the work to say where it has
    got to, and waitress is multi-threaded, so the poll is answered while the
    save is still running.
    """
    def on_change(percent, key, message):
        _table_jobs[datasource_name] = {
            "status": "pending",
            "progress": percent,
            "stage": key,
            "stage_label": TABLE_STAGES.get(key, (0, 0, key))[2],
            "message": message,
            "error": None,
        }

    return _staged_reporter(TABLE_STAGES, on_change)


def finish_table_job(datasource_name, error=None):
    _table_jobs[datasource_name] = {
        "status": "error" if error else "ready",
        "progress": 100,
        "stage": "failed" if error else "ready",
        "stage_label": "Failed" if error else "Ready",
        "message": str(error) if error else "Cell table ready",
        "error": str(error) if error else None,
    }


def get_table_job_status(datasource_name):
    """Where the table load has got to, or "ready" when nothing is running.

    "ready" for an unknown datasource on purpose: the browser starts polling
    the moment it posts, and may well ask before the server thread doing the
    work has reached its first stage. An absent record means "nothing to
    report", never "something went wrong".
    """
    return _table_jobs.get(datasource_name) or {
        "status": "ready", "progress": 100, "stage": "ready",
        "stage_label": "Ready", "message": None, "error": None,
    }


def _label_geometry_for(datasource_name, label_file):
    """The reference frame a boundary table has to be drawn into, or None.

    None for an ordinary raster mask, which carries its own geometry. Failing
    to resolve one for a table that needs it is NOT raised here: the job
    reports it as the mask's error, where the import page and the edit page
    both already show it, rather than as a 500 on whichever request happened
    to attach the mask.
    """
    from plexora.server.utils import boundary_mask

    if not boundary_mask.is_boundary_source(label_file):
        return None
    project = Project.find(datasource_name)
    if project is None:
        return None
    try:
        return boundary_mask.geometry_for(project, label_file)
    except ValueError:
        return None


def _image_levels_for(datasource_name):
    """The project's image level count, or None: what a 3-D label volume's
    pyramid is built down to."""
    project = Project.find(datasource_name)
    if project is None:
        return None
    try:
        return int(project.image.max_level or 0) or None
    except (AttributeError, TypeError, ValueError):
        return None


def start_segmentation_job(datasource_name, label_file, data_directory,
                           mode=segmentation_pyramid.DEFAULT_MODE):
    """Convert a label mask into the layer the viewer draws, on a background
    thread, so the request that triggers it never blocks on the conversion.

    That conversion is tens of seconds on a large mask, so both import flows
    start it the moment their first form page is submitted and then report
    progress out of get_segmentation_job_status() while the user works through
    the second page.
    """
    lock = _segmentation_job_lock_for(datasource_name)
    if not lock.acquire(blocking=False):
        return  # already running for this datasource
    # Resolved NOW, on the request's thread, while the data root is still the
    # one this project was opened from. See _patch_config_segmentation.
    config_file = Project.config_path_for(datasource_name)
    # Same reason, for the same reason: a boundary table says where its cells
    # are and nothing about the picture they sit in, so the answer has to be
    # read off the project -- and by the time this job runs, the project it
    # was started for may not be the one that is open.
    label_geometry = _label_geometry_for(datasource_name, label_file)
    image_levels = _image_levels_for(datasource_name)
    # Reading this costs a header parse, and it is the only chance to explain
    # *why* a mask the user thinks is ready is being converted anyway.
    work = describe_segmentation_work(label_file, mode)
    _segmentation_jobs[datasource_name] = {
        "status": "pending",
        "error": None,
        "progress": 0,
        "stage": "loading",
        "stage_label": SEGMENTATION_STAGES["loading"][2],
        # `work` says WHY a mask the user thinks is ready is being converted
        # anyway, so it leads; the stage says what is happening right now.
        "message": work,
    }

    #: The mask that replaced this one while it converted, still waiting for
    #: a conversion of its own -- the replacement's job was refused by the
    #: lock above ("already running"), so this one starts it on the way out.
    follow_up = []

    def _stale():
        """Whether the project no longer names this file as its mask -- it
        was removed, replaced, or read as an image while this converted. The
        derived file stays (a cache); the record is not this job's to write."""
        attached = _attached_mask(datasource_name, config_file)
        if attached is not None and attached[0] == str(label_file):
            return False
        if attached is not None and attached[1] == "pending":
            follow_up.append(attached)
        return True

    def on_change(percent, key, message):
        record = _segmentation_jobs.get(datasource_name)
        if record is None:
            return
        record["progress"] = percent
        record["stage"] = key
        record["stage_label"] = SEGMENTATION_STAGES.get(key, (0, 0, key))[2]
        record["message"] = message

    # One bar for every run of the job: on the website it runs again each
    # time it looks in on the page's build (below).
    stage, report = _staged_reporter(SEGMENTATION_STAGES, on_change)
    runs = 0

    def _run():
        from plexora.server.providers.browser import PageBuilding

        nonlocal runs
        runs += 1
        # Without threads the job gives the worker back while the page builds
        # the mask's pyramid, rather than wait inside it (`_page_holds`).
        if not _work.threaded():
            _page_holds.set(False)
        # A run looking in again says only how far the build is.
        again = runs > 1
        quiet_stage = (lambda key, *rest, **named: None if key in ("loading", "inspecting")
                       else stage(key, *rest, **named)) if again else stage
        queued_again = False
        try:
            quiet_stage("loading")
            try:
                result = convertOmeTiff(
                    label_file,
                    dataDirectory=data_directory,
                    isLabelImg=True,
                    progress_callback=report,
                    stage_callback=quiet_stage,
                    segmentation_mode_=mode,
                    label_geometry=label_geometry,
                    image_levels=image_levels,
                )
            except PageBuilding:
                if _stale():
                    _segmentation_jobs.pop(datasource_name, None)
                    return
                # Requests are answered before it runs again; the page's
                # answer to its next look waits for the build to end.
                _work.spawn(_run, name=f"segmentation-{datasource_name}")
                queued_again = True
                return
            # The record first, then the job's own "ready": a mask removed or
            # replaced between the check and the write keeps the patch from
            # landing (it compares the record's source), and a "ready" written
            # before it would go on serving the mask that was taken off.
            # A patch that did not land is asked about again: a shared
            # registry this user cannot write refuses it too, and that mask
            # is still this project's to serve.
            stale = _stale()
            if not stale and not _patch_config_segmentation(
                    datasource_name, result["segmentation"], "ready",
                    segmentation_source=label_file, config_file=config_file):
                stale = _stale()
            if stale:
                _segmentation_jobs.pop(datasource_name, None)
                return
            _segmentation_jobs[datasource_name] = {
                "status": "ready",
                "error": None,
                "segmentation": result["segmentation"],
                # Carried with the path because the viewer adopts the mask
                # without a reload, and a finer mask is a differently sized
                # tile source (see viewerManager.load_label_image).
                "scale": segmentation_pyramid.generated_mask_scale(
                    result["segmentation"]) or 1,
                "progress": 100,
                "stage": "ready",
                "stage_label": "Ready",
                "message": "Segmentation mask ready",
            }
            # Reloaded only if this is still the project being viewed AND the
            # registry it was started against is still the one in force. This
            # job outlives a great deal -- a delete, a switch to another
            # project, a change of data directory -- and a background thread
            # that reloads "the project called X" against whatever registry
            # happens to be current is a thread that can adopt somebody else's.
            #
            # Asked under load_lock. A first open that is still running --
            # seconds, for an image read from the web -- has already read the
            # mask as pending and not yet set `source`, so an unlocked check
            # skipped the reload and that open then kept "no mask" until the
            # page was refreshed: every mask tile a 500. Waiting for it means
            # `source` is settled before it is compared.
            #
            # A reload that fails is not the mask's failure: the conversion
            # and the record above stand, and the next open picks the mask up.
            # The reload's own error (an image briefly unreadable, a node
            # refusing the table) is recorded by load_datasource itself;
            # letting it reach the handler below took a good mask off.
            try:
                with load_lock:
                    if (source == datasource_name
                            and Project.config_path_for(datasource_name) == config_file
                            and Project.find(datasource_name) is not None):
                        load_datasource(datasource_name, reload=True)
            except Exception as exc:
                _log.warning("%s: reloading after the mask converted failed -- %s",
                             datasource_name, exc)
        except Exception as exc:
            if _stale():
                _segmentation_jobs.pop(datasource_name, None)
                return
            _segmentation_jobs[datasource_name] = {
                "status": "error",
                "error": str(exc),
                "progress": 0,
                "stage": "failed",
                "stage_label": "Failed",
                "message": "Segmentation mask failed",
            }
            _patch_config_segmentation(
                datasource_name, None, "error", segmentation_source=label_file,
                config_file=config_file,
            )
        finally:
            if not queued_again:
                lock.release()
                # Not `source`: that is the module's loaded-project global, which
                # the completion handler above compares against, and a loop
                # variable of the same name would make it a local of `_run`.
                for replacement, _status, wanted_mode in follow_up:
                    start_segmentation_job(datasource_name, replacement,
                                           data_directory, wanted_mode)

    # Named so a test teardown (conftest `_finish_layer_builds`) can find and
    # join it while PLEXORA_DATA_PATH still points at that test's root.
    _work.spawn(_run, name=f"segmentation-{datasource_name}")


def get_segmentation_job_status(datasource_name):
    if datasource_name in _segmentation_jobs:
        return _segmentation_jobs[datasource_name]
    entry = get_config().get(datasource_name, {})
    if _waits_for_open(entry, datasource_name):
        # A mask left unconverted -- at a web address, or one whose job ended
        # with the process that started it -- and now somebody is waiting on
        # it: the viewer it was added to, the import dialog that registered
        # it, a script's `wait=True`. Its conversion starts here as it would
        # on opening the sample (`load_config`).
        load_config(datasource_name)
        if datasource_name in _segmentation_jobs:
            return _segmentation_jobs[datasource_name]
        entry = get_config().get(datasource_name, {})
    # Fall back to config.json's persisted status (server restarted mid-job,
    # or this process never ran the job -- e.g. multi-worker deployment).
    status = entry.get("segmentation_status", "ready")
    return {
        "status": status,
        "error": None,
        "progress": 100 if status == "ready" else 0,
        # A restarted server has no record of which phase the job was in, so it
        # says so rather than guessing: the client shows an unnamed stage
        # instead of asserting one that may be minutes out of date.
        "stage": "ready" if status == "ready" else None,
        "stage_label": "Ready" if status == "ready" else None,
        "message": None,
        # Reported here as well as in the in-memory record above, because the
        # viewer takes the finished mask on without reloading the page and needs
        # the path to do it. This branch is the one a restarted server serves,
        # and a viewer that got no path here would have no way to pick the mask
        # up short of the reload this replaced.
        "segmentation": entry.get("segmentation"),
        "scale": int(entry.get("segmentationScale") or 1),
    }


def logTransform(csvPath, skip_columns=[]):
    df = pl.read_csv(csvPath)
    transform_cols = [c for c in df.columns if c not in skip_columns]
    df = df.with_columns([pl.col(c).log1p().alias(c) for c in transform_cols])
    df.write_csv(csvPath)

