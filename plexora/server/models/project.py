"""The project record: one typed view of one config.json entry.

A project used to be a bare dict written by four different functions with four
slightly different key sets, and read by everything. The keys drifted: roles
shared a dict with file paths and processing flags (`featureData[0]`), only
element `[0]` of that list was ever used, `has_feature_data` duplicated a fact
already implied by whether there was a table at all, and `image_id` was declared
in the plugin contract but written by nobody.

This module is the one place that knows the on-disk shape. Everything else asks
it questions -- `project.dataset.roles.x`, `project.has_table` -- so adding a
field is a change here rather than a search across the tree.

Two rules make it safe to write through:

**Unknown keys survive.** Anything this module does not model lands in `extra`
and is written back verbatim. A save can therefore never silently drop a key it
did not know about, which is exactly how editing an AnnData project used to
destroy it (the old save rebuilt the entry from `{}` and lost `data_type` and
the read spec).

**Changes go through `patch()`.** It merges. There is deliberately no API for
replacing an entry wholesale.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, ClassVar, Iterable, Mapping

from plexora import paths
from plexora._transient_locks import past_transient_locks
from plexora.server.models import sources

#: Serializes read-modify-write of config.json within the process. Needed
#: because the segmentation job patches the same file from a background thread
#: while a request may be saving an edit -- without this, whichever wrote last
#: silently discarded the other's change. Re-entrant so `mutate()` can hold it
#: across a load/save pair that each take it again.
_CONFIG_LOCK = threading.RLock()

#: How many times this process has written a config. Bumped under the lock on
#: every successful write, and read by anything that caches something derived
#: from a project's record -- layer pyramids, layer tiles, their ETags.
#:
#: Deliberately NOT data_model.load_generation. That one moves when a different
#: project is loaded, which would evict every layer's open pyramid for nothing,
#: and it does NOT move when a layer is added to the project being looked at,
#: which would go on serving the old one. Same shape as node/resources.py's
#: counter, for the same reason.
#:
#: Process-local and monotonic, not a content hash: it only ever has to answer
#: "is what I cached still from the config I read", and a second process writing
#: the file is already outside what an in-process cache can see.
_config_generation = 0


def config_generation() -> int:
    with _CONFIG_LOCK:
        return _config_generation


#: Per project: the `config_generation` of the last write that changed that
#: project's record. What a cache of one project's files keys on
#: (layer_sources.open_layer): a write of ANOTHER project, or the viewer's
#: lastOpenedAt stamp on every page view, used to evict every open layer
#: pyramid with its full-plane window scans and GMM fits (audit sc-routes-3,
#: sc-datasets-5). Taken from the global counter, not counted per project, so
#: it never goes backwards or repeats within the process.
_project_generations: dict = {}

#: Entry keys that are bookkeeping, not anything a project's files are read
#: through. A write that changes only these does not move the project's
#: generation.
_UNTRACKED_KEYS = frozenset({"lastOpenedAt"})

#: Set by `bump_config_generation`, which does not say which project changed.
_every_project_generation = 0


def project_generation(name) -> int:
    """The config generation at which `name`'s record last changed in this
    process (0 when it has not changed since the process started)."""
    with _CONFIG_LOCK:
        return max(_project_generations.get(name, 0), _every_project_generation)


def _changed_projects(before: dict, after: dict) -> list:
    """The project names whose record differs between two configs, ignoring
    `_UNTRACKED_KEYS`."""
    def tracked(entry):
        if not isinstance(entry, dict):
            return entry
        return {k: v for k, v in entry.items() if k not in _UNTRACKED_KEYS}

    return [name for name in set(before) | set(after)
            if tracked(before.get(name)) != tracked(after.get(name))]


@contextmanager
def config_transaction():
    """Hold the config write lock across several operations.

    Use it when a decision depends on what is already stored -- `mutate()` is
    this plus a load and a save, and is what most callers want.
    """
    with _CONFIG_LOCK:
        yield


#: config.json as this thread's `batched_writes` holds it, per file, until the batch ends.
_batch = threading.local()


def _batch_key(path) -> str:
    # One file under any of its names (/var and /private/var on a Mac): the save and the lookup spell it apart.
    return os.path.realpath(str(path))


def _pending(path):
    held = getattr(_batch, "configs", None)
    return None if held is None else held.get(_batch_key(path))


@contextmanager
def batched_writes():
    """Save many projects with one write of each config.json: within it, this thread's writes are held (and
    read back) in memory, and written when it ends. The write lock is held throughout, so no other writer
    lands in between. Saving the columns of hundreds of tables rewrote the whole registry once per table
    (2026-12-17). Nested batches are one batch. Never around work that waits on another thread's save (an
    import's jobs): that thread would wait on the lock, or its write be lost under the batch's."""
    with _CONFIG_LOCK:
        if getattr(_batch, "configs", None) is not None:
            yield
            return
        _batch.configs = {}
        try:
            yield
        finally:
            held, _batch.configs = _batch.configs, None
            for path, config in held.items():
                write_config(path, config)


def read_config(path) -> dict:
    """Read the whole of config.json, or {} if there isn't one yet.

    Every reader in the process goes through this, so that no read can land in
    the middle of a write. Reading the file directly is what produced
    "Expecting value: line 1 column 1 (char 0)" during an import: the reader
    caught a truncated file while another thread was rewriting it.
    """
    path = Path(path)
    pending = _pending(path)
    if pending is not None:
        return pending
    with _CONFIG_LOCK:
        if not path.exists():
            return {}
        text = _past_transient_locks(lambda: path.read_text(encoding="utf-8"))
    # A zero-byte config is "no projects", not a parse error. It can only come
    # from a crash or from a version of this code that wrote in place, and
    # treating it as {} loses nothing that is still on disk.
    if not text.strip():
        return {}
    # Each project's files as this app finds them: the website and the
    # desktop app may share one config.json (server/models/sources.py).
    return sources.localize_config(json.loads(text) or {})


#: config.json as `read_config` returns it, per file, with the state it was
#: read at: (generation, size, mtime_ns). Never handed out (callers change
#: what they are given): `config_names` lists it, `read_entry` copies one entry.
_parsed_cache: dict = {}


def _parsed(path) -> dict:
    """`read_config(path)`, parsed again only once this process has written a
    record (`config_generation`) or the file's size or mtime has moved
    (another process's write, or the website's store reading the folder in
    again)."""
    path = Path(path)
    pending = _pending(path)
    if pending is not None:
        return pending
    try:
        stat = path.stat()
    except OSError:
        return {}
    key = (_config_generation, stat.st_size, stat.st_mtime_ns)
    held = _parsed_cache.get(str(path))
    if held is not None and held[0] == key:
        return held[1]
    config = read_config(path)
    _parsed_cache[str(path)] = (key, config)
    return config


def config_names(path) -> list:
    """The project names in config.json, as `read_config(path)` lists them,
    without parsing the file again while it is unchanged (`_parsed`).

    Every page's context lists the projects (page_routes.template_data), and a
    tool's panel or any route that opens one project (`Project.load`) parsed
    every root's whole config.json for it: 4-5 ms a request for a 1.6 MB
    config of 127 projects on the desktop, several times that in the
    website's Python."""
    return list(_parsed(path))


def read_entry(path, name: str) -> dict:
    """One project's entry of config.json (a copy: the caller's to change),
    as `read_config(path)[name]` gives it; KeyError when it is not there."""
    config = _parsed(path)
    if name not in config:
        raise KeyError(name)
    return copy.deepcopy(config[name])


def bump_config_generation() -> int:
    """Say that a project record changed. Returns the new generation."""
    global _config_generation, _every_project_generation
    with _CONFIG_LOCK:
        _config_generation += 1
        _every_project_generation = _config_generation
        return _config_generation


def write_config(path, config) -> None:
    """Replace config.json in one step.

    The new copy is written to a sibling temp file and renamed over the old
    one, so a concurrent reader sees either the whole previous file or the
    whole new one -- never the empty window that `open(path, "w")` opens for as
    long as it takes to serialize a few hundred KB. The lock keeps writers off
    each other; the rename is what protects readers in other processes (a
    notebook sidecar and a CLI server can share one data directory).
    """
    path = Path(path)
    held = getattr(_batch, "configs", None)
    if held is not None:
        # In a batch: written once, when it ends (`batched_writes`).
        held[_batch_key(path)] = config or {}
        return
    # Kept as callers hand it in (localized, like `_parsed`) so the write can
    # tell which projects' records it changes; `record_config` rewrites paths.
    given = config or {}
    # The paths as recorded, so the other app's survive; in a registry the
    # website shares, with this computer's files identified for it
    # (server/models/sources.py).
    config = sources.record_config(config, shared=paths.is_website_library(path.parent))
    with _CONFIG_LOCK:
        try:
            changed = _changed_projects(_parsed(path), given)
        except (OSError, ValueError):
            changed = list(given)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            with tmp.open("w", encoding="utf-8") as handle:
                json.dump(config, handle, indent=4)
                handle.flush()
                os.fsync(handle.fileno())
            _past_transient_locks(lambda: os.replace(tmp, path))
            # After the rename, not before: a bump for a write that then failed
            # would evict caches that were still correct, and the whole point of
            # the counter is that it moves exactly when the record does.
            global _config_generation
            _config_generation += 1
            for name in changed:
                _project_generations[name] = _config_generation
        finally:
            # Nothing to remove on the happy path -- the rename consumed it.
            tmp.unlink(missing_ok=True)


#: Config.json is not the only thing here that renames a file over another one
#: -- every zarr store does, and meets the same refusal -- so the retry moved
#: to a leaf module both can reach. Kept under its old name because this is
#: where the rest of the tree imports it from.
_past_transient_locks = past_transient_locks


#: Column roles the core records centrally. A plugin names these, never a
#: literal column name -- see plexora/api/dataset.py.
ROLE_NAMES = ("cell_id", "x", "y", "image_id", "celltype", "z", "t")

#: Human labels for the roles, used by the requirements modal and the edit page
#: so the wording is identical wherever a role is asked for.
ROLE_LABELS = {
    "cell_id": "Cell ID column",
    "x": "X coordinate column",
    "y": "Y coordinate column",
    "image_id": "Image ID column",
    "celltype": "Cell type column",
    # A cell's depth in a z-stack, in planes (an object table measured from a
    # 3-D label volume names it; plexora/server/volume/objects.py).
    "z": "Z coordinate column",
    # The frame a row belongs to, in a time series' object table (measured
    # per frame; plexora/server/volume/objects.py).
    "t": "Frame column",
}

#: The column roles the import used to ask about, and no longer does.
#:
#: There was a screen after a CSV import that asked for the marker/metadata
#: split and these four roles. It is gone: the split is a `confirm`-tier
#: requirement and the first tool that reads markers puts the predictor's
#: guess in front of the user once, which is how AnnData has always behaved
#: and is one question instead of a checkpoint everybody walks through.
#:
#: The decision the list encoded still stands and is worth keeping: an import
#: never asks for a cell-type column, because nothing in core reads one. A
#: plugin that wants an annotation column declares it
#: (`Requires(roles=("celltype",))`) and is asked through the requirements
#: modal at the moment it matters. The edit page offers every role, because
#: that is an editor rather than a checkpoint.

#: Feature-table formats. The key doubles as the adapter registry key
#: (server/models/adapters/__init__.py). `csv` and `parquet` are the FLAT ones
#: -- the file is the table -- and `adapters.is_flat_table` is what asks that,
#: rather than each caller comparing against "csv" and missing the other.
DATA_TYPES = ("csv", "parquet", "anndata", "spatialdata")

#: How per-cell results are drawn over the image, best first. A segmentation
#: mask shows the real cell shape and is preferred whenever one exists;
#: centroids are the fallback for a project that has coordinates but no mask.
#:
#: The order is the default: `Project.cell_layer` resolves to the first option
#: the project can actually draw, and the stored value only ever records a user
#: overriding that on the edit page. This used to be a question the host asked
#: before a cell-drawing tool could open, on the grounds that both look
#: plausible on screen -- but a user who supplied a mask wants the mask, and
#: making them say so before Thresholding would open was a dialog with a
#: foregone conclusion.
CELL_LAYERS = ("segmentation", "centroids")

#: How an image's pixels are read: as one true-colour picture, or as a stack of
#: independent marker channels. Detected from the file at registration
#: (server/utils/brightfield.py) and overridable per project; absent means Auto.
#: Only the first is ever an `image_kind` -- a fluorescence image is named for
#: the container it came out of ("ome_tiff", "ome_zarr"), because that is what
#: it was before this distinction existed and what every stored config says.
IMAGE_TYPE_BRIGHTFIELD = "brightfield"
IMAGE_TYPE_FLUORESCENCE = "fluorescence"
IMAGE_TYPES = (IMAGE_TYPE_BRIGHTFIELD, IMAGE_TYPE_FLUORESCENCE)


def _clean(mapping):
    """Drop None values so an absent role is absent from the JSON rather than
    stored as an explicit null -- keeps hand-inspected config files readable."""
    return {k: v for k, v in (mapping or {}).items() if v is not None}


#: What a pixel is worth, when anybody knows. Deliberately the same
#: `{value, unit, source}` shape figure_builder's own `normalize_pixel_size`
#: produces, because the two ends of it are the same fact: the viewer's scale
#: bar and a figure's scale bar have to be able to disagree about presentation
#: and never about length.
PIXEL_SIZE_SOURCES = ("metadata", "manual")
DEFAULT_PIXEL_SIZE_UNIT = "µm"


def normalize_pixel_size(raw):
    """A calibration, or None -- never a default.

    The rule figure_builder already states and the viewer now shares: a missing
    calibration means no physical scale bar and a bar counted in pixels
    instead. Quietly assuming some conventional value produces a scale bar that
    is wrong and looks exactly like one that is right, which is the one failure
    a scale bar must not have.

    `source` is kept because it changes what the number means -- a value
    somebody typed for an uncalibrated import is not the same evidence as one
    the file stated -- and because it is what decides whether the viewer offers
    to edit it at all.
    """
    if not isinstance(raw, Mapping):
        return None
    try:
        value = float(raw.get("value"))
    except (TypeError, ValueError):
        return None
    if not value > 0:
        return None
    source = str(raw.get("source") or "").strip()
    unit = str(raw.get("unit") or "").strip() or DEFAULT_PIXEL_SIZE_UNIT
    return {
        "value": value,
        "unit": unit,
        "source": source if source in PIXEL_SIZE_SOURCES else "manual",
    }


