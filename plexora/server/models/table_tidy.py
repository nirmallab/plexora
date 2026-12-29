"""A cell table from another tool, copied into the project the way Plexora reads one.

QuPath, HALO, inForm, CellProfiler and the rest each write a cell table their
own way: marker names wrapped in what was measured (`Cell: CD8 mean`), positions
in microns or as a box's edges, an id that is text or missing, and often every
image of a study in one file. `spatialbridge.tables` knows those headers, for
Plexora and SCIMAP Pro alike. This module is what an import does with it:

- `prepare` writes this project's own copy: only its image's rows, markers
  under their plain names, positions in the image's pixels, a `CellID` and an
  `imageid`. The file the user handed over is never written.
- `match_mask` gives the cells the mask's own labels, when the table has none
  that agree: each cell is looked up in the mask at its position. A table with
  the labels and no positions gets those instead, from the labels' middles. It
  runs whenever a project comes to have both, whichever was attached first.

What was done is recorded in `DataSpec.derived["tidy"]`, in plain fields.

**A table that needs none of this is left alone**: a header no tool's rules
match, holding one image, is read exactly as it was before.

**When the mask cannot say.** Cells that do not sit one to a label (another
segmentation's mask, a table of another image) are never forced onto it: fewer
than `MIN_ON_LABEL` of them on a label of their own changes nothing, and the
cells keep the tool's numbers or the file's order.
"""

from __future__ import annotations

import logging
import math
import os
import re
from dataclasses import replace
from pathlib import Path

import numpy as np

from plexora import _work

_log = logging.getLogger(__name__)

#: The share of the cells that must each sit on a mask label of its own.
MIN_ON_LABEL = 0.8
#: How far ahead of the next scale one must be, when the table does not say
#: which unit its positions are in: any scale lands many cells on some label.
MARGIN = 0.1
#: More values than this in a column is a column about cells, not images.
_MOST_IMAGES = 5000
#: Cells tried per scale, and the side of the squares the mask is read in.
_SAMPLE = 400
_BLOCK = 2048
#: Pixels around a cell's middle that still count as on it: a ring-shaped or
#: concave cell's middle can fall just outside its own label.
_REACH = 2


# -- reading ---------------------------------------------------------------------


#: Channel names sent to a data node with a table; a panel has fewer.
_MOST_CHANNELS = 200


def layout_of(path, data_type, *, measure=None, columns=None):
    """`spatialbridge.tables`' reading of the table at `path`, or None.

    `columns` is `inspect_flat_table`'s, when the caller has it already."""
    from spatialbridge.tables import recognize

    from plexora.server.models.adapters import inspection, read_flat_table
    from plexora.server.models.adapters.classify import is_numeric_dtype

    if columns is None:
        columns = inspection.inspect_flat_table(path, data_type)["columns"]
    names = [c["name"] for c in columns]
    sample = None
    if any(name.strip().lower() == "analysis inputs" for name in names):
        rows = read_flat_table(path, data_type, n_rows=1)
        sample = rows.row(0, named=True) if rows.height else None
    return recognize(names, measure=measure, sample=sample,
                     numeric=[c["name"] for c in columns if is_numeric_dtype(c["dtype"])])


def images_in(path, data_type, *, fewest=2):
    """`{"column", "values"}` when the table at `path` holds several images'
    cells, else None: the tool's own image column, or the one a header no tool
    wrote names by the usual words. A column numbering the microscope's fields
    inside one image is not it. `fewest`: 1 to be told the one image a table
    names, which is what says whose cells they are in a folder of images."""
    from plexora.api.records import flat_images
    from plexora.server.models.adapters import inspection

    try:
        document = inspection.inspect_flat_table(path, data_type)
        layout = layout_of(path, data_type, columns=document["columns"])
        column = layout.image_id if layout is not None else document["roles"].get("image_id")
        if not column or (layout is not None and column == layout.fov):
            return None
        values = [str(v) for v in flat_images(str(path), column)]
    except Exception:  # noqa: BLE001 -- an unreadable table says so where it is read
        return None
    if not fewest <= len(values) <= _MOST_IMAGES:
        return None
    # Bare numbers under a header no tool wrote (the cores of one TMA slide):
    # a number in the image's own name is no evidence it is that one.
    weak = layout is None and all(v.strip().isdigit() for v in values)
    return {"column": column, "values": values, **({"weak": True} if weak else {})}


