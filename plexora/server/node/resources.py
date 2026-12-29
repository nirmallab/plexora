"""What a node is serving, and the state each of those things is in.

A node is a Plexora process with the viewer, the project registry and the
plugin store all switched off. It has no config.json, no SQLite, no figures and
no ROIs -- it holds files and answers questions about them. That is the whole
of the "singular Plexora database" rule: application truth lives on the
primary, and a node never becomes a second place where a project is described.

So this module is deliberately not `data_model`. Two differences follow from
one fact -- a node serves SEVERAL resources at once:

- **No module globals for "the loaded one".** There is a registry keyed by
  resource id, and every read names which resource it is about. data_model's
  single-loaded-datasource globals are the right design for a viewer showing
  one project and the wrong one here.
- **The read spec arrives from the primary.** A node is told *how* to read a
  table (which matrix, which subset, which obs column is the cell id) on every
  load, and it stores that spec only for as long as the process runs. The
  project that owns those answers is on the primary, and it stays there --
  which is also why restarting a node loses nothing.

What a node DOES hold is derived: the loaded frame, the open pyramid, a tile
cache. All of it is reconstructible from the files it was pointed at, and none
of it is anybody's only copy.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from plexora.server.providers.base import (RESOURCE_KINDS, ResourceError,
                                           SpecNotLoaded, is_remote_locator)

#: How `--serve` names one resource: `kind:id=path`.
#:
#: The id is the node's own name for it and is what the primary records in the
#: project's resource binding. It is chosen by whoever starts the node rather
#: than generated, because it has to survive a restart: a node that renumbered
#: its resources on every launch would orphan every project pointing at it.
SERVE_SYNTAX = "kind:id=path"

#: What a resource is doing right now.
#:
#: Everything named on a command line is `ready` by the time the node answers
#: at all -- startup does the waiting. A resource added while the node is
#: RUNNING cannot borrow that guarantee: a raw segmentation mask has to be
#: converted before a single tile of it can be served, and on a whole-slide
#: mask that is minutes. So the state is something the node reports and a
#: caller polls, rather than something inferred from a request that hangs.
READY = "ready"
PREPARING = "preparing"
ERROR = "error"


#: How many read specs one table resource keeps loaded at once. Each is a
#: loaded frame -- for subsets of a cohort, a slide's rows each -- and one
#: evicted is loaded again by the primary on its next read (`SpecNotLoaded`),
#: so this bounds memory and costs a reload, never a wrong row.
LOADED_SPECS = 4


class UnknownResource(KeyError):
    """This node does not serve anything by that name."""


@dataclass
class LoadedSpec:
    """One read spec's loaded table: the provider and its synthesized project."""

    provider: Any
    spec: Any
    project: Any


class RWLock:
    """Many readers, one writer -- with `with lock:` still meaning "writer".

    A resource's lock exists to keep a reload from swapping the frame under
    something that is reading it. That is a writer/reader problem, and it had
    been solved with an exclusive lock, which also serialized every reader
    against every other reader. On an image node the readers are tile requests
    and the expensive per-channel work, so one channel's GaussianMixture fit --
    a second of pure CPU over an already-materialized overview, touching no
    file -- held off every tile of every channel for that second. During the
    per-channel warm that is twenty such seconds, landing exactly when a user
    has just opened a project and started to zoom.

    **This does not make tile reads parallel, and is not meant to.** The pixels
    come through a zarr view over a tifffile store, which takes its own lock
    per file; concurrent readers still queue there for the I/O itself. What
    this removes is the queueing for work that is not I/O at all.

    `__enter__` acquires the WRITE lock, so every existing `with resource.lock:`
    keeps exactly the exclusivity it was written against and only the call
    sites deliberately moved to `lock.read` become shared. Write is reentrant
    per thread, as the `RLock` it replaces was, and a thread already holding
    write may take `read` without deadlocking -- both cases are counted on the
    same depth so releasing in either order is safe.

    Writers are preferred: a reader arriving while a writer waits queues behind
    it. Without that, a steady stream of tile requests can starve a reload
    indefinitely, which is the one thing the lock was there to make safe.
    """

    __slots__ = ("_cond", "_readers", "_writer", "_depth", "_waiting_writers", "read")

    def __init__(self):
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        #: Thread ident of the writer, or None. Also the reentrancy check.
        self._writer = None
        self._depth = 0
        self._waiting_writers = 0
        #: A plain object rather than a @contextmanager generator: this is
        #: entered by many threads at once, and a generator-based context
        #: manager cannot be.
        self.read = _SharedGuard(self)

    # -- writer ------------------------------------------------------------

    def acquire_write(self):
        me = threading.get_ident()
        with self._cond:
            if self._writer == me:
                self._depth += 1
                return
            self._waiting_writers += 1
            try:
                while self._writer is not None or self._readers:
                    self._cond.wait()
            finally:
                self._waiting_writers -= 1
            self._writer = me
            self._depth = 1

    def release_write(self):
        with self._cond:
            self._depth -= 1
            if self._depth <= 0:
                self._writer = None
                self._depth = 0
                self._cond.notify_all()

    def __enter__(self):
        self.acquire_write()
        return self

    def __exit__(self, *exc):
        self.release_write()
        return False

    # -- reader ------------------------------------------------------------

    def acquire_read(self):
        me = threading.get_ident()
        with self._cond:
            if self._writer == me:
                # Already exclusive; a nested read is free and must not be
                # counted as a reader, or releasing write would leave it stuck.
                self._depth += 1
                return
            while self._writer is not None or self._waiting_writers:
                self._cond.wait()
            self._readers += 1

    def release_read(self):
        me = threading.get_ident()
        with self._cond:
            if self._writer == me:
                self._depth -= 1
                if self._depth <= 0:
                    self._writer = None
                    self._depth = 0
                    self._cond.notify_all()
                return
            self._readers -= 1
            if self._readers <= 0:
                self._readers = 0
                self._cond.notify_all()


