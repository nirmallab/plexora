from __future__ import annotations

import copy
import os
import threading
from collections import OrderedDict

import numpy as np

from . import classify
from .flat_table import is_flat_table, read_flat_table
from .anndata_adapter import (
    _LazyObs,
    _child,
    _child_keys,
    _describe_obsm_mapping,
    _matrix_shape,
    _read_elem,
    describe_obsm,
    is_multi_image_identifier,
    plexora_cell_columns,
    probed_obsm,
    var_names as _var_names,
)

# Read-only structural inspection of not-yet-registered source files -- used
# by the standalone import wizard (a future Stage 3 endpoint) to populate a
# progressive-disclosure config UI, and reusable directly from Jupyter/tests.
# Deliberately separate from data_model.py's module-global-based caching:
# these operate on files that aren't loaded (or registered) yet.

#: Past this many distinct values a column is never a usable subset choice --
#: a per-cell numeric id or a centroid coordinate is effectively unique per row
#: -- and listing its values anyway inflates the inspection payload to tens of
#: MB. A config page embeds that payload as a literal JavaScript object
#: ({{data|tojson}}, not JSON.parse'd), so a bloated one freezes the importing
#: browser tab outright. Confirmed against a real 686k-cell exemplar, whose
#: id/centroid columns alone produced a 30MB payload.
_MAX_CANDIDATE_VALUES = 500


def _is_numeric(series) -> bool:
    try:
        return bool(np.issubdtype(series.dtype, np.number))
    except TypeError:
        return False


#: Rows looked at before a column is counted in full. A column whose first
#: rows already hold more distinct values than a dropdown can is a centroid,
#: a morphology measure or a per-cell id, and can never be a subset choice --
#: and counting all of it was most of an inspection: `value_counts` over nine
#: float columns of a 5M-cell table took 15 of the 16 seconds, four times per
#: import, for a number nothing read past "more than 500".
_HEAD_ROWS = 20_000


def _distinct_values(series):
    """(count, sorted values) for one obs column, in a single pass.

    This used to be three passes over every column -- `nunique` inside the
    candidate test, `nunique` again for the count, then `dropna().unique()` for
    the values -- and on a table spanning sixty images those three passes are
    most of what the import form waits on. The field renders nothing while it
    waits, so the only way a user discovers the inspection is running is to
    press Save and be told to try again in a moment. `value_counts` answers
    both questions at once.

    The values are only materialized when there are few enough to be a usable
    dropdown; past that they are dropped rather than counted differently, which
    is what keeps the count honest for the ambiguity warning.

    Two shortcuts, neither of which changes an answer that is read. A
    categorical states its values -- counting its codes is a bincount over
    small integers. And a column whose first `_HEAD_ROWS` rows already exceed
    the dropdown is reported as just past it (`_MAX_CANDIDATE_VALUES + 1`)
    without the full count, because "more than a dropdown holds" is all any
    reader of the count asks.
    """
    import pandas as pd

    if isinstance(series.dtype, pd.CategoricalDtype):
        codes = np.asarray(series.cat.codes)
        categories = series.cat.categories
        used = np.bincount(codes[codes >= 0], minlength=len(categories)) > 0
        n_unique = int(used.sum())
        if n_unique > _MAX_CANDIDATE_VALUES:
            return n_unique, []
        return n_unique, sorted(str(value) for value in categories[used])
    if len(series) > _HEAD_ROWS:
        head = series.iloc[:_HEAD_ROWS].nunique(dropna=True)
        if head > _MAX_CANDIDATE_VALUES:
            return _MAX_CANDIDATE_VALUES + 1, []
    counts = series.value_counts(dropna=True)
    n_unique = int(len(counts))
    if n_unique > _MAX_CANDIDATE_VALUES:
        return n_unique, []
    return n_unique, sorted(str(value) for value in counts.index)


