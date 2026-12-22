from __future__ import annotations

import json
import os
import re

import numpy as np
import polars as pl

from .base import MetadataColumn, NormalizedDatasource, TablePlan

# Column name used to hold the resolved observation ID (adata.obs_names, or a
# custom obs column when `obs_id_field` is set) in the materialized table,
# when the caller doesn't provide an explicit obs_id_field. data_model.py's
# gating/query code (e.g. get_channel_cells) treats config['featureData'][0]
# ['idField'] as a literal column name that must exist in the loaded table --
# unlike CSV, AnnData has no single "the ID column" without this fallback.
DEFAULT_ID_COLUMN = "obs_id"

# These three column names are load-bearing: 'id' is the positional row index
# every downstream gating/query function keys off, 'X'/'Y' are the resolved
# coordinate columns. If a real obs column (e.g. a literal "id" column, seen
# in real exemplar data) were used as obs_id_field/celltype without this
# guard, it would silently overwrite one of these dict keys when the table is
# built below -- corrupting the positional id or coordinates rather than
# raising. See _reject_reserved_collisions().
_RESERVED_COLUMN_NAMES = {"id", "X", "Y"}

# The "does this column identify an image/sample/region" heuristic lives in
# classify.py, which owns every column-name vocabulary in one place. Re-exported
# here because this module is where the ambiguity guard below enforces it, and
# adapters/inspection.py has always imported it from this name.
from .classify import is_likely_image_identifier_name  # noqa: F401
from .classify import is_numeric_dtype


def _read_elem(node):
    """anndata's reader for one on-disk element, public path preferred.

    The private import is the fallback for older anndata, matching what the ROI
    plugin's exporter does against the same files."""
    try:
        from anndata.io import read_elem  # anndata >= 0.10, public API
    except ImportError:  # pragma: no cover - older anndata
        from anndata._io.specs import read_elem

    return read_elem(node)


#: Rows read from the matrix at a time. Sized so one block is a working set of
#: tens of MB whatever the panel width -- that product, not the file, is what
#: bounds the build's memory. Clamped low so a 1500-plex panel still gets
#: blocks worth reading, and high so a 3-marker table is not read in dribbles.
_BLOCK_TARGET_BYTES = 64 * 1024 * 1024
_MIN_BLOCK_ROWS = 1024
_MAX_BLOCK_ROWS = 65536