class _SharedGuard:
    """The `lock.read` handle: a context manager, and acquire/release."""

    __slots__ = ("_lock",)

    def __init__(self, lock):
        self._lock = lock

    def acquire(self):
        self._lock.acquire_read()

    def release(self):
        self._lock.release_read()

    def __enter__(self):
        self._lock.acquire_read()
        return self

    def __exit__(self, *exc):
        self._lock.release_read()
        return False


@dataclass
class Resource:
    """One thing a node serves, and whatever it has loaded of it."""

    id: str
    kind: str
    #: What is actually served. For a mask this is the derived pyramid once
    #: `_make_mask_servable` has repointed it, which is not what anybody asked
    #: for -- see `source_path`.
    path: str
    #: The path this resource was ASKED for, before any conversion repointed
    #: it. Two things need it and neither can use `path`: the manifest, which
    #: has to record what to re-serve rather than a derived file that may have
    #: been cleaned up, and the idempotence check in `Registry.add`, which is
    #: asked about the original path every time.
    source_path: str = ""
    state: str = READY
    #: Why `state` is `error`, in a sentence worth putting in front of a user.
    error: str | None = None
    #: Whether this has been through `app._make_mask_servable`. Masks only, and
    #: the reason it is recorded rather than inferred from `path != source_path`
    #: is that the commonest good outcome of that check is no change at all --
    #: a mask that was already a servable pyramid. Without the flag, sharing
    #: such a mask twice would put it back into `preparing` and make the caller
    #: poll for a conversion that is not going to happen.
    prepared: bool = False
    #: Masks only: `file_stamp` of `source_path` when it was last prepared.
    #: `prepared` alone would outlive a mask rewritten at the same path (a
    #: segmentation re-run into the same `cell.ome.tif`), and the node would
    #: keep serving the pyramid converted from the old cells -- see
    #: `forget_rewritten_source`.
    source_stamp: str | None = None
    #: Masks only: restored from the manifest and not yet checked. Preparing it
    #: waits for the first thing that asks about it -- a status probe when a
    #: project opens, or a tile -- so a node coming back is never held up
    #: converting a mask nobody is looking at (see `api._prepare_on_first_use`).
    prepare_on_use: bool = False
    #: Masks only: "filled"/"outlines" for what `path` now holds, decided by
    #: `app._convert_mask_if_needed` and kept because that is the only moment
    #: anything reads enough of the file to know. None until preparation has
    #: run, which `state` already reports as `preparing`.
    mask_mode: str | None = None
    #: Masks only: the level count of the image this node serves at the
    #: mask's size (`app._image_levels`), which a 3-D mask's label pyramid is
    #: built down to, as the viewer's own machine builds one. None when no
    #: such image is served here.
    image_levels: int | None = None
    #: Masks only: a sentence about something that worked but is worth knowing,
    #: e.g. that the mask's folder is read-only so its pyramid lives under this
    #: node's data root instead. Shown by the CLI and the viewer; never a refusal.
    warning: str | None = None
    #: Masks only, while converting: {"stage", "done", "total"}, so a viewer
    #: waiting on the conversion can show how far along it is. None otherwise.
    progress: dict | None = None
    #: Images only: what `providers.local.detect_image_type` made of the file,
    #: and why. Recorded once when the resource is added, for the same reason
    #: `mask_mode` is: the node is the only process that can open the file, and
    #: an image's mode is not something the primary can work out from a
    #: `node://` address. It decides how this node READS the image (see
    #: `_provider_for`) and travels to the primary in `describe()` and in the
    #: geometry response, which is what lets an H&E slide served from a node
    #: come out as one colour layer instead of three additive channels.
    #:
    #: None for an image the detector could not inspect and for a snapshot with
    #: no file behind it -- absence means fluorescence, the same default the
    #: local path keeps.
    image_type: str | None = None
    image_type_reason: str | None = None
    #: Images only: which image of a microscope file holding several this
    #: resource serves (a CZI's scenes, a LIF's images: server/utils/formats),
    #: and every image the file holds, by name -- one resource per image, each
    #: under its own id (`nodes.resource_id_for(path, index)`). 0 and () for
    #: every other file.
    image_index: int = 0
    images: tuple = ()
    #: Images only: `image_pyramid.flat_image_report` for a large channel
    #: stack written with one resolution level, plus where its pyramidized
    #: copy would go -- what the primary's import dialog offers to build. None
    #: for every image that does not need one, and once the copy is served.
    pyramid: dict | None = None
    #: Bumped every time the underlying data is (re)read, so the primary can
    #: tell a cached answer from a stale one without asking what changed. The
    #: counterpart of data_model's `load_generation`, per resource rather than
    #: per process -- which is the whole reason it is per resource: a table
    #: reloading must not invalidate an image node's tile ETags.
    generation: int = 0
    provider: Any = None
    #: The in-memory snapshot this resource serves, for a node running inside
    #: the process that owns the data -- the notebook kernel (see
    #: `plexora/memory.py` and `providers/memory.py`). None for every resource
    #: that came from a file, which is every resource a `plexora node serve`
    #: has. It is what `load_table` branches on, and the only thing anywhere
    #: that distinguishes the two.
    memory: Any = None
    #: Tables only: the read spec the primary last pushed, and the synthesized
    #: project record built from it so plugin code sees the handles it expects.
    #: What a read that names no spec gets -- a primary too old to name one.
    spec: Any = None
    project: Any = None
    #: Tables only: every spec loaded lately, by `http.spec_key`, most recent
    #: last, as `LoadedSpec`s. One table file is commonly several projects (a
    #: cohort .h5ad imported once per slide, each with its own subset), all on
    #: this one resource id, so a read names the spec it means and gets that
    #: spec's rows whoever loaded since. At most `LOADED_SPECS` are kept.
    loaded_specs: "OrderedDict[str, LoadedSpec]" = field(default_factory=OrderedDict)
    #: Serializes load against read. A reload swaps the frame under whatever is
    #: reading it, and a describe() halfway through that would be describing
    #: two different tables. `with resource.lock:` is the writer -- see RWLock
    #: for why readers get their own door and what it does not buy.
    lock: "RWLock" = field(default_factory=lambda: RWLock())
    #: One lock per derived key, so two requests that miss the same cache entry
    #: at once compute it once. Worth having only because the entries are
    #: expensive: a quantization window is a full-resolution read of a whole
    #: channel plane, and doing it twice is the cost of a channel, not of a
    #: dictionary write. Guarded by `lock` when a new entry is added.
    compute_locks: dict = field(default_factory=dict)
    #: Images and masks only: the open pyramid, kept across requests because a
    #: pan is a burst of tile reads against one file and reopening a pyramidal
    #: TIFF is a directory walk each time.
    opened: Any = None
    #: Images only: the mean-pooled overview and the OME header that came out
    #: of the same open. Held together because one file read produced all three.
    opened_overview: Any = None
    opened_metadata: Any = None
    #: Per-resource derived results -- quantization windows, stats packets, GMM
    #: fits. Dropped whenever the pyramid is reopened, which is the only event
    #: that can invalidate them.
    derived: dict = field(default_factory=dict)

    @property
    def reads_colour(self) -> bool:
        """Whether this image's three samples are one picture rather than three
        channels -- what `LocalImageProvider(rgb=...)` is asked."""
        from plexora.server.models.project import IMAGE_TYPE_BRIGHTFIELD

        return self.image_type == IMAGE_TYPE_BRIGHTFIELD

    @property
    def loaded(self) -> bool:
        return self.generation > 0

    def repoint(self, path) -> None:
        """Serve a different file for this resource.

        Startup only, and in practice only for a mask: the file named on the
        command line is the operator's own, and what the tile route hands out
        is the pyramid derived from it. The provider is rebuilt rather than
        told -- it closed over the path it was constructed with.
        """
        self.path = str(path)
        self.provider = _provider_for(self.kind, self.path, rgb=self.reads_colour,
                                      image_index=self.image_index)
        self.opened = None
        if self.generation:
            # A mask served raw while it converted is now served from its
            # pyramid. New generation, so no tile or ETag from the raw reads is
            # mistaken for one of the pyramid's.
            self.generation += 1

    def forget_rewritten_source(self) -> bool:
        """Put a prepared mask back to unprepared when its file has been
        rewritten since; whether it was.

        Re-running segmentation into the same file is the normal way a mask
        changes, and sharing it again lands on `Registry.add`'s idempotent
        branch, which hands back this resource -- still pointed at the pyramid
        converted from the old cells. Undone here: served raw from the source
        again, everything opened from the old file dropped, and a new
        generation so no tile of the old cells is taken for one of the new.
        `prepare_on_use` then reconverts it on the next share, prepare or
        status probe, and the derived file left from last time is not adopted
        because it is older than the mask.

        A stat, so it is asked by the share, prepare and status routes, never
        per tile. A mask that cannot be stat'ed is left as it is.
        """
        if self.kind != "segmentation" or not self.prepared or self.memory is not None:
            return False
        stamp = file_stamp(self.source_path)
        if self.source_stamp is None or stamp is None or stamp == self.source_stamp:
            return False
        from plexora.server.node.api import _close_volumes

        with self.lock:
            if not self.prepared:
                return False
            self.prepared = False
            self.source_stamp = None
            self.prepare_on_use = True
            self.path = self.source_path
            self.provider = _provider_for(self.kind, self.path, rgb=self.reads_colour,
                                          image_index=self.image_index)
            self.opened = None
            self.opened_overview = None
            self.opened_metadata = None
            _close_volumes(self.derived)
            self.derived = {}
            self.compute_locks = {}
            self.mask_mode = None
            self.image_levels = None
            self.warning = None
            self._label_volume_held = None
            if self.generation:
                self.generation += 1
        return True

    def _label_volume_facts(self):
        """`LabelVolume.describe()` for a mask served as a label volume, else
        None. Kept per path: `/hello` asks on every handshake."""
        path = str(self.path or "")
        held = getattr(self, "_label_volume_held", None)
        if held is not None and held[0] == path:
            return held[1]
        from plexora.server.volume import labels as volume_labels

        facts = None
        if path and volume_labels.is_label_volume(path):
            try:
                facts = volume_labels.open_label_volume(path).describe()
            except Exception:  # noqa: BLE001 -- a store mid-write says nothing yet
                return None
        self._label_volume_held = (path, facts)
        return facts

    def describe(self) -> dict:
        """What `/hello` says about this resource."""
        fingerprint = None
        try:
            fingerprint = self.provider.fingerprint()
        except Exception:  # pragma: no cover - an unreadable file at handshake
            fingerprint = None
        described = {
            "id": self.id,
            "kind": self.kind,
            "generation": self.generation,
            "loaded": self.loaded,
            # What a caller polls between sharing a mask and attaching it. Sent
            # for every resource, not only the ones that can be anything but
            # ready, so a primary reading `/hello` never has to know which
            # kinds convert.
            "state": self.state,
            "error": self.error,
            "fingerprint": fingerprint.to_dict() if fingerprint is not None else None,
        }
        if self.kind == "segmentation":
            # Which kind of mask this is, so the primary records the matching
            # `segmentationMode` rather than assuming the default. The two
            # render differently and neither fails: a filled pyramid drawn as
            # outlines has the shader trace the boundary of each cell's
            # interior, and an outline mask drawn as filled has it trace the
            # boundary of each stroke and hollow it out. Wrong pictures, no
            # errors -- so the node, which is the only process that can read
            # the file, says which it is.
            #
            # Read off `mask_mode` rather than out of the file, because the
            # file only answers for masks Plexora wrote. A user's own servable
            # label pyramid -- the input that costs no conversion at all, and
            # so the one a node is likeliest to be handed -- carries no marker,
            # and reporting None for it had the primary write no
            # `segmentationMode`, which the viewer reads as outlines and draws
            # as solid blobs. `_make_mask_servable` knows the answer for every
            # mask, marker or not, and it is a handshake cheaper besides: this
            # used to open a TIFF per resource per `/hello`.
            #
            # A mask still converting, or one whose conversion failed, has no
            # mode yet and reports None. `state` is what says so.
            described["mask_mode"] = self.mask_mode
            # Additive, like `image_type`: an older node omits both and the
            # primary shows neither.
            described["warning"] = self.warning
            described["progress"] = self.progress
            # A 3-D mask (a label volume: one id per cell across planes) says
            # so, with its extent, and the primary reads it as one
            # (providers/node.NodeLabelVolume, `/volume/info`'s ndim). Absent
            # for a 2-D mask -- and from an older node, which served a 3-D
            # mask flattened anyway.
            facts = self._label_volume_facts()
            if facts is not None:
                described["label_volume"] = facts
        if self.kind == "image":
            # A flat image's pyramidization offer, and how far a build of it
            # has got. Additive, like everything else here: an older node
            # omits both and the primary never offers.
            described["pyramid"] = self.pyramid
            described["progress"] = self.progress
            # Which way this node is reading the pixels, on the same terms as
            # `mask_mode` above and for the same reason: three interleaved
            # samples are a legal way to write an H&E slide and a legal way to
            # write a 3-plex panel, the file is the only thing that can tell
            # them apart, and this is the only process that can read the file.
            #
            # Additive, with no API_VERSION bump. A node too old to say it
            # omits the key and the primary keeps its old behaviour, which is
            # to record an ordinary channel stack.
            described["image_type"] = self.image_type
            described["image_type_reason"] = self.image_type_reason
            # Which image of a file holding several, and what the file holds:
            # the primary offers each image as a sample, and checks a node it
            # asked for image k actually serves image k (an older node omits
            # both and serves the first).
            described["image_index"] = self.image_index
            if len(self.images) > 1:
                described["images"] = list(self.images)
        return described