def _inspect_group(group) -> dict:
    """Everything the config UI needs about an AnnData, read on disk.

    Shared by `inspect_anndata` and `inspect_spatialdata_table`, because a
    SpatialData table IS an AnnData and its config page offers exactly the same
    choices. Neither loads the table: `read_h5ad(path, backed='r')` -- what this
    replaced -- keeps X on disk but still materializes obs -- including the observation index, which is
    1.2M strings and ~253 MB on a real multi-image table, and which nothing in
    this document needs. Reading the group directly means the only columns that
    cost anything are the ones being described, and the index costs nothing.

    Works for both formats: an h5py File and a zarr group answer `keys()`,
    `attrs` and slicing identically, which is the same property that lets
    SpatialDataAdapter override only `_open_group`.
    """
    obs = _LazyObs(group)
    written = plexora_cell_columns(obs)
    obs_columns = []
    for column in obs.columns:
        series = obs[column]
        n_unique, values = _distinct_values(series)
        is_candidate = (not _is_numeric(series)) and 1 < n_unique <= _MAX_CANDIDATE_VALUES
        obs_columns.append({
            "name": column,
            "dtype": str(series.dtype),
            "is_subset_candidate": is_candidate,
            # The adapter's own guard, word for word, so the UI reserves its
            # "this file may span multiple images" warning for identifier-
            # shaped columns -- and so every column `plan()` would refuse over
            # is asked about here first. Not tied to `is_candidate`: an integer
            # image id, or more images than a dropdown lists, is refused all
            # the same.
            "likely_multi_image_identifier": is_multi_image_identifier(
                column, n_unique, written, values=values),
            "values": values,
        })

    var_names = _var_names(group)
    n_var = len(var_names)
    if not n_var:
        matrix = _child(group, "X")
        n_var = (_matrix_shape(matrix)[1] or 0) if matrix is not None else 0

    obsm = _describe_obsm_mapping(_child(group, "obsm")) or probed_obsm(group)
    return {
        "obs_count": int(obs.n_rows),
        # anndata's Layers/AxisArrays mappings can report a spurious `None` key
        # (observed with anndata 0.13.2) even when no real entry of that name
        # exists -- filter it out.
        "obsm_keys": [entry["name"] for entry in obsm],
        "obsm": obsm,
        "layers": [name for name in _child_keys(group, "layers") if name],
        "obs_columns": obs_columns,
        "var_names": var_names,
        "n_var": int(n_var),
    }


def inspect_flat_table(path, data_type="csv") -> dict:
    """Structural inspection of a flat table: its columns and their dtypes.

    Reads a small number of rows rather than the file: a real quantification
    table runs to millions of rows, and nothing here needs values -- only
    names, and enough of each column to tell a number from a label. Polars
    infers from the rows it is given, so a column that is empty at the top of
    the file can be misread; that is acceptable because the user confirms the
    split on the classification screen, which is the whole reason it exists.

    (A parquet states its dtypes in the footer and could not be misread that
    way, but it is inspected through the same prefix read regardless: the
    output has to be the same document for both, or the classification screen
    would be looking at two different shapes.)
    """
    frame = read_flat_table(path, data_type, n_rows=_DTYPE_SAMPLE_ROWS)
    columns = [{"name": name, "dtype": _dtype_of(frame, name, dtype)} for name, dtype in frame.schema.items()]
    return {
        "data_type": data_type,
        "columns": columns,
        **classify.with_cell_id(classify.classify_columns(columns), frame.to_dict(as_series=False)),
    }


#: Rows read to infer a flat table's dtypes. Enough to get past a sparse first
#: row, cheap enough to run on every keystroke-triggered inspection.
_DTYPE_SAMPLE_ROWS = 200

#: The share of a text column's values that must read as numbers for it to be
#: a number column with a few text values in it ("<LOD", "n.d.").
_MOSTLY_NUMERIC = 0.8