def _rows(path, data_type, subset):
    """The table's rows, or those of one image."""
    from plexora.server.models.adapters.flat_table import read_flat_rows, read_flat_table

    column, value = (subset or {}).get("column"), (subset or {}).get("value")
    if not column:
        # On the website the page reads a picked table (polars there cannot).
        from plexora.server.providers.browser import page_table

        frame = page_table(path, data_type)
        return read_flat_table(path, data_type) if frame is None else frame
    frame = read_flat_rows(path, data_type, column, value)
    if not frame.height:
        raise ValueError(f"No row of {Path(path).name} has {column} = {value}.")
    return frame


# -- the project's copy --------------------------------------------------------------


def prepare(source, folder, data_type, *, image=None, pixel_size=None, subset=None, measure=None, keep=None,
            columns=None, channels=None):
    """Write the project's tidy copy of the table at `source` into `folder`.

    Args:
        source: The table as handed over.
        folder: The project's own folder.
        data_type: `csv` or `parquet`.
        image: What the project's image is called.
        pixel_size: Its microns per pixel, when known.
        subset: `{"column", "value"}`: the rows that are this image's.
        measure: `(part, statistic)`, one of `Layout.measures`.
        keep: The copy the project reads now, which is never written over.
        channels: A function giving the image's channel names, asked only for
            a table whose tool numbers its channels (Imaris).

    Returns:
        dict | None: `{path, data_type, derived, roles, markers}`, or None
        when the table is read as it is.
    """
    made = _tidied(source, data_type, image=image, pixel_size=pixel_size, subset=subset, measure=measure,
                   columns=columns, channels=channels)
    if made is None:
        return None
    frame, record, roles, markers = made
    target = _place(Path(folder), Path(source), (subset or {}).get("value"), keep)
    write(frame, target)
    return {"path": target, "data_type": "parquet", "derived": {"tidy": record}, "roles": roles, "markers": markers}


def _tidied(source, data_type, *, image=None, pixel_size=None, subset=None, measure=None, columns=None,
            channels=None):
    """`(frame, record, roles, markers)` for `prepare` and `read_here`, or None
    when the table is read as it is."""
    from spatialbridge.tables import tidy

    layout = layout_of(source, data_type, measure=measure, columns=columns)
    called_id = layout is None and _cells_are_in_id(source, data_type)
    if layout is None and not called_id and not (subset or {}).get("column"):
        return None
    frame = _rows(source, data_type, subset)
    if layout is None:
        record, roles, markers = {}, None, None
        if called_id:
            frame = frame.rename({"id": "CellID"})
            record["cell_id"] = {"from": "id"}
    else:
        # The rows are this image's already: its own name, not the file's path to it.
        names = _channel_names(channels) if layout.tool == "imaris" else None
        frame, record = tidy(frame, layout, image=image, pixel_size=pixel_size, channels=names)
        record["measures"] = [list(one) for one in layout.measures]
        if measure:
            record["chose"] = list(measure)
        present = set(frame.columns)
        roles = {"cell_id": "CellID", "image_id": "imageid" if "imageid" in present else None,
                 "x": "X_centroid" if "X_centroid" in present else None,
                 "y": "Y_centroid" if "Y_centroid" in present else None,
                 "celltype": layout.celltype if layout.celltype in present else None}
        # As `tidy` named them: Imaris' numbered channels have the image's names now.
        renamed = {column: name for name, column in record["markers"].items()}
        markers = [renamed.get(m.column, m.name) for m in layout.markers] or None
    if (subset or {}).get("column"):
        record["rows"] = {"column": subset["column"], "value": str(subset["value"])}
    return frame, record, roles, markers