def node_image_dir(resource_id) -> Path:
    """Where this node keeps an image's pyramidized copy when the image's own
    folder is read-only: under the node's data root, on the machine the data
    is on, one folder per resource (two samples' `image.tif` are two files)."""
    from plexora import paths

    return paths.data_root() / "node-images" / str(resource_id)


def note_flat_image(resource) -> None:
    """Serve a finished pyramidized copy of this image if there is one, or
    record the offer to build one if it needs it.

    Header reads only. Adopting here is what makes a node restored from its
    manifest -- which records the ORIGINAL path -- come back serving the copy
    it built last time rather than offering to build it again.
    """
    from plexora.server.utils import image_pyramid

    resource.pyramid = None
    if resource.reads_colour or resource.memory is not None:
        return
    source = resource.source_path or resource.path
    try:
        report = image_pyramid.flat_image_report(source)
        if report is None:
            return
        # A copy of either kind (compressed or exact) is served as it is.
        where = image_pyramid.resolve_derived_image(
            source, node_image_dir(resource.id), either=True,
            compressed=bool(report.get("compressible")) and image_pyramid.compress_default())
    except Exception:  # noqa: BLE001 -- an offer, never a reason to refuse the file
        return
    if where.existing is not None:
        serve_image_copy(resource, where.existing)
        return
    resource.pyramid = {**report, "output": str(where.target),
                        "output_name": where.target.name}