@dataclass(frozen=True)
class ColumnRoles:
    """Role -> column name. A None role is not an error; it is information that
    has not been collected yet, and something may ask for it later."""

    cell_id: str | None = None
    x: str | None = None
    y: str | None = None
    image_id: str | None = None
    celltype: str | None = None
    #: The plane a cell sits at, for a table of 3-D objects. None for every
    #: 2-D table, which is every table before volumes.
    z: str | None = None
    #: The frame a row belongs to, for a time series' objects (one row per
    #: cell per frame). None for every other table.
    t: str | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> "ColumnRoles":
        raw = raw or {}
        return cls(**{role: raw.get(role) or None for role in ROLE_NAMES})

    def to_dict(self) -> dict:
        return _clean({role: getattr(self, role) for role in ROLE_NAMES})

    def get(self, role: str) -> str | None:
        if role not in ROLE_NAMES:
            raise KeyError(f"Unknown column role: {role!r}")
        return getattr(self, role)

    def missing(self, roles: Iterable[str]) -> list[str]:
        """Which of `roles` have no column assigned, in the order given."""
        return [role for role in roles if not self.get(role)]

    def with_values(self, values: Mapping[str, Any]) -> "ColumnRoles":
        """Copy with `values` applied. An empty string clears a role, which is
        how the edit form expresses "unset this"; an absent key leaves it be."""
        changes = {}
        for role, value in (values or {}).items():
            if role not in ROLE_NAMES:
                continue
            changes[role] = (value or None) if isinstance(value, str) else None
        return replace(self, **changes)


@dataclass(frozen=True)
class ColumnGroups:
    """The marker/metadata split for this dataset.

    A property of the imported data, not of any one plugin, so it is stored
    centrally and every plugin reads the same answer. Empty means nobody has
    classified the columns yet.
    """

    markers: tuple[str, ...] = ()
    metadata: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> "ColumnGroups":
        raw = raw or {}
        return cls(
            markers=tuple(raw.get("markers") or ()),
            metadata=tuple(raw.get("metadata") or ()),
        )

    def to_dict(self) -> dict:
        return {"markers": list(self.markers), "metadata": list(self.metadata)}

    @property
    def classified(self) -> bool:
        """Whether the split has been established. Metadata alone does not
        count: a table with no markers has nothing to threshold or plot, and
        treating that as classified would let a marker-hungry plugin open onto
        an empty panel."""
        return bool(self.markers)

    @property
    def all(self) -> tuple[str, ...]:
        return tuple(self.markers) + tuple(self.metadata)


@dataclass(frozen=True)
class DataSpec:
    """The feature table: where it is, how to read it, and what its columns mean.

    `coordinates`/`features`/`subset` are the AnnData/SpatialData read spec and
    stay opaque here -- the adapters own their shape. Everything else is
    format-independent.
    """

    type: str
    src: str
    table: str | None = None
    coordinates: Mapping[str, Any] = field(default_factory=dict)
    features: Mapping[str, Any] = field(default_factory=dict)
    subset: Mapping[str, Any] = field(default_factory=dict)
    #: AnnData/SpatialData only: which obs column supplies the cell identifier,
    #: or None to use the positional row index.
    #:
    #: This looks like a duplicate of `roles.cell_id` and is not. The role
    #: names a column in the table that comes OUT of the adapter; this names an
    #: input to it. They usually hold the same string, but None here means
    #: "number the rows", which is a different instruction from the role naming
    #: a column that happens to be called "id" -- and real exemplar data does
    #: have an obs column literally named "id". Collapsing the two turned the
    #: adapter's "that name is reserved" error into a silent fallback to
    #: positional ids, quietly ignoring the column the user picked.
    obs_id_field: str | None = None
    normalization: str = "none"
    is_transformed: bool = False
    celltype_data: str | None = None
    roles: ColumnRoles = field(default_factory=ColumnRoles)
    columns: ColumnGroups = field(default_factory=ColumnGroups)
    #: AnnData/SpatialData only: the source file's `obs` column names, exactly
    #: as the file carries them and in its own order.
    #:
    #: Recorded because it is the vocabulary the role questions are asked in
    #: for these formats. `columns.metadata` is not: the adapter builds the
    #: table from a read spec and emits four columns (`id`, `X`, `Y`, the id
    #: field) plus the markers, so offering that list asked the user to choose
    #: which of Plexora's own synthesized columns holds the cell id -- a
    #: question with only one possible answer, and never the one they wanted.
    obs_columns: tuple[str, ...] = ()
    #: AnnData/SpatialData only: the extra expression matrices the source file
    #: carries alongside `X`. Recorded for the same reason as `obs_columns` --
    #: it is what the user picks between when saying which matrix holds the
    #: marker intensities, and re-reading the file to find out would mean
    #: opening it every time the edit page loads.
    layers: tuple[str, ...] = ()
    #: AnnData/SpatialData only: the source file's `obsm` arrays, as
    #: {"name": str, "shape": [int, ...]}. Recorded for the same reason as
    #: `layers`, and the shape travels with the name because it is the only
    #: thing that distinguishes one candidate from another: a store commonly
    #: carries `spatial` and `X_umap` with identical (n, 2) float32 shapes, so
    #: the user picking between them needs to see both listed rather than have
    #: one chosen for them by name.
    obsm: tuple[Mapping[str, Any], ...] = ()
    #: The user's explicit answer that this table covers exactly one image, as
    #: opposed to simply having no image-id column recorded.
    #:
    #: A separate field rather than a blank `roles.image_id`, because those are
    #: different states: "I looked and there is one image" is an answer, while
    #: an absent role is a question nobody has put. Whether a table spans
    #: several images cannot be told from the data -- deciding it needs to know
    #: WHICH column is the image id, which is the very thing being asked -- so
    #: it is asked rather than inferred from a column-name heuristic.
    single_image: bool = False
    #: The user's explicit answer that no obs column holds the cell identifier,
    #: so the rows are numbered instead.
    #:
    #: The same distinction `single_image` draws, for the same reason. An unset
    #: `obs_id_field` cannot carry it: that is also the state of a project
    #: nobody has asked yet, and the importer leaves it unset on every AnnData
    #: and SpatialData it registers. Without somewhere to record the answer,
    #: "number the rows" could only be said by leaving the question blank -- and
    #: a blank that satisfies a requirement is indistinguishable from a default
    #: that was never looked at, which is how a project came to keep a
    #: positional cell id while its mask was labelled by an obs column.
    row_number_ids: bool = False
    #: The user's explicit answer that this table places no cell in depth: a
    #: 2-D table over a z-stack (cells segmented on a projection, say), whose
    #: cells belong to every plane.
    #:
    #: The same distinction `single_image` draws, for the same reason. On a
    #: z-stack the Z column is asked for with X and Y, and an unset `roles.z`
    #: is also the state of a question nobody has put -- so "there is no Z"
    #: needs somewhere to be recorded, or it could only be said by leaving the
    #: question blank and would be asked again every time.
    flat_cells: bool = False
    #: What the IMPORTER changed about this table on the way in, or `{}`.
    #:
    #: A flat table is copied into the project directory, and a Xenium cell
    #: table is also corrected there -- string cell ids get a numeric
    #: `cell_index` beside them, micron coordinates are scaled into the
    #: reference image's pixels (see `server/utils/xenium_cells.py`). Both are
    #: silent improvements to a file the user handed over, which is exactly
    #: the kind of thing that has to be written down: without this a user
    #: comparing Plexora's `x_centroid` against the run's own would find two
    #: different numbers and nothing anywhere saying why.
    #:
    #: Opaque to everything except whoever displays it. It is provenance, not
    #: configuration -- nothing reads it back to decide how to read the table.
    derived: Mapping[str, Any] = field(default_factory=dict)
    #: How this table is read differently from what its file says, or `{}`:
    #: cell ids shifted onto the mask's labels, coordinates scaled into the
    #: image's pixels (server/models/table_correction.py).
    #:
    #: Unlike `derived`, this IS configuration: every reader of the table
    #: applies it on the way in, here and on a data node, and the file itself
    #: is never written. Removing it is the whole of undoing it.
    correction: Mapping[str, Any] = field(default_factory=dict)
    #: What this source still needs before it can be read at all, from
    #: ("table", "subset"). Empty for every source that can.
    #:
    #: The whole point of registering an image and a .zarr store together
    #: without first deciding which of its six tables to load. The path the
    #: user gave is a fact and is recorded; which table inside it is a question
    #: nobody has answered yet, and the old code answered it by refusing the
    #: import. Recording the question instead lets the project exist, open as
    #: an image, and be asked exactly once -- by whichever tool first needs a
    #: table, through the same requirements modal that asks for everything
    #: else.
    #:
    #: It is a list rather than a flag because there are two distinct
    #: unanswerable questions, and a store can raise the second only after the
    #: first is answered ("which table" then "which image within it").
    unresolved: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> "DataSpec | None":
        if not raw or not raw.get("src"):
            return None
        return cls(
            type=raw.get("type") or "csv",
            src=raw["src"],
            table=raw.get("table") or None,
            coordinates=dict(raw.get("coordinates") or {}),
            features=dict(raw.get("features") or {}),
            subset=dict(raw.get("subset") or {}),
            obs_id_field=raw.get("obsIdField") or None,
            normalization=raw.get("normalization") or "none",
            is_transformed=bool(raw.get("isTransformed")),
            celltype_data=raw.get("celltypeData") or None,
            roles=ColumnRoles.from_dict(raw.get("roles")),
            columns=ColumnGroups.from_dict(raw.get("columns")),
            obs_columns=tuple(raw.get("obsColumns") or ()),
            layers=tuple(raw.get("layers") or ()),
            obsm=tuple(dict(entry) for entry in (raw.get("obsm") or ())),
            single_image=bool(raw.get("singleImage")),
            row_number_ids=bool(raw.get("rowNumberIds")),
            flat_cells=bool(raw.get("flatCells")),
            derived=dict(raw.get("derived") or {}),
            correction=dict(raw.get("correction") or {}),
            unresolved=tuple(str(key) for key in (raw.get("unresolved") or ())),
        )

    def to_dict(self) -> dict:
        out = {
            "type": self.type,
            "src": self.src,
            "normalization": self.normalization,
            "isTransformed": self.is_transformed,
            "roles": self.roles.to_dict(),
            "columns": self.columns.to_dict(),
        }
        if self.table:
            out["table"] = self.table
        if self.coordinates:
            out["coordinates"] = dict(self.coordinates)
        if self.features:
            out["features"] = dict(self.features)
        if self.subset:
            out["subset"] = dict(self.subset)
        if self.obs_id_field:
            out["obsIdField"] = self.obs_id_field
        if self.celltype_data:
            out["celltypeData"] = self.celltype_data
        if self.obs_columns:
            out["obsColumns"] = list(self.obs_columns)
        if self.layers:
            out["layers"] = list(self.layers)
        if self.obsm:
            out["obsm"] = [dict(entry) for entry in self.obsm]
        if self.derived:
            out["derived"] = dict(self.derived)
        if self.correction:
            out["correction"] = dict(self.correction)
        if self.single_image:
            out["singleImage"] = True
        if self.row_number_ids:
            out["rowNumberIds"] = True
        if self.flat_cells:
            out["flatCells"] = True
        # Written only when there is something outstanding, so an ordinary
        # project's entry is byte-identical to what it was before this field
        # existed.
        if self.unresolved:
            out["unresolved"] = list(self.unresolved)
        return out

    @property
    def is_resolved(self) -> bool:
        """Whether this source can actually be read.

        Every consumer that would open the file asks this first (through
        `Project.has_table`), because the alternative is an adapter raising
        "a SpatialData datasource needs a table" from inside a tile request.
        """
        return not self.unresolved

    def resolved(self, **answers) -> "DataSpec":
        """This spec with `answers` applied and those questions struck off.

        The one way `unresolved` shrinks: answering is setting the field, so
        the two cannot drift apart.
        """
        remaining = tuple(key for key in self.unresolved
                          if not answers.get(key))
        return replace(self, **answers, unresolved=remaining)

    @property
    def path(self) -> Path:
        return Path(self.src)


#: An `ImageSpec.kind` with no image file behind it.
#:
#: A sample whose picture is not a raster image at all -- transcripts on their
#: own, a table and a mask, spots -- still needs a coordinate system for every
#: other layer's transform to be expressed in, and every viewer surface still
#: needs width/height/maxLevel to exist. A blank frame is that coordinate
#: system with nothing drawn in it: geometry computed from the layers' own
#: extent at registration, `src` None, no channels, and transparent tiles
#: served from a route of their own so the channel-tile hot path never learns
#: this kind exists.
IMAGE_KIND_BLANK = "blank"