def _block_rows(n_features: int, itemsize: int = 4) -> int:
    width = max(1, int(n_features)) * max(1, int(itemsize))
    return int(min(_MAX_BLOCK_ROWS, max(_MIN_BLOCK_ROWS, _BLOCK_TARGET_BYTES // width)))


# -- on-disk node helpers -----------------------------------------------------
#
# All of these work identically against an h5py File/Group and a zarr Group,
# which is what lets SpatialDataAdapter override `_open_group` and nothing else.


def _is_zarr_source(path) -> bool:
    """Whether an AnnData source is zarr (a store, local or remote) rather
    than an .h5ad file."""
    from pathlib import Path

    from plexora.server.providers.base import is_remote_locator

    if is_remote_locator(path):
        return True
    try:
        return Path(path).is_dir()
    except (OSError, TypeError):
        return False


def open_anndata_zarr(path):
    """The root group of an AnnData written to zarr, local or remote."""
    import zarr

    from plexora.server.providers.base import is_remote_locator

    if is_remote_locator(path):
        from .spatialdata_adapter import remote_node

        return remote_node(path)
    from pathlib import Path

    return zarr.open_group(Path(path), mode="r")


def _child(group, name):
    """One child of an on-disk group, or None. `in` rather than `.get`, because
    h5py Groups and zarr Groups disagree about `.get`'s default handling."""
    try:
        return group[name] if name in group else None
    except (KeyError, TypeError):
        return None


def _child_keys(group, name) -> list[str]:
    node = _child(group, name)
    if node is None:
        return []
    try:
        return [str(key) for key in node.keys()]
    except (AttributeError, TypeError):
        return []


def _encoding_of(node) -> str:
    """anndata's own label for how a node is stored: '', 'csr_matrix', 'csc_matrix'.

    A sparse matrix written before anndata 0.7 carries no `encoding-type`; it
    says `h5sparse_format` = 'csr'/'csc' instead (the h5sparse convention), and
    is the same three arrays underneath -- anndata's `sparse_dataset` reads it.
    """
    try:
        encoding = node.attrs.get("encoding-type")
        if not encoding:
            legacy = node.attrs.get("h5sparse_format")
            if legacy is not None and len(_text(legacy)):
                return f"{_text(legacy)}_matrix"
        return _text(encoding) if encoding else ""
    except (AttributeError, TypeError):
        return ""


def _matrix_shape(node):
    """(rows, columns) of an on-disk matrix, from metadata only.

    A dense matrix carries its shape on the array; a sparse one is a GROUP and
    carries it in an attr (`shape`, or `h5sparse_shape` before anndata 0.7).
    Neither read costs a value.
    """
    shape = getattr(node, "shape", None)
    if shape is None:
        try:
            shape = node.attrs.get("shape")
            if shape is None:
                shape = node.attrs.get("h5sparse_shape")
        except (AttributeError, TypeError):
            shape = None
    if shape is None or len(shape) < 2:
        return None, None
    return int(shape[0]), int(shape[1])


def _sparse_dataset(node):
    """anndata's backed sparse wrapper, which slices rows off disk via indptr.

    `should_cache_indptr` is left at its default True: the group is opened once
    and read many times, which is exactly the case that default is for.
    """
    try:
        from anndata.io import sparse_dataset  # anndata >= 0.11, public API
    except ImportError:  # pragma: no cover - older anndata
        from anndata._core.sparse_dataset import sparse_dataset

    return sparse_dataset(node)


def _dense_block(dataset, row_indices, start, stop):
    """Rows [start, stop) of the planned table, dense, as a 2-D array.

    Three shapes of read, and the distinction is worth the branch: no subset at
    all is a plain slab; a subset whose rows happen to be contiguous -- which is
    the ordinary case, since one image's cells are written together -- is also a
    slab, just an offset one; only a genuinely scattered subset pays for fancy
    indexing. h5py requires the index list to be ascending, which
    `np.flatnonzero` guarantees.
    """
    if row_indices is None:
        block = dataset[start:stop]
    else:
        wanted = row_indices[start:stop]
        first, last = int(wanted[0]), int(wanted[-1])
        if last - first + 1 == len(wanted):
            block = dataset[first:last + 1]
        else:
            block = dataset[wanted]
    if hasattr(block, "toarray"):
        block = block.toarray()
    return np.asarray(block)


def _finish_features(values, apply_log_transform):
    """The two transforms every feature column gets, in order, as float32.

    -inf is scrubbed to 0 before the log, not after: log1p(-inf) is nan, and a
    nan marker silently drops the cell out of every gate rather than gating it
    at zero.
    """
    values = np.asarray(values, dtype=np.float32)
    values = np.where(np.isneginf(values), np.float32(0.0), values)
    if apply_log_transform:
        values = np.log1p(values)
    return np.ascontiguousarray(values, dtype=np.float32)


def _describe_obsm_mapping(obsm) -> list[dict]:
    """`describe_obsm` against a bare mapping rather than an AnnData."""
    entries = []
    if obsm is None:
        return entries
    if _is_compound(obsm):
        keys = list(obsm.dtype.names)
    else:
        try:
            keys = list(obsm.keys())
        except (AttributeError, TypeError):
            return entries
    for name in keys:
        if not name:
            continue
        entry = {"name": str(name)}
        shape = getattr(_member(obsm, name), "shape", None)
        if shape is not None:
            entry["shape"] = [int(dim) for dim in shape]
        entries.append(entry)
    return entries


#: obsm names worth asking for by name when a store cannot say what it holds.
#: Conventional: scanpy, squidpy, Space Ranger exports and SpatialData all use
#: these for coordinates and embeddings.
WELL_KNOWN_OBSM = ("spatial", "X_spatial", "centroids", "X_centroids",
                   "X_umap", "X_tsne", "X_pca")


def probed_obsm(group) -> list[dict]:
    """obsm entries found by asking for the well-known names one by one.

    For a table at a web address whose host can neither list nor offers
    consolidated metadata: `obsm.keys()` is empty there, and a coordinate
    question with nothing to offer is worse than one with a likely guess.
    Asked concurrently, in one round, through the chunk cache.
    """
    from plexora.server.utils.remote_store import ChunkCacheStore

    node = _child(group, "obsm")
    store = getattr(node, "store", None)
    if node is None or not isinstance(store, ChunkCacheStore):
        return []
    base = str(getattr(node, "path", "")).strip("/")
    store.read_many([f"{base}/{name}/{doc}".lstrip("/") for name in WELL_KNOWN_OBSM
                     for doc in ("zarr.json", ".zarray", ".zgroup")])
    return _describe_obsm_mapping(
        {name: node[name] for name in WELL_KNOWN_OBSM if name in node})


def describe_obsm(adata) -> list[dict]:
    """Each obsm array as {"name", "shape"}.

    Lives here rather than in inspection.py because both this adapter and that
    module need it, and inspection already imports from this direction --
    the reverse would be a cycle.

    Shape is read off the array's own metadata, never by materializing it: a
    backed h5ad and a zarr group both report it without a read, and an
    embedding on a million-cell table is not something to load in order to
    label a dropdown. An entry whose shape cannot be determined still appears,
    without one -- leaving it out would hide a candidate, which is the failure
    this list exists to prevent.
    """
    return _describe_obsm_mapping(adata.obsm)


#: The attribute listing the obs columns Plexora itself wrote onto the cells
#: (ROI "Map to cells"). They annotate cells; whatever they are called, they do
#: not say which image a cell is in. Kept on the AnnData's own group, not on
#: obs: every Plexora write into obs (ROI, QC flags) unlinks and rewrites the
#: obs group, which would drop an attribute kept there.
PLEXORA_CELL_COLUMNS_ATTR = "plexora-cell-columns"


def plexora_cell_columns(obs) -> set[str]:
    """The obs columns Plexora wrote, as recorded on the AnnData group, or none.

    Takes a lazily read obs or the AnnData group itself. A frame from anywhere
    else has no record to read, and every column is then the file's own.
    """
    node = getattr(obs, "_root", obs)
    try:
        written = node.attrs.get(PLEXORA_CELL_COLUMNS_ATTR)
    except (AttributeError, TypeError):
        return set()
    if written is None:
        return set()
    # Kept as JSON text: one string attribute reads the same from h5py and
    # zarr, where a list of strings does not.
    try:
        names = json.loads(_text(written))
    except (TypeError, ValueError):
        return set()
    if not isinstance(names, list):
        return set()
    return {str(name) for name in names}


def is_multi_image_identifier(column, n_unique, written=(), values=()) -> bool:
    """The one rule for "this column may split the table into images".

    Shared by the adapter's guard and inspection's `ambiguous`, so the import
    asks about every column that `plan()` would later refuse over: the name
    says image, the values say more than one -- numeric or text, and however
    many there are -- and the column is not an analysis result
    (`looks_like_result`): a QC flag such as `spatialOutlier_2_image_region`
    (background / review) names categories of one image, not images.
    """
    return (column not in written and n_unique > 1
            and is_likely_image_identifier_name(column)
            and not looks_like_result(column, values))


#: The start of a column name an analysis writes (SCIMAP Pro's QC and outlier
#: labels, Plexora's QC regions), matched case-insensitively.
RESULT_NAME = re.compile(r"^(spatial_?outlier|qc[_\W]|plexora_qc|flag|is_?edge|image_?qc|outlier)", re.I)
#: Values that are a verdict on a cell, not the name of an image.
VERDICT_VALUES = frozenset({"keep", "kept", "background", "review", "background_review", "flagged", "flag",
                            "pass", "passed", "fail", "failed", "artifact", "artefact", "outlier", "ok",
                            "exclude", "excluded", "include", "included", "true", "false", "edge", "low",
                            "high", "unknown", "nan", "none", ""})


def looks_like_result(column, values=()) -> bool:
    """Whether a column is a result of an analysis rather than an identifier:
    its name starts like a QC or outlier label, or every one of its values is
    a verdict on a cell (keep, background, review, ...). QA-DATA-10: such a
    column is never offered as the image column."""
    if RESULT_NAME.match(str(column)):
        return True
    words = {str(v).strip().lower() for v in values or ()}
    return bool(words) and words <= VERDICT_VALUES


def _likely_image_identifier_columns(obs) -> list[str]:
    """Obs columns whose NAME says image and whose VALUES say more than one.

    Takes the obs frame rather than an AnnData, because the guard now runs
    before anything opens the matrix -- which is the whole point of it.
    """
    written = plexora_cell_columns(obs)
    candidates = []
    for column in obs.columns:
        # The name first: a column it rules out is never read.
        if column in written or not is_likely_image_identifier_name(column):
            continue
        if is_multi_image_identifier(column, _distinct_count(obs[column]), written,
                                     values=_some_values(obs[column])):
            candidates.append(column)
    return candidates


def _some_values(column, limit=50) -> list:
    """Up to `limit` distinct values, off the categories when there are some."""
    category = getattr(column, "cat", None)
    if category is not None:
        return [str(v) for v in list(category.categories)[:limit]]
    try:
        return [str(v) for v in column.dropna().unique()[:limit]]
    except Exception:  # noqa: BLE001
        return []


def _distinct_count(column) -> int:
    """How many distinct values a column holds, read off its categories when it
    has them -- which is free, where `nunique()` on a stringified copy is one
    Python object per row."""
    category = getattr(column, "cat", None)
    if category is not None:
        codes = np.asarray(category.codes)
        return int(np.unique(codes[codes >= 0]).size)
    return int(column.nunique(dropna=True))


def _deduplicate_names(names: list[str]) -> list[str]:
    """Make a list of names unique by suffixing repeats.

    Real multiplexed-imaging panels commonly re-stain or re-image the same
    marker across cycles (PTPRC/CD45 twice, for instance), which produces
    duplicate names. Repeats are suffixed `_1`, `_2`, ... in the order they
    appear -- the same convention AnnData's own `var_names_make_unique()`
    uses.

    Args:
        names (list[str]): Names in their original order. May contain
            duplicates.

    Returns:
        list[str]: The same names in the same order, with every repeat past
        the first made unique by an appended `_<n>` suffix.

    Example:
        ```python
        from plexora.api import deduplicate_names

        deduplicate_names(["CD45", "CD3", "CD45"])
        # ["CD45", "CD3", "CD45_1"]
        ```
    """
    seen: dict[str, int] = {}
    result = []
    for name in names:
        if name not in seen:
            seen[name] = 0
            result.append(name)
        else:
            seen[name] += 1
            result.append(f"{name}_{seen[name]}")
    return result


# -- layouts written before anndata 0.7 ---------------------------------------
#
# Three things changed under the readers above, and a file from before each
# change is still a file a user has:
#
# * anndata < 0.7 (0.5, 0.6) wrote `obs`, `var` and `obsm` as ONE compound
#   (structured) HDF5 dataset, not a group: a field per column, the index as
#   the first field ("index"; "obs_names"/"var_names" in older scanpy files). A
#   categorical column is its integer codes, its labels in
#   `uns/<column>_categories`.
# * anndata 0.7.x wrote groups, but a categorical column is a plain dataset of
#   codes whose `categories` attr REFERENCES `__categories/<column>` -- read as
#   a plain array it is the codes, which is what a viewer used to show.
# * a sparse matrix before 0.7 says `h5sparse_format`/`h5sparse_shape`, not
#   `encoding-type`/`shape` (handled in `_encoding_of`/`_matrix_shape`).
#
# All three are read lazily here, column by column, exactly as current files
# are; `anndata.read_h5ad` is the reference they are tested against.

#: Field names an index has gone by in a compound dataframe. anndata itself
#: takes the FIRST field whatever it is called (`read_dataframe_legacy`), so
#: these only decide which field when more than one could be it.
_LEGACY_INDEX_FIELDS = ("index", "_index", "obs_names", "var_names",
                        "row_names", "col_names", "smp_names")


class LegacyAnnDataError(ValueError):
    """An .h5ad whose layout this reader does not understand.

    A ValueError, so every route that shows a read-spec error shows this one,
    and its message is the whole explanation a user needs.
    """


def _legacy_layout_error(node, what) -> LegacyAnnDataError:
    version = None
    try:
        version = node.file.attrs.get("encoding-version")
    except (AttributeError, TypeError):
        version = None
    written = (f"written in anndata's on-disk format {_text(version)}" if version
               else "written by an old anndata (before 0.7)")
    return LegacyAnnDataError(
        f"This .h5ad file was {written}, and its `{what}` is stored in a layout "
        "Plexora cannot read directly. Re-save it with a current anndata -- in "
        "Python: `import anndata; anndata.read_h5ad('in.h5ad')"
        ".write_h5ad('out.h5ad')` -- and import the new file.")


def _is_compound(node) -> bool:
    """Whether a node is a compound (structured) dataset -- a pre-0.7 frame."""
    if node is None or hasattr(node, "keys"):
        return False
    dtype = getattr(node, "dtype", None)
    return dtype is not None and getattr(dtype, "names", None) is not None


class _Field:
    """One field of a compound dataset, sliced like an array of its own.

    `dataset.fields(name)[rows]` reads that field alone from disk (h5py); a
    store without `fields` reads the rows and picks the field.
    """

    attrs: dict = {}

    def __init__(self, dataset, name):
        self._dataset = dataset
        self._name = name
        sub = dataset.dtype.fields[name][0]
        self.dtype = sub.base
        self.shape = (int(dataset.shape[0]),) + tuple(sub.shape)

    def __getitem__(self, key):
        rest = ()
        if isinstance(key, tuple):
            key, rest = key[0], key[1:]
        if isinstance(key, np.ndarray):
            key = key.tolist() if key.size else slice(0, 0)
        fields = getattr(self._dataset, "fields", None)
        if fields is not None:
            values = np.asarray(fields(self._name)[key])
        else:
            values = np.asarray(self._dataset[key][self._name])
        return values[(slice(None),) + tuple(rest)] if rest else values


def _member(node, name):
    """`node[name]`, for a group or for a compound dataset's field."""
    if _is_compound(node):
        return _Field(node, name)
    return node[name]


def _has_member(node, name) -> bool:
    if node is None:
        return False
    if _is_compound(node):
        return name in node.dtype.names
    try:
        return name in node
    except (KeyError, TypeError):
        return False


def _labels(values) -> list:
    """Category labels as stored, with HDF5's bytes decoded."""
    values = np.asarray(values)
    if values.ndim == 0:
        values = values.reshape(1)
    return [value.decode() if isinstance(value, bytes) else value
            for value in values.tolist()]


def _is_integer(node) -> bool:
    try:
        return np.issubdtype(np.dtype(node.dtype), np.integer)
    except (AttributeError, TypeError):
        return False


def _codes_to_categorical(codes, labels, ordered=False):
    import pandas as pd

    codes = np.asarray(codes).astype(np.int64, copy=False)
    # A code outside the labels is missing, as -1 is; from_codes refuses it.
    codes = np.where((codes < 0) | (codes >= len(labels)), -1, codes)
    return pd.Series(pd.Categorical.from_codes(codes, categories=labels,
                                               ordered=bool(ordered)))


def var_names(group) -> list[str]:
    """The var index as text, for any layout the frame readers know.

    A current file's `var` goes through anndata's own reader, as it always has;
    a pre-0.7 compound one is the index field, read on its own.
    """
    var = _child(group, "var")
    if var is None:
        return []
    if _is_compound(var):
        return [str(name) for name in _LazyObs(group, "var").index_take(None)]
    if not hasattr(var, "keys"):
        raise _legacy_layout_error(var, "var")
    return [str(name) for name in _read_elem(var).index]


class _LazyObs:
    """The obs frame, read one column at a time.

    `read_elem(group["obs"])` materializes EVERY annotation column plus the
    whole index -- measured at ~380 MB for a 1.2M-cell table, which became the
    floor under a load that no longer reads the matrix at all. Almost nothing
    wants the whole frame: the multi-image guard asks a couple of
    identifier-shaped columns for their distinct counts, and the plan wants the
    subset column, the coordinates, the identifier and the celltype. So a
    column is read when it is asked for and cached after, and a column nobody
    asks for is never read at all.

    Presents just enough of the pandas surface that `_subset_mask` and
    `_likely_image_identifier_columns` work against either this or a real
    DataFrame -- both are also called with a real one from elsewhere.
    """

    def __init__(self, group, axis="obs"):
        self._root = group
        self._node = group[axis]
        self._compound = _is_compound(self._node)
        self._categories = {}
        self._cache = {}
        if self._compound:
            # anndata < 0.7: one structured dataset, the index its first field.
            names = [str(name) for name in self._node.dtype.names]
            self._index_key = next(
                (name for name in _LEGACY_INDEX_FIELDS if name in names),
                names[0] if names else "index")
            self.columns = [name for name in names if name != self._index_key]
            return
        if not hasattr(self._node, "keys"):
            # A plain array where a frame should be: no layout anndata ever
            # wrote that this reader knows, so say what to do rather than fail
            # on the first `.keys()`.
            raise _legacy_layout_error(self._node, axis)
        self._index_key = _text(self._node.attrs.get("_index", "_index"))
        # The file's own column order when it records one, which is what a user
        # picking from a dropdown expects to see; the group's key order is the
        # fallback and is arbitrary.
        order = None
        try:
            order = self._node.attrs.get("column-order")
        except (AttributeError, TypeError):
            order = None
        if order is not None and len(order):
            self.columns = [_text(name) for name in order]
        else:
            # `__categories` is anndata 0.7's store of category labels, not a
            # column.
            self.columns = [str(key) for key in self._node.keys()
                            if str(key) not in (self._index_key, "__categories")]

    def _column(self, key):
        """The on-disk node for one column (or the index), any layout."""
        return _member(self._node, key)

    def _categories_of(self, key, node):
        """(labels, ordered) when a column is a categorical stored the old way
        -- codes in a plain dataset -- else None. Cached per column."""
        if key in self._categories:
            return self._categories[key]
        found = None
        if getattr(node, "shape", None) is not None and _is_integer(node):
            found = (self._uns_categories(key, node) if self._compound
                     else self._referenced_categories(node))
        self._categories[key] = found
        return found

    def _referenced_categories(self, node):
        """anndata 0.7.x: the column's `categories` attr points at
        `__categories/<column>` -- an HDF5 object reference, or a path in a
        store that has none. Resolved against this frame's group, as anndata's
        own `read_series` resolves it against the column's parent."""
        try:
            pointer = node.attrs.get("categories")
        except (AttributeError, TypeError):
            return None
        if pointer is None:
            return None
        try:
            target = self._node[_text(pointer) if isinstance(pointer, (str, bytes))
                                else pointer]
            ordered = bool(target.attrs.get("ordered", False))
            return _labels(target[()]), ordered
        except (KeyError, TypeError, ValueError, AttributeError):
            return None

    def _uns_categories(self, key, node):
        """anndata < 0.7: labels in `uns/<column>_categories`, applied only
        when every code fits them -- `anndata.compat._clean_uns`'s own test,
        because obs and var columns of one name shared that one entry."""
        uns = _child(self._root, "uns")
        stored = _child(uns, f"{key}_categories") if uns is not None else None
        if stored is None or getattr(stored, "shape", None) is None:
            return None
        labels = _labels(stored[()])
        codes = np.asarray(node[:])
        if codes.size and int(codes.max()) >= len(labels):
            return None
        return labels, False

    def _read_column(self, key, row_indices):
        """One column in a layout `_node_take` does not cover, or None."""
        node = self._column(key)
        categories = self._categories_of(key, node)
        if categories is not None:
            labels, ordered = categories
            return _codes_to_categorical(_rows(node, row_indices), labels, ordered)
        if self._compound:
            import pandas as pd

            values = np.asarray(_rows(node, row_indices))
            if values.dtype.kind == "S":
                # `tolist` hands back Python bytes (not numpy's), which
                # `_decoded` decodes as UTF-8.
                return pd.Series(_decoded(values.tolist()), dtype=object)
            return pd.Series(values)
        return None

    def take(self, name, row_indices):
        """One obs column, restricted to the planned rows, read on disk.

        The subset-aware counterpart to `__getitem__`, for the columns the plan
        only ever needs the kept rows of -- the coordinates, the celltype, the
        identifier. `__getitem__` still reads the whole column, because the two
        callers that need one (the subset mask and the multi-image guard) are
        asking a question ABOUT every row.
        """
        key = str(name)
        if key in self._cache:
            return _take(self._cache[key], row_indices)
        taken = self._read_column(key, row_indices)
        if taken is not None:
            return taken
        taken = _node_take(self._column(key), row_indices)
        if taken is None:
            return _take(self[key], row_indices)
        return taken

    def __contains__(self, name):
        return str(name) in self.columns

    def __getitem__(self, name):
        import pandas as pd

        key = str(name)
        if key not in self._cache:
            column = self._read_column(key, None)
            if column is None:
                column = pd.Series(_read_elem(self._column(key)))
            self._cache[key] = column
        return self._cache[key]

    def index_take(self, row_indices):
        """The observation names for the planned rows, as text.

        Sliced ON DISK, which is the whole point. `read_elem` on the index
        builds a pandas string array covering every source row -- measured at
        **253 MB** for a 1.2M-cell table, and it was the single largest
        allocation left in a load that no longer reads the matrix at all, paid
        in full to keep twenty thousand names. h5py and zarr both take an
        ascending index list and return only those elements.

        The fallback covers an index that is not a plain array (a categorical
        one, encoded as a group), where `read_elem` is the only reader that
        understands the encoding.
        """
        node = self._column(self._index_key)
        taken = _node_take(node, row_indices)
        if taken is None:
            taken = _take(_read_elem(node), row_indices)
        elif _encoding_of(node) == "nullable-string-array":
            # Already text, decoded by `_node_take`.
            return np.asarray(taken, dtype=object)
        return _as_text(np.asarray(taken))

    @property
    def n_rows(self) -> int:
        """Row count from array metadata, without reading a column."""
        if self._compound:
            return int(self._node.shape[0])
        for key in ([self._index_key] + self.columns):
            try:
                node = self._node[key]
            except (KeyError, TypeError):
                continue
            shape = getattr(node, "shape", None)
            if shape:
                return int(shape[0])
            for child in ("codes", "values", "data"):
                child_shape = getattr(_child(node, child), "shape", None)
                if child_shape:
                    return int(child_shape[0])
        return 0


def _take(values, row_indices):
    """`values` restricted to the planned rows, or unchanged when all are kept.

    Each branch slices the container in its OWN representation. Going through
    `np.asarray` first would be correct and ruinous: on a pandas string array
    it materializes every source row as a Python object before throwing all but
    the subset away, which is the cost the subset exists to avoid.
    """
    if row_indices is None:
        return values
    if hasattr(values, "iloc"):
        return values.iloc[row_indices]
    if hasattr(values, "take"):           # pandas/Arrow extension array
        return values.take(row_indices)
    return np.asarray(values)[row_indices]


def _node_take(node, row_indices):
    """Rows of one on-disk obs element, read WITHOUT materializing the element.

    `read_elem` is the general reader and it always reads everything: on a
    1.2M-cell table, pulling the observation index that way cost **253 MB** and
    was the largest allocation left in a load that no longer touches the matrix
    at all -- paid in full to keep the twenty thousand rows of one image.

    So the three encodings that actually occur are sliced at the array level
    instead. Which one a column gets depends on its cardinality, not its dtype:
    anndata wrote a three-value string column as `categorical` and a
    1.2M-unique string index as `nullable-string-array` in the same file.

    Returns None for anything else, which is the caller's signal to fall back to
    `read_elem`. Correctness first: an encoding this does not recognise is read
    the slow, known-good way rather than guessed at.
    """
    import pandas as pd

    def rows(child):
        return _rows(child, row_indices)

    if getattr(node, "shape", None) is not None:
        return pd.Series(rows(node))

    encoding = _encoding_of(node)
    if encoding == "categorical":
        codes = _child(node, "codes")
        categories = _child(node, "categories")
        if codes is None or categories is None:
            return None
        # Categories are the distinct levels, not one entry per row, so they are
        # read whole -- that is the point of the encoding.
        try:
            ordered = bool(node.attrs.get("ordered", False))
        except (AttributeError, TypeError):
            ordered = False
        return pd.Series(pd.Categorical.from_codes(
            np.asarray(rows(codes)),
            categories=[_text(value) for value in _read_elem(categories)],
            ordered=ordered))

    if encoding.startswith("nullable-"):
        values = _child(node, "values")
        if values is None:
            return None
        taken = np.asarray(rows(values), dtype=object)
        mask = _child(node, "mask")
        if mask is not None:
            # pandas' masked convention, which anndata mirrors: True is missing.
            missing = np.asarray(rows(mask), dtype=bool)
            if missing.any():
                taken = taken.copy()
                taken[missing] = None
        if encoding == "nullable-string-array":
            # Decoded here, once: `index_take` used to decode the same three
            # million names a second time (`_as_text`), each through a
            # function call. And kept as objects: a bare `pd.Series` of str
            # converts them all to Arrow strings, which the caller converts
            # straight back -- half a second at 3M names, for nothing.
            return pd.Series(_decoded(taken), dtype=object)
        return pd.Series(taken)
    return None


#: How far apart the first and last of the wanted rows may be, as a multiple
#: of how many there are, for one slab read and a take in memory to beat
#: HDF5's point selection -- which reads 250k contiguous coordinates in
#: 76 ms where a slab takes under one.
_SLAB_SPREAD = 4


def _rows(child, row_indices):
    """`child[row_indices]` for an on-disk array, read the cheap way.

    h5py's point selection is slow per element, and the rows a subset keeps
    are almost always one contiguous block (anndata writes a cohort image by
    image) or close to it. So a contiguous run is one slab, and a sparse one
    that does not spread too far is a slab plus a take in memory. Only a
    genuinely scattered selection pays for point selection.
    """
    if row_indices is None:
        return child[:]
    wanted = np.asarray(row_indices)
    if wanted.size == 0:
        return child[0:0]
    first, last = int(wanted[0]), int(wanted[-1]) + 1
    span = last - first
    if span == wanted.size and (wanted.size < 2 or bool(np.all(np.diff(wanted) == 1))):
        return child[first:last]
    if span <= _SLAB_SPREAD * wanted.size and bool(np.all(np.diff(wanted) > 0)):
        return np.asarray(child[first:last])[wanted - first]
    return child[wanted]


def _decoded(values) -> np.ndarray:
    """An object array of `str`, decoding HDF5's bytes in one pass.

    `None` stays None. Already-decoded text (zarr hands back `str`) is passed
    through untouched -- `_as_text` relies on that to make a second call free.
    """
    return np.asarray([value.decode() if type(value) is bytes else value
                       for value in values], dtype=object)


def _text(value):
    """One value as text, decoding HDF5's bytes (zarr hands back str already)."""
    return value.decode() if isinstance(value, bytes) else str(value)


def _as_text(values) -> np.ndarray:
    """A string array, decoding HDF5's bytes.

    h5py hands back `bytes` for a variable-length string dataset where zarr
    hands back `str`; `str(b"c0")` is "b'c0'", so the decode is not optional.
    """
    return np.asarray([value if type(value) is str else _text(value)
                       for value in values], dtype=object)


def _string_equals(column, value) -> np.ndarray:
    """`column.astype(str) == str(value)`, without stringifying the column.

    `astype(str).to_numpy()` builds one Python string per row -- on a 1.2M-cell
    multi-image table that was most of what choosing an image cost, and it was
    paid before a single intensity had been read. An image-id column is
    essentially always categorical, and a categorical answers exactly this
    question from its integer codes.
    """
    target = str(value)
    category = getattr(column, "cat", None)
    if category is not None:
        levels = [str(level) for level in category.categories]
        try:
            code = levels.index(target)
        except ValueError:
            return np.zeros(len(column), dtype=bool)
        return np.asarray(category.codes) == code
    return column.astype(str).to_numpy() == target


#: Past this many feature columns the table is WIDE and its features are read
#: on demand rather than loaded (see `NormalizedDatasource.lazy_features`).
#: Every imaging panel is far below it -- the widest seen is ~120 markers -- so
#: only a whole-transcriptome matrix crosses, and for those loading every
#: column is not slow, it is impossible. Read from the environment each time
#: so a test (or a site with a lot of memory) can move it.
WIDE_FEATURE_LIMIT = 1024


def wide_feature_limit() -> int:
    try:
        return int(os.environ.get("PLEXORA_WIDE_FEATURE_LIMIT") or
                   WIDE_FEATURE_LIMIT)
    except ValueError:
        return WIDE_FEATURE_LIMIT


class AnnDataAdapter:
    """Adapter for AnnData (.h5ad)-backed datasources.

    Takes the project's DataSpec (server/models/project.py). `coordinates`,
    `features` and `subset` are the read spec -- how to get from the file to a
    table -- and are the adapter's own vocabulary; the project record stores
    them without interpreting them. Roles describe the table that comes out.

    The table this produces always has a positional 'id' column plus 'X'/'Y',
    which is why those three names are reserved below.
    """

    def __init__(self, spec):
        self.spec = spec
        self.path = spec.src
        self.coordinates = dict(spec.coordinates or {})
        self.features = dict(spec.features or {}) or {'source': 'X'}
        self.subset = dict(spec.subset or {})
        self.celltype_column = spec.roles.celltype
        # The obs column the user named as the image identifier, if they did.
        # An answer beats the name heuristic below: it is the only way to catch
        # a table keyed on a column called "roi" or "core", which the heuristic
        # does not recognise and would wave through.
        self.image_id_column = spec.roles.image_id
        # The other answer to the same question: "this table covers one image".
        # It is what the record keeps in place of the name heuristic (see
        # DataSpec.single_image), so the heuristic must not overrule it.
        self.single_image = bool(getattr(spec, "single_image", False))
        # Which obs column supplies the identifier, or None for the positional
        # row index (the default -- see the uint32-packing note in
        # datasource.py). Deliberately read from the read spec rather than
        # inferred from the cell_id role: an obs column literally named "id"
        # exists in real data, and it must hit the reserved-name guard below
        # rather than being mistaken for "just number the rows".
        self.obs_id_field = spec.obs_id_field
        # Explicit opt-in only -- no heuristic guessing at whether the
        # chosen feature source "looks" already transformed. Same contract and
        # same transform as CsvAdapter, so a threshold means the same thing
        # whichever format the project was imported from.
        self.apply_log_transform = bool(spec.is_transformed)

    def _open_group(self):
        """The on-disk AnnData as a mapping, open for reading.

        THE format-specific step, and the only one: `sparse_dataset`,
        `read_elem` and plain array slicing all work identically against an
        h5py File and a zarr group, so everything downstream of this is shared
        verbatim with SpatialDataAdapter, which overrides only this method.

        A context manager, because h5py owns a file descriptor that has to be
        closed and zarr does not -- see the nullcontext in
        adapters/spatialdata_adapter.py.
        """
        if _is_zarr_source(self.path):
            # An AnnData written to zarr -- a directory here, or a store at a
            # web address. Same mapping interface as the h5py file below.
            import contextlib

            return contextlib.nullcontext(open_anndata_zarr(self.path))
        import h5py

        return h5py.File(self.path, "r")

    def _read_adata(self):
        """The whole thing, in memory.

        Only two callers remain, both deliberate: `load_table()`, which exists
        for code (and tests) that genuinely want an eager frame, and `stream()`'s
        fallback for an adapter that has not implemented `_open_group`. Nothing
        on the loading path should reach for this -- that is what `plan()` and
        `stream()` are for.
        """
        import anndata as ad

        if _is_zarr_source(self.path):
            from plexora.server.providers.base import is_remote_locator

            if is_remote_locator(self.path):
                from .spatialdata_adapter import read_remote_table

                return read_remote_table(open_anndata_zarr(self.path))
            return ad.read_zarr(self.path)
        return ad.read_h5ad(self.path)

    def _read_obs(self):
        """adata.obs on its own, as a pandas DataFrame.

        Deliberately not `self._read_adata().obs`: that materializes X, which is
        the expensive part of the file and the one part a metadata column can
        never need. Reading the obs element alone turns "colour cells by a
        phenotype column" from a full re-import into a directory read.

        `anndata.io.read_elem` is the public reader for one element of an
        on-disk AnnData; the private path is the fallback for older versions,
        matching what the ROI plugin's exporter does against the same files.
        """
        with self._open_group() as group:
            return _read_elem(group["obs"])

    def _subset_mask(self, obs):
        """The rows load_table() keeps, or None when it keeps every row.

        The single source of truth for the subset, so anything reading obs
        outside load_table() lands on the same cells. Getting this wrong is not
        a visible error -- the values simply belong to different cells than the
        ones on screen, shifted by however many rows the other image contributed.
        """
        column = self.subset.get('column')
        if not column:
            return None
        if column not in obs.columns:
            raise ValueError(f"Subset column {column!r} not found in adata.obs")
        value = self.subset.get('value')
        mask = _string_equals(obs[column], value)
        if not mask.any():
            raise ValueError(f"No observations match {column}={value!r}")
        return mask

    def read_obs_column(self, name: str) -> MetadataColumn:
        """One obs column, subset the same way the loaded table was.

        Raises KeyError for a column the file does not have, which is how the
        caller tells "no such column" from "this format has nothing to add"
        (CsvAdapter returns None for the latter).
        """
        with self._open_group() as group:
            obs = _LazyObs(group)
            if name not in obs.columns:
                raise KeyError(name)
            mask = self._subset_mask(obs)
            column = obs[name]
            if mask is not None:
                column = column[mask]

        categories = None
        if hasattr(column, "cat"):
            # The file's own level order (see MetadataColumn.categories). Taken
            # before the values are flattened to strings, which is the only
            # moment it still exists.
            categories = tuple(str(level) for level in column.cat.categories)
            column = column.astype(object)
        values = column.to_numpy()
        return MetadataColumn(name=name, values=values, categories=categories)

    # -- planning: everything that needs no matrix read ---------------------

    def plan(self, stage=None) -> TablePlan:
        """See TablePlan. Reads obs and var; never opens the matrix.

        This is where every read-spec error is raised, which is what lets a
        route validate a user's answer -- and restore the previous project when
        it is wrong -- in milliseconds rather than behind a full file read.

        `stage` (data_model.TABLE_STAGES) is told which part it is in, so the
        viewer can say "Mapping cells to images" rather than one word for all
        of it.
        """
        say = stage or (lambda key: None)
        with self._open_group() as group:
            obs = _LazyObs(group)
            say("subset")
            row_indices = self._plan_rows(obs)
            n_rows = int(len(row_indices) if row_indices is not None else obs.n_rows)
            if n_rows == 0:
                raise ValueError("Resolved AnnData subset has zero observations")

            say("coordinates")
            x_values, y_values = self._resolve_coordinates(group, obs, row_indices)
            # A cell with a NaN position is kept and simply not drawn -- the
            # same as a CSV row with an empty x (data_model.load_ball_tree).
            # Only a table where NO cell has one is refused: there is nothing
            # to put on the image, and that is a wrong read spec, not missing
            # values.
            if not (np.isfinite(x_values) & np.isfinite(y_values)).any():
                raise ValueError("Resolved X/Y coordinates contain no finite "
                                 "values -- no cell has a position")

            names, source, obs_values = self._plan_features(group, obs, row_indices)
            say("identifiers")
            id_field_name, id_values = self._resolve_identifier(obs, row_indices)

            names = _deduplicate_names(names)
            reserved = _RESERVED_COLUMN_NAMES | {id_field_name}
            collisions = [name for name in names if name in reserved]
            if collisions:
                raise ValueError(f"Feature name(s) collide with reserved columns: {collisions}")

            columns = {
                "id": np.arange(n_rows, dtype=np.int64),
                # Coordinates stay float64 while the markers narrow to float32.
                # There are two of them against forty of those, so the saving
                # would be noise -- and they are positions: a marker rounded in
                # the seventh digit is the same marker, a centroid rounded in
                # the seventh digit is a cell drawn somewhere else.
                "X": x_values,
                "Y": y_values,
                id_field_name: id_values,
            }
            columns.update(obs_values)

            celltype_column = None
            if self.celltype_column:
                if self.celltype_column not in obs.columns:
                    raise ValueError(
                        f"celltype column {self.celltype_column!r} not found in adata.obs")
                if self.celltype_column in reserved:
                    raise ValueError(
                        f"celltype column {self.celltype_column!r} collides with a "
                        f"reserved/ID column name -- choose a different column.")
                # A missing type (NaN in a categorical) is "" -- what a cell
                # with no type already reads as -- rather than the float nan
                # that `astype(str)` leaves in a categorical, which polars
                # refuses in a string column and so failed the whole load.
                celltypes = obs.take(self.celltype_column, row_indices)
                columns[self.celltype_column] = np.asarray(
                    celltypes.astype(object).where(celltypes.notna(), "").astype(str))
                celltype_column = self.celltype_column

            return TablePlan(
                rows=n_rows,
                row_indices=row_indices,
                columns=columns,
                feature_columns=list(names),
                feature_source=source,
                id_column="id",
                obs_id_column=id_field_name,
                x_column="X",
                y_column="Y",
                celltype_column=celltype_column,
                obs_columns=list(obs.columns),
                # anndata's Layers mapping can report a spurious `None` key
                # (observed with anndata 0.13.2) even when no such layer exists
                # -- filtered out here the same way adapters/inspection.py does.
                layers=[str(k) for k in _child_keys(group, "layers") if k],
                # Recorded so the coordinate question has candidates to offer
                # without reopening the file. Same codec as inspection's, so the
                # import path and the edit page describe an array identically.
                obsm=_describe_obsm_mapping(_child(group, "obsm")),
            )

    def _plan_rows(self, obs):
        """Which source rows the table keeps, ascending, or None for all.

        The multi-image guard lives here rather than in `load_table` because
        this is now the first thing that looks at the file, and refusing to
        load sixty images onto one image has to happen before anything
        expensive -- not after the read that the refusal was supposed to avoid.
        """
        if self.subset.get('column'):
            return np.flatnonzero(self._subset_mask(obs))

        named = self.image_id_column
        if named and named in obs.columns:
            # The user told us which column identifies the image, so ask that
            # column rather than guessing which one to ask. This is the check
            # the name heuristic below cannot make: it only fires for
            # conventionally-named columns, so a table keyed on an unrecognised
            # name loaded whole and drew several images' cells over one image,
            # with nothing said.
            images = _distinct_count(obs[named])
            if images > 1:
                raise ValueError(
                    f"Column {named!r} covers {images} images, but no "
                    "subset was specified -- loading them all would draw "
                    "several images' cells over one image. Choose which "
                    "image to load."
                )
        elif not self.single_image:
            ambiguous = _likely_image_identifier_columns(obs)
            if ambiguous:
                raise ValueError(
                    "AnnData object has candidate image/sample identifier "
                    f"column(s) {ambiguous} with more than one distinct "
                    "value, but no subset was specified -- refusing to "
                    "silently load all observations. Set dataSource.subset "
                    "(or subset_by/subset_value) to pick one image/sample."
                )
        return None

    def _resolve_identifier(self, obs, row_indices):
        """(column name, values) for the observation identifier."""
        if self.obs_id_field:
            if self.obs_id_field not in obs.columns:
                raise ValueError(f"obs_id_field {self.obs_id_field!r} not found in adata.obs")
            if self.obs_id_field in _RESERVED_COLUMN_NAMES:
                raise ValueError(
                    f"obs_id_field {self.obs_id_field!r} collides with a reserved "
                    f"column name ({sorted(_RESERVED_COLUMN_NAMES)}) -- choose a "
                    "different observation ID column, or leave it unset to use "
                    "adata.obs_names."
                )
            column = obs.take(self.obs_id_field, row_indices)
            # A numeric obs column stays numeric. The usual reason to name one
            # here is that it holds the segmentation mask's own label values,
            # and the centroid cache packs the cell id into a uint32 -- a
            # stringified integer only survives that round trip by being parsed
            # back out again. The index below has no such expectation and is
            # genuinely text, so it keeps the str cast.
            values = (column.to_numpy() if is_numeric_dtype(column.dtype)
                      else column.astype(str).to_numpy())
            return self.obs_id_field, values
        # Sliced on disk, not after: the subset is what the table holds, and
        # reading every source row's name first is the difference between
        # twenty thousand strings and one and a half million.
        return DEFAULT_ID_COLUMN, obs.index_take(row_indices)

    def _plan_features(self, group, obs, row_indices):
        """(names, source, obs-sourced values) for the marker columns.

        Names and the matrix's width come from `var` and the matrix's own shape
        attribute -- metadata on both counts. Only the 'obs' source produces
        values here, because those are annotation columns already in hand and
        there is no matrix to stream.
        """
        source = self.features.get('source', 'X')
        if source == 'obs':
            obs_columns = self.features.get('obs_columns') or []
            if not obs_columns:
                raise ValueError(
                    "dataSource.features.obs_columns is required when features.source='obs'")
            missing = [c for c in obs_columns if c not in obs.columns]
            if missing:
                raise ValueError(f"obs feature columns not found in adata.obs: {missing}")
            values = {}
            for name in obs_columns:
                values[name] = _finish_features(
                    obs.take(name, row_indices).to_numpy(dtype=np.float64),
                    self.apply_log_transform)
            return list(obs_columns), ('obs', None), values

        if source == 'X':
            node, layer = self._matrix_node(group, None), None
        elif source == 'layer':
            layer = self.features.get('layer')
            if not layer:
                raise ValueError(
                    "dataSource.features.layer is required when features.source='layer'")
            node = self._matrix_node(group, layer)
        else:
            raise ValueError(f"Unknown features.source: {source!r}")

        names = var_names(group)
        width = _matrix_shape(node)[1]
        if width is not None and width != len(names):
            raise ValueError(
                f"The feature matrix has {width} columns but var names {len(names)} "
                "-- the file's var index does not describe its matrix.")
        return names, ('layer' if layer else 'X', layer), {}

    def _matrix_node(self, group, layer):
        """The on-disk node holding a feature matrix, unread."""
        if layer is None:
            node = _child(group, "X")
            if node is None:
                raise ValueError(
                    "This file has no X matrix -- choose a layer, or a set of "
                    "obs columns, to read the marker values from.")
            return node
        layers = _child(group, "layers")
        if layers is None or layer not in _child_keys(group, "layers"):
            raise ValueError(f"Layer {layer!r} not found in adata.layers")
        return layers[layer]

    def sample_features(self, n: int, seed: int = 0) -> dict:
        """{marker: float32 values} for a seeded sample of at most `n` of the
        table's rows, read from the configured matrix AS STORED: no log1p,
        whatever the project says, so a caller asking "does this matrix look
        log-transformed?" never sees a transform (`autogate.expression`).

        One read of `n` ascending rows, dense or sparse; -inf is scrubbed to 0
        exactly as the table's own reader does."""
        with self._open_group() as group:
            obs = _LazyObs(group)
            row_indices = self._plan_rows(obs)
            names, source, obs_values = self._plan_features(group, obs, row_indices)
            names = _deduplicate_names(names)
            total = int(len(row_indices) if row_indices is not None else obs.n_rows)
            rng = np.random.default_rng(seed)
            take = min(int(n), total)
            picked = np.sort(rng.choice(total, size=take, replace=False)) if take else \
                np.zeros(0, dtype=np.int64)
            rows = picked if row_indices is None else np.asarray(row_indices)[picked]
            if source[0] == 'obs':
                return {name: _finish_features(obs.take(name, rows).to_numpy(
                    dtype=np.float64), False) for name in names}
            node = self._matrix_node(group, source[1])
            encoding = _encoding_of(node)
            if not rows.size:
                return {name: np.zeros(0, dtype=np.float32) for name in names}
            if encoding in ('csr_matrix', 'csc_matrix'):
                block = _dense_block(_sparse_dataset(node), rows, 0, rows.size)
            else:
                block = _dense_block(node, rows, 0, rows.size)
        block = _finish_features(block, False)
        return {name: block[:, j] for j, name in enumerate(names)}

    # -- streaming: the only part that touches the matrix --------------------

    def stream(self, plan: TablePlan, sink, progress=None) -> None:
        """Read the marker values in row blocks and hand them to `sink`.

        Peak memory is one block -- `block_rows x n_markers x 4 bytes` -- not
        one dataset, whatever the file's size. That is the whole reason this
        method is separate from `plan()`.
        """
        kind, layer = plan.feature_source
        if kind == 'obs':
            return  # already values on the plan; there is no matrix to read

        names = plan.feature_columns
        if not names:
            return

        with self._open_group() as group:
            node = self._matrix_node(group, layer)
            encoding = _encoding_of(node)

            if encoding == 'csc_matrix':
                # Row-block access to a column-major matrix touches every
                # column's indptr for every block, which is pathological. The
                # sink is per column anyway, so invert the loop: one full
                # source column at a time, take the rows we keep, discard.
                # Peak is one source column, still bounded by the row count
                # rather than the panel.
                self._stream_by_column(node, plan, names, sink, progress)
                return
            self._stream_by_block(node, plan, names, sink, progress, encoding)

    def _stream_by_block(self, node, plan, names, sink, progress, encoding):
        dataset = _sparse_dataset(node) if encoding == 'csr_matrix' else node
        itemsize = getattr(getattr(node, "dtype", None), "itemsize", 4) or 4
        block = _block_rows(len(names), itemsize)
        total = (plan.rows + block - 1) // block
        for step, start in enumerate(range(0, plan.rows, block)):
            stop = min(start + block, plan.rows)
            values = _dense_block(dataset, plan.row_indices, start, stop)
            values = _finish_features(values, self.apply_log_transform)
            for index, name in enumerate(names):
                sink(name, start, values[:, index])
            if progress is not None:
                progress(step + 1, total)

    def _stream_by_column(self, node, plan, names, sink, progress):
        dataset = _sparse_dataset(node)
        rows = plan.row_indices
        for index, name in enumerate(names):
            column = dataset[:, index]
            column = np.asarray(getattr(column, "toarray", lambda: column)()).reshape(-1)
            if rows is not None:
                column = column[rows]
            sink(name, 0, _finish_features(column, self.apply_log_transform))
            if progress is not None:
                progress(index + 1, len(names))

    # -- the eager frame, now assembled from the two halves above ------------

    def load_table(self, stage=None, report=None) -> NormalizedDatasource:
        """The whole table in memory, for callers that genuinely want one.

        Kept as a thin composition of `plan()` and `stream()` rather than as a
        second implementation, so there is exactly one description of what this
        format's table means. The store (server/models/feature_store.py) uses
        the same two halves and never builds this.
        """
        if stage is not None:
            stage("metadata")
        plan = self.plan(stage=stage)
        if self._is_wide(plan):
            return self._narrow_table(plan)
        if stage is not None:
            stage("preparing")
        values = {name: np.empty(plan.rows, dtype=np.float32)
                  for name in plan.feature_columns
                  if name not in plan.columns}

        def sink(name, start, block):
            values[name][start:start + len(block)] = block

        self.stream(plan, sink, progress=report)

        columns = {}
        for name in ("id", "X", "Y", plan.obs_id_column):
            columns[name] = plan.columns[name]
        for name in plan.feature_columns:
            columns[name] = plan.columns.get(name)
            if columns[name] is None:
                columns[name] = values[name]
        if plan.celltype_column:
            columns[plan.celltype_column] = plan.columns[plan.celltype_column]

        return NormalizedDatasource(
            table=pl.DataFrame(columns),
            id_column=plan.id_column,
            x_column=plan.x_column,
            y_column=plan.y_column,
            feature_columns=list(plan.feature_columns),
            celltype_column=plan.celltype_column,
            obs_columns=list(plan.obs_columns),
            layers=list(plan.layers),
            obsm=list(plan.obsm),
        )

    # -- wide tables: features on demand -------------------------------------

    def _is_wide(self, plan) -> bool:
        return (plan.feature_source[0] != 'obs'
                and len(plan.feature_columns) > wide_feature_limit())

    def _narrow_table(self, plan) -> NormalizedDatasource:
        """The table without its features: ids, coordinates, cell type.

        Every feature name is still listed -- the marker list, gating's
        channel list and `TableHandle.markers` all read `feature_columns` --
        but no value of any of them is read here.
        """
        columns = {name: plan.columns[name]
                   for name in ("id", "X", "Y", plan.obs_id_column)}
        if plan.celltype_column:
            columns[plan.celltype_column] = plan.columns[plan.celltype_column]
        self._wide = self._wide_plan_from(plan)
        return NormalizedDatasource(
            table=pl.DataFrame(columns),
            id_column=plan.id_column,
            x_column=plan.x_column,
            y_column=plan.y_column,
            feature_columns=list(plan.feature_columns),
            celltype_column=plan.celltype_column,
            obs_columns=list(plan.obs_columns),
            layers=list(plan.layers),
            obsm=list(plan.obsm),
            lazy_features=True,
        )

    def _wide_plan_from(self, plan):
        return {"index": {name: i for i, name in enumerate(plan.feature_columns)},
                "rows": plan.row_indices, "n_rows": plan.rows,
                "source": plan.feature_source}

    def _wide_plan(self):
        """Names -> matrix column, and the kept rows. Metadata only, cached."""
        found = getattr(self, "_wide", None)
        if found is not None:
            return found
        with self._open_group() as group:
            obs = _LazyObs(group)
            row_indices = self._plan_rows(obs)
            names, source, _ = self._plan_features(group, obs, row_indices)
            n_rows = int(len(row_indices) if row_indices is not None
                         else obs.n_rows)
        names = _deduplicate_names(names)
        self._wide = {"index": {name: i for i, name in enumerate(names)},
                      "rows": row_indices, "n_rows": n_rows, "source": source}
        return self._wide

    def read_feature_column(self, name) -> np.ndarray:
        """One feature's values for the table's rows, as float32.

        Subset and transformed exactly as `stream` would have, so a lazily
        read column is the column the eager table would have held. A `csc`
        matrix -- what a converted 10x matrix is -- makes this one contiguous
        slice of `data` and `indices`; a `csr` or dense one is a scan, correct
        and slow, and is what a notebook's own wide AnnData costs.

        Raises KeyError for a name that is not a feature.
        """
        wide = self._wide_plan()
        j = wide["index"].get(name)
        if j is None:
            raise KeyError(name)
        kind, layer = wide["source"]
        if kind == 'obs':
            raise KeyError(name)
        with self._open_group() as group:
            node = self._matrix_node(group, layer)
            encoding = _encoding_of(node)
            shape = _matrix_shape(node)
            n = int(shape[0])
            if encoding == 'csc_matrix':
                lo, hi = (int(v) for v in node["indptr"][j:j + 2])
                column = np.zeros(n, dtype=np.float32)
                if hi > lo:
                    column[np.asarray(node["indices"][lo:hi])] = \
                        np.asarray(node["data"][lo:hi], dtype=np.float32)
            elif encoding == 'csr_matrix':
                dataset = _sparse_dataset(node)
                column = np.empty(n, dtype=np.float32)
                block = _block_rows(shape[1] or 1, 4)
                for start in range(0, n, block):
                    stop = min(start + block, n)
                    column[start:stop] = _dense_block(
                        dataset, None, start, stop)[:, j]
            else:
                column = np.asarray(node[:, j], dtype=np.float32)
        rows = wide["rows"]
        if rows is not None:
            column = column[rows]
        return _finish_features(column, self.apply_log_transform)

    def describe_features(self) -> dict:
        """`{name: _describe_column-shaped dict}` for every feature.

        From the per-gene statistics a 10x conversion writes into `var` when
        they are there and describe the rows the table keeps (no subset):
        a whole transcriptome is described without reading a single value.
        Otherwise one column at a time through `read_feature_column`, which
        is correct for any wide AnnData and as slow as its layout.
        """
        wide = self._wide_plan()
        names = sorted(wide["index"], key=wide["index"].get)
        stored = None
        if wide["rows"] is None and wide["source"][0] == 'X':
            stored = self._stored_description(names, wide["n_rows"])
        if stored is not None:
            return stored
        from plexora.server.models import data_model

        return {name: data_model._describe_column(self.read_feature_column(name))
                for name in names}

    def _stored_description(self, names, n_rows):
        prefix = "plx_log_" if self.apply_log_transform else "plx_"
        wanted = ("mean", "std", "min", "max", "q25", "q50", "q75",
                  "hist_lo", "hist_hi")
        with self._open_group() as group:
            var = _child(group, "var")
            varm = _child(group, "varm")
            if var is not None and not hasattr(var, "keys"):
                return None  # a pre-0.7 compound var: no stored statistics
            keys = set(var.keys()) if var is not None else set()
            hist_key = "plx_log_hist" if self.apply_log_transform else "plx_hist"
            if (varm is None or hist_key not in _child_keys(group, "varm")
                    or not all(f"{prefix}{k}" in keys for k in wanted)):
                return None
            values = {k: np.asarray(_read_elem(var[f"{prefix}{k}"]),
                                    dtype=np.float64) for k in wanted}
            hist = np.asarray(varm[hist_key][:], dtype=np.float64)
        if len(hist) != len(names):
            return None
        out = {}
        bins = hist.shape[1]
        for i, name in enumerate(names):
            lo, hi = values["hist_lo"][i], values["hist_hi"][i]
            width = (hi - lo) / bins
            mids = lo + width * (np.arange(bins) + 0.5)
            out[name] = {
                'count': int(n_rows),
                'mean': float(values["mean"][i]),
                'std': float(values["std"][i]),
                'min': float(values["min"][i]),
                '25%': float(values["q25"][i]),
                '50%': float(values["q50"][i]),
                '75%': float(values["q75"][i]),
                'max': float(values["max"][i]),
                # Four significant figures: a histogram is drawn, not read, and
                # this payload is 18,000 of them.
                'histogram': [{'x': float(f"{mids[b]:.4g}"),
                               'y': float(f"{hist[i, b]:.4g}")}
                              for b in range(bins)],
            }
        return out

    def _resolve_coordinates(self, group, obs, row_indices):
        source = self.coordinates.get('source')
        obsm_node = _child(group, "obsm")

        def has_obsm(name):
            # Asked by name rather than looked up in `keys()`: a store at a web
            # address whose host cannot list answers a name it cannot enumerate.
            # (A pre-0.7 obsm is one compound dataset; its names are fields.)
            return _has_member(obsm_node, name)

        if source is None:
            if not has_obsm('spatial'):
                raise ValueError(
                    "Could not tell where each cell is: this table has no "
                    "obsm['spatial'] and no obs columns named like X and Y. "
                    "Choose the columns that hold them (coordinate_source='obs' "
                    "with x=/y=, or 'obsm' with obsm_key=)."
                )
            source, obsm_key = 'obsm', 'spatial'
        else:
            obsm_key = self.coordinates.get('obsm_key')

        if source == 'obsm':
            obsm_key = obsm_key or 'spatial'
            if not has_obsm(obsm_key):
                raise ValueError(f"obsm key {obsm_key!r} not found in adata.obsm")
            node = _member(obsm_node, obsm_key)
            shape = getattr(node, "shape", None)
            if shape is None or len(shape) != 2 or shape[1] < 2:
                raise ValueError(f"adata.obsm[{obsm_key!r}] must be 2D with at least 2 columns")
            # Only the two columns that are coordinates, never the rest: this
            # array is routinely an embedding whose other 1534 dimensions
            # nobody asked for.
            xy = np.asarray(node[:, :2])
            if row_indices is not None:
                xy = xy[row_indices]
            # Positions stated in another picture's pixels -- a Visium run's
            # are in the full-resolution microscope image, and the sample is
            # drawn in the hires picture `tissue_hires_scalef` of it.
            scale = float(self.coordinates.get('scale') or 1.0)
            return (xy[:, 0].astype(np.float64) * scale,
                    xy[:, 1].astype(np.float64) * scale)

        if source == 'obs':
            x_col = self.coordinates.get('x_column')
            y_col = self.coordinates.get('y_column')
            if not x_col or not y_col:
                raise ValueError(
                    "dataSource.coordinates.x_column/y_column are required "
                    "when coordinates.source='obs'"
                )
            if x_col not in obs.columns or y_col not in obs.columns:
                raise ValueError(f"Coordinate columns {x_col!r}/{y_col!r} not found in adata.obs")
            return (obs.take(x_col, row_indices).to_numpy(dtype=np.float64),
                    obs.take(y_col, row_indices).to_numpy(dtype=np.float64))

        raise ValueError(f"Unknown coordinates.source: {source!r}")