def serve_image_copy(resource, copy) -> None:
    """Serve `copy` -- the pyramidized copy of this image -- from now on.

    Everything opened or derived from the original goes with it: the copy is
    the same pixels, but a pyramid with different levels; `repoint` bumps
    the generation of a loaded resource, which is what tells the primary its
    cached tiles are stale.
    """
    resource.repoint(copy)
    resource.opened_overview = None
    resource.opened_metadata = None
    resource.derived = {}
    resource.pyramid = None


class Registry:
    """Every resource one node process serves."""

    def __init__(self):
        self._resources: dict[str, Resource] = {}
        self._lock = threading.RLock()

    def add(self, kind: str, resource_id: str, path: str,
            state: str = READY, image_index: int = 0) -> Resource:
        """Serve one more file, or return the one already serving it.

        Adding the same `(kind, id, path)` twice is a no-op rather than a
        refusal. A resource id is derived from the file's own path (see
        `nodes.share_path`), so a user reopening a project, retrying after a
        dropped tunnel, or opening a second tab all ask for exactly the
        resource this node is already serving -- and a refusal there is one the
        caller can neither act on nor distinguish from a genuine clash.

        `image_index` is which image of a microscope file holding several an
        image resource serves (each image is a resource of its own).
        """
        try:
            image_index = int(image_index or 0)
        except (TypeError, ValueError):
            raise ResourceError(f"{image_index!r} is not an image number") from None
        kind = (kind or "").strip().lower()
        if kind not in RESOURCE_KINDS:
            raise ResourceError(
                f"{kind!r} is not a resource kind. Use one of: "
                f"{', '.join(RESOURCE_KINDS)}.")
        _refuse_web_address(path)
        resource_id = (resource_id or "").strip()
        if not resource_id:
            raise ResourceError(f"a resource needs an id -- write it as {SERVE_SYNTAX}")
        resolved = Path(path).expanduser()
        if not resolved.exists():
            raise ResourceError(f"there is nothing at {resolved}")

        with self._lock:
            existing = self._resources.get(resource_id)
            if existing is not None:
                if (existing.kind == kind and existing.source_path == str(resolved)
                        and existing.image_index == image_index):
                    return existing
                raise ResourceError(
                    f"this node already serves a different resource called "
                    f"{resource_id!r}")
            resource = Resource(id=resource_id, kind=kind, path=str(resolved),
                                source_path=str(resolved), state=state)
            if kind == "image":
                resource.images = _image_names(str(resolved))
                if image_index and not image_index < len(resource.images):
                    raise ResourceError(
                        f"{resolved.name} holds {max(len(resource.images), 1)} "
                        f"image(s); there is no image {image_index + 1}")
                resource.image_index = image_index
                detection = _detect_image_type(str(resolved), image_index)
                if detection is not None:
                    resource.image_type = detection.verdict
                    resource.image_type_reason = detection.reason
            resource.provider = _provider_for(kind, str(resolved),
                                              rgb=resource.reads_colour,
                                              image_index=resource.image_index)
            if kind == "image":
                note_flat_image(resource)
            self._resources[resource_id] = resource
            return resource

    def add_memory(self, kind: str, resource_id: str, snapshot) -> Resource:
        """Serve something this process is holding, rather than a file.

        The counterpart of `add` for a node running inside the process that owns
        the data -- the notebook kernel. Two differences, both structural rather
        than convenience:

        There is no path to check for existence. `path` is set to
        `memory://<id>` so that the several diagnostics printing it say
        something true, and `api._file_fingerprint` deliberately fails to stat
        it -- which is what keeps the on-disk quantization-window store away
        from an array that can change between notebook cells.

        `prepared` is True on arrival. A mask on disk has to be read, and
        usually converted, before a tile of it can be served; a mask snapshot
        was built as a servable label pyramid by the code that took it, so
        there is nothing to wait for and nothing to poll.

        Re-adding an id that is already here REPLACES the snapshot, which is
        what `viewer.refresh()` is. The generation is bumped and everything
        derived from the old snapshot is dropped, under the write lock, so a
        request in flight finishes against the snapshot it started with.
        """
        kind = (kind or "").strip().lower()
        if kind not in RESOURCE_KINDS:
            raise ResourceError(
                f"{kind!r} is not a resource kind. Use one of: "
                f"{', '.join(RESOURCE_KINDS)}.")
        resource_id = (resource_id or "").strip()
        if not resource_id:
            raise ResourceError("a resource needs an id")

        with self._lock:
            existing = self._resources.get(resource_id)
            if existing is not None:
                if existing.kind != kind or existing.memory is None:
                    raise ResourceError(
                        f"this node already serves a different resource called "
                        f"{resource_id!r}")
                _replace_snapshot(existing, snapshot)
                return existing
            resource = Resource(
                id=resource_id, kind=kind,
                path=f"memory://{resource_id}", source_path=f"memory://{resource_id}",
                state=READY, prepared=True, memory=snapshot,
            )
            resource.provider = snapshot.provider()
            if kind == "segmentation":
                resource.mask_mode = getattr(snapshot, "mode", None)
            self._resources[resource_id] = resource
            return resource

    def remove(self, resource_id: str) -> bool:
        """Stop serving one resource. False if it was not being served.

        Nothing on disk is touched: the node was pointed at somebody's file and
        was never given permission to delete it -- and a derived mask pyramid
        beside it may well be what another project is reading.
        """
        with self._lock:
            return self._resources.pop(str(resource_id).strip(), None) is not None

    def get(self, resource_id: str, kind: str | None = None) -> Resource:
        resource = self._resources.get(resource_id)
        if resource is None:
            known = ", ".join(sorted(self._resources)) or "none"
            raise UnknownResource(
                f"this node does not serve {resource_id!r} (it serves: {known})")
        if kind is not None and resource.kind != kind:
            raise UnknownResource(
                f"{resource_id!r} is a {resource.kind} on this node, not a {kind}")
        return resource

    def all(self) -> list[Resource]:
        return [self._resources[key] for key in sorted(self._resources)]

    def __len__(self) -> int:
        return len(self._resources)