@dataclass(frozen=True)
class ImageSpec:
    """The reference frame of one sample, and usually a picture.

    Not "the one input every project has" any more: `kind` may be
    IMAGE_KIND_BLANK, in which case `src` is None, `channels` is empty, and the
    geometry was computed from what the other layers cover rather than read
    from a file. Everything downstream still reads width/height/maxLevel and
    still gets an answer, which is the whole point of doing it this way rather
    than making the image optional.

    `channels` keeps the stored `imageData` shape ({name, fullname, src}) --
    the viewer's tile path indexes it directly and is deliberately untouched by
    this refactor.

    `pyramid`/`pyramid_key` are the OME-Zarr counterpart of SegmentationSpec's
    `derived`/`source_key`, and only an OME-Zarr image ever has them: a store
    that arrives without enough resolution levels to zoom out of gets the
    missing coarse ones derived once at import (server/utils/ome_zarr.py), and
    the key fingerprints the source so a later load can tell with a stat whether
    they still correspond. Both are dropped from the config when unset, so every
    project that predates them is written back byte for byte.

    `image_type_choice` is the user's Auto/H&E/Fluorescence override and
    `image_type_detected`/`image_type_reason` are what the detector concluded
    at registration (server/utils/brightfield.py). The three are separate on
    purpose: `kind` is the mode actually being served and every gate in the app
    reads it, the choice outlives whatever the detector said, and the reason is
    what the edit page shows so the user can tell whether overriding is
    warranted. None of them is ever written back to the image file.
    """

    src: str | None = None
    kind: str = "ome_tiff"
    channels: tuple[Mapping[str, Any], ...] = ()
    width: int | None = None
    height: int | None = None
    max_level: int | None = None
    tile_width: int | None = None
    tile_height: int | None = None
    num_channels: int | None = None
    pyramid: str | None = None
    pyramid_key: str | None = None
    image_type_choice: str | None = None
    image_type_detected: str | None = None
    image_type_reason: str | None = None
    #: `{value, unit, source}` or None. Only ever written when the user typed
    #: one: a calibration the FILE states is read from the file on every load
    #: and is not copied in here, so re-importing a corrected image picks the
    #: correction up instead of being overridden by a stale copy. Dropped from
    #: the config when unset, so every project that predates it is written back
    #: byte for byte.
    pixel_size: Mapping[str, Any] | None = None
    #: What this image IS, as opposed to how it is read and drawn: `multiplex`,
    #: `he`, `xenium_morphology`, `picture`, `blank`. `kind` is the reader, and
    #: every gate in the app is keyed on it; this is the modality, and it is
    #: what a plugin matches on. A free string on purpose -- core must not hold
    #: the list of what vendors make, or every new instrument is a change here.
    modality: str | None = None
    #: The file `src` was made from, when `src` is a pyramidized copy Plexora
    #: wrote of a flat multiplex image (server/utils/image_pyramid.py), and
    #: that file's fingerprint when the copy was made. The viewer reads `src`
    #: and nothing else; these say where it came from, so re-picking the
    #: original finds this project, and the edit page can say so. Dropped from
    #: the config when unset.
    source: str | None = None
    source_key: str | None = None
    #: What a VOLUME is, recorded at registration (plexora/server/volume).
    #: `axes` is the served axes ("czyx", "tczyx"); `shape` the served extent
    #: `{t, c, z, y, x}`; `default_view` the view token the viewer opens on;
    #: `z_semantics`/`t_semantics` whether a stored z/t axis is depth/time or
    #: imaging cycles folded into channels (see volume/sources/tiff.py for why
    #: that is a decision and not a fact). All None for a planar image, and
    #: dropped from the config when unset, so every project that predates
    #: volumes is written back byte for byte.
    axes: str | None = None
    shape: Mapping[str, int] | None = None
    default_view: str | None = None
    z_semantics: str | None = None
    t_semantics: str | None = None
    #: The z step and frame interval somebody TYPED, `{value, unit, source}`
    #: like `pixel_size`. What the file states is read from the file on every
    #: load and never copied in here (same rule as `pixel_size`).
    pixel_size_z: Mapping[str, Any] | None = None
    frame_interval: Mapping[str, Any] | None = None
    #: Projections pinned to disk as layers: `[{token, layer, path, key, pinnedAt}]`.
    views: tuple[Mapping[str, Any], ...] = ()
    #: Which image inside `src` this is, for a file that holds several (a
    #: CZI's scenes, an ND2's positions, a LIF's images, an MCD's
    #: acquisitions, a VSI's scan areas: server/utils/formats): the position
    #: in what the file lists. Not part of `src`, which stays the real path
    #: everything that stats, relinks or ships the file reads. Written only
    #: for a file holding more than one image, so every other project is
    #: written back byte for byte; absent reads as the first (`index`).
    image_index: int | None = None

    @property
    def index(self) -> int:
        """`image_index`, with absent read as 0: the first image of the file."""
        return int(self.image_index or 0)

    @classmethod
    def from_entry(cls, entry: Mapping[str, Any]) -> "ImageSpec":
        return cls(
            src=entry.get("channelFile"),
            kind=entry.get("image_kind") or "ome_tiff",
            channels=tuple(entry.get("imageData") or ()),
            width=entry.get("width"),
            height=entry.get("height"),
            max_level=entry.get("maxLevel"),
            tile_width=entry.get("tileWidth"),
            tile_height=entry.get("tileHeight"),
            num_channels=entry.get("num_channels"),
            pyramid=entry.get("imagePyramid"),
            pyramid_key=entry.get("imagePyramidKey"),
            image_type_choice=entry.get("imageTypeChoice"),
            image_type_detected=entry.get("imageTypeDetected"),
            image_type_reason=entry.get("imageTypeReason"),
            pixel_size=normalize_pixel_size(entry.get("pixelSize")),
            modality=entry.get("imageModality"),
            source=entry.get("imageSource"),
            source_key=entry.get("imageSourceKey"),
            axes=entry.get("imageAxes") or None,
            shape=_volume_shape(entry.get("imageShape")),
            default_view=entry.get("imageDefaultView") or None,
            z_semantics=entry.get("imageZSemantics") or None,
            t_semantics=entry.get("imageTSemantics") or None,
            pixel_size_z=normalize_pixel_size(entry.get("pixelSizeZ")),
            frame_interval=_frame_interval(entry.get("frameInterval")),
            views=tuple(v for v in (entry.get("imageViews") or ()) if isinstance(v, Mapping)),
            image_index=_image_index(entry.get("imageIndex")),
        )

    def to_entry(self) -> dict:
        return _clean({
            "channelFile": self.src,
            "image_kind": self.kind,
            "imageData": list(self.channels),
            "width": self.width,
            "height": self.height,
            "maxLevel": self.max_level,
            "tileWidth": self.tile_width,
            "tileHeight": self.tile_height,
            "num_channels": self.num_channels,
            "imagePyramid": self.pyramid,
            "imagePyramidKey": self.pyramid_key,
            "imageTypeChoice": self.image_type_choice,
            "imageTypeDetected": self.image_type_detected,
            "imageTypeReason": self.image_type_reason,
            "pixelSize": dict(self.pixel_size) if self.pixel_size else None,
            "imageModality": self.modality,
            "imageSource": self.source,
            "imageSourceKey": self.source_key,
            "imageAxes": self.axes,
            "imageShape": dict(self.shape) if self.shape else None,
            "imageDefaultView": self.default_view,
            "imageZSemantics": self.z_semantics,
            "imageTSemantics": self.t_semantics,
            "pixelSizeZ": dict(self.pixel_size_z) if self.pixel_size_z else None,
            "frameInterval": dict(self.frame_interval) if self.frame_interval else None,
            "imageViews": [dict(v) for v in self.views] if self.views else None,
            "imageIndex": self.image_index,
        })

    @property
    def depth(self) -> int:
        """Planes along z served as depth (1 for a planar image)."""
        try:
            return max(1, int((self.shape or {}).get("z", 1)))
        except (TypeError, ValueError):
            return 1

    @property
    def frames(self) -> int:
        """Time points served as frames (1 for a still image)."""
        try:
            return max(1, int((self.shape or {}).get("t", 1)))
        except (TypeError, ValueError):
            return 1

    @property
    def is_volumetric(self) -> bool:
        return self.depth > 1 or self.frames > 1

    @property
    def is_blank(self) -> bool:
        """Whether this frame has no image file behind it.

        Asked rather than compared, because the places that care are asking
        "is there a picture" and not "which reader" -- the provider, the
        thumbnail, the resources row and the edit page's image section.
        """
        return self.kind == IMAGE_KIND_BLANK

    @property
    def real_channels(self) -> list[Mapping[str, Any]]:
        """Image channels, excluding the 'Area' placeholder that only exists
        when segmentation was registered."""
        return [c for c in self.channels if c.get("fullname") != "Area"]

    @property
    def channel_names(self) -> list[str]:
        return [c["fullname"] for c in self.real_channels]


def _volume_shape(value) -> dict | None:
    """A stored `{t, c, z, y, x}`, or None for anything unusable."""
    if not isinstance(value, Mapping):
        return None
    out = {}
    for axis in ("t", "c", "z", "y", "x"):
        try:
            size = int(value.get(axis, 1))
        except (TypeError, ValueError):
            return None
        if size < 1:
            return None
        out[axis] = size
    return out


def _image_index(value) -> int | None:
    """A stored `imageIndex`: a position, or None for absent or unusable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        index = int(value)
    except (TypeError, ValueError):
        return None
    return index if index >= 0 else None


def _frame_interval(raw) -> dict | None:
    """A typed frame interval `{value, unit, source}` (unit defaults to s)."""
    if not isinstance(raw, Mapping):
        return None
    normalized = normalize_pixel_size({**raw, "unit": raw.get("unit") or "s"})
    return normalized


def _mask_scale(value) -> int:
    """A stored mask scale, or 1 for anything that is not a power of two."""
    try:
        scale = int(value or 1)
    except (TypeError, ValueError):
        return 1
    return scale if scale >= 1 and scale & (scale - 1) == 0 else 1


@dataclass(frozen=True)
class SegmentationSpec:
    """The mask, when there is one.

    `derived` is the pyramid Plexora serves; `source`/`source_key` fingerprint
    the user's original so a later load can confirm the derived file is still
    current with a stat instead of rebuilding it.
    """

    derived: str | None = None
    source: str | None = None
    source_key: str | None = None
    mode: str | None = None
    status: str = "ready"
    #: Where a mask stated as POLYGONS lands in the reference frame, when the
    #: run says so -- `[a, b, c, d, e, f]` in the layers' canvas order. None
    #: for a raster mask, which is in the reference frame by construction, and
    #: for a Xenium run, whose boundaries share the transcripts' frame (see
    #: `boundary_mask.geometry_for`). Written only when set, so every existing
    #: project round-trips byte for byte.
    transform: tuple | None = None
    #: Mask pixels per reference-image pixel: 1, or a power of two when the
    #: mask was drawn from polygons finer than the image
    #: (`boundary_mask.mask_scale`). Its level `j` is the image's level
    #: `j - log2(scale)`. Written only when above 1.
    scale: int = 1

    @classmethod
    def from_entry(cls, entry: Mapping[str, Any]) -> "SegmentationSpec":
        return cls(
            derived=entry.get("segmentation") or None,
            source=entry.get("segmentationSource") or None,
            source_key=entry.get("segmentationSourceKey") or None,
            mode=entry.get("segmentationMode") or None,
            status=entry.get("segmentation_status") or "ready",
            transform=normalize_transform(entry.get("segmentationTransform")),
            scale=_mask_scale(entry.get("segmentationScale")),
        )

    def to_entry(self) -> dict:
        out = {"segmentation": self.derived, "segmentation_status": self.status}
        out.update(_clean({
            "segmentationSource": self.source,
            "segmentationSourceKey": self.source_key,
            "segmentationMode": self.mode,
            "segmentationTransform": (list(self.transform)
                                      if self.transform else None),
            "segmentationScale": self.scale if self.scale > 1 else None,
        }))
        return out

    @property
    def extra_levels(self) -> int:
        """Levels the mask has past the image's finest."""
        return self.scale.bit_length() - 1

    @property
    def available(self) -> bool:
        """A mask the viewer can serve right now. A pending job has a source but
        no derived pyramid yet, so this is False until it lands."""
        return bool(self.derived)

    @property
    def pending(self) -> bool:
        return self.status == "pending"

    @property
    def requested(self) -> bool:
        """The user has supplied a mask, whether or not it is servable yet."""
        return bool(self.derived or self.source)


#: The three scientific resources a project can have, in the order the attach
#: screens present them. Deliberately not "everything a project owns": ROIs,
#: figures, gates and settings are application state, they live in this
#: server's own database, and they are never bound to anywhere else.
RESOURCE_KINDS = ("image", "segmentation", "table")


@dataclass(frozen=True)
class ResourceBinding:
    """Where one scientific resource lives, when it is not simply here.

    A project with no bindings is the ordinary single-server project, and that
    is the state of every project registered before this existed: absence means
    local, so there is no migration and nothing to backfill.

    What this holds is deliberately not a path. A path is the answer for a local
    resource and is recorded where it always was (`channelFile`, `segmentation`,
    `dataset.src`); a node-backed resource has no path on this machine, and
    storing the node's own filesystem layout here would bake one machine's
    mount points into a file another machine reads.

    `fingerprint` is what the resource looked like when it was attached -- size,
    mtime, and the per-kind identity facts (`row_count`, the cell-id range, the
    image's dimensions). It is checked before anything is written back through
    the node, because a table whose row count changed cannot receive per-row
    results: every value would land on a different cell than the one it was
    computed for.
    """

    kind: str
    provider: str = "local"
    node: str | None = None
    resource_id: str | None = None
    fingerprint: Mapping[str, Any] | None = None
    capabilities: tuple[str, ...] = ()
    #: Subkeys this class does not model, preserved verbatim -- the same
    #: promise `Project.extra` makes, applied per binding so a newer Plexora's
    #: extra facts survive a save by an older one.
    extra: Mapping[str, Any] = field(default_factory=dict)

    _FIELDS: ClassVar[tuple] = ("provider", "node", "resource_id",
                                "fingerprint", "capabilities")

    @property
    def is_node(self) -> bool:
        return self.provider == "node"

    @classmethod
    def from_dict(cls, kind: str, raw: Mapping[str, Any] | None) -> "ResourceBinding | None":
        if not raw:
            return None
        return cls(
            kind=kind,
            provider=raw.get("provider") or "local",
            node=raw.get("node") or None,
            resource_id=raw.get("resource_id") or None,
            fingerprint=dict(raw["fingerprint"]) if raw.get("fingerprint") else None,
            capabilities=tuple(raw.get("capabilities") or ()),
            extra={k: v for k, v in raw.items() if k not in cls._FIELDS},
        )

    def to_dict(self) -> dict:
        out = dict(self.extra)
        out["provider"] = self.provider
        out.update(_clean({
            "node": self.node,
            "resource_id": self.resource_id,
            "fingerprint": dict(self.fingerprint) if self.fingerprint else None,
        }))
        if self.capabilities:
            out["capabilities"] = list(self.capabilities)
        return out

    def can(self, capability: str) -> bool:
        """Whether the node serving this declared it can do something.

        Asked rather than assumed because a node is a pip install of its own:
        one built without the ROI plugin cannot run `roi.map_cells`, and finding
        that out from a 404 halfway through a user's export is a worse answer
        than not offering the button.
        """
        return capability in self.capabilities