def _channel_names(channels) -> list:
    try:
        return list((channels() if callable(channels) else channels) or ())
    except Exception:  # noqa: BLE001 -- the markers then keep the tool's numbers
        return []


def _cells_are_in_id(source, data_type) -> bool:
    """Whether the cells' numbers are in a column called `id`, a name Plexora
    gives its own row numbers: the copy calls it CellID. An index written out
    with the table (0, 1, 2 ...) numbers rows, not cells."""
    from spatialbridge.tables import cell_id_column

    from plexora.server.models.adapters import inspection, read_flat_table

    head = read_flat_table(source, data_type, n_rows=200)
    if "id" not in head.columns or "CellID" in head.columns:
        return False
    if inspection.inspect_flat_table(source, data_type)["roles"].get("cell_id"):
        return False
    values = head["id"].to_list()
    return values != list(range(len(values))) and cell_id_column(["id"], {"id": values}) == "id"


def as_tidied(inspection, tidied) -> dict:
    """`inspect_flat_table`'s answer for the copy, with the columns `prepare`
    already knows the meaning of said rather than guessed again."""
    if tidied["roles"] is None:
        return inspection
    out = dict(inspection)
    out["roles"] = {**inspection["roles"], **{r: c for r, c in tidied["roles"].items() if c}}
    if tidied["markers"]:
        names = [c["name"] for c in inspection["columns"]]
        markers = set(tidied["markers"])
        out["markers"] = [n for n in names if n in markers]
        out["metadata"] = [n for n in names if n not in markers]
    return out


def _place(folder, source, value, keep):
    stem = source.name.split(".")[0] if source.name.count(".") == 1 else source.stem
    if value is not None:
        stem = f"{stem}_{value}"
    stem = re.sub(r"[^\w+-]+", "_", stem).strip("_")[:120] or "cells"
    folder.mkdir(parents=True, exist_ok=True)
    target, i = folder / f"{stem}.parquet", 2
    while target.exists() and (_same(target, keep) or _same(target, source)):
        target, i = folder / f"{stem}-{i}.parquet", i + 1
    return target


def _same(a, b) -> bool:
    try:
        return bool(b) and Path(a).samefile(b)
    except (OSError, ValueError):
        return False


def write(frame, target) -> None:
    """`frame` at `target`, whole or not at all."""
    from plexora._transient_locks import past_transient_locks

    partial = target.with_name(f".{target.name}.{os.getpid()}.part")
    try:
        frame.write_parquet(partial)
        past_transient_locks(lambda: os.replace(partial, target))
    finally:
        partial.unlink(missing_ok=True)


# -- the mask's labels ---------------------------------------------------------------