def _replace_snapshot(resource: Resource, snapshot) -> None:
    """Serve a newer snapshot of the same in-memory object.

    Under the WRITE lock, which is the whole reason this is a function rather
    than three assignments at the call site: `_reading` hands out the open
    pyramid under a read lock, and swapping it from under one of those is
    exactly the race the lock exists to prevent.

    Everything derived is dropped rather than checked -- quantization windows,
    stats packets, mixture fits, the open pyramid -- because all of them
    describe the snapshot being replaced. The generation bump is what the
    primary's ETags key on, so a browser holding tiles of the old snapshot
    re-fetches rather than believing them.
    """
    with resource.lock:
        resource.memory = snapshot
        resource.provider = snapshot.provider()
        resource.opened = None
        resource.opened_overview = None
        resource.opened_metadata = None
        resource.derived = {}
        resource.compute_locks = {}
        if resource.kind == "segmentation":
            resource.mask_mode = getattr(snapshot, "mode", resource.mask_mode)
        resource.state = READY
        resource.error = None
        resource.generation += 1


def _image_names(path) -> tuple:
    """Every image a microscope file holding several holds, by name (what
    `image_index` counts); () for every other file, and for one that cannot
    be read here -- the read path says why, in its own words."""
    from plexora.server.utils import formats

    try:
        if not formats.handles(path):
            return ()
        names = tuple(str(name) for name in formats.image_names(path))
    except Exception:  # noqa: BLE001
        return ()
    return names if len(names) > 1 else ()


