"""What a path dropped on the start page is, before anything is made of it.

The start page (no project open) identifies a path first and shows it: one
cell table, a folder of tables (one dataset, a project per table), or
something else -- an image, a vendor run -- which the page hands to the main
importer. Read-only: nothing here writes, registers or copies.

Every count is cheap: a delimited file's rows are its line breaks (none past
`COUNT_LIMIT`), a Parquet's come from its footer, an `.h5ad`'s from the shape
h5py reports, and an image column is read from a bounded sample.
"""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path

from plexora.plugins.scimap.server.adapter import RunError
from plexora.server.models.adapters.flat_table import readable
from plexora.server.models.import_proposal import _read_with_another

#: The suffixes a cell table is read from (a `.zarr` folder besides).
TABLE_SUFFIXES = {".csv": "csv", ".tsv": "tsv", ".txt": "txt", ".parquet": "parquet",
                  ".pq": "parquet", ".h5ad": "h5ad"}

#: Past this size a delimited file's cells are not counted (None).
COUNT_LIMIT = 300 * 1024 * 1024

#: Rows read to find the images an image column holds.
SAMPLE_ROWS = 50_000

#: Image ids listed at most.
IMAGES_SHOWN = 50

#: Names of a folder's other entries given as examples.
EXAMPLES_SHOWN = 3


def _local(path) -> Path:
    if not isinstance(path, str) or not path.strip().strip("'\"").strip():
        raise RunError("invalid_input", "Choose a file or a folder.")
    text = path.strip().strip("'\"").strip()
    from plexora.server.providers.base import is_addressed

    if is_addressed(text):
        raise RunError("invalid_input", "Only a file or folder on this computer can be added here. "
                                        "Use More ways to import for remote data.")
    return Path(os.path.expanduser(text)).absolute()