def _dtype_of(frame, name, dtype) -> str:
    """A column's dtype as the split reads it: a text column whose values are
    numbers but for a few ("<LOD" among intensities) is a number column. Read
    as text, a marker that an instrument flagged below its limit of detection
    a few times was filed as metadata and never analyzed; read as numbers, the
    reader is told the text values are missing, and says so."""
    import polars as pl

    if dtype != pl.Utf8 and str(dtype) not in ("String", "Utf8"):
        return str(dtype)
    text = frame[name].drop_nulls().cast(pl.Utf8).str.strip_chars()
    text = text.filter(text != "")
    if text.len() < 5:
        return str(dtype)
    numbers = int(text.cast(pl.Float64, strict=False).is_not_null().sum())
    return "Float64" if numbers / text.len() >= _MOSTLY_NUMERIC else str(dtype)

#: obsm keys that conventionally hold cell centroids, in preference order.
_SPATIAL_OBSM_KEYS = ("spatial", "X_spatial", "spatial_centroid")


def propose_coordinates(inspection: dict) -> dict:
    """Where this file keeps each cell's position, or {} when nothing says.

    A well-known `obsm` array first, then a pair of `obs` columns named like
    coordinates (`X_centroid`/`Y_centroid`, `x`/`y`, ...). The one rule every
    importer uses, so a folder of samples and a single file dropped on the
    import page cannot come to different answers about the same `.h5ad`.
    """
    obsm_keys = inspection.get("obsm_keys") or []
    obsm_key = next((k for k in _SPATIAL_OBSM_KEYS if k in obsm_keys), None)
    if obsm_key:
        return {"source": "obsm", "obsm_key": obsm_key}
    names = [c.get("name") for c in inspection.get("obs_columns") or [] if c.get("name")]
    guessed = classify.guess_roles(names)
    if guessed.get("x") and guessed.get("y"):
        return {"source": "obs", "x_column": guessed["x"], "y_column": guessed["y"]}
    return {}


#: Columns that number the microscope's fields inside one image (CosMx: `fov`).
_FIELD_OF_VIEW = {"fov", "fovid", "fieldofview", "field"}


def is_field_of_view(name) -> bool:
    """Whether a column of this name numbers the microscope's fields."""
    return classify.normalize_column_name(name) in _FIELD_OF_VIEW


def _without_fields_of_view(ambiguous: list, names: list) -> list:
    """`ambiguous` without the fields of view, when `imageid` names the image. A CosMx table read by SCIMAP Pro
    holds one image (`imageid`) of twenty fields (`fov`) in one frame: twenty projects would cut its tissue apart."""
    if not any(classify.normalize_column_name(name) == "imageid" for name in names):
        return ambiguous
    return [name for name in ambiguous if not is_field_of_view(name)]


def propose_read_spec(inspection: dict) -> dict:
    """How to read this file, worked out from its own structure.

    The import page asks for a path and nothing else, so everything the old
    two-step config form made the user choose has to be answered from the file
    itself. Almost all of it can be: `obsm['spatial']` is near-universal for
    centroids, `X` is the feature matrix by definition, and a positional cell
    id is the right default regardless (see the uint32-packing note in
    datasource.py).

    Returns the read spec plus `ambiguous`: the columns that make the file span
    several images, which is the one thing that genuinely cannot be guessed --
    picking an image for the user would silently load the wrong cells. The
    caller turns that into a subset choice on the form.

    An unresolved coordinate source is NOT an error here. It leaves the x/y
    roles unset, and whatever first needs them asks for them.
    """
    obs_columns = inspection.get("obs_columns") or []

    return {
        "coordinates": propose_coordinates(inspection),
        "features": {"source": "X"},
        "ambiguous": _without_fields_of_view(
            [c["name"] for c in obs_columns if c.get("likely_multi_image_identifier")],
            [str(c.get("name")) for c in obs_columns]),
        **classify.classify_from_inspection(inspection),
    }