def _detect_image_type(path, index=0):
    """What the detector makes of an image this node is about to serve, or None.

    Never raises. A file the detector cannot inspect is still a file this node
    was asked to serve: refusing to register it here would turn "I could not
    tell what kind of image this is" into "this node does not serve that", and
    the read path already reports an unreadable image in terms the user can act
    on. None is the same absence a node too old to detect anything produces,
    and it means fluorescence -- the default everywhere else.
    """
    from plexora.server.providers import local as local_providers

    try:
        return (local_providers.detect_image_type(path, index=index) if index
                else local_providers.detect_image_type(path))
    except Exception:
        return None


def _refuse_web_address(path) -> None:
    """A node serves files on its own disk; a web address is read by the
    primary directly, through its own chunk cache, and needs no node."""
    if is_remote_locator(path):
        raise ResourceError(
            "A data node serves files on its own machine, not web addresses. "
            "Open the address directly -- Plexora reads it through its cache.")


def detect_kind(path: str) -> dict:
    """Which kind of resource one path on THIS machine is, before it is served.

    The counterpart of `add()` for a caller that does not know what it picked.
    Everything else names the kind before the file is opened -- `--serve` on a
    command line, a data field because the field IS a kind -- but Import
    Sample cannot: what a browsed file is, is the question that screen was
    opened to answer, and answering it means reading the file, which only this
    process can do.

    `mask` carries the three-valued verdict rather than collapsing it. None
    means the file reads as both a small label mask and a grey image, and the
    primary asks the user instead of guessing -- the same question it asks
    about a file on its own disk.

    Nothing is added to the registry here. Somebody browsing a directory
    should not leave a node serving every file they looked at on the way.
    """
    from plexora.server.models.import_proposal import (
        IMAGE_SUFFIXES, TABLE_SUFFIXES, looks_like_label_image)
    from plexora.server.utils import dicom_wsi, ome_zarr

    _refuse_web_address(path)
    resolved = Path(unquote_path(path)).expanduser()
    if not resolved.exists():
        raise ResourceError(f"there is nothing at {resolved}")

    detected = {"path": str(resolved), "name": resolved.name,
                "kind": None, "mask": False, "reason": ""}
    suffix = resolved.suffix.lower()
    zarr_image = False
    try:
        zarr_image = bool(ome_zarr.is_zarr_image_path(resolved))
    except Exception:
        zarr_image = False
    # A DICOM whole-slide image IS a folder -- one instance per level, per
    # channel -- and the provider below reads it as one image, exactly as it
    # does on the primary's own disk. Refusing it as a "run folder" made every
    # slide in Imaging Data Commons unimportable from a VM next to its bucket.
    dicom_slide = False
    if resolved.is_dir() and not zarr_image:
        try:
            dicom_slide = bool(dicom_wsi.is_dicom_path(resolved))
        except Exception:
            dicom_slide = False

    if resolved.is_dir() and not (zarr_image or dicom_slide):
        # A run directory is a BUNDLE -- several layers and a calibration --
        # and proposing one needs a walk the primary does on its own disk and
        # has no equivalent of here. Said plainly, because "this node does not
        # serve that" is the wrong sentence for a folder that is right there.
        detected["reason"] = (
            f"{resolved.name} is a folder. Pick the files inside it -- a whole "
            f"run folder can only be imported from the machine Plexora is "
            f"running on.")
        return detected

    if dicom_slide:
        detected["kind"] = "image"
        return detected
    if suffix in IMAGE_SUFFIXES or zarr_image:
        verdict = looks_like_label_image(resolved)
        detected["mask"] = verdict
        detected["kind"] = "segmentation" if verdict else "image"
        # The header's size and channel count, so a primary planning a whole
        # folder (`dataset_scan`) can match masks by size and check a channel
        # list's length, as it does on its own disk. Added later than the
        # rest: a primary reading an older node finds no `geometry`.
        detected["geometry"] = _geometry_or_none(resolved)
        return detected
    if suffix in TABLE_SUFFIXES or suffix == ".parquet":
        detected["kind"] = "table"
        return detected

    detected["reason"] = f"Plexora does not read {resolved.name}."
    return detected


def _geometry_or_none(path):
    from plexora.server.models.import_proposal import _geometry_of

    try:
        found = _geometry_of(path)
    except Exception:  # noqa: BLE001 -- a header nobody can read is no geometry
        return None
    return {key: found.get(key) for key in ("width", "height", "numChannels")} \
        if found else None