#: Keys ImageSpec, SegmentationSpec and the Project itself own. Anything else
#: in an entry is unmodelled and round-trips through `extra`.
_MODELLED_KEYS = frozenset({
    "channelFile", "image_kind", "imageData", "width", "height", "maxLevel",
    "tileWidth", "tileHeight", "num_channels", "imagePyramid", "imagePyramidKey",
    "imageTypeChoice", "imageTypeDetected", "imageTypeReason", "pixelSize",
    "imageModality", "imageSource", "imageSourceKey", "bundles",
    "segmentation", "segmentation_status", "segmentationSource",
    "segmentationSourceKey", "segmentationMode", "segmentationScale",
    "segmentationTransform", "dataset", "createdAt", "lastOpenedAt", "cellLayer", "confirmed",
    "resources", "spatialLayers", "imageRender", "imageDepth",
    "imageAxes", "imageShape", "imageDefaultView", "imageZSemantics",
    "imageTSemantics", "pixelSizeZ", "frameInterval", "imageViews", "imageIndex",
    "title", "id",
})


#: What a stored project id may look like. Plexora writes 32 hex characters
#: (`new_project_id`); anything of this shape that another app or a bundle
#: wrote is kept as it is, and anything else is treated as no id, so the next
#: write gives the project a proper one.
_ID_SHAPE = re.compile(r"^[0-9A-Za-z_-]{8,64}$")


def new_project_id() -> str:
    """A project id: `uuid4().hex`, 32 hex characters. Long enough to be
    unique between users and machines, because a bundle carries it from one
    person's library to another's and a later sync keys on it."""
    return uuid.uuid4().hex


def clean_project_id(value: Any) -> str | None:
    """A stored id as it is, or None when there is none or it is not one."""
    if isinstance(value, str) and _ID_SHAPE.match(value.strip()):
        return value.strip()
    return None


#: Requirement keys that describe the feature table rather than the project.
#: Swapping the data file invalidates the answers to these -- the columns they
#: name may not exist in the new file -- while the mask and the cell-layer
#: choice are unaffected by it.
def _is_table_scoped(key: str) -> bool:
    return (key in ("table", "markers", "features", "coordinates")
            or key.startswith("role:"))


def _with_coordinate_spec(spec, answer: Mapping[str, Any]):
    """Validate one coordinate answer and write it onto a DataSpec.

    Shared by `with_coordinates` and the obs half of `with_role_answers`, so
    the two cannot disagree about what a valid answer is.

    Validation is against what the file was recorded as carrying. An obsm key
    is only checked when that list is known: a project imported before obsm was
    recorded has an empty list, and refusing every answer because we never
    looked would block the one control that can fix it.
    """
    answer = dict(answer or {})
    source = answer.get("source")
    if source == "obsm":
        key = (answer.get("obsm_key") or "").strip()
        if not key:
            raise ValueError("Choose which obsm array holds the coordinates.")
        known = [entry.get("name") for entry in spec.obsm]
        if known and key not in known:
            raise ValueError(f"This file has no obsm array named {key!r}.")
        return replace(spec, coordinates={"source": "obsm", "obsm_key": key})
    if source == "obs":
        x = (answer.get("x_column") or "").strip()
        y = (answer.get("y_column") or "").strip()
        if not x or not y:
            raise ValueError("Pick both an X and a Y coordinate column, or neither.")
        known = list(spec.obs_columns)
        missing = [c for c in (x, y) if known and c not in known]
        if missing:
            raise ValueError(f"This file has no obs column named {missing[0]!r}.")
        return replace(spec, coordinates={
            "source": "obs", "x_column": x, "y_column": y})
    raise ValueError("Say whether the coordinates are in obs or obsm.")


#: Written by a requirements modal that could not name the role it was asking
#: about (Requirement.describe() did not send `role`, so every select posted
#: under this one key). Its presence in a stored `confirmed` list means the
#: role answers recorded alongside it were discarded before they reached the
#: project -- see _repair_confirmed.
_LOST_ROLE_KEY = "role:undefined"


#: The longest display name a project may carry. Long enough for a sentence
#: about a sample, short enough that a card and the viewer's corner label can
#: still show it on one line with an ellipsis.
MAX_TITLE = 120