def spec_from_inspection(document: dict) -> dict:
    """A DataSpec-ready dict for a table that can only be inspected remotely.

    A node's /inspect document (which embeds a `propose_read_spec` result as
    `proposed`) is turned into the same read spec `register_anndata_datasource`
    or the CSV import would have built from a local copy of the file. The
    parity that matters: a table attached from a data node must come out shaped
    exactly as the same file would have, imported locally -- the synthesized
    X/Y roles included, because the adapter emits columns under those literal
    names whatever machine it runs on.
    """
    data_type = document.get("data_type")
    proposal = document.get("proposed") or propose_read_spec(document)
    if is_flat_table(data_type):
        # The predictor's guesses, exactly as _register_csv forwards them; the
        # classification screen remains the place they get confirmed.
        roles = {k: v for k, v in (document.get("roles") or {}).items() if v}
        return {"type": data_type, "roles": roles}
    fields = {
        "type": data_type or "anndata",
        "coordinates": dict(proposal.get("coordinates") or {}),
        "features": dict(proposal.get("features") or {"source": "X"}),
        # The adapter synthesizes X/Y columns and a positional id under these
        # literal names -- the same roles register_anndata_datasource writes.
        "roles": {"x": "X", "y": "Y", "cell_id": "id"},
    }
    if document.get("table"):
        fields["table"] = document["table"]
    return fields


#: The last few files inspected, keyed by what they are on disk. One import of
#: one .h5ad asked the same question four times -- the import itself, the
#: requirements modal's field as it opened, and twice more when the image was
#: chosen -- and each asked it of every obs column of the whole file.
_INSPECTED: "OrderedDict[tuple, dict]" = OrderedDict()
_INSPECTED_LOCK = threading.Lock()
_INSPECTED_LIMIT = 8


def _file_key(path):
    """(path, size, mtime) of a local file, or None for anything else -- a
    zarr store is a directory whose own mtime says nothing about its
    contents, and a web address has no stat."""
    try:
        resolved = os.path.realpath(os.fspath(path))
        stat = os.stat(resolved)
    except (OSError, TypeError, ValueError):
        return None
    if not os.path.isfile(resolved):
        return None
    return (resolved, stat.st_size, stat.st_mtime_ns)


def inspect_anndata(path) -> dict:
    """Structural inspection of an .h5ad file: obsm keys, layers, obs
    columns (flagging which look like image/sample subset candidates and,
    for those, their available values), var names, and observation count.

    Remembered per file version (`_file_key`): a rewritten file is a new key,
    so nothing stale is ever answered. A copy is handed out, because callers
    are free to edit what they are given.
    """
    from .anndata_adapter import _is_zarr_source, open_anndata_zarr

    if _is_zarr_source(path):
        return {"data_type": "anndata", **_inspect_group(open_anndata_zarr(path))}
    key = _file_key(path)
    if key is not None:
        with _INSPECTED_LOCK:
            known = _INSPECTED.get(key)
            if known is not None:
                _INSPECTED.move_to_end(key)
                return copy.deepcopy(known)
    import h5py

    with h5py.File(path, "r") as handle:
        document = {"data_type": "anndata", **_inspect_group(handle)}
    if key is not None:
        with _INSPECTED_LOCK:
            _INSPECTED[key] = copy.deepcopy(document)
            while len(_INSPECTED) > _INSPECTED_LIMIT:
                _INSPECTED.popitem(last=False)
    return document


def source_layers(spec) -> list[str]:
    """The extra expression matrices a project's source file carries.

    Recorded at import (DataSpec.layers), so this is only reached for a project
    imported before that was recorded -- but it has to be reached, because the
    one control that can fix a project reading the wrong matrix would otherwise
    be the one control it never offers.

    Cheaper than a full inspection on purpose: a zarr group listing, or a backed
    h5ad open, so nothing materializes a second matrix just to learn its name.
    Best-effort -- an unreadable file means no picker, which is what every
    surface here did before there was one.
    """
    # `is_resolved`, not just `spec`: a source whose table nobody has chosen
    # cannot be read, and asking anyway opens the store on every requirements
    # fetch to learn nothing -- the `except` below would swallow it, which is
    # worse than not asking, because a large store is slow to open.
    if spec is None or is_flat_table(spec.type) or not spec.is_resolved:
        return []
    if spec.layers:
        return list(spec.layers)
    try:
        if spec.type == "spatialdata":
            from .spatialdata_adapter import list_table_layers

            return list_table_layers(spec.src, spec.table)
        import anndata as ad

        adata = ad.read_h5ad(spec.src, backed="r")
        try:
            return [str(name) for name in adata.layers.keys() if name]
        finally:
            if adata.isbacked:
                adata.file.close()
    except Exception:
        return []