def file_stamp(path) -> str | None:
    """size:mtime of a file, or None when it cannot be stat'ed -- what tells a
    mask rewritten in place from the one that was prepared (the same identity
    `api._file_fingerprint` keys stored windows on, and for the same reason:
    hashing a whole-slide mask would cost more than reconverting it)."""
    import os

    if not path:
        return None
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def _provider_for(kind: str, path: str, rgb: bool = False, image_index: int = 0):
    """The local provider that reads this kind of resource.

    The same classes the primary uses for a resource on its own disk -- one
    implementation, two transports. A table's provider is built without a spec
    and gets one on its first `load`, because the spec belongs to the project
    and the project is on the primary.

    `rgb` is the image counterpart of the flag `resolve_providers` reads off a
    project's `image_kind`: a node has no project to read it from, so the
    detection it made when the resource was added stands in. It matters only
    for a brightfield file whose planes are stored SEPARATELY -- an interleaved
    one is found by `is_rgb_layout` inside the provider either way -- and
    without it such a slide is served as three additive channels on black.
    """
    from plexora.server.providers.local import (
        LocalImageProvider,
        LocalSegmentationProvider,
        LocalTableProvider,
    )

    if kind == "image":
        return LocalImageProvider(path, rgb=rgb, image_index=image_index)
    if kind == "segmentation":
        return LocalSegmentationProvider(path)
    return LocalTableProvider(None)


# -- what a node was serving last time ------------------------------------
#
# A manifest is `--serve` flags written down, and deliberately nothing more:
# kinds, ids and paths on THIS machine. It never holds a project name, a role,
# a read spec or a token, because those are the primary's and a node that
# started keeping them would be a second place a project is described -- the
# one thing this whole design refuses (see the module docstring).
#
# It exists so that a laptop node started fresh by `plexora connect` serves the
# files last session shared, under the same ids, without the user pointing at
# anything again. That is the entire "reopen a project and it just works"
# promise on the local side.


def load_manifest(path) -> list[tuple[str, str, str, int]]:
    """`(kind, id, path, image_index)` for everything a manifest names, or
    nothing. `image_index` is which image of a file holding several (0 when
    the entry does not say, as every entry before it did not).

    A manifest that cannot be read is not an error worth refusing to start
    over: the worst case is a node that serves only what its command line
    named, which is exactly the behaviour of every node before manifests
    existed.
    """
    import json

    try:
        raw = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return []
    entries = []
    for entry in (raw or {}).get("resources") or ():
        kind = str(entry.get("kind") or "").strip()
        resource_id = str(entry.get("id") or "").strip()
        file_path = str(entry.get("path") or "").strip()
        try:
            index = max(0, int(entry.get("index") or 0))
        except (TypeError, ValueError):
            index = 0
        if kind and resource_id and file_path:
            entries.append((kind, resource_id, file_path, index))
    return entries


def save_manifest(path, registry) -> bool:
    """Record what this node serves. Best effort, and never fatal.

    Written 0600 through the same helper the node and remote registries use:
    the paths in here describe somebody's filesystem in detail, which is not a
    thing to leave world-readable on a shared machine even though it is not a
    secret in the token sense.
    """
    from plexora.server.models.secret_store import write_private_json

    payload = {"resources": [
        # `source_path`, not `path`: what to ask for again, rather than the
        # derived pyramid a mask conversion left behind. Re-asking is cheap --
        # the conversion is adopted rather than repeated -- and it keeps the
        # manifest true after a derived file is cleaned up.
        {"kind": resource.kind, "id": resource.id,
         "path": resource.source_path or resource.path,
         # Which image of a file holding several; absent for every other.
         **({"index": resource.image_index} if resource.image_index else {})}
        for resource in registry.all()
    ]}
    try:
        write_private_json(Path(path), payload)
    except OSError:
        return False
    return True


def parse_serve(argument: str) -> tuple[str, str, str]:
    """`kind:id=path` as its three parts.

    Written this way rather than as three flags because a node commonly serves
    several resources and the three parts of one belong together on the command
    line: `--serve table:cells=/data/cells.h5ad --serve image:slide=/data/s.tif`
    reads as two things, where three parallel repeated flags would have to be
    matched up by position.
    """
    kind, separator, rest = str(argument).partition(":")
    if not separator:
        raise ResourceError(f"--serve {argument!r} is not {SERVE_SYNTAX}")
    resource_id, separator, path = rest.partition("=")
    if not separator or not path:
        raise ResourceError(f"--serve {argument!r} is not {SERVE_SYNTAX}")
    return kind.strip(), resource_id.strip(), unquote_path(path)


def unquote_path(path: str) -> str:
    """A path with the quotes a person put round it taken back off.

    Anyone whose path has a space in it quotes it, because everywhere else that
    a path is typed -- a shell, mostly -- it has to be. Here it must not be:
    these entries reach the node as one argv element already, and in the
    Settings textarea the line ending is the separator, so a quote is never
    punctuation and always a character in a filename that does not exist. The
    failure it caused was a hard one to read, too: the path came back in the
    error message looking correct, because the offending quote sat flush
    against the message's own.
    """
    path = str(path).strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
        path = path[1:-1].strip()
    return path