def clean_title(value: Any, name: str) -> str | None:
    """A display name as it should be stored, or None for "use the name".

    Trimmed, with every run of whitespace inside it folded to one space, so a
    pasted title with a tab or a line break in it reads as the words it is.
    Empty, or the project's own name, is None: a title that says the same as
    the key is not a title, and storing it would freeze today's name into a
    second field. Raises ValueError for anything that cannot be shown on one
    line -- a control character -- or that is longer than `MAX_TITLE`.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("A project name must be text.")
    # Line breaks and tabs are whitespace a paste brings along, not content:
    # they are folded below. Any other control character is refused.
    if any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r" for ch in value):
        raise ValueError("A project name cannot contain control characters.")
    cleaned = " ".join(value.split())
    if not cleaned or cleaned == name:
        return None
    if len(cleaned) > MAX_TITLE:
        raise ValueError(f"That name is too long (limit {MAX_TITLE} characters).")
    return cleaned


def read_title(value: Any, name: str) -> str | None:
    """A stored title, read leniently: a hand-edited entry whose title no
    longer passes `clean_title` shows the project's name rather than failing
    to load."""
    try:
        return clean_title(value, name)
    except ValueError:
        return None


def _repair_depth(value: Any) -> int:
    """How many registered layers sit beneath the reference image, repaired.

    Read rather than validated, because this is a stored index into a list
    that can shrink: remove the layer the image was dragged above and the
    stored depth outlives it. `all_layers` clamps to the list it actually has,
    so a depth that is too large only ever means "on top" -- which is what the
    user last asked for -- and anything unreadable means the default, which is
    the ground.
    """
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _repair_confirmed(keys: Iterable[str]) -> tuple[str, ...]:
    """Drop role confirmations that were recorded without the answer.

    A project carrying `role:undefined` was set up through the broken modal:
    the user picked columns, the answers were thrown away, and the questions
    were marked answered anyway -- so the project kept its guessed roles and
    nothing would ever ask again. Un-confirming the roles is what puts them
    back in front of the user once, which is the only way the real answer can
    still be given. Every other confirmation is left alone; those keys were
    posted correctly.

    Done on read so existing configs repair themselves without a migration.
    """
    keys = tuple(keys or ())
    if _LOST_ROLE_KEY not in keys:
        return keys
    return tuple(k for k in keys if not k.startswith("role:"))


def _resources_from_entry(entry: Mapping[str, Any]) -> dict:
    """The `resources` block as typed bindings, keeping only the remote ones.

    A binding that says `provider: "local"` is dropped rather than kept as an
    object meaning "here", so `project.resources` reads as "the resources that
    are somewhere else" and an empty mapping is unambiguous. That matters
    downstream: `ProviderSet.has_remote` is what every dispatch guard tests,
    and a project holding three local bindings must produce the same False as a
    project holding none.
    """
    raw = entry.get("resources")
    if not isinstance(raw, Mapping):
        return {}
    bindings = {}
    for kind in RESOURCE_KINDS:
        binding = ResourceBinding.from_dict(kind, raw.get(kind))
        if binding is not None and binding.is_node:
            bindings[kind] = binding
    return bindings


#: What a layer draws, and therefore how the viewer draws it. Five kinds, not
#: one per modality: this is a rendering strategy, and a channel group IS an
#: image layer with more than one channel, spots and bins ARE points with a
#: render hint, and an annotation IS a shape somebody can edit. A `surface` is
#: a triangle mesh in the volume's voxel frame, drawn by the 3-D view's mesh
#: renderer (plexora/server/surface). Adding a kind means adding a renderer;
#: adding a modality does not.
LAYER_KINDS = ("image", "labels", "points", "shapes", "surface")

#: What a registered layer may be RE-categorised as after import, per kind,
#: as (modality, what the edit page calls it). Within a kind only: the kind
#: is how the layer is drawn, and turning a picture into points is not a
#: correction but a different import. For a points layer the modality picks
#: the builder that prepares it, so changing it rebuilds the layer; for the
#: others it is what the layer is called and filed as, and the pixels are
#: drawn exactly as before.
LAYER_CATEGORIES = {
    "image": (("he", "H&E / brightfield"),
              ("multiplex", "Fluorescence / multiplex"),
              ("xenium_morphology", "Morphology"),
              ("picture", "Picture")),
    "labels": (("mask", "Segmentation mask"),),
    # Only modalities a builder is registered for: one without a builder
    # waits forever, which is what a Visium spots points layer used to do.
    "points": (("transcripts", "Transcripts"),
               ("visium_bins", "Visium HD bins")),
    "shapes": (("cell_boundaries", "Cell boundaries"),
               ("nucleus_boundaries", "Nucleus boundaries"),
               ("annotations", "Annotations")),
}

#: The id of the layer synthesized from `Project.image`. Reserved: a stored
#: layer may not claim it, because it is the coordinate system every other
#: layer's transform is expressed against.
REFERENCE_LAYER_ID = "__image__"

#: The ids of the two layers synthesized from `Project.segmentation` and the
#: table's coordinate roles. Reserved for the same reason.
MASK_LAYER_ID = "__mask__"
CENTROID_LAYER_ID = "__centroids__"

RESERVED_LAYER_IDS = (REFERENCE_LAYER_ID, MASK_LAYER_ID, CENTROID_LAYER_ID)

#: An affine that changes nothing, in the order every consumer of it wants:
#: [a, b, c, d, e, f] as canvas's setTransform/SVG's matrix() take them, NOT a
#: numpy 2x3. The client's hot path is `ctx.transform(...layer.transform)`, and
#: a conversion there would run per overlay per frame.
IDENTITY_TRANSFORM = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def normalize_transform(raw):
    """Six finite floats, or None for "this layer is already in place".

    None rather than the identity tuple, so `to_entry` can leave the key out
    and every project that predates layers is written back byte for byte. It is
    also the honest value: a layer with no transform has not been registered,
    which is a different claim from one registered as aligned.
    """
    if raw is None:
        return None
    try:
        values = tuple(float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    if len(values) != 6 or not all(v == v and abs(v) != float("inf") for v in values):
        return None
    return values


@dataclass(frozen=True)
class LayerSpec:
    """One registered layer of one project's spatial scene.

    The generalisation of `ImageSpec`: everything a layer needs to be drawn in
    the reference coordinate system, and nothing about what the data means. A
    transcript layer's gene vocabulary, a cell layer's phenotypes and a spot
    layer's expression are all absent on purpose -- they belong to whichever
    plugin interprets them, and putting them here would send them to the client
    on every viewer boot (see `/config`).

    `kind` decides the renderer; see LAYER_KINDS.

    `transform` maps this layer's own pixel/coordinate space into the reference
    layer's full-resolution pixel grid. Stored separately from the data it
    describes, so registering a layer never rewrites the file it came from, and
    absent when the two already coincide.

    `binding` is this layer's own resource, when it lives on another machine.
    Deliberately per-layer rather than per-project: a scene can perfectly well
    have its morphology image on an HPC node and its transcripts here.

    `render` is the per-kind bag the client reads -- opacity, colours, point
    size, outline width. Unmodelled on purpose: it is presentation, the server
    never acts on it, and every addition to it would otherwise be a change here.
    """

    id: str
    kind: str = "image"
    label: str = ""
    src: str | None = None
    #: Same `{name, fullname, src}` shape as ImageSpec.channels, because the
    #: tile path indexes it identically and one channel UI has to serve both.
    channels: tuple[Mapping[str, Any], ...] = ()
    width: int | None = None
    height: int | None = None
    max_level: int | None = None
    tile_width: int | None = None
    tile_height: int | None = None
    #: Which entry of the reference image's `imageData` this layer's tiles come
    #: from, for the layers that borrow it rather than having a source of their
    #: own. Exactly one does: the mask, whose tiles are served as `imageData[0]`
    #: -- the "Area" placeholder. Stated here so the client stops re-deriving
    #: "index 0, but only when the project has a segmentation" in three places
    #: that can disagree.
    channel_index: int | None = None
    #: The derived coarse levels, as ImageSpec.pyramid -- a layer store that
    #: arrives without enough resolution levels gets them built once at
    #: registration, and the key fingerprints the source.
    pyramid: str | None = None
    pyramid_key: str | None = None
    transform: tuple[float, ...] | None = None
    #: Which of the source's coordinate systems `transform` was read from
    #: ("global" for SpatialData). Kept so a re-read can tell whether the stored
    #: transform still corresponds to what the file says.
    coordinate_system: str | None = None
    pixel_size: Mapping[str, Any] | None = None
    #: What this layer IS, as opposed to how it is drawn: `transcripts`,
    #: `cell_boundaries`, `he`, `multiplex`, `visium_spots`, `mask`. `kind` is
    #: the renderer and is one of four; this is open, and it is what a plugin
    #: declares it can interpret. Core never holds the list -- see
    #: `plexora.api.layers` and `Requires.layers`.
    modality: str | None = None
    #: Where this layer came from, when it came from a bundle rather than a
    #: file somebody pointed at: `{bundle, format, root}`. Kept so "+ Add
    #: Layer" can offer the rest of a run it already knows about, and so
    #: re-importing a store after a corrected pixel size replaces its layers in
    #: place instead of appending a second copy of each.
    source: Mapping[str, Any] | None = None
    #: `ready` | `pending` | `failed`. SegmentationSpec's pattern, per layer,
    #: for the layers whose drawable form has to be built first -- transcript
    #: tiles, derived coarse levels. Written only when it is not `ready`, so
    #: every layer registered before this existed reads back byte for byte.
    status: str = "ready"
    #: What this layer still needs before it can be drawn or interpreted, the
    #: way `DataSpec.unresolved` has it: a question recorded rather than an
    #: import refused. The Layer Manager shows it; answering it strikes it off.
    unresolved: tuple[str, ...] = ()
    #: How `transform` was arrived at: `store` (the file declared it), `run` or
    #: `pixel_size` (derived from a calibration), `assumed` (nothing said so,
    #: and the panel says "aligned by assumption"), `manual` (somebody set it).
    #: Provenance rather than a second transform, and load-bearing for exactly
    #: one thing: correcting a pixel size recomputes the `pixel_size`-sourced
    #: transforms and leaves a stored or a manual one alone.
    transform_source: str | None = None
    render: Mapping[str, Any] = field(default_factory=dict)
    binding: "ResourceBinding | None" = None
    visible: bool = True
    extra: Mapping[str, Any] = field(default_factory=dict)

    #: Keys this class models. Anything else round-trips through `extra`, on the
    #: same rule the Project itself follows.
    _MODELLED: ClassVar[frozenset] = frozenset({
        "id", "kind", "label", "src", "channels", "width", "height", "maxLevel",
        "tileWidth", "tileHeight", "channelIndex", "pyramid", "pyramidKey", "transform",
        "coordinateSystem", "pixelSize", "render", "resource", "visible",
        "modality", "source", "status", "unresolved", "transformSource",
    })

    @classmethod
    def from_entry(cls, entry: Mapping[str, Any]) -> "LayerSpec":
        entry = entry or {}
        kind = entry.get("kind")
        return cls(
            id=str(entry.get("id") or ""),
            kind=kind if kind in LAYER_KINDS else "image",
            label=str(entry.get("label") or ""),
            src=entry.get("src"),
            channels=tuple(entry.get("channels") or ()),
            width=entry.get("width"),
            height=entry.get("height"),
            max_level=entry.get("maxLevel"),
            tile_width=entry.get("tileWidth"),
            tile_height=entry.get("tileHeight"),
            channel_index=entry.get("channelIndex"),
            pyramid=entry.get("pyramid"),
            pyramid_key=entry.get("pyramidKey"),
            transform=normalize_transform(entry.get("transform")),
            coordinate_system=entry.get("coordinateSystem"),
            pixel_size=normalize_pixel_size(entry.get("pixelSize")),
            modality=entry.get("modality") or None,
            source=(dict(entry["source"])
                    if isinstance(entry.get("source"), Mapping) else None),
            status=entry.get("status") or "ready",
            unresolved=tuple(str(key) for key in (entry.get("unresolved") or ())
                             if key),
            transform_source=entry.get("transformSource") or None,
            render=dict(entry.get("render") or {}),
            binding=ResourceBinding.from_dict("image", entry.get("resource")),
            visible=entry.get("visible") is not False,
            extra={k: v for k, v in entry.items() if k not in cls._MODELLED},
        )

    def to_entry(self) -> dict:
        entry = dict(self.extra)
        entry["id"] = self.id
        entry["kind"] = self.kind
        entry.update(_clean({
            "label": self.label or None,
            "src": self.src,
            "channels": list(self.channels) or None,
            "width": self.width,
            "height": self.height,
            "maxLevel": self.max_level,
            "tileWidth": self.tile_width,
            "tileHeight": self.tile_height,
            "channelIndex": self.channel_index,
            "pyramid": self.pyramid,
            "pyramidKey": self.pyramid_key,
            "transform": list(self.transform) if self.transform else None,
            "coordinateSystem": self.coordinate_system,
            "pixelSize": dict(self.pixel_size) if self.pixel_size else None,
            "modality": self.modality,
            "source": dict(self.source) if self.source else None,
            "transformSource": self.transform_source,
            "render": dict(self.render) or None,
            # Only a node binding is written. A local one is the absence of a
            # key, exactly as `Project.resources` has it.
            "resource": (self.binding.to_dict()
                         if self.binding is not None and self.binding.is_node else None),
        }))
        # Written only when false: True is the default, and an explicit `true`
        # in every layer entry is noise in a file people read.
        if not self.visible:
            entry["visible"] = False
        # Same rule for the two build-state keys. `ready` and "nothing
        # outstanding" are what every layer written before these existed meant,
        # so omitting them is what keeps those entries byte for byte.
        if self.status != "ready":
            entry["status"] = self.status
        if self.unresolved:
            entry["unresolved"] = list(self.unresolved)
        return entry

    @property
    def is_remote(self) -> bool:
        return self.binding is not None and self.binding.is_node

    @property
    def affine(self) -> tuple[float, ...]:
        """The transform as six numbers, identity where none is stored. For
        drawing; read `transform` to tell "aligned" from "never registered"."""
        return self.transform or IDENTITY_TRANSFORM

    @property
    def available(self) -> bool:
        """A layer the viewer can draw right now.

        `SegmentationSpec.available`, generalised: a layer whose tiles are
        still being built has a source and a place in the stack but nothing to
        show, and drawing it would request tiles that 404.
        """
        return self.status == "ready"

    @property
    def pending(self) -> bool:
        return self.status == "pending"

    @property
    def failed(self) -> bool:
        return self.status == "failed"

    def resolved(self, **answers) -> "LayerSpec":
        """This layer with `answers` applied and those questions struck off.

        `DataSpec.resolved`'s contract, for the same reason: answering IS
        setting the field, so the value and the list of what is outstanding
        cannot drift apart. Answers that name no field of this class strike
        their question off without setting anything -- a question can be about
        something stored elsewhere (which table a store's cells are in), and
        the layer still has to stop asking it.
        """
        remaining = tuple(key for key in self.unresolved if not answers.get(key))
        known = {name: value for name, value in answers.items()
                 if name in _LAYER_FIELD_NAMES}
        return replace(self, **known, unresolved=remaining)


#: The names `LayerSpec.resolved` may write. Computed once rather than listed,
#: so it cannot fall behind the dataclass.
_LAYER_FIELD_NAMES = frozenset(LayerSpec.__dataclass_fields__)


def _bundles_from_entry(entry: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """The `bundles` block, dropping anything with no id.

    A bundle is a note about where a group of layers came from, not something
    the viewer draws, so an unusable entry is dropped rather than repaired --
    on the same rule `_layers_from_entry` follows.
    """
    raw = entry.get("bundles")
    if not isinstance(raw, (list, tuple)):
        return ()
    out, seen = [], set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        bundle_id = str(item.get("id") or "")
        if not bundle_id or bundle_id in seen:
            continue
        seen.add(bundle_id)
        out.append(dict(item))
    return tuple(out)


def _layers_from_entry(entry: Mapping[str, Any]) -> tuple["LayerSpec", ...]:
    """The `spatialLayers` block as typed specs, dropping the unusable.

    A layer with no id cannot be addressed, ordered or transformed, and a layer
    claiming a reserved id would shadow the reference image -- both are dropped
    rather than repaired, because either one means the writer did not know what
    it was doing and guessing would hide that.
    """
    raw = entry.get("spatialLayers")
    if not isinstance(raw, (list, tuple)):
        return ()
    layers, seen = [], set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        layer = LayerSpec.from_entry(item)
        if not layer.id or layer.id in RESERVED_LAYER_IDS or layer.id in seen:
            continue
        seen.add(layer.id)
        layers.append(layer)
    return tuple(layers)


@dataclass(frozen=True)
class Project:
    """One registered project."""

    name: str
    image: ImageSpec = field(default_factory=ImageSpec)
    segmentation: SegmentationSpec = field(default_factory=SegmentationSpec)
    dataset: DataSpec | None = None
    created_at: str | None = None
    last_opened_at: str | None = None
    #: One of CELL_LAYERS when the user has overridden the default on the edit
    #: page, None otherwise. Read `cell_layer` rather than this: that resolves
    #: the default, and it is what every drawing surface wants.
    cell_layer_choice: str | None = None
    #: Requirement keys the user has explicitly answered, as opposed to values
    #: the column predictor guessed. The two are indistinguishable by looking at
    #: the stored value, and they are not the same thing: a guess should be put
    #: in front of the user once, an answer never again.
    confirmed: tuple[str, ...] = ()
    #: kind -> ResourceBinding, for the resources that are NOT on this machine.
    #:
    #: Empty for every single-server project, which is what makes the whole
    #: multi-source path free when it is not used: `resolve_providers` reads
    #: this, finds nothing, and hands back three local providers.
    resources: Mapping[str, "ResourceBinding"] = field(default_factory=dict)
    #: Registered layers beyond the reference image -- a second slide, a
    #: transcript layer, boundary polygons. Empty for every project that
    #: predates them, which is what makes the whole layer path free when it is
    #: not used.
    #:
    #: Named `spatial_layers` rather than `layers` because `project.dataset`
    #: already has a `layers` -- the expression matrices in an AnnData file --
    #: and two attributes one dot apart meaning entirely different things is a
    #: trap nobody would hit twice but everybody hits once. Stored under
    #: `spatialLayers` for the same reason.
    spatial_layers: tuple["LayerSpec", ...] = ()
    #: How the reference image is DRAWN, for the choices that belong to the
    #: user rather than to the file -- today the ground its channels composite
    #: onto, and nothing else.
    #:
    #: The reference layer is synthesized from `ImageSpec` rather than stored
    #: (see `reference_layer`), so it had nowhere to put an answer to a
    #: question about presentation. It needed one the moment the image stopped
    #: being the one layer with nothing underneath it: a ground is only worth
    #: naming when it can be seen, and it can be seen now.
    #:
    #: Empty for every project that has never been asked, which is what keeps
    #: `imageRender` out of every config.json that does not need it.
    image_render: Mapping[str, Any] = field(default_factory=dict)
    #: How many registered layers are drawn BENEATH the reference image.
    #:
    #: 0 -- the ground, where it has always been and where all but a handful of
    #: projects will leave it. Anything else is a user who dragged the image's
    #: card up the stack, which is a thing they can do now: a project whose
    #: reference happens to be the multiplex and whose H&E arrived as a layer
    #: is the same scene as one imported the other way round, and which image
    #: was opened first should not decide which one can be on top.
    #:
    #: An index rather than a place in `spatial_layers`, because the reference
    #: is not one of them -- it is synthesized, it carries no transform, and
    #: every other layer's registration is expressed against it.
    image_depth: int = 0
    #: Where groups of layers came from: `[{id, format, root, label}]`, one per
    #: store or run this sample was imported from.
    #:
    #: Not derivable from the layers themselves, and worth keeping for two
    #: things: "+ Add Layer" offers the rest of a run it already knows about
    #: without the user finding the folder again, and a re-import of the same
    #: root replaces those layers in place. Empty for every project imported
    #: from loose files, which is what keeps it free when it is not used.
    bundles: tuple[Mapping[str, Any], ...] = ()
    #: What the user calls this project, when that is not its name. None for
    #: every project that has never been given one, and for one whose title was
    #: cleared. `name` stays the key -- config.json, the folder, `<name>.db`,
    #: every URL -- so renaming is this field and nothing else. Read
    #: `display_name` rather than this: that resolves the fallback.
    title: str | None = None
    #: The project's identity, beside its name: `uuid4().hex`, stored under
    #: `id`. `name` stays the key of everything -- config.json, the folder,
    #: every URL -- and this is what recognises the same project through two
    #: locations, in a bundle, and in a dataset that recorded it.
    #:
    #: Always set. A record whose entry has none -- one written before ids
    #: existed, or one being built for a registration -- is given one when it
    #: is made, and copies made from it (`patch`) carry the same one, so every
    #: registry gains ids on its next write with no migration pass and a
    #: record reports one id however it is copied before it is saved. Kept
    #: from then on; a project registered again under the same name keeps the
    #: one it had (`save`). `recorded_id` says whether config.json holds it
    #: yet. Not compared: two reads of one entry are the same record.
    id: str | None = field(default=None, compare=False)
    #: Keys this module does not model, preserved verbatim across a save.
    extra: Mapping[str, Any] = field(default_factory=dict)
    #: The root this project's registry entry was read from, and therefore
    #: where its image, mask and feature table live.
    #:
    #: None for a project built in memory rather than loaded -- `save()` then
    #: falls back to the user's own root, which is what the programmatic
    #: registration API in plexora/datasource.py wants.
    #:
    #: Never serialized: it is a fact about where the entry was found, not a
    #: field of the entry, and writing it would freeze one machine's layout
    #: into a file that another machine reads.
    home_root: Path | None = None
    #: Whether `id` was made for this record rather than read or given --
    #: what `save` and `recorded_id` ask. An init field so `patch` carries
    #: it with the id.
    _id_made: bool = field(default=False, compare=False, repr=False)

    def __post_init__(self):
        if clean_project_id(self.id) is None:
            object.__setattr__(self, "id", new_project_id())
            object.__setattr__(self, "_id_made", True)

    @property
    def recorded_id(self) -> str | None:
        """The id as config.json records it, or None for an entry not
        written since ids existed (its `id` is then the one its next write
        will record)."""
        return None if self._id_made else self.id

    # -- construction ----------------------------------------------------

    @classmethod
    def from_entry(cls, name: str, entry: Mapping[str, Any] | None,
                   home_root=None) -> "Project":
        entry = entry or {}
        return cls(
            name=name,
            home_root=Path(home_root) if home_root is not None else None,
            image=ImageSpec.from_entry(entry),
            segmentation=SegmentationSpec.from_entry(entry),
            dataset=DataSpec.from_dict(entry.get("dataset")),
            created_at=entry.get("createdAt"),
            last_opened_at=entry.get("lastOpenedAt"),
            cell_layer_choice=(entry.get("cellLayer")
                               if entry.get("cellLayer") in CELL_LAYERS else None),
            confirmed=_repair_confirmed(entry.get("confirmed")),
            resources=_resources_from_entry(entry),
            spatial_layers=_layers_from_entry(entry),
            image_render=dict(entry.get("imageRender") or {}),
            image_depth=_repair_depth(entry.get("imageDepth")),
            bundles=_bundles_from_entry(entry),
            title=read_title(entry.get("title"), name),
            id=clean_project_id(entry.get("id")),
            extra={k: v for k, v in entry.items() if k not in _MODELLED_KEYS},
        )

    def to_entry(self) -> dict:
        entry = dict(self.extra)
        entry["id"] = self.id
        entry.update(self.image.to_entry())
        entry.update(self.segmentation.to_entry())
        entry.update(_clean({
            "createdAt": self.created_at,
            "lastOpenedAt": self.last_opened_at,
            # The user's override only. Writing the resolved default would
            # freeze today's answer into the file, so a project that later
            # gained a mask would go on drawing centroids.
            "cellLayer": self.cell_layer_choice,
            # Absent rather than null when there is none, like the rest of
            # this block: the name is what every older entry means.
            "title": self.title,
        }))
        if self.confirmed:
            entry["confirmed"] = list(self.confirmed)
        # Omitted entirely when empty, not written as {}. Absence is what says
        # "everything is local", and it is the state of every project that
        # predates this key -- writing an empty object into every config.json
        # on the next save would be a migration nobody asked for.
        if self.resources:
            entry["resources"] = {kind: binding.to_dict()
                                  for kind, binding in self.resources.items()}
        # Same rule, same reason: absence means "one image, as it always was",
        # and writing an empty list into every config.json on the next save
        # would be a migration nobody asked for.
        if self.spatial_layers:
            entry["spatialLayers"] = [layer.to_entry() for layer in self.spatial_layers]
        # Same rule once more: a project that has never been asked where its
        # image sits or what it sits on says nothing about either, and the
        # defaults are what every project that predates the questions means.
        if self.image_render:
            entry["imageRender"] = dict(self.image_render)
        if self.image_depth:
            entry["imageDepth"] = int(self.image_depth)
        # Same rule again: absence is what every project imported from loose
        # files means, and writing an empty list into every config.json would
        # be a migration nobody asked for.
        if self.bundles:
            entry["bundles"] = [dict(bundle) for bundle in self.bundles]
        # Written even when None: an explicit null is what says "this project
        # has no feature table", as opposed to an older entry that predates the
        # key. Nothing here has to guess.
        entry["dataset"] = self.dataset.to_dict() if self.dataset else None
        return entry

    def patch(self, **changes) -> "Project":
        """Copy with the named fields replaced. Merge semantics: a field not
        named is carried across untouched, `extra` included."""
        if "id" in changes and "_id_made" not in changes:
            # An id somebody names is the project's, not one made for it.
            changes["_id_made"] = False
        return replace(self, **changes)

    @property
    def display_name(self) -> str:
        """What to show a person: the title when there is one, else the name."""
        return self.title or self.name

    def with_title(self, value: Any) -> "Project":
        """Copy with a new display name. Empty, or the name itself, clears it;
        anything `clean_title` refuses raises ValueError."""
        return self.patch(title=clean_title(value, self.name))

    # -- questions everything else asks ----------------------------------

    @property
    def has_table(self) -> bool:
        """Whether there is a feature table this project can actually read.

        False for a source whose path is recorded but whose table has not been
        chosen yet. That is the point: every consumer of this -- the data
        model, the providers, centroid tiles, the plugin API, the edit page --
        already has a correct image-only branch, and routing an unresolved
        source down it is how registering an image beside a six-table .zarr
        store stopped being an error. `has_data_source` is the question to ask
        when what you want to know is whether the user has named a file.
        """
        return self.dataset is not None and self.dataset.is_resolved

    @property
    def visium_spot_radius(self) -> float | None:
        """A standard Visium spot's radius in reference pixels, or None.

        From the run's own bundle: the spot diameter Space Ranger states in
        full-res pixels, times what the reference is of that frame. Only for
        a sample whose TABLE is that run's spots -- a Visium bundle beside
        somebody's own cell table says nothing about how big a cell is.
        """
        if not self.has_table:
            return None
        table = Path(str(self.dataset.src or "")).name
        for bundle in self.bundles:
            diameter = bundle.get("spotDiameterFullres")
            if bundle.get("format") != "visium" or not diameter:
                continue
            # The run's converted matrix is named `<run folder>_<matrix>.h5ad`
            # (import_routes._tenx_context).
            run = Path(str(bundle.get("root") or "")).name
            if run and table.startswith(f"{run}_") and "feature_bc_matrix" in table:
                return float(diameter) / 2.0 * float(bundle.get("frameScale") or 1.0)
        return None

    @property
    def has_data_source(self) -> bool:
        """Whether the user has named a feature-table file at all.

        True for an unresolved one, where `has_table` is False. The edit page
        and the requirements modal ask this so they can show the path back
        rather than an empty box: the user typed it, and asking for it again is
        asking a question that was already answered.
        """
        return self.dataset is not None

    @property
    def unresolved(self) -> tuple[str, ...]:
        """What this project's data source still needs. Empty for most."""
        return self.dataset.unresolved if self.dataset else ()

    @property
    def source_kind(self) -> str | None:
        return self.dataset.type if self.dataset else None

    @property
    def roles(self) -> ColumnRoles:
        return self.dataset.roles if self.dataset else ColumnRoles()

    @property
    def columns(self) -> ColumnGroups:
        return self.dataset.columns if self.dataset else ColumnGroups()

    @property
    def columns_are_structural(self) -> bool:
        """Whether the marker/metadata split comes from the file's own shape.

        AnnData and SpatialData draw the line themselves -- `var` is markers,
        `obs` is annotations -- so there is nothing for the user to confirm. A
        flat table's header does not, whether it is a CSV's or a parquet's,
        which is the entire reason the classification screen exists.
        """
        return self.source_kind in ("anndata", "spatialdata")

    # -- where the scientific data lives ---------------------------------

    def resource(self, kind: str) -> "ResourceBinding | None":
        """The binding for one resource, or None when it is on this machine."""
        if kind not in RESOURCE_KINDS:
            raise KeyError(f"Unknown resource kind: {kind!r}")
        return self.resources.get(kind)

    @property
    def is_distributed(self) -> bool:
        return bool(self.resources)

    # -- layers ----------------------------------------------------------

    @property
    def reference_layer(self) -> "LayerSpec":
        """The image every other layer's transform is expressed against.

        Synthesized from `ImageSpec` rather than stored, so a project that
        predates layers still has one and nothing has to be migrated. It never
        carries a transform: it IS the coordinate system, and giving it one
        would mean asking what that one is relative to.
        """
        image = self.image
        return LayerSpec(
            id=REFERENCE_LAYER_ID,
            kind="image",
            label=self.name,
            src=image.src,
            # Deliberately NOT image.channels. The client already has them as
            # `config.imageData` and indexes that list directly; a second copy
            # would be sent on every viewer boot, for every project, to be
            # ignored. A REGISTERED image layer does carry its own channels --
            # it has no other place to put them.
            width=image.width,
            height=image.height,
            max_level=image.max_level,
            tile_width=image.tile_width,
            tile_height=image.tile_height,
            pyramid=image.pyramid,
            pyramid_key=image.pyramid_key,
            pixel_size=image.pixel_size,
            modality=image.modality,
            binding=self.resources.get("image"),
            # `imageKind` LAST: it is read off the file and is not the user's
            # to overwrite, and `image_render` is a bag this module does not
            # otherwise interpret.
            render=_clean({**self.image_render, "imageKind": image.kind}),
        )

    @property
    def all_layers(self) -> tuple["LayerSpec", ...]:
        """Every layer the viewer draws, bottom of the stack first.

        The first entries are synthesized from `ImageSpec`, `SegmentationSpec`
        and the table's coordinate roles -- which is what makes a layer list
        describe exactly what a pre-layers project already draws, at the
        position it already draws it. Registered layers follow in their stored
        order.

        The mask and centroid layers carry no `src` of their own where the
        viewer derives one: the mask's tiles come from `imageData[0]`, which is
        the "Area" placeholder, and centroids come from the table's coordinate
        roles through the centroid tile cache. Both are named here so the Layer
        Manager can show them and a plugin can address them; neither is a new
        route.
        """
        # The registered layers drawn UNDER the image, if the user dragged its
        # card up the stack. Empty for every project that has not -- see
        # `image_depth` -- and clamped, because the stored depth can outlive
        # the layers it was counted against.
        depth = min(self.image_depth, len(self.spatial_layers))
        layers = list(self.spatial_layers[:depth])
        layers.append(self.reference_layer)
        if self.segmentation.available:
            channels = list(self.image.channels)
            layers.append(LayerSpec(
                id=MASK_LAYER_ID,
                kind="labels",
                label="Cell boundaries",
                modality="mask",
                src=(channels[0].get("src") if channels else None),
                # The mask's OWN grid: the image's, or a power of two finer
                # with a level per doubling past the image's finest.
                width=(self.image.width * self.segmentation.scale
                       if self.image.width else self.image.width),
                height=(self.image.height * self.segmentation.scale
                        if self.image.height else self.image.height),
                max_level=(self.image.max_level + self.segmentation.extra_levels
                           if self.image.max_level else self.image.max_level),
                tile_width=self.image.tile_width,
                tile_height=self.image.tile_height,
                # The mask's tiles are served as imageData[0] -- the "Area"
                # placeholder the import inserts when a segmentation is
                # registered. Named here once instead of re-derived by position
                # wherever the label layer has to be told apart from a channel.
                channel_index=0 if channels else None,
                binding=self.resources.get("segmentation"),
                render=_clean({"segmentationMode": self.segmentation.mode}),
            ))
        if self.has_table and self.roles.x and self.roles.y:
            spots = self.visium_spot_radius
            layers.append(LayerSpec(
                id=CENTROID_LAYER_ID,
                kind="points",
                label="Spot centroids" if spots else "Cell centroids",
                modality="centroids",
                binding=self.resources.get("table"),
                # A Visium table's rows are 55 micron spots, drawn at the
                # size they cover rather than as dots of a fixed screen size.
                render=({"pointKind": "centroid", "radius": spots} if spots
                        else {"pointKind": "centroid"}),
            ))
        layers.extend(self.spatial_layers[depth:])
        return tuple(layers)

    def layer(self, layer_id: str) -> "LayerSpec | None":
        """One layer by id, synthesized ones included, or None."""
        for layer in self.all_layers:
            if layer.id == layer_id:
                return layer
        return None

    def with_layer(self, layer: "LayerSpec") -> "Project":
        """Add a layer, or replace the one already holding that id.

        Refuses a reserved id rather than storing one that `all_layers` would
        then shadow -- a layer written but never drawn is the worst of the
        available failures.
        """
        if not layer.id:
            raise ValueError("A layer needs an id.")
        if layer.id in RESERVED_LAYER_IDS:
            raise ValueError(f"{layer.id!r} is reserved for the viewer's own layers.")
        others = [existing for existing in self.spatial_layers if existing.id != layer.id]
        index = next((i for i, existing in enumerate(self.spatial_layers)
                      if existing.id == layer.id), len(others))
        others.insert(index, layer)
        return self.patch(spatial_layers=tuple(others))

    def with_bundle(self, bundle: Mapping[str, Any]) -> "Project":
        """Record where a group of layers came from, replacing by id.

        Replace rather than append, for the reason `with_layer` keeps a layer's
        position: re-importing the same run after a corrected pixel size is a
        correction, not a second run.
        """
        bundle = dict(bundle or {})
        bundle_id = str(bundle.get("id") or "")
        if not bundle_id:
            raise ValueError("A bundle needs an id.")
        bundle["id"] = bundle_id
        others = [b for b in self.bundles if b.get("id") != bundle_id]
        index = next((i for i, b in enumerate(self.bundles)
                      if b.get("id") == bundle_id), len(others))
        others.insert(index, bundle)
        return self.patch(bundles=tuple(others))

    def bundle(self, bundle_id: str) -> Mapping[str, Any] | None:
        for entry in self.bundles:
            if entry.get("id") == bundle_id:
                return entry
        return None

    def layers_from(self, bundle_id: str) -> tuple["LayerSpec", ...]:
        """Every registered layer that came out of one bundle."""
        return tuple(layer for layer in self.spatial_layers
                     if (layer.source or {}).get("bundle") == bundle_id)

    def without_layer(self, layer_id: str) -> "Project":
        """Drop a registered layer. A reserved id is a no-op: those are
        synthesized from the image, the mask and the table, and the way to
        remove one is to remove what it is synthesized from."""
        return self.patch(spatial_layers=tuple(
            layer for layer in self.spatial_layers if layer.id != layer_id))

    def with_layer_order(self, ids: Iterable[str]) -> "Project":
        """Restack the registered layers, bottom of the stack first.

        THE SAME PARTIAL-ORDER RULE the client's `LayerStack.setOrder` follows:
        an id the caller did not mention keeps its place underneath rather than
        falling off. The two have to agree, because the client sends the order
        it is showing and the next `/config` has to give that order back --
        a stored order that dropped the layers the panel had no card for would
        lose them on the round trip.

        THE REFERENCE IMAGE MAY BE NAMED, and it is the only synthesized layer
        that may. It is not stored among the registered ones -- it is
        synthesized, it carries no transform, and every other layer's
        registration is expressed against it -- so what is kept is how many of
        them it was dragged above (`image_depth`), not a position in a list it
        is not in.

        The mask and the centroids still may not. Where those go is a fact
        about how the viewer composites -- the mask is lifted over everything
        and centroids are drawn on the overlay, above the whole world -- rather
        than something to store, so naming one means the caller believes it can
        move something it cannot.
        """
        wanted = [str(entry) for entry in ids or () if entry]
        for layer_id in wanted:
            if layer_id in RESERVED_LAYER_IDS and layer_id != REFERENCE_LAYER_ID:
                raise ValueError(
                    f"{layer_id!r} is drawn from the project itself and is not "
                    "ordered with the registered layers.")
        if wanted.count(REFERENCE_LAYER_ID) > 1:
            raise ValueError("The reference image is one layer, named once.")
        known = {layer.id: layer for layer in self.spatial_layers}
        unknown = [layer_id for layer_id in wanted
                   if layer_id != REFERENCE_LAYER_ID and layer_id not in known]
        if unknown:
            raise ValueError(f"no such layer(s): {unknown!r}")

        # Where the image was named, counted in registered layers below it.
        # Unnamed leaves the stored depth alone rather than resetting it: the
        # partial-order rule this whole method follows is that an id the
        # caller did not mention keeps what it had.
        depth = self.image_depth
        if REFERENCE_LAYER_ID in wanted:
            depth = wanted.index(REFERENCE_LAYER_ID)
            wanted = [layer_id for layer_id in wanted
                      if layer_id != REFERENCE_LAYER_ID]
            # Counted against the FULL list, not the named part: the layers
            # the caller did not mention are filed underneath, so they end up
            # below the image too and the count has to include them.
            depth += len(self.spatial_layers) - len(wanted)

        mentioned = set(wanted)
        rest = [layer for layer in self.spatial_layers if layer.id not in mentioned]
        return self.patch(
            spatial_layers=tuple(rest + [known[layer_id] for layer_id in wanted]),
            image_depth=max(0, min(depth, len(self.spatial_layers))))

    def with_resource(self, kind: str, binding: "ResourceBinding | None") -> "Project":
        """Bind one resource to a node, or unbind it back to local.

        Merge semantics, like everything else here: binding the table leaves
        the image and the mask exactly as they were. Passing None removes the
        binding, which is how a resource comes home -- the user copies the file
        onto this machine and repoints the project at it.
        """
        if kind not in RESOURCE_KINDS:
            raise KeyError(f"Unknown resource kind: {kind!r}")
        resources = dict(self.resources)
        if binding is None or not binding.is_node:
            resources.pop(kind, None)
        else:
            resources[kind] = binding
        return self.patch(resources=resources)

    def with_roles(self, values: Mapping[str, Any]) -> "Project":
        """Assign column roles centrally. No-op without a table -- a role names
        a column, and there are no columns until there is one."""
        if not self.dataset:
            return self
        values = {role: self._columns_now((column,))[0] for role, column in values.items()}
        return self.patch(dataset=replace(self.dataset, roles=self.roles.with_values(values)))

    # -- which matrix the intensities come from ------------------------------

    @property
    def feature_source(self) -> str:
        """Which matrix is read, as the picker words it: `"X"` for the main
        matrix, `"layer:<name>"` for one of `adata.layers`.

        Prefixed rather than bare so a layer that anndata permits to be called
        "X" cannot be confused with the main matrix.
        """
        layer = (self.dataset.features or {}).get("layer") if self.dataset else None
        return f"layer:{layer}" if layer else "X"

    @property
    def feature_options(self) -> list[dict]:
        """Every matrix this file offers, worded for a picker.

        Empty for a CSV, which has exactly one table of numbers and nothing to
        choose between. For AnnData and SpatialData it is always at least `X`,
        so a file with no layers still gets a one-option list rather than an
        empty one -- the caller decides whether one option is worth a control,
        and the log switch beside it is a real question either way.
        """
        if not self.has_table or not self.columns_are_structural:
            return []
        return [{"value": "X", "label": "X — the main matrix"}] + [
            {"value": f"layer:{name}", "label": f'layers["{name}"]'}
            for name in self.dataset.layers
        ]

    @property
    def log_transformed(self) -> bool:
        """Whether the values are log1p'd as they are read."""
        return bool(self.dataset.is_transformed) if self.dataset else False

    def with_log_transform(self, enabled: bool) -> "Project":
        """Log1p the matrix on the way in, or stop doing so.

        Separate from which matrix is read because it composes with it: a file
        may carry raw counts in `X` and nothing else, and thresholding raw
        counts on a linear axis is unreadable. This is the only way to say "the
        values I have are counts" without going back and editing the file.
        """
        if not self.dataset:
            return self
        return self.patch(dataset=replace(self.dataset, is_transformed=bool(enabled)))

    def with_layers(self, names: Iterable[str]) -> "Project":
        """Record which matrices the source file carries.

        Backfill for a project imported before they were recorded, so the
        choice below can be validated against a real list rather than an empty
        one -- see project_routes._source_layers.
        """
        if not self.dataset:
            return self
        return self.patch(dataset=replace(self.dataset, layers=tuple(names or ())))

    def with_obsm(self, entries: Iterable[Mapping[str, Any]]) -> "Project":
        """Record which obsm arrays the source file carries, and their shapes.

        Backfill for a project imported before they were recorded, exactly like
        `with_layers` -- and needed for the same reason: without it the one
        control that can correct a project reading its coordinates from the
        wrong array is the one control that has nothing to offer.
        """
        if not self.dataset:
            return self
        return self.patch(dataset=replace(
            self.dataset, obsm=tuple(dict(entry) for entry in (entries or ()))))

    def with_feature_source(self, value: str) -> "Project":
        """Point the reader at a different expression matrix.

        Worth being able to change after import, not only during it: raw counts
        and a log-transformed copy live side by side in one file, and which one
        was read decides what every marker histogram in the app is a histogram
        of. Getting it wrong is not a cosmetic mistake -- thresholds set against
        raw counts mean nothing on a log-scaled panel.
        """
        if not self.dataset:
            return self
        value = (value or "").strip()
        if value == "X":
            features = {"source": "X"}
        elif value.startswith("layer:"):
            layer = value.split(":", 1)[1]
            if layer not in self.dataset.layers:
                raise ValueError(f"This file has no matrix named {layer!r}.")
            features = {"source": "layer", "layer": layer}
        else:
            # Neither an answer nor a clearing -- leave the spec alone rather
            # than writing something the adapter cannot read.
            return self
        return self.patch(dataset=replace(self.dataset, features=features))

    # -- the role questions, in the vocabulary they are asked in -------------
    #
    # For a CSV a role simply names a column of the table, and asking, storing
    # and reading it are all the same string. For AnnData and SpatialData the
    # table does not exist until the adapter builds it, and three of the roles
    # are really instructions for building it: which obs column identifies a
    # cell, and which two hold its coordinates. The three properties below are
    # the translation, so every surface asks one question ("which obs column?")
    # and every reader still gets a name that is in the loaded table.

    @property
    def role_columns(self) -> list[str]:
        """The columns to offer when asking which one fills a role.

        Unfiltered on purpose. Which of a file's own annotations holds the cell
        id is not something a name heuristic gets to decide -- guessing is what
        the prefilled answer is for, and narrowing the list just hides the
        column the user was looking for.
        """
        # `has_table`, not `dataset`: an unresolved source has no column
        # vocabulary yet -- nothing has opened the file -- and offering an
        # empty list is asking a question with no answers in it.
        if not self.has_table:
            return []
        if self.dataset.obs_columns:
            return list(self.dataset.obs_columns)
        # A CSV, or an AnnData imported before obs columns were recorded: every
        # column of the table, metadata first because a role names a
        # measurement about a cell far more often than a marker measured on one.
        return list(self.columns.metadata) + list(self.columns.markers)

    @property
    def role_answers(self) -> dict:
        """The current answers, in the same vocabulary. Inverse of
        `with_role_answers`, and what a form prefills its selects from."""
        if not self.has_table:
            return {}
        if not self.columns_are_structural:
            return self.roles.to_dict()
        # x/y are deliberately absent: for these formats the coordinate source
        # is one question with its own answer shape (see `coordinate_options`),
        # not two independent column roles. An obsm array supplies both axes at
        # once, so "which obs column is X" has no answer for it -- which is why
        # this used to report a blank and let `role_defaults` label it.
        return _clean({
            # None means "number the rows", which is a real answer and not a
            # gap -- see DataSpec.obs_id_field.
            "cell_id": self.dataset.obs_id_field,
            # Read straight off the source file by whatever needs it, so this
            # one is an obs name in both vocabularies.
            "image_id": self.roles.image_id,
            "celltype": self.roles.celltype,
        })

    @property
    def role_defaults(self) -> dict:
        """The answer a role has that names no column, worded for an option.

        Only the cell id has one, and only for the formats where the adapter
        can number the rows itself. It is offered as a real choice rather than
        as the wording on a blank: a blank that satisfies the question looks
        exactly like a default nobody read, which is the whole failure this
        replaces. See DataSpec.row_number_ids.
        """
        if not self.has_table or not self.columns_are_structural:
            return {}
        return {"cell_id": "Row number (0, 1, 2 … in file order)"}

    @property
    def coordinate_options(self) -> dict:
        """What the coordinate question is made of: the candidate sources, and
        which one is currently recorded.

        Both vocabularies are offered because a file can answer in either -- an
        `obsm` array holding both axes, or a pair of `obs` columns -- and which
        one a given file uses is not something a name heuristic gets to settle.
        Every obsm array is listed with its shape rather than filtered down to
        the ones that "look spatial": a store routinely carries `spatial` and
        `X_umap` at identical (n, 2) float32, so filtering cannot separate them
        and choosing by name is the mistake this replaces.

        `current` is the recorded read spec, which for a fresh import is the
        importer's proposal -- a prefill to accept or correct, never a settled
        answer. It is empty when nothing was detected.
        """
        if not self.has_table or not self.columns_are_structural:
            return {}
        return {
            "obsm": [dict(entry) for entry in self.dataset.obsm],
            "obs": list(self.dataset.obs_columns),
            "current": dict(self.dataset.coordinates or {}),
        }

    def with_role_answers(self, values: Mapping[str, Any]) -> "Project":
        """Record answers to the role questions.

        For AnnData and SpatialData this writes the read spec as well as the
        roles: naming an obs column in `roles.cell_id` alone would point the
        role at a column the loaded table does not have. Going through the read
        spec is what makes the answer take effect -- and it matters, because a
        segmentation overlay only lines up when the cell ids are the mask's own
        label values, which live in obs and never in a positional row index.
        """
        if not self.dataset:
            return self
        values = {role: value for role, value in (values or {}).items()
                  if role in ROLE_NAMES}
        # Naming an image-id column is the other answer to the question
        # `single_image` answers, so it retracts it. Applied before the format
        # split because it holds for every format -- a CSV spans several images
        # exactly as readily as an AnnData does.
        project = self
        if values.get("image_id"):
            project = project.patch(dataset=replace(project.dataset, single_image=False))
        # Likewise naming a Z column retracts "the cells have no Z".
        if values.get("z"):
            project = project.patch(dataset=replace(project.dataset, flat_cells=False))
        if not project.columns_are_structural:
            return project.with_roles(values)

        spec = project.dataset
        roles = {}
        if "cell_id" in values:
            column = values["cell_id"] or None
            # Naming a column is the other answer to the question
            # `row_number_ids` answers, so it retracts it -- the same way
            # naming an image-id column retracts `single_image` above.
            spec = replace(spec, obs_id_field=column,
                           row_number_ids=spec.row_number_ids and not column)
            # The adapter names the emitted column after the obs field it was
            # given, and falls back to its positional "id" when given none.
            roles["cell_id"] = column or "id"
        if "x" in values or "y" in values:
            # The obs half of the coordinate question, still reachable from the
            # programmatic API and from a CSV-shaped payload. The surfaces ask
            # it through `with_coordinates` now, which can also express the
            # obsm answer these two selects have no way to name.
            coordinates = dict(spec.coordinates or {})
            x = (values["x"] if "x" in values else coordinates.get("x_column")) or None
            y = (values["y"] if "y" in values else coordinates.get("y_column")) or None
            if x and y:
                spec = _with_coordinate_spec(
                    spec, {"source": "obs", "x_column": x, "y_column": y})
            elif not x and not y:
                spec = replace(spec, coordinates={})
            else:
                # Half a position is not a position, and applying it would read
                # one axis from obs and the other from obsm.
                raise ValueError(
                    "Pick both an X and a Y coordinate column, or neither.")
            # The adapter always emits its coordinates under these two names,
            # whichever obs columns they were read from.
            roles["x"], roles["y"] = "X", "Y"
        for role in ("image_id", "celltype"):
            if role in values:
                roles[role] = values[role]
        return self.patch(dataset=replace(spec, roles=spec.roles.with_values(roles)))

    def with_coordinates(self, answer: Mapping[str, Any]) -> "Project":
        """Record where each cell's position is read from.

        One question with two answer shapes, because the file has two places to
        put the same thing:

            {"source": "obsm", "obsm_key": "spatial"}
            {"source": "obs", "x_column": "X_centroid", "y_column": "Y_centroid"}

        Validated against what the file actually carries, so a stale form or a
        renamed key is refused rather than stored and discovered later by the
        adapter -- at which point the project is already unreadable.
        """
        if not self.dataset:
            return self
        spec = _with_coordinate_spec(self.dataset, answer)
        # The adapter always emits its coordinates under these two names,
        # whichever source they were read from.
        return self.patch(dataset=replace(
            spec, roles=spec.roles.with_values({"x": "X", "y": "Y"})))

    def with_single_image(self, flag: bool = True) -> "Project":
        """Record the user's answer that this table covers exactly one image.

        Kept apart from `roles.image_id` on purpose -- see DataSpec.single_image.
        Setting it clears any image-id column, since the two are alternative
        answers to one question rather than facts that can both hold.
        """
        if not self.dataset:
            return self
        spec = self.dataset
        if flag:
            spec = replace(spec, roles=spec.roles.with_values({"image_id": None}))
        return self.patch(dataset=replace(spec, single_image=bool(flag)))

    def _one_image_by_default(self) -> "Project":
        """A table whose columns are known, with no image-ID column and none a column's name suggests, is one
        image (owner, 2026-12-10): recorded as `single_image`, so gating and the notebook need not ask.

        This overrides the rule DataSpec.single_image states (asked, never inferred) for the plain case only:
        a flat table (CSV, TSV, Parquet) of numbers alone, no column of which a name suggests an image
        column. A text column could name images, so a table with one is still asked, as are AnnData and
        SpatialData, a project that is one image's share of a table (`subset`) and one with nothing
        classified yet. Naming an image-ID column retracts the answer, as it always did."""
        spec = self.dataset
        if (spec is None or spec.single_image or spec.roles.image_id or spec.subset
                or spec.type not in ("csv", "tsv", "parquet") or not spec.src):
            return self
        names = [*spec.columns.markers, *spec.columns.metadata]
        if not names:
            return self
        from plexora.server.models.adapters import classify

        if classify.guess_roles(names).get("image_id") or _has_text_column(spec):
            return self
        return self.patch(dataset=replace(spec, single_image=True))

    def with_flat_cells(self, flag: bool = True) -> "Project":
        """Record the user's answer that this table places no cell in depth.

        Kept apart from `roles.z` on purpose -- see DataSpec.flat_cells.
        Setting it clears any Z column, since the two are alternative answers
        to one question.
        """
        if not self.dataset:
            return self
        spec = self.dataset
        if flag:
            spec = replace(spec, roles=spec.roles.with_values({"z": None}))
        return self.patch(dataset=replace(spec, flat_cells=bool(flag)))

    def with_row_number_ids(self, flag: bool = True) -> "Project":
        """Record the user's answer that no obs column holds the cell id.

        Kept apart from an unset `obs_id_field` on purpose -- see
        DataSpec.row_number_ids. Setting it clears any named column, since the
        two are alternative answers to one question.

        AnnData and SpatialData only: a CSV's cell id is a column of the file
        the user classified, and there is no row-numbering fallback to choose.
        """
        if not self.dataset or not self.columns_are_structural:
            return self
        spec = self.dataset
        if flag:
            spec = replace(spec, obs_id_field=None,
                           roles=spec.roles.with_values({"cell_id": "id"}))
        return self.patch(dataset=replace(spec, row_number_ids=bool(flag)))

    def _columns_now(self, names) -> list:
        """Column names as this project's table has them: a table imported
        from another tool may be named in its file's own words (table_tidy)."""
        from plexora.server.models.table_tidy import column_now

        return [column_now(self.dataset, name) for name in names]

    def with_columns(self, markers: Iterable[str], metadata: Iterable[str]) -> "Project":
        if not self.dataset:
            return self
        groups = ColumnGroups(markers=tuple(self._columns_now(markers or ())),
                              metadata=tuple(self._columns_now(metadata or ())))
        return self.patch(dataset=replace(self.dataset, columns=groups))

    # -- the cell layer --------------------------------------------------

    @property
    def cell_layer_options(self) -> list[str]:
        """How this project could draw per-cell results, best first.

        Segmentation leads because it shows the real cell shape; centroids are
        the fallback and need only coordinates. An empty list means the project
        can draw neither, and whatever wants to is missing something more basic
        -- a mask, or the coordinate roles.
        """
        options = []
        if self.segmentation.requested:
            options.append("segmentation")
        if self.roles.x and self.roles.y:
            options.append("centroids")
        return options

    @property
    def cell_layer(self) -> str | None:
        """How this project draws per-cell results.

        The user's override if they made one on the edit page, otherwise the
        best this project can do: the mask when there is one, centroids
        otherwise. None only when it can draw neither, in which case whatever
        wanted to draw is missing something more basic.

        A stale override -- centroids chosen back when there was no mask, say --
        is honoured, because it is still a choice somebody made.
        """
        options = self.cell_layer_options
        if self.cell_layer_choice in options:
            return self.cell_layer_choice
        return options[0] if options else None

    def with_cell_layer(self, value: str | None) -> "Project":
        """Record an override, or clear one.

        None and "" both mean "no override" -- go back to whatever this project
        resolves to. Being able to say that matters as much as being able to
        choose: an override outlives the state it was made in, so a project
        whose mask was still converting when somebody saved the edit page would
        otherwise be pinned to centroids for good, with no way back.

        An unknown value is ignored rather than stored -- the client sends this
        and the viewer would have nothing to draw.
        """
        if value and value not in CELL_LAYERS:
            return self
        return self.patch(cell_layer_choice=value or None)

    @property
    def image_type(self) -> str:
        """The mode this project is being served in, override or not.

        Read off `image.kind` rather than off the choice, because the choice
        can be "Auto" and because a re-registration is what turns a choice into
        a served mode -- so this is always what the viewer is actually doing,
        which is what a caller asking the question wants to know.
        """
        return IMAGE_TYPE_BRIGHTFIELD if self.image.kind == IMAGE_TYPE_BRIGHTFIELD \
            else IMAGE_TYPE_FLUORESCENCE

    def with_image_type(self, value: str | None) -> "Project":
        """Record an H&E/fluorescence override, or clear one.

        None and "" both mean "no override" -- go back to what the detector
        makes of the file. Being able to say that matters as much as being able
        to choose, for the same reason it does for the cell layer: an override
        outlives the state it was made in.

        Storing the choice does not change what is served; the caller
        re-registers the image, because the two modes disagree about the
        project's channel count and layer list. An unknown value is ignored
        rather than stored.
        """
        if value and value not in IMAGE_TYPES:
            return self
        return self.patch(image=replace(self.image, image_type_choice=value or None))

    # -- what the user has actually answered -----------------------------

    def with_confirmed(self, keys: Iterable[str]) -> "Project":
        """Mark requirement keys as explicitly answered.

        Additive: confirming one thing never un-confirms another, so the modal
        can post only the keys it showed.
        """
        seen = set(self.confirmed)
        added = []
        for key in keys or ():
            # Deduped against the batch as well as against what is stored: the
            # modal's `confirm` list and the answers it carries name the same
            # keys, and both reach here.
            if key and key not in seen:
                seen.add(key)
                added.append(key)
        if not added:
            return self
        return self.patch(confirmed=self.confirmed + tuple(added))

    def unconfirmed(self, keys: Iterable[str]) -> list[str]:
        """Which of `keys` the user has never answered, in the order given."""
        return [key for key in keys if key not in self.confirmed]

    def forget_table_answers(self) -> "Project":
        """Drop the answers that describe the feature table.

        Called when the data file is replaced: the roles and the marker split
        were confirmed against columns that may not exist in the new file, so
        the fresh predictions have to be put in front of the user again.

        The two answers that name no column go with them. "One image" and
        "number the rows" were said about the old table and say nothing about
        the new one -- and left standing they would keep their questions
        answered, so neither would ever be asked about the file that replaced
        it.
        """
        project = self.patch(
            confirmed=tuple(k for k in self.confirmed if not _is_table_scoped(k)))
        if not project.dataset:
            return project
        return project.patch(dataset=replace(
            project.dataset, single_image=False, row_number_ids=False))

    # -- persistence -----------------------------------------------------

    @staticmethod
    def _config_path(data_root=None) -> Path:
        return paths.config_path(data_root)

    @property
    def is_shared(self) -> bool:
        """Whether this project belongs to a root the user cannot write to.

        A shared project is readable by everyone on the machine and editable by
        nobody through Plexora: the site administrator who provisioned the root
        owns it. What a user produces while exploring one -- gates, ROIs,
        figures -- is theirs and goes to their own root instead, which is what
        `paths.project_state_dir` is for.
        """
        return self.home_root is not None and self.home_root not in paths.owned_roots()

    @property
    def read_dir(self) -> Path:
        """Where this project's image, mask and feature table are read from."""
        return paths.project_dir(self.name, self.home_root)

    @property
    def state_dir(self) -> Path:
        """Where this user's own state for this project is written."""
        return paths.project_state_dir(self.name)

    @classmethod
    def load(cls, name: str, data_root=None) -> "Project":
        """Read one project. Raises KeyError if it is not registered.

        Searches every root when `data_root` is not given, the user's own
        first, so a project of the user's own shadows a shared one of the same
        name -- somebody who has made their own copy means to open it.
        """
        for root in ([Path(data_root)] if data_root is not None else paths.roots()):
            try:
                entry = read_entry(paths.config_path(root), name)
            except KeyError:
                continue
            return cls.from_entry(name, entry, home_root=root)
        raise KeyError(f"Unknown datasource: {name!r}")

    @classmethod
    def find(cls, name: str, data_root=None) -> "Project | None":
        """Read one project, or None. For the many callers that already have a
        fallback for an unknown/stale datasource name."""
        try:
            return cls.load(name, data_root)
        except KeyError:
            return None

    @staticmethod
    def load_all(data_root=None) -> dict:
        """Every registered project, as raw entries keyed by name.

        Merged across the roots when `data_root` is not given. Earlier roots
        win, and `paths.roots()` puts the user's own first -- the same
        precedence `load()` applies, kept in step because the two disagreeing
        would mean a name listed from one root opened the other.
        """
        if data_root is not None:
            return read_config(paths.config_path(data_root))
        merged: dict = {}
        for root in paths.roots():
            for name, entry in read_config(paths.config_path(root)).items():
                merged.setdefault(name, entry)
        return merged

    @staticmethod
    def load_roots() -> dict:
        """Which root each visible project came from, keyed by name.

        Same precedence as `load_all`. Lets a caller that already has the
        merged entries tell the user's projects from the shared ones without
        re-reading every config.
        """
        found: dict = {}
        for root in paths.roots():
            for name in config_names(paths.config_path(root)):
                found.setdefault(name, root)
        return found

    @staticmethod
    def root_for(name: str) -> Path | None:
        """The root whose config.json holds `name`, or None if none does."""
        for root in paths.roots():
            if name in config_names(paths.config_path(root)):
                return root
        return None

    @staticmethod
    def at_directory(path) -> str | None:
        """The name of the registered project whose directory IS `path`, or None.

        Dropping a project folder on the window means "open it", not "import
        its contents as a new sample" -- which would find the project's own
        derived pyramids and propose them as images.
        """
        try:
            candidate = Path(path).expanduser().resolve()
        except (OSError, RuntimeError, TypeError):
            return None
        if candidate.name not in Project.load_all():
            return None
        for root in paths.roots():
            try:
                if paths.project_dir(candidate.name, root).resolve() == candidate:
                    return candidate.name
            except (OSError, RuntimeError):
                continue
        return None

    @staticmethod
    def config_path_for(name: str) -> Path:
        """The config.json holding `name`'s entry.

        Falls back to the user's own root for a name nobody has registered,
        which is what a caller writing a brand-new entry wants. Callers that
        intend to WRITE must also check `paths.is_writable` on the parent: this
        happily returns a path inside a read-only shared root, because that is
        genuinely where the entry lives.
        """
        root = Project.root_for(name)
        return paths.config_path(root if root is not None else paths.data_root())

    def _write_root(self, data_root=None) -> Path:
        """The root this project's entry is written to.

        An explicit argument wins, then the root it was loaded from, then where
        a new project goes (`paths.new_projects_root`: the user's own root that
        holds the name, else the library shared with the website, else their
        data root). A shared project resolves to the shared root and the write
        will fail there -- deliberately, since silently redirecting it into the
        user's root would fork the registry entry and leave two projects with
        one name. Callers that can do something better refuse earlier, on
        `is_shared`.
        """
        if data_root is not None:
            return Path(data_root)
        return self.home_root if self.home_root is not None else paths.new_projects_root(self.name)

    def save(self, data_root=None) -> dict:
        """Write this project back, leaving every other project untouched.

        Only the target root's own config.json is read and rewritten -- never
        the merged view, which would copy every shared project into the user's
        registry the first time they saved anything.
        """
        root = self._write_root(data_root)
        path = paths.config_path(root)
        with _CONFIG_LOCK:
            config = read_config(path)
            entry = self._one_image_by_default().to_entry()
            # A record built afresh for a name already here -- registering the
            # same project again -- is the same project, and keeps its id.
            stored = config.get(self.name)
            if self._id_made and isinstance(stored, Mapping):
                entry["id"] = clean_project_id(stored.get("id")) or self.id
            config[self.name] = entry
            write_config(path, config)
            return config[self.name]

    @classmethod
    def mutate(cls, name: str, change, data_root=None) -> "Project | None":
        """Read-modify-write one project atomically with respect to other
        writers in this process.

        `change` takes a Project and returns one. Returns None if the project
        vanished before the lock was taken -- which really happens: the
        segmentation job outlives a delete.
        """
        with _CONFIG_LOCK:
            project = cls.find(name, data_root)
            if project is None:
                return None
            updated = change(project)
            updated.save(data_root)
            return updated

    def delete(self, data_root=None) -> None:
        """Remove this project from the registry. Does not touch its data
        directory -- the caller owns that, since it may want the files kept."""
        root = self._write_root(data_root)
        path = paths.config_path(root)
        with _CONFIG_LOCK:
            config = read_config(path)
            config.pop(self.name, None)
            write_config(path, config)


def _has_text_column(spec) -> bool:
    """Whether a flat table has a column of text, other than its cell id (read from its first rows); True
    when it cannot be read, so the image question is asked rather than answered by default."""
    try:
        import polars as pl

        if spec.type == "parquet":
            schema = pl.read_parquet_schema(spec.src)
        else:
            from pathlib import Path

            from plexora.server.models.adapters.flat_table import delimited_options

            schema = pl.read_csv(spec.src, n_rows=200, **delimited_options(Path(spec.src))).schema
    except Exception:  # noqa: BLE001 -- unreadable: ask
        return True
    own = {spec.roles.cell_id}
    return any(name not in own and dtype in (pl.String, pl.Categorical) for name, dtype in schema.items())


def ensure_id(name: str, data_root=None) -> str:
    """Project `name`'s id, given one and written now if it has none yet.

    For a caller that needs the id before anything else would write the
    record -- a bundle being exported. Only the `id` key of the entry is
    added; nothing else in it is rebuilt. Raises KeyError for a name that is
    not registered (in `data_root`, or in any root).

    A project on a root this user cannot write -- a shared one -- cannot keep
    an id, so it is given one derived from where it is and its name: the same
    every time it is asked for here, and never written.
    """
    with config_transaction():
        root = Path(data_root) if data_root is not None else Project.root_for(name)
        if root is None:
            raise KeyError(f"Unknown datasource: {name!r}")
        path = paths.config_path(root)
        config = read_config(path)
        entry = config.get(name)
        if not isinstance(entry, dict):
            raise KeyError(f"Unknown datasource: {name!r}")
        existing = clean_project_id(entry.get("id"))
        if existing:
            return existing
        if not paths.is_writable(root):
            return uuid.uuid5(uuid.NAMESPACE_URL,
                              f"{Path(root).resolve().as_uri()}#{name}").hex
        entry["id"] = new_project_id()
        write_config(path, config)
        return entry["id"]


def all_projects(data_root=None) -> list[Project]:
    if data_root is not None:
        return [Project.from_entry(name, entry, home_root=data_root)
                for name, entry in Project.load_all(data_root).items()]
    homes = Project.load_roots()
    return [Project.from_entry(name, entry, home_root=homes.get(name))
            for name, entry in Project.load_all().items()]