def _format(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix == ".zarr" and path.is_dir():
        return "zarr"
    return TABLE_SUFFIXES.get(suffix) if path.is_file() else None


def inspect(path) -> dict:
    """`{path, kind, name, tables, other, importable, plan}` for one path
    (see the route `POST /api/tables/inspect`)."""
    resolved = _local(path)
    out = {"path": str(resolved), "kind": "missing", "name": resolved.stem or resolved.name,
           "tables": [], "other": {"count": 0, "examples": []}, "importable": False,
           "plan": {"makes": "none", "count": 0, "warnings": []}}
    if not resolved.exists():
        return out
    fmt = _format(resolved)
    if fmt:
        out["kind"] = "table"
        out["tables"] = [describe(resolved, fmt)]
    elif resolved.is_dir():
        out["kind"] = "folder"
        out["name"] = resolved.name
        tables, other = _folder(resolved)
        out["tables"] = tables
        out["other"] = {"count": len(other), "examples": other[:EXAMPLES_SHOWN]}
    else:
        out["kind"] = "other"
    good = [t for t in out["tables"] if not t["error"]]
    warnings = out["plan"]["warnings"]
    # A table of several images is no warning: the page offers one project
    # per image (`image_column`, `image_count`), which `/api/tables` makes.
    # A table that cannot be used says why on its own row, so not again here.
    for table in good:
        if table.get("cut_off"):
            warnings.append(f"{Path(table['path']).name}: {table['cut_off']}")
    # The same file twice (a copy beside the original): its cells would be counted twice.
    for table, first in _same_content(good):
        table["duplicate_of"] = [Path(first["path"]).name]
        warnings.append(f"{Path(table['path']).name} holds the same cells as {Path(first['path']).name}; "
                        "it is left out so they are not counted twice.")
    # A notebook's working file made from tables listed beside it holds their cells again: left out by
    # default (`duplicate_of`), with a line saying why (owner, 2026-12-05).
    names = {Path(t["path"]).name for t in good}
    for table in good:
        made = [n for n in made_from(table["path"]) if n in names and n != Path(table["path"]).name]
        if made:
            table["duplicate_of"] = made
            shown = ", ".join(made[:2]) + (f" and {len(made) - 2} more" if len(made) > 2 else "")
            warnings.append(f"{Path(table['path']).name} was made by Plexora from {shown}; it is left out so "
                            "their cells are not added twice.")
    good = [t for t in good if not t.get("duplicate_of")] or good
    if len(good) > 1:
        warnings.extend(_column_differences(good))
    for table in out["tables"]:
        table.pop("_names", None)
    out["plan"]["count"] = len(good)
    out["plan"]["makes"] = ("dataset" if len(good) > 1 else "project") if good else "none"
    if out["kind"] == "other" or (out["kind"] == "folder" and not out["tables"]):
        out["importable"] = _importable(resolved)
    return out


def _folder(folder: Path):
    """The folder's tables one level deep (sorted by name), and the names of
    everything else in it. A `.txt` with no delimited header is a readme, not
    a table."""
    tables, other = [], []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
    except OSError as exc:
        raise RunError("invalid_input", f"{folder.name} could not be read: {exc.strerror or exc}") from exc
    within = _read_with_another(folder)
    for entry in entries:
        if entry.name.startswith(".") or entry.name in within:
            continue
        fmt = _format(entry)
        if fmt == "txt" and not _delimited_header(entry):
            fmt = None
        found = describe(entry, fmt) if fmt else None
        if found is not None and not _is_sheet(found):
            tables.append(found)
        else:
            other.append(entry.name)
    return tables, other


#: More rows than this is no list of samples.
_SHEET_ROWS = 5_000


def _is_sheet(entry: dict) -> bool:
    """Whether a table lists samples rather than cells: a short one whose
    header names no position, no cell and no tool, beside the cell tables."""
    from plexora.server.models.adapters.classify import guess_roles

    if entry["format"] not in ("csv", "tsv", "txt", "parquet") or entry["error"] or entry.get("tool"):
        return False
    if not entry.get("_names") or entry["cells"] is None or entry["cells"] > _SHEET_ROWS:
        return False
    roles = guess_roles(entry["_names"])
    return not (roles.get("cell_id") or roles.get("x") or roles.get("y") or "id" in entry["_names"])


def describe(path: Path, fmt: str) -> dict:
    """One table's row: its size, cells, columns and image column. A table
    that cannot be read says why in `error` and is never fatal."""
    entry = {"path": str(path), "name": path.stem, "format": fmt,
             "size": 0, "cells": None, "columns": None,
             "image_column": None, "images": [], "image_count": 0, "error": None,
             # Another tool's export (`_known`): which tool, and how many markers.
             "tool": None, "markers": None}
    try:
        entry["size"] = path.stat().st_size if path.is_file() else 0
        if fmt in ("csv", "tsv", "txt"):
            _delimited(path, fmt, entry)
        elif fmt == "parquet":
            _parquet(path, entry)
        elif fmt == "h5ad":
            _h5ad(path, entry)
        else:
            _zarr(path, entry)
    except Exception as exc:  # noqa: BLE001 -- an unreadable table is reported, not raised
        said = str(exc)
        if fmt in ("h5ad", "parquet") and re.search(r"truncated|signature not found|bad object header|magic bytes|"
                                                    r"footer", said, re.I):
            entry["error"] = f"{path.name} is damaged or only partly copied. Copy or download it again."
        else:
            entry["error"] = (str(exc).splitlines()[0][:200] if str(exc) else
                              f"{path.name} could not be read.")
    return entry


# -- delimited text -----------------------------------------------------------


def _delimited_header(path: Path):
    """`(columns, delimiter)` from the first line, or None when it has no two
    columns under one delimiter (core's `_looks_like_a_table` rule)."""
    try:
        with open(path, "rb") as handle:
            line = handle.readline(1 << 20)
    except OSError:
        return None
    text = line.decode("utf-8-sig", errors="ignore").rstrip("\r\n")
    delimiter = "\t" if path.suffix.lower() == ".tsv" else max((",", "\t", ";"), key=text.count)
    if text.count(delimiter) < 1:
        return None
    return next(csv.reader([text], delimiter=delimiter), []), delimiter


def _delimited(path: Path, fmt: str, entry: dict) -> None:
    path = readable(path)
    header = _delimited_header(path)
    if header is None:
        raise ValueError(f"{path.name} has no delimited header; it does not look like a table.")
    columns, delimiter = header
    entry["columns"] = len(columns)
    entry["_names"] = list(columns)
    if entry["size"] <= COUNT_LIMIT:
        entry["cells"] = _rows(path)
        if entry["cells"] == 0:
            raise ValueError(f"{path.name} has column names but no cells.")
        cut = _cut_off(path, delimiter, len(columns))
        if cut:
            entry["cut_off"] = cut
    column = _known(path, "csv", entry) or _image_column(columns)
    if column:
        entry["image_column"] = column
        if entry["size"] <= COUNT_LIMIT and _whole_column(path, column, entry):
            return
        try:
            import polars as pl

            frame = pl.read_csv(path, columns=[column], n_rows=SAMPLE_ROWS, separator=delimiter,
                                infer_schema_length=0, encoding="utf8-lossy")
            entry["images"] = _distinct(frame.get_column(column).to_list())
            entry["image_count"] = len(entry["images"])
        except Exception:  # noqa: BLE001 -- the column is named, its values unread
            entry["images"] = []


def _known(path: Path, data_type: str, entry: dict) -> str | None:
    """Fill in what is known of a table another tool wrote: `tool`, its
    markers by the names they will have, and (returned) its image column."""
    from plexora.server.models import table_tidy

    try:
        layout = table_tidy.layout_of(path, data_type)
    except Exception:  # noqa: BLE001 -- an ordinary table as far as anyone can tell
        return None
    if layout is None:
        return None
    entry["tool"] = layout.label or None
    entry["markers"] = len(layout.markers)
    entry["_names"] = [m.name for m in layout.markers] or entry["_names"]
    return layout.image_id


def _whole_column(path: Path, column: str, entry: dict) -> bool:
    """Every image the column names (core's `flat_images`, one column of the
    whole file): a table sorted by image holds its second image past any
    sample. False when it cannot be read; the sample answers then."""
    try:
        from plexora.api.records import flat_images

        found = flat_images(str(path), column)
    except Exception:  # noqa: BLE001
        return False
    entry["image_count"] = len(found) if len(found) > 1 else 0
    entry["images"] = [str(v) for v in found[:IMAGES_SHOWN]] if len(found) > 1 else []
    return True


def _cut_off(path: Path, delimiter: str, n_columns: int) -> str | None:
    """Whether the file's last row stops short (a copy or an export that did
    not finish): fewer fields than the header and no line break after it."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - (1 << 16)))
            tail = handle.read()
    except OSError:
        return None
    if not tail or tail.endswith(b"\n"):
        return None
    last = tail.rsplit(b"\n", 1)[-1].decode("utf-8", errors="ignore")
    fields = next(csv.reader([last], delimiter=delimiter), [])
    if len(fields) >= n_columns:
        return None
    return (f"its last row has {len(fields)} of {n_columns} values; the file looks cut off "
            "(an export or a copy that did not finish).")


#: Bytes read from each end of a file to tell two files with the same size apart.
_SAME_BYTES = 1 << 20


def _same_content(tables) -> list:
    """`[(table, first table with the same bytes)]`: files of one size whose
    first and last megabyte, and whole content when small, are the same."""
    import hashlib

    def digest(path):
        h = hashlib.sha1()
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            if size <= 4 * _SAME_BYTES:
                h.update(handle.read())
            else:
                h.update(handle.read(_SAME_BYTES))
                handle.seek(size - _SAME_BYTES)
                h.update(handle.read(_SAME_BYTES))
        return size, h.hexdigest()

    seen, out = {}, []
    by_size = {}
    for table in tables:
        if Path(table["path"]).is_file():
            by_size.setdefault(table.get("size"), []).append(table)
    for group in by_size.values():
        if len(group) < 2:
            continue
        for table in group:
            try:
                key = digest(table["path"])
            except OSError:
                continue
            if key in seen:
                out.append((table, seen[key]))
            else:
                seen[key] = table
    return out


def _rows(path: Path) -> int:
    breaks, last = 0, b""
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1 << 22)
            if not block:
                break
            breaks += block.count(b"\n")
            last = block[-1:]
    # The header is a line and not a row; a last row with no line break after
    # it is a row all the same.
    return max(breaks - 1 + (0 if last in (b"\n", b"") else 1), 0)


# -- parquet, AnnData ---------------------------------------------------------


def _parquet(path: Path, entry: dict) -> None:
    import pyarrow.parquet as pq

    handle = pq.ParquetFile(str(path))
    entry["cells"] = int(handle.metadata.num_rows)
    names = list(handle.schema_arrow.names)
    entry["columns"] = len(names)
    entry["_names"] = names
    column = _known(path, "parquet", entry) or _image_column(names)
    if column:
        entry["image_column"] = column
        _whole_column(path, column, entry)


def _h5ad(path: Path, entry: dict) -> None:
    import h5py

    with h5py.File(path, "r") as handle:
        rows, columns = _anndata_shape(handle)
    entry["cells"], entry["columns"] = rows, columns
    _anndata_images(path, entry)


def _anndata_shape(handle):
    from plexora.server.models.adapters.anndata_adapter import _child, _matrix_shape

    matrix = _child(handle, "X")
    if matrix is not None:
        return tuple(int(v) for v in _matrix_shape(matrix))
    return None, None


def _zarr(path: Path, entry: dict) -> None:
    from plexora.server.models.adapters import detect_data_type

    kind = detect_data_type(str(path))
    if kind == "anndata":
        entry["cells"], entry["columns"] = _zarr_shape(path / "X")
        _anndata_images(path, entry)
    elif kind == "spatialdata":
        # The table the notebook reads (context.anndata_path): "table", else the store's first one.
        tables = path / "tables"
        names = sorted(p.name for p in tables.iterdir() if p.is_dir()) if tables.is_dir() else []
        name = "table" if "table" in names else (names[0] if names else None)
        if name:
            entry["cells"], entry["columns"] = _zarr_shape(tables / name / "X")
            _anndata_images(tables / name, entry)


def _zarr_shape(array: Path):
    """An AnnData zarr's X shape from its metadata file, when it says so
    (dense: `.zarray`/`zarr.json` shape; sparse: the group's `shape`)."""
    for name, read in ((".zarray", lambda d: d.get("shape")),
                       (".zattrs", lambda d: d.get("shape")),
                       ("zarr.json", lambda d: d.get("shape") or (d.get("attributes") or {}).get("shape"))):
        try:
            shape = read(json.loads((array / name).read_text()))
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(shape, list) and len(shape) == 2:
            return int(shape[0]), int(shape[1])
    return None, None


def _anndata_images(path: Path, entry: dict) -> None:
    """The obs column that splits an AnnData into images (core's own reading,
    cached per file version)."""
    try:
        from plexora.server.models.import_proposal import _image_column as anndata_images

        found = anndata_images(path)
    except Exception:  # noqa: BLE001
        found = None
    if found:
        entry["image_column"] = found["column"]
        entry["images"] = [str(v) for v in found["values"][:IMAGES_SHOWN]]
        entry["image_count"] = len(found["values"])


# -- shared ---------------------------------------------------------------------


def made_from(path) -> list:
    """The file names a table Plexora prepared says it was made from (its
    `uns["plexora_analysis"]` record's `sources`), read from the record alone;
    [] for any other file."""
    path = Path(path)
    if path.suffix.lower() != ".h5ad" or not path.is_file():
        return []
    try:
        import h5py

        with h5py.File(path, "r") as handle:
            uns = handle.get("uns")
            node = uns.get("plexora_analysis") if uns is not None else None
            if node is None or not hasattr(node, "shape"):
                return []
            value = node[()]
        text = value.decode() if isinstance(value, bytes) else str(value)
        record = json.loads(text)
    except Exception:  # noqa: BLE001 -- no record to read: not one of ours
        return []
    return [Path(str(s.get("file") or "")).name for s in record.get("sources") or ()
            if isinstance(s, dict) and s.get("file")]



#: Column names given as examples in a warning.
NAMES_SHOWN = 4


def _column_differences(tables) -> list:
    """What a join of these tables would lose, said before anything is made.
    The notebook joins a dataset's tables on the markers every table has
    (working.prepare, `join="inner"`); names written differently ("CD3" /
    "cd3") are matched when the data is prepared, and the same marker under
    another name is suggested there (panel.py). Only flat tables are compared
    (their header is read already); an AnnData's features are not."""
    from plexora.plugins.scimap.server import panel

    named = [t for t in tables if t.get("_names")]
    if len(named) < 2:
        return []
    joined = panel.plan({t["path"]: list(t["_names"]) for t in named})
    out = []

    def some(names):
        names = list(names)
        return ", ".join(names[:NAMES_SHOWN]) + (f" and {len(names) - NAMES_SHOWN} more" if len(names) > NAMES_SHOWN else "")

    if joined["matched"]:
        shown = lambda n: f"“{n}”" if n != n.strip() else n  # noqa: E731 -- a space is seen only in quotes
        pairs = [f"{shown(m['names'][0])} → {m['to']}" for m in joined["matched"]]
        out.append(f"{len(pairs)} {'spelling' if len(pairs) == 1 else 'spellings'} matched ({some(pairs)}).")
    left = joined["left_out"]
    if left:
        suggested = {n for s in joined["suggest"] for n in [s["to"], *s["names"]]}
        rest = [n for n in left if n not in suggested]
        if joined["suggest"]:
            pairs = [" / ".join([*s["names"], s["to"]]) for s in joined["suggest"]]
            out.append(f"{len(pairs)} possible {'synonym' if len(pairs) == 1 else 'synonyms'} to confirm in Prepare "
                       f"({some(pairs)}).")
        if rest:
            n_common = len(joined["common"])
            every = "both" if len(named) == 2 else f"all {len(named)}"
            out.append(f"{len(rest)} {'column' if len(rest) == 1 else 'columns'} not in every table, left out "
                       f"({some(rest)}). {n_common} in {every}.")
    return out


def _image_column(columns) -> str | None:
    """The image-id column core guesses from the names alone (`imageid`, ...)."""
    from plexora.server.models.adapters.classify import guess_roles

    return guess_roles(columns).get("image_id")


def _distinct(values) -> list:
    out, seen = [], set()
    for value in values:
        if value is None or value == "":
            continue
        text = str(value)
        if text not in seen:
            seen.add(text)
            out.append(text)
            if len(out) >= IMAGES_SHOWN:
                break
    return out if len(out) > 1 else []


def _importable(path: Path) -> bool:
    """Whether core's import inspection would make a sample of it (an image,
    a vendor run, SpatialData, OME-Zarr): the page then hands it over."""
    try:
        from plexora.server.models import import_proposal

        proposal = import_proposal.inspect_paths([str(path)])
        return bool(proposal.importable)
    except Exception:  # noqa: BLE001 -- not importable as far as anyone can tell
        return False