def load_table(resource: Resource, spec_dict: Mapping[str, Any], reload: bool = False, registry=None) -> dict:
    """Read this node's table under the read spec the primary just sent.

    The spec is applied every time rather than cached-and-compared, because the
    primary is the only thing that knows when it changed -- a user re-answering
    "which column is the cell id" happens over there, and the answer arriving
    here IS the notification.

    Returns what the primary needs to record: the new generation, the
    fingerprint the write paths will check against, and enough of the loaded
    table's shape to validate it against the image and the mask.
    """
    from plexora.server.models.project import DataSpec, Project
    from plexora.server.providers.http import spec_key

    # Named by what the primary SENT, before the path below is swapped in:
    # the primary computes the same name from the same dict without asking.
    key = spec_key(dict(spec_dict or {}))
    spec = DataSpec.from_dict(dict(spec_dict or {}))
    if spec is None:
        raise ResourceError("the table read spec has no source file")
    # The path is this NODE's, always: the primary's copy of the spec names a
    # file on the primary's filesystem (or nothing at all), and honouring it
    # here is how a node would be talked into reading somebody else's file.
    spec = _with_src(spec, resource.path)

    from plexora.server.providers.local import LocalTableProvider

    tidied = None
    with resource.lock:
        # A fresh provider rather than a mutated one: the provider holds the
        # frame it loaded, and swapping the spec underneath a live object is
        # how a reader ends up with one table's rows under another's schema.
        #
        # The memory branch is the one place a node distinguishes a snapshot
        # from a file. It is never reached by a `plexora node serve`, whose
        # every resource came from `--serve` or a manifest and therefore has
        # `memory is None`.
        if resource.memory is not None:
            from plexora.server.providers.memory import MemoryTableProvider

            provider = MemoryTableProvider(spec, resource.memory, resource.id)
        else:
            spec, tidied = _tidily(spec, resource, registry)
            provider = LocalTableProvider(spec, resource.id)
        loaded = provider.load(reload=reload)
        resource.provider = provider
        resource.spec = spec
        resource.project = _project_for(resource, spec)
        resource.loaded_specs.pop(key, None)
        resource.loaded_specs[key] = LoadedSpec(provider, spec, resource.project)
        while len(resource.loaded_specs) > LOADED_SPECS:
            resource.loaded_specs.popitem(last=False)
        resource.generation += 1
        fingerprint = resource.provider.fingerprint()
        return {
            # The name to read this spec back by. A primary that predates it
            # ignores it, and its reads get the latest spec, as they always did.
            "spec": key,
            "generation": resource.generation,
            "fingerprint": fingerprint.to_dict() if fingerprint is not None else None,
            "columns": list(loaded.table.columns),
            "row_count": int(loaded.table.height),
            "id_column": loaded.id_column,
            "x_column": loaded.x_column,
            "y_column": loaded.y_column,
            "feature_columns": list(loaded.feature_columns),
            "celltype_column": loaded.celltype_column,
            "obs_columns": list(loaded.obs_columns),
            "layers": list(loaded.layers),
            "obsm": [dict(entry) for entry in loaded.obsm],
            # What was done to a table another tool wrote (table_tidy). A node
            # from before that says nothing here.
            **({"tidy": tidied} if tidied is not None else {}),
        }


def _tidily(spec, resource, registry):
    """The spec for this node's own copy of the table, when the project asks
    for one (`table_tidy.read_here`): another tool's columns, one image's rows
    out of a study's file, the labels of a mask served here too."""
    from plexora import paths
    from plexora.server.models import table_tidy

    asked = table_tidy.asks(spec)
    if asked is None:
        return spec, None
    mask = None
    if asked.get("mask") and registry is not None:
        try:
            mask = registry.get(asked["mask"], kind="segmentation")
        except UnknownResource:
            pass
    # The mask as it was shared, which is readable while its pyramid is made.
    path = (mask.source_path or mask.path) if mask is not None else None

    def open_mask(_id):
        opened = table_tidy.open_plane(path) if path else None
        return (*opened, Path(path).name) if opened else None

    return table_tidy.read_here(spec, resource.path, paths.data_root() / "node-tables" / str(resource.id),
                                open_mask, file_stamp(path) if path else None)


def _with_src(spec, path):
    from dataclasses import replace

    return replace(spec, src=str(path))


def _project_for(resource: Resource, spec):
    """A project record for the node's own use.

    Plugin code -- the ROI writer, gating's `uns` writer -- takes a `Dataset`,
    and a `Dataset` is built from a `Project`. On the primary that comes from
    config.json; here it is synthesized from the spec the primary pushed, so
    the same functions run against the same shapes without knowing which
    machine they are on.

    It is NOT persisted anywhere, and that is the point: it is a view of what
    the primary said, for the duration of one load. The moment this process
    exits, the only record of the project is back where it belongs.
    """
    from plexora.server.models.project import Project

    return Project.from_entry(resource.id, {"dataset": spec.to_dict()})


def table_view(resource: Resource, key: str | None = None) -> LoadedSpec:
    """The loaded table a read means: the spec named by `key`, or with no key
    (a primary too old to send one) the spec loaded last.

    Call with the resource's lock held: a named spec is moved to the recent
    end, so the specs in use are the ones kept.
    """
    if key:
        loaded = resource.loaded_specs.get(key)
        if loaded is None:
            raise SpecNotLoaded(
                f"table {resource.id!r} is not loaded under this read spec on "
                f"this node (never, or not since other projects' specs "
                f"replaced it); the primary loads it again")
        resource.loaded_specs.move_to_end(key)
        return loaded
    if resource.project is None:
        raise ResourceError(
            f"resource {resource.id!r} has not been loaded yet; the primary "
            f"must POST its read spec first")
    return LoadedSpec(resource.provider, resource.spec, resource.project)


def dataset_for(resource: Resource, key: str | None = None):
    """The plugin-API handle set for a node-side table.

    Built with the read spec's own provider bound to the table handle, so
    `frame()` reads what this node loaded rather than reaching for data_model's
    globals -- which on a node describe nothing at all.
    """
    return dataset_of(table_view(resource, key))


def dataset_of(view: LoadedSpec):
    """`dataset_for` of a spec already looked up."""
    from plexora.api.dataset import _project_data_for

    return _project_data_for(view.project, table_provider=view.provider)