def labels_at(plane, x, y, *, reach=_REACH):
    """The mask label under each position: an int64 array, 0 where there is none.

    `plane` is anything read as `plane[rows, cols]` with a `shape`. Read a
    square at a time and only where there are cells, a few squares at once, so
    memory is a few squares whatever the mask's size.
    """
    height, width = (int(size) for size in plane.shape[-2:])
    x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    out = np.zeros(x.shape[0], dtype=np.int64)
    inside = np.isfinite(x) & np.isfinite(y) & (x >= 0) & (y >= 0) & (x < width) & (y < height)
    rows = np.flatnonzero(inside)
    if not rows.size:
        return out
    col, row = x[rows].astype(np.int64), y[rows].astype(np.int64)
    square = (row // _BLOCK) * (width // _BLOCK + 1) + col // _BLOCK
    order = np.argsort(square, kind="stable")
    cuts = np.flatnonzero(np.diff(square[order])) + 1

    def look(chosen):
        r, c = row[chosen], col[chosen]
        top, left = max(0, int(r.min()) - reach), max(0, int(c.min()) - reach)
        block = np.asarray(plane[slice(top, min(height, int(r.max()) + reach + 1)),
                                 slice(left, min(width, int(c.max()) + reach + 1))])
        r, c = r - top, c - left
        found = block[r, c].astype(np.int64)
        missing = np.flatnonzero(found == 0)
        for dr, dc in _ring(reach):
            if not missing.size:
                break
            rr, cc = r[missing] + dr, c[missing] + dc
            ok = (rr >= 0) & (cc >= 0) & (rr < block.shape[0]) & (cc < block.shape[1])
            found[missing[ok]] = block[rr[ok], cc[ok]]
            missing = missing[found[missing] == 0]
        out[rows[chosen]] = found

    groups = np.split(order, cuts)
    if len(groups) > 1:
        with _work.executor(max_workers=min(4, len(groups))) as pool:
            list(pool.map(look, groups))
    else:
        look(groups[0])
    return out


def _ring(reach):
    """Offsets around a pixel, the nearest first."""
    offsets = [(dr, dc) for dr in range(-reach, reach + 1) for dc in range(-reach, reach + 1) if dr or dc]
    return sorted(offsets, key=lambda o: (o[0] ** 2 + o[1] ** 2, o))


def own_labels(labels) -> np.ndarray:
    """Which cells are the first on their label: two cells never share one."""
    labels = np.asarray(labels)
    first = np.zeros(labels.shape[0], dtype=bool)
    first[np.unique(labels, return_index=True)[1]] = True
    return first & (labels > 0)


def ids_from(labels) -> np.ndarray:
    """A cell id for every row: its label, and past the mask's last label for
    the cells that have none of their own."""
    own = own_labels(labels)
    ids = np.where(own, labels, 0).astype(np.int64)
    rest = np.flatnonzero(~own)
    ids[rest] = int(labels.max(initial=0)) + 1 + np.arange(rest.size)
    return ids


class _Served:
    """A mask read through its provider (a data node, a pyramid), as a plane."""

    def __init__(self, read_region, height, width):
        self._read, self.shape = read_region, (height, width)

    def __getitem__(self, index):
        rows, cols = index
        return np.asarray(self._read(0, (cols.start, rows.start, cols.stop, rows.stop)))


def _open_mask(project):
    """`(plane, closer)` for the project's label mask at the image's size, or
    `(None, ...)` when it has none this can read: outlines drawn as lines,
    polygons, a stack, or a mask of another size."""
    nothing = (None, lambda: None)
    if project.image.depth > 1:
        return nothing
    if project.resource("segmentation") is not None:
        # On a data node: read over the wire, a square at a time.
        from plexora.server.providers import resolve_providers

        served = resolve_providers(project).segmentation
        if served is None or not (project.image.height and project.image.width):
            return nothing
        return _Served(served.read_region, int(project.image.height), int(project.image.width)), lambda: None
    path = project.segmentation.source or project.segmentation.derived
    size = (int(project.image.height or 0), int(project.image.width or 0))
    return (open_plane(path, size if all(size) else None) if path else None) or nothing


def open_plane(path, size=None):
    """`(plane, closer)` for the label mask at `path`, or None when it is not
    one flat plane of labels (of `size`, when that is given)."""
    from plexora.server.utils import segmentation_pyramid as pyramid

    if pyramid.is_polygon_source(path) or (not pyramid._is_remote(path) and not Path(path).exists()):
        return None
    plane = None if pyramid._is_remote(path) else pyramid._memmap_plane(path)
    closer = lambda: None  # noqa: E731
    if plane is None:
        plane, closer = pyramid._open_level_zero(path)
    shape = tuple(int(n) for n in plane.shape)
    if len(shape) != 2 or (size and shape != tuple(size)) or not np.issubdtype(plane.dtype, np.integer):
        closer()
        return None
    return plane, closer


def match_mask(name) -> dict | None:
    """Give project `name`'s cells their mask's labels, when they need them.

    Looks only at a table of this project's own (`derived["tidy"]`) or one with
    no cell id at all; everything else is the user's answer and stays. Returns
    the record it wrote (`{"mask", "cells", "on_label", ...}`), or None when
    nothing was changed.
    """
    from plexora.server.models.project import Project

    project = Project.find(name)
    try:
        return _match(name, project) if project is not None else None
    except Exception:  # noqa: BLE001 -- the import is good without it; the cells keep their numbers
        _log.warning("The cells of %s could not be looked up in its mask", name, exc_info=True)
        return None


def _wants_ids(spec) -> bool:
    from plexora.server.models.adapters import is_flat_table

    if spec is None or not is_flat_table(spec.type) or spec.unresolved or not (spec.roles.x and spec.roles.y):
        return False
    record = (spec.derived or {}).get("tidy")
    if record and record.get("tool"):
        return spec.roles.cell_id in (None, "CellID")
    return spec.roles.cell_id is None and not spec.row_number_ids


def _wants_positions(spec) -> bool:
    """A table that numbers its cells as the mask does and does not say where they are."""
    from plexora.server.models.adapters import is_flat_table

    if spec is None or not is_flat_table(spec.type) or spec.unresolved or spec.roles.x or spec.roles.y:
        return False
    record = (spec.derived or {}).get("tidy") or {}
    return bool(spec.roles.cell_id) and not (record.get("cell_id") or {}).get("numbered")


def _match(name, project):
    from plexora import paths
    from plexora.server.models.project import Project
    from plexora.server.utils.pixel_scale import pixel_size

    spec = project.dataset
    if not (_wants_ids(spec) or _wants_positions(spec)) or project.resource("table") is not None:
        return None
    plane, close = _open_mask(project)
    if plane is None:
        return None
    try:
        frame = _rows(spec.src, spec.type, None)
        found = _seen_in(plane, frame, spec, _mask_name(project), (pixel_size(project) or {}).get("value"))
    finally:
        close()
    if found is None:
        return None
    changed, record, roles = found
    target = _place(paths.project_state_dir(name), Path(spec.src), None, spec.src)
    write(changed, target)
    added = [c for c in changed.columns if c not in frame.columns]

    def apply(current):
        held = current.dataset
        if held is None or held.src != spec.src:
            return current  # another table was attached meanwhile
        columns = held.columns
        return current.patch(dataset=replace(
            held, src=str(target), type="parquet",
            roles=replace(held.roles, **roles),
            columns=replace(columns, metadata=(*columns.metadata, *(c for c in added if c not in (
                *columns.markers, *columns.metadata)))),
            derived={**held.derived, "tidy": record}))

    now = Project.mutate(name, apply)
    before = Path(spec.src)
    if ((spec.derived or {}).get("tidy") and now.dataset is not None and now.dataset.src == str(target)
            and before.parent == target.parent):
        # The first copy, which nothing names any more.
        try:
            before.unlink(missing_ok=True)
        except OSError:
            pass  # open elsewhere (Windows): it stays until the project goes
    return record.get("placed") or record.get("cell_id")


def _seen_in(plane, frame, spec, mask, stated):
    """`(frame, record, new roles)` with what the mask `plane` says of the
    cells of `frame`, or None when nothing is to change."""
    record = (spec.derived or {}).get("tidy")
    return (_placed(frame, spec.roles, record, plane, mask) if _wants_positions(spec)
            else _relabelled(frame, spec.roles, record, plane, mask, stated))


def _placed(frame, roles, record, plane, mask):
    """The cells at the middle of their labels."""
    import polars as pl

    ids = frame[roles.cell_id].cast(pl.Float64, strict=False).fill_null(-1).to_numpy().astype(np.int64)
    middles = label_middles(plane)
    if middles is None or not ids.size:
        return None
    known = (ids > 0) & (ids < middles.shape[1])
    x, y = np.full((2, ids.size), np.nan)
    x[known], y[known] = middles[:, ids[known]]
    if np.isfinite(x).mean() < MIN_ON_LABEL or {"X_centroid", "Y_centroid"} & set(frame.columns):
        return None
    record = {**(record or {}), "placed": {"mask": mask, "cells": int(ids.size), "on_label": int(np.isfinite(x).sum())},
              "unit": "px"}
    return (frame.with_columns(pl.Series("X_centroid", x, nan_to_null=True), pl.Series("Y_centroid", y, nan_to_null=True)),
            record, {"x": "X_centroid", "y": "Y_centroid"})


#: Labels past this are ids of another kind than a count of cells.
_MOST_LABELS = 50_000_000


def label_middles(plane):
    """`(x, y)` of the middle of every label of `plane`, by label (NaN for one
    it does not hold), or None when its labels run past `_MOST_LABELS`. Read
    a band of squares at a time; what is held is three numbers a label."""
    height, width = (int(size) for size in plane.shape[-2:])
    sums = np.zeros((3, 1), dtype=np.float64)

    def square(corner):
        top, left = corner
        block = np.asarray(plane[slice(top, min(height, top + _BLOCK)), slice(left, min(width, left + _BLOCK))])
        rows, cols = np.nonzero(block)
        if not rows.size:
            return None
        labels = block[rows, cols].astype(np.int64)
        low = int(labels.min())
        if int(labels.max()) > _MOST_LABELS:
            return False
        labels -= low
        return low, np.stack([np.bincount(labels), np.bincount(labels, cols + left), np.bincount(labels, rows + top)])

    corners = [(top, left) for top in range(0, height, _BLOCK) for left in range(0, width, _BLOCK)]
    with _work.executor(max_workers=min(4, len(corners) or 1)) as pool:
        for start in range(0, len(corners), 16):
            for found in pool.map(square, corners[start:start + 16]):
                if found is False:
                    return None
                if found is None:
                    continue
                low, part = found
                if low + part.shape[1] > sums.shape[1]:
                    sums = np.pad(sums, ((0, 0), (0, low + part.shape[1] - sums.shape[1])))
                sums[:, low:low + part.shape[1]] += part
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(sums[0] > 0, sums[1:] / sums[0], np.nan)


def _relabelled(frame, roles, record, plane, mask, stated):
    """The cells of `frame` under the labels `plane` has where they are."""
    import polars as pl

    record = dict(record or {})
    x, y = (frame[c].cast(pl.Float64, strict=False).fill_null(float("nan")).to_numpy() for c in (roles.x, roles.y))
    scale = _scale(plane, x, y, stated, record.get("unit"))
    if scale is None:
        return None
    ids, found = None, {"mask": mask, "from": "table"}
    own = frame["CellID"].to_numpy() if roles.cell_id == "CellID" else None
    if own is None or not _agrees(plane, x * scale, y * scale, own):
        labels = labels_at(plane, x * scale, y * scale)
        on = int(own_labels(labels).sum())
        if on < MIN_ON_LABEL * max(1, len(labels)):
            return None
        ids = ids_from(labels)
        found = {"mask": mask, "from": "mask", "cells": int(len(labels)), "on_label": on}
    elif scale == 1.0:
        return None
    changes = []
    if ids is not None:
        before = (record.get("cell_id") or {}).get("from")
        if before and before not in frame.columns:
            # The tool's own number, which the first copy took as the cell id.
            changes.append(pl.col("CellID").alias(before if before != "CellID" else "CellID_in_file"))
        changes.append(pl.Series("CellID", ids))
        record["cell_id"] = found
    if scale != 1.0:
        changes += [(pl.col(c).cast(pl.Float64) * scale).alias(c) for c in (roles.x, roles.y)]
        record["unit"] = "px"
        record["scale_from_mask"] = scale
    return frame.with_columns(changes), record, {"cell_id": "CellID"} if ids is not None else {}


def _mask_name(project) -> str:
    return re.split(r"[\\/]", str(project.segmentation.source or project.segmentation.derived))[-1]


def _sampled(x, y):
    rows = np.flatnonzero(np.isfinite(x) & np.isfinite(y))
    if rows.size > _SAMPLE:
        # A patch of neighbours rather than cells from everywhere: one square
        # of the mask answers for them, and neighbours are what a wrong scale
        # piles onto each other.
        middle = rows[rows.size // 2]
        near = np.argsort((x[rows] - x[middle]) ** 2 + (y[rows] - y[middle]) ** 2, kind="stable")
        rows = rows[near[:_SAMPLE]]
    return rows


def _agrees(plane, x, y, ids) -> bool:
    """Whether the table's own ids are the labels under its cells."""
    rows = _sampled(x, y)
    if not rows.size:
        return False
    return float(np.mean(labels_at(plane, x[rows], y[rows]) == ids[rows])) >= MIN_ON_LABEL


def _scale(plane, x, y, stated, unit):
    """What to multiply the positions by to sit on the mask: 1.0 when they
    already do, None when nothing tried puts the cells on labels.

    `stated` is the image's microns per pixel. Only a table that does not say
    it is in pixels is tried at other scales."""
    from plexora.server.models.table_correction import _xy_candidates

    rows = _sampled(x, y)
    if not rows.size:
        return None

    def share(factor):
        return float(own_labels(labels_at(plane, x[rows] * factor, y[rows] * factor)).mean())

    height, width = (int(n) for n in plane.shape[-2:])
    here = share(1.0)
    if unit == "px":
        return 1.0 if here >= MIN_ON_LABEL else None
    tried = {1.0: here}
    for factor, _said in _xy_candidates(x, y, width, height, stated):
        if factor != 1.0 and math.isfinite(factor):
            tried[float(factor)] = share(factor)
    ranked = sorted(tried.items(), key=lambda item: (-item[1], item[0] != 1.0))
    best, score = ranked[0]
    if score < MIN_ON_LABEL or (len(ranked) > 1 and score - ranked[1][1] < MARGIN and best != 1.0):
        return None
    return best


# -- on a data node ------------------------------------------------------------------


def asked_of_node(project, *, subset=None, measure=None, mask=None) -> dict:
    """What a project sends with its read spec for a table a data node holds
    (`derived["tidy"]["read"]`): enough for the node to make the same copy
    there, on its own disk (`read_here`). `mask` is the id the project's mask
    has on that node, when it is there too."""
    from plexora.server.utils.pixel_scale import pixel_size

    column, value = (subset or {}).get("column"), (subset or {}).get("value")
    asked = {"image": project.name, "pixel_size": (pixel_size(project) or {}).get("value"), "mask": mask,
             "measure": list(measure) if measure else None,
             "channels": list(project.image.channel_names if project.image else ())[:_MOST_CHANNELS] or None,
             "rows": {"column": str(column), "value": str(value or "")} if column else None}
    return {key: value for key, value in asked.items() if value is not None}


def asks(spec) -> dict | None:
    return ((getattr(spec, "derived", None) or {}).get("tidy") or {}).get("read")


def read_here(spec, source, folder, open_mask=None, mask_stamp=None):
    """On a data node: `(the spec to load, what was done)` for a table whose
    spec asks to be read tidily.

    The copy is kept in `folder` under a name made of the file as it is now
    and of what was asked, so opening the project again reads it, and a
    changed file is copied anew. `open_mask(id)` returns `(plane, closer,
    name)` or None, and `mask_stamp` says which version of that mask it is.

    What was done is None for a spec that asks nothing; otherwise `{"copy",
    "roles", "markers", "record"}`, with `copy` False for a table read as it is.
    """
    import hashlib
    import json

    from plexora.server.models.adapters import detect_data_type, inspection, is_flat_table

    asked = asks(spec)
    data_type = detect_data_type(source)
    if asked is None or not is_flat_table(data_type):
        return spec, None
    source, folder = Path(source), Path(folder)
    stat = source.stat()
    said = json.dumps([asked, mask_stamp, bool(spec.row_number_ids)], sort_keys=True, default=str)
    file = hashlib.sha1(str(source).encode()).hexdigest()[:8]
    stamp = f"{file}-{stat.st_size:x}-{stat.st_mtime_ns:x}"
    stem = re.sub(r"[^\w+-]+", "_", source.name.split(".")[0])[:60] or "cells"
    target = folder / f"{stem}-{stamp}-{hashlib.sha1(said.encode()).hexdigest()[:10]}.parquet"
    note = target.with_suffix(".json")
    try:
        done = json.loads(note.read_text())
        if done.get("copy") and not target.exists():
            done = None
    except (OSError, ValueError):
        done = None
    if done is None:
        done = _made_here(spec, source, data_type, asked, target, open_mask)
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob(f"*-{file}-*"):
            # Copies of the file as it was before it changed.
            if f"-{stamp}-" not in old.name:
                old.unlink(missing_ok=True)
        note.write_text(json.dumps(done))
    roles = type(spec.roles).from_dict({**done["roles"], **spec.roles.to_dict()})
    if not done["copy"]:
        return replace(spec, src=str(source), type=data_type, roles=roles), done
    spec = replace(spec, src=str(target), type="parquet", roles=roles)
    if not spec.columns.markers:
        found = done["markers"]
        if not found:
            found = inspection.inspect_flat_table(target, "parquet")["markers"]
        spec = replace(spec, columns=replace(spec.columns, markers=tuple(found)))
    return spec, done


def _made_here(spec, source, data_type, asked, target, open_mask) -> dict:
    from plexora.server.models.adapters import inspection
    from plexora.server.models.adapters.flat_table import read_flat_table

    made = _tidied(source, data_type, image=asked.get("image"), pixel_size=asked.get("pixel_size"),
                   subset=asked.get("rows"), measure=asked.get("measure"), channels=asked.get("channels"))
    guessed = inspection.inspect_flat_table(source, data_type)["roles"] if made is None or made[2] is None else {}
    frame, record, roles, markers = made if made is not None else (None, {}, None, None)
    named = {role: column for role, column in {**guessed, **(roles or {})}.items() if column}
    opened = open_mask(asked["mask"]) if asked.get("mask") and open_mask is not None else None
    if opened is not None:
        plane, close, name = opened
        try:
            seen = replace(spec, src=str(source), type="parquet", unresolved=False, derived={"tidy": record},
                           roles=type(spec.roles).from_dict(named))
            if _wants_ids(seen) or _wants_positions(seen):
                found = _seen_in(plane, frame if frame is not None else read_flat_table(source, data_type),
                                 seen, name, asked.get("pixel_size"))
                if found is not None:
                    frame, record, more = found
                    named.update(more)
        except Exception:  # noqa: BLE001 -- the table is good without it; the cells keep their numbers
            _log.warning("The cells of %s could not be looked up in the mask", source.name, exc_info=True)
        finally:
            close()
    if frame is None:
        return {"copy": False, "record": {}, "roles": named, "markers": None}
    target.parent.mkdir(parents=True, exist_ok=True)
    write(frame, target)
    return {"copy": True, "record": record, "roles": named, "markers": markers}


# -- names ---------------------------------------------------------------------------


def column_now(spec, column):
    """The column of the project's copy that `column` of the user's file became,
    so an answer given in the file's own names still finds it."""
    record = ((getattr(spec, "derived", None) or {}).get("tidy")) or {}
    if not column or not record.get("tool"):
        return column
    known = {raw: name for name, raw in (record.get("markers") or {}).items()}
    for axis, name in (("x", "X_centroid"), ("y", "Y_centroid")):
        source = (record.get(axis) or {}).get("from") or ()
        if len(source) == 1:
            known[source[0]] = name
    taken = (record.get("cell_id") or {}).get("from")
    if taken and taken not in ("mask", "table"):
        known[taken] = "CellID"
    if (record.get("image_id") or {}).get("from"):
        known.setdefault(record["image_id"]["from"], "imageid")
    return known.get(column, column)