def source_obsm(spec) -> list[dict]:
    """The obsm arrays a project's source file carries, with their shapes.

    The coordinate question's counterpart to `source_layers`, and reached for
    the same reason: a project imported before obsm was recorded would
    otherwise be offered no candidates at all, and that is precisely the
    project whose coordinate source was picked by a name heuristic nobody was
    shown.

    Best-effort in the same way -- an unreadable file means no obsm choices,
    which is what every surface offered before this existed.
    """
    # Same guard as `source_layers`, for the same reason.
    if spec is None or is_flat_table(spec.type) or not spec.is_resolved:
        return []
    if spec.obsm:
        return [dict(entry) for entry in spec.obsm]
    try:
        if spec.type == "spatialdata":
            from .spatialdata_adapter import open_table_group

            # The group, not the table read whole: shapes are metadata, and
            # reading the table would load its matrix to label a dropdown.
            group = open_table_group(spec.src, spec.table)
            return _describe_obsm_mapping(_child(group, "obsm")) or probed_obsm(group)
        import anndata as ad

        adata = ad.read_h5ad(spec.src, backed="r")
        try:
            return describe_obsm(adata)
        finally:
            if adata.isbacked:
                adata.file.close()
    except Exception:
        return []


def coordinate_inputs(src, data_type="anndata", table=None) -> dict:
    """`{obsm_keys, obs_columns}` -- the names `propose_coordinates` reads, and
    nothing else.

    No values: the full inspection counts every obs column's distinct values,
    which on a 5M-cell table is seconds paid for the one question (which
    image?) a caller that already answered it does not ask. An inspection
    already remembered for this file version is used as it stands.
    """
    from .anndata_adapter import _is_zarr_source, open_anndata_zarr

    if data_type == "spatialdata":
        from .spatialdata_adapter import open_table_group

        return _names_of(open_table_group(src, table))
    if _is_zarr_source(src):
        return _names_of(open_anndata_zarr(src))
    key = _file_key(src)
    if key is not None:
        with _INSPECTED_LOCK:
            known = _INSPECTED.get(key)
        if known is not None:
            return {"obsm_keys": list(known.get("obsm_keys") or []),
                    "obs_columns": [{"name": c.get("name")}
                                    for c in known.get("obs_columns") or []]}
    import h5py

    with h5py.File(src, "r") as handle:
        return _names_of(handle)


def _names_of(group) -> dict:
    obsm = _describe_obsm_mapping(_child(group, "obsm")) or probed_obsm(group)
    return {"obsm_keys": [entry["name"] for entry in obsm],
            "obs_columns": [{"name": str(name)} for name in _LazyObs(group).columns]}


def inspect_spatialdata_table(store, table) -> dict:
    """Same inspection, for one table inside a SpatialData (.zarr) store.

    Reads only the named table (see spatialdata_adapter.read_spatialdata_table
    for why the whole store is deliberately not opened) -- and now only the
    parts of it this document describes. It used to materialize the table,
    excused by the user having picked a single one; that excuse does not
    survive a store whose chosen table is a 1536-dimensional embedding.
    """
    from .spatialdata_adapter import open_table_group

    group = open_table_group(store, table)
    return {
        "data_type": "spatialdata",
        "store": str(store),
        "table": str(table),
        "region_key": _region_key(group),
        **_inspect_group(group),
    }


def _region_key(group) -> str | None:
    """The obs column a SpatialData table names the element it annotates by (`uns/spatialdata_attrs`), or
    None. Its value is an element's name ("cells"), not an image's (`classify_from_inspection`)."""
    try:
        attrs = group["uns"]["spatialdata_attrs"]
        key = attrs["region_key"][()]
    except Exception:  # noqa: BLE001 -- a table without the attrs has no region key
        return None
    key = key.decode() if isinstance(key, bytes) else key
    return str(key) if key else None
