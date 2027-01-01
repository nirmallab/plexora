"""The working file: the one AnnData every step of a notebook reads and writes.

Prepare makes it, once, in the results folder the user chose (the table's own
folder by default):

* a **CSV or Parquet** project is read with SCIMAP Pro's own reader,
  `io.readIntensityTable`, given the project's column roles -- so the cell
  ids, coordinates and markers are the ones Plexora already knows -- and
  written as `<results>/<project>.h5ad`;
* an **AnnData** project is used in place when the results folder is its own
  folder and it already has an image column; otherwise it is copied into the
  results folder with one added (`imageid` = the project's name);
* a **dataset** reads each member the same way and joins them on their shared
  markers (`imageid` = each project's name, so every spatial graph stays inside
  one image), as `<results>/<dataset>.h5ad`.

What Prepare decided is written into the file (`uns["plexora_analysis"]`) as well as
into the notebook, so the file explains itself to anyone who opens it in
Jupyter, and an exported script can rely on the same columns.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from plexora.plugins.scimap.server import context as ctx, markernames
from plexora.plugins.scimap.server.adapter import RunError

IMAGE_COLUMN = "imageid"
X_COLUMN = "X_centroid"
Y_COLUMN = "Y_centroid"

_meta_cache: dict = {}
_meta_lock = threading.Lock()

# One lock per working file. HDF5 will not open a file for writing while this
# process holds a read handle on it (nor the reverse), so a run holds the lock
# for as long as it may write, and every reader outside the runner thread takes
# it too. The status poll never waits: during a write it answers from its cache.
_file_locks: dict = {}
_file_locks_guard = threading.Lock()


def _file_lock(path) -> threading.RLock:
    key = os.path.realpath(str(path))
    with _file_locks_guard:
        lock = _file_locks.get(key)
        if lock is None:
            lock = _file_locks[key] = threading.RLock()
        return lock


#: How many `writing` blocks hold each file (by real path): a lock held only by a reader is worth a short wait.
_writers: dict = {}
#: When the write that holds each file began (monotonic), and the reads going on beside a long one (`read_turn`).
_writing_since: dict = {}
_beside: dict = {}
_beside_done = threading.Condition()
#: A write this young is waited for by a page's read (a label, the sample details: a second or two); beside a longer
#: one the read goes on. And how long a write waits for the reads that began beside the one before it.
SHORT_WRITE, READS_END = 5.0, 30.0


def being_written(path) -> bool:
    with _file_locks_guard:
        return bool(_writers.get(os.path.realpath(str(path))))


_graph_cache: dict = {}


def graph_check(path, key="connectivities") -> dict | None:
    """`{rows, cols, isolated}` of a neighbor graph in the working file
    (`obsp[key]`): its shape, and how many cells have no neighbor. Read from
    the sparse index alone, cached on the file's modification time. None when
    it cannot be read now (missing, or a step is writing the file)."""
    import h5py
    import numpy as np

    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return None
    hit = _graph_cache.get((str(path), key))
    if hit and hit[0] == stamp:
        return hit[1]
    lock = read_lock(path)
    if lock is None:
        return None
    try:
        with h5py.File(path, "r") as f:
            node = f.get(f"obsp/{key}")
            if node is None:
                return None
            if isinstance(node, h5py.Dataset):
                rows, cols = (int(v) for v in node.shape)
                dense = node[()]
                degree = (dense != 0).sum(axis=1) - (np.diag(dense) != 0 if rows == cols else 0)
            else:
                rows, cols = (int(v) for v in node.attrs["shape"])
                indptr = np.asarray(node["indptr"][()])
                kind = str(node.attrs.get("encoding-type", "csr_matrix"))
                if kind.startswith("csc"):
                    degree = np.bincount(np.asarray(node["indices"][()]), minlength=rows)
                else:
                    degree = np.diff(indptr)
        found = {"rows": rows, "cols": cols, "isolated": int((np.asarray(degree) <= 0).sum())}
    except (OSError, KeyError, ValueError):
        return None
    finally:
        lock.release()
    _graph_cache[(str(path), key)] = (stamp, found)
    return found


def read_lock(path, wait=15.0):
    """The file's lock for a short read, or None when a step is writing the file (or a reader keeps it past
    `wait` seconds): the caller then answers from its last reading. A read never waits on a write, which can
    take minutes, but does wait on another read, so a poll made while the runner reads the file (its summary
    right after a step, say) is not answered with nothing."""
    lock = _file_lock(path)
    if lock.acquire(blocking=False):
        return lock
    if being_written(path) or not lock.acquire(timeout=wait):
        return None
    return lock


class reading:
    """`with reading(path):` around a read of the working file on the runner thread after its step has finished
    (the summary and figures): the step's cell already shows done, so a label typed then must wait for this read
    rather than open the file for writing beside it ("file is already open", QA-STATE-05). Not counted as a
    writer, so the label and the status poll know a short wait will do."""

    def __init__(self, path):
        self._lock = _file_lock(path) if path else None

    def __enter__(self):
        if self._lock is not None:
            self._lock.acquire()
        return self

    def __exit__(self, *exc):
        if self._lock is not None:
            self._lock.release()
        return False


@contextlib.contextmanager
def read_turn(path):
    """Around a page's read of the working file, so that no step starts writing beside it (HDF5 refuses the write:
    "file is already open for read-only"). A write that began under `SHORT_WRITE` seconds ago is waited for; beside a
    longer one the read goes on, and the next write waits for it."""
    lock = read_lock(path)
    key = None
    if lock is None:
        # A write is going on. HDF5 lets a read open beside a writer, and refuses a writer while a read is open: a read
        # that began beside one write and was still open when the next began made that write fail ("Another program
        # has the data file open", 2027-01-01). So a short write is waited for, and the read then holds the lock; a
        # read beside a long one is counted, and the next write waits for it to close (`writing.__enter__`).
        key = os.path.realpath(str(path))
        with _file_locks_guard:
            since = _writing_since.get(key)
        left = SHORT_WRITE - (time.monotonic() - since) if since is not None else 0.0
        waited = _file_lock(path)
        if left > 0 and waited.acquire(timeout=left):
            lock, key = waited, None
        else:
            with _beside_done:
                _beside[key] = _beside.get(key, 0) + 1
    try:
        yield
    finally:
        if lock is not None:
            lock.release()
        if key is not None:
            with _beside_done:
                left = _beside.get(key, 1) - 1
                if left > 0:
                    _beside[key] = left
                else:
                    _beside.pop(key, None)
                _beside_done.notify_all()


class writing:
    """`with writing(path):` around anything that may write the working file."""

    def __init__(self, path):
        self._path = str(path) if path else None
        self._lock = _file_lock(path) if path else None
        self._key = os.path.realpath(self._path) if self._path else None

    def __enter__(self):
        if self._lock is not None:
            self._lock.acquire()
            with _file_locks_guard:
                _writers[self._key] = _writers.get(self._key, 0) + 1
                first = _writers[self._key] == 1
                if first:
                    _writing_since[self._key] = time.monotonic()
            if first:
                # The reads that began beside the write before this one close first (`read_turn`).
                with _beside_done:
                    _beside_done.wait_for(lambda: not _beside.get(self._key), timeout=READS_END)
        return self

    def __exit__(self, *exc):
        if self._lock is None:
            return False
        with _file_locks_guard:
            left = _writers.get(self._key, 1) - 1
            if left > 0:
                _writers[self._key] = left
            else:
                _writers.pop(self._key, None)
                _writing_since.pop(self._key, None)
        try:
            # Describe the file again before letting go of it: a reader that
            # finds the lock taken keeps the last description, so the first
            # view after a step would otherwise show its columns missing.
            _refresh_described(self._path)
        finally:
            self._lock.release()
        return False


def _refresh_described(path) -> None:
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return
    with _meta_lock:
        keys = [k for k, (was, _) in _meta_cache.items() if k[0] == path and was != stamp]
    for _, image_column in keys:
        try:
            _describe(path, stamp, image_column)
        except Exception:  # noqa: BLE001 -- the next read describes it
            pass


class reading:
    """`with reading(path):` around a read from a request thread. Waits for a
    run's write to finish, up to `timeout` seconds, then raises TimeoutError."""

    def __init__(self, path, timeout=30.0):
        self._lock = _file_lock(path)
        self._timeout = timeout

    def __enter__(self):
        if not self._lock.acquire(timeout=self._timeout):
            raise TimeoutError("A step is writing the working file.")
        return self

    def __exit__(self, *exc):
        self._lock.release()
        return False


def safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name)).strip("._") or "notebook"
    return cleaned[:80]


def check_folder(folder) -> str:
    """The folder as an absolute path, made if missing, refused if unwritable."""
    if not folder or not str(folder).strip():
        raise RunError("invalid_input", "Choose a folder for the results.")
    path = Path(os.path.expanduser(str(folder))).resolve()
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RunError("invalid_input", f"That folder cannot be created: {exc.strerror}.") from exc
    if not os.access(path, os.W_OK):
        raise RunError("invalid_input", "That folder cannot be written to. Choose another.")
    return str(path)


def half_position(roles) -> list:
    """The position role still to set when only one of X and Y is: half a pair is a mistake, neither is a
    table without positions (`no_positions`)."""
    roles = roles or {}
    return [r for r in ("x", "y") if not roles.get(r)] if (roles.get("x") or roles.get("y")) else []


def no_positions(info) -> bool:
    """Whether a table has no cell positions at all: neither X nor Y set, and for AnnData no coordinates of
    its own. It is prepared for expression-only steps; the spatial steps are off (owner, 2026-12-18)."""
    roles = info.get("roles") or {}
    if roles.get("x") or roles.get("y"):
        return False
    return not (info["type"] in ctx.ANNDATA and info.get("coordinates"))


def plan(context: dict, results_dir: str, options=None) -> dict:
    """What Prepare will do, before it does it: one row per project, the file
    it will write, and anything that stops it. `options` are Prepare's own
    (`log`): a log1p choice made for every table settles the mixed case."""
    folder = str(Path(os.path.expanduser(results_dir)).resolve()) if results_dir else ""
    rows, problems = [], []
    for name in context["projects"]:
        info = ctx.table_of(name)
        if not info.get("has_table"):
            problems.append(f"{name} has no cell table.")
            rows.append({"project": name, "ok": False, "why": "No cell table"})
            continue
        if not info.get("supported"):
            problems.append(f"{name}'s table ({info['type']}) cannot be prepared yet.")
            rows.append({"project": name, "ok": False, "why": f"{info['type']} tables are not supported yet"})
            continue
        # No cell ID column is no problem: the reader numbers the cells. Nor are no positions (`no_positions`).
        missing = half_position(info["roles"]) if info["type"] in ctx.TABULAR else []
        if missing:
            problems.append(f"{name} has no column marked as the cell's {' and '.join(m.upper() for m in missing)} "
                            "position.")
        rows.append({"project": name, "ok": not missing, "type": info["type"], "file": info["file"],
                     # A data node holds the table: Prepare fetches it to the results folder first.
                     "source": ({"node": (info.get("fetched") or {}).get("node"), "fetched": bool(info.get("fetched"))}
                                if info.get("on_node") else None),
                     "markers": len(info["markers"]) or None, "marker_names": list(info["markers"]),
                     "roles": info["roles"], "pixel_size": info["pixel_size"],
                     "log_transformed": info["log_transformed"], "values": ctx.values_of(info),
                     "no_positions": no_positions(info),
                     "why": f"No {', '.join(missing)} column" if missing else ""})
    path, mode = target(context, folder, (options or {}).get("file"))
    if mode == "in_place" and ((options or {}).get("rename") or (options or {}).get("leave_out")
                               or markers_left_out(ctx.table_of(context["projects"][0]).get("markers"), options)):
        # Renamed or left-out markers are the notebook's choice, not the file's:
        # the project's own .h5ad is never rewritten for them, so it is copied.
        path, mode = str(Path(folder) / f"{safe_name(context['name'])}.h5ad"), "copy"
    own = (options or {}).get("path")
    if own and path and os.path.realpath(own) != os.path.realpath(path):
        # The notebook's own copy (owner D1): Prepare remakes that file, never
        # the one another notebook works on.
        path, mode = str(own), ("copy" if mode == "in_place" else mode)
    beside = False
    if mode != "in_place":
        path, beside = _never_over(path, options)
    if context["kind"] == "dataset" and (options or {}).get("log") is None:
        # Judged from the values, not the viewer's log1p switch: a table whose
        # values are logged already is read as it is, a raw one is logged, and
        # the two would be joined into one matrix on different scales.
        mixed = mixed_scales([r for r in rows if r.get("ok")])
        if mixed:
            problems.append(mixed)
    return {"rows": rows, "problems": problems, "path": path, "file": Path(path).name if path else "",
            "mode": mode, "results_dir": folder, "exists": bool(path and Path(path).is_file()), "beside": beside}


def _never_over(path, options) -> tuple[str, bool]:
    """`(path, beside)`: where Prepare writes instead of over a file that is not this library's own (`sharing.ours`).
    `beside` when that is another name than the data's: the notebook remakes that file from then on."""
    from plexora.plugins.scimap.server import sharing

    options = options or {}
    if not path or options.get("path"):
        return path, False  # the notebook's own copy, a name only it was given
    held = options.get("beside")
    if held and Path(held).parent == Path(path).parent and (not os.path.exists(held) or sharing.ours(held)):
        return str(held), True
    if os.path.exists(path) and not sharing.ours(path):
        return sharing.free_path(path), True
    return path, False


def _already_logged(values) -> bool:
    """A table whose values are logged (or otherwise transformed: negative
    values) is read as it is; raw and unclear values are logged."""
    return values in ("logged", "scaled")


def mixed_scales(rows) -> str | None:
    """The problem when tables on different scales would be joined: some logged (or transformed: negative
    values) and some raw, flat or AnnData. `rows` carry `values` (`ctx.values_of`), `type` and `file` (or
    `project`). None when they agree, or when a table's values cannot be told (it is not counted)."""
    judged = [r for r in rows if r.get("type") in ctx.TABULAR + ctx.ANNDATA and r.get("values")
              and (r.get("type") in ctx.TABULAR or r["values"] != "unclear")]
    logged = [r for r in judged if _already_logged(r["values"])]
    if not logged or len(logged) == len(judged):
        return None
    names = [str(r.get("file") or r.get("project")) for r in logged]
    shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    raw = len(judged) - len(logged)
    return (f"{shown} {'holds' if len(names) == 1 else 'hold'} logged values, {raw} other "
            f"table{'s' if raw != 1 else ''} raw ones. Turn on log1p to log the raw ones.")


def _on_log_scale(adata, values) -> None:
    """One table of a mixed join, with log1p on: in the layout SCIMAP Pro's reader gives a logged table (X
    and the `log` layer log1p values, `raw` the intensities), whatever it held. Raw values are logged;
    logged ones are kept and their intensities restored by expm1, the exact inverse; values with negatives
    (transformed some other way) are left as they are."""
    import anndata as ad
    import numpy as np
    import scipy.sparse as sparse

    if values == "scaled":
        return
    X = adata.X
    if values == "logged":
        intensities = X.expm1() if sparse.issparse(X) else np.expm1(np.asarray(X))
        logged = X
    else:
        intensities = X
        logged = X.log1p() if sparse.issparse(X) else np.log1p(np.asarray(X, dtype=np.float32))
    adata.raw = ad.AnnData(X=intensities, var=adata.var.copy(), obs=adata.obs[[]].copy())
    adata.X = logged
    adata.layers["log"] = logged.copy()


def non_marker_channels(names, strip=None) -> list:
    """The channels that mark no cell type, as SCIMAP Pro names them:
    `scimappro._channels.suspectChannels` (the list its reader warns with) --
    nuclear stains, A488-style blank and secondary channels,
    autofluorescence, background and isotype controls. Prepare leaves them
    out of the markers unless switched off; they stay in the table.

    Its patterns match whole names, so text the reader will remove from
    every name (`strip`) is removed first. Its duplicates (Ki67_570 beside
    Ki67) are not included: which copy to keep is the scientist's call."""
    try:
        from scimappro._channels import suspectChannels
    except ImportError:  # an older SCIMAP Pro: nothing is suggested
        return []
    names = [str(n) for n in names or ()]
    cut = [n.replace(strip, "") if strip else n for n in names]
    found = set((suspectChannels(cut) or {}).get("background") or ())
    return [n for n, c in zip(names, cut) if c in found]


def needs_copy(path) -> bool:
    """Whether SCIMAP Pro's reader, which reads comma-separated text, needs a
    copy of this delimited table first: another separator or a decimal comma,
    or a column with no name (a pandas index written out), which the working
    file cannot store."""
    from plexora.server.models.adapters.flat_table import _header_line, delimited_options

    try:
        options = delimited_options(path)
        if options.get("separator", ",") != "," or options.get("decimal_comma"):
            return True
        import csv as _csv

        header = next(_csv.reader([_header_line(path)]), [])
    except (OSError, StopIteration):
        return False
    return any(not str(name).strip() for name in header)


def reader_copy(path, numeric=()) -> tuple[str, list]:
    """A comma-separated temporary copy of the table at `path` (any separator,
    decimal comma or Parquet, read as core reads it), and what was changed to
    make it, in words: a blank column name named after its place, and text
    among a number column's values (`numeric`: "N/A", "<LOD") read as missing,
    counted per column. The caller removes the file."""
    import polars as pl

    from plexora.server.models.adapters.flat_table import read_flat_table

    kind = "parquet" if str(path).lower().endswith((".parquet", ".pq")) else "csv"
    frame = read_flat_table(path, kind)
    name = Path(path).name
    notes = []
    blank = {c: f"column_{i + 1}" for i, c in enumerate(frame.columns) if not str(c).strip()}
    if blank:
        frame = frame.rename(blank)
        notes.append(f"{name} has {len(blank)} column{'s' if len(blank) != 1 else ''} with no name "
                     f"(a row number written out, usually): named {', '.join(blank.values())}.")
    empties = {}
    for column in numeric:
        if column not in frame.columns:
            continue
        if frame.schema[column].is_numeric():
            empty = int(frame[column].null_count())
            if empty:
                empties.setdefault(empty, []).append(column)
            continue
        text = frame[column].cast(pl.Utf8).str.strip_chars()
        values = text.cast(pl.Float64, strict=False)
        lost = text.is_not_null() & (text != "") & values.is_null()
        count = int(lost.sum())
        frame = frame.with_columns(values.alias(column))
        if count:
            seen = [str(v) for v in text.filter(lost).unique(maintain_order=True).head(3).to_list()]
            notes.append(f"{column}: {count:,} value{'s are' if count != 1 else ' is'} text, not a number "
                         f"({', '.join(repr(v) for v in seen)}), read as missing.")
    for empty, columns in empties.items():
        # Columns missing the same number of values say it once (a row cut short empties every column alike).
        if len(columns) == 1:
            notes.append(f"{columns[0]}: {empty:,} value{'s are' if empty != 1 else ' is'} empty or 'N/A', "
                         "read as missing.")
        else:
            named = ", ".join(columns[:4]) + (f" and {len(columns) - 4} more" if len(columns) > 4 else "")
            notes.append(f"{named}: {empty:,} value{'s' if empty != 1 else ''} each empty or 'N/A', "
                         "read as missing.")
    handle, tmp = tempfile.mkstemp(suffix=".csv", prefix="scimap-")
    os.close(handle)
    frame.write_csv(tmp)
    return tmp, notes


def drop_dna_default(projects, own=None) -> bool:
    """Whether Preprocess leaves out DNA, AF and background when nobody chose: yes when any project is a
    flat table (its reader's own default) or a table measured from the image, whose every channel is in it; no for
    any other AnnData or SpatialData table, which is read as it is unless the person leaves markers out. `own`: the
    notebook's working file, so a re-Prepare of an .h5ad notebook leaves out what it left out before."""
    tables = [ctx.table_of(name) for name in projects or ()]
    if any(t.get("type") in ctx.TABULAR for t in tables):
        return True
    path = (own or {}).get("path")
    if path and Path(path).exists():
        made = next((c for c in (read_record(path) or {}).get("calls") or [] if c.get("function") == "io.init"), {})
        return bool(non_marker_channels(made.get("markers_left_out") or ()))
    return any(measured_here(t.get("src")) for t in tables)


def measured_here(path) -> bool:
    """Whether a table was measured from an image and its mask by SCIMAP Pro (`im.quantify`, Segment & Quantify):
    every channel of the image is among its markers, the nuclear stain and the backgrounds included."""
    if not str(path or "").endswith(".h5ad"):
        return False
    try:
        import h5py

        with h5py.File(path, "r") as root:
            return "quantification" in root.get("uns", {})
    except OSError:
        return False


def markers_left_out(names, options) -> list:
    """The markers of a table read as it is (AnnData, SpatialData) that Preprocess leaves out: those not
    chosen under Markers, then, with `drop_dna`, SCIMAP Pro's channels that mark no cell type. Never every
    marker: a choice that would leave none leaves none out, as the flat-table reader does."""
    options = options or {}
    names = [str(n) for n in (names if names is not None else ())]
    chosen = [m for m in (options.get("markers") or []) if m in names] or names
    keep = list(chosen)
    if options.get("drop_dna"):
        out = set(non_marker_channels(keep))
        keep = [m for m in keep if m not in out] or keep
    kept = set(keep)
    return [m for m in names if m not in kept]


def _leave_out_markers(sm, adata, names):
    """`names` out of the markers through `pp.dropFeatures` (X and raw together); their values stay in the
    table as obs columns, as a flat table's reader keeps the columns it is not given as markers. A name
    obs already holds keeps obs's own column."""
    import numpy as np

    if not names:
        return adata
    values = adata[:, list(names)].X
    values = values.toarray() if hasattr(values, "toarray") else np.asarray(values)
    for i, name in enumerate(names):
        if name not in adata.obs.columns:
            adata.obs[name] = values[:, i].astype(float)
    out = sm.pp.dropFeatures(adata, dropMarkers=list(names), verbose=False, progress=False)
    return out if out is not None else adata


def nonfinite_counts(path, columns) -> dict:
    """`{"columns": {name: count}, "cells": n}`: the missing or infinite values in a flat table's marker
    columns (QA-R5-09). The reader refuses to log them; this only names them."""
    import polars as pl

    frame = pl.read_csv(path, columns=list(columns), infer_schema_length=10000) if columns else pl.read_csv(path)
    numbers = [c for c, t in zip(frame.columns, frame.dtypes) if t.is_numeric()]
    if not numbers:
        return {"columns": {}, "cells": 0}
    bad = frame.select([(pl.col(c).is_null() | (pl.col(c).cast(pl.Float64).is_nan())
                         | pl.col(c).cast(pl.Float64).is_infinite()).alias(c) for c in numbers])
    counts = {c: int(bad[c].sum()) for c in numbers}
    cells = int(bad.select(pl.any_horizontal(pl.all())).to_series().sum())
    return {"columns": {c: n for c, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n}, "cells": cells}


def nonfinite_offer(path, kwargs, notes=None, original=None) -> RunError:
    """Prepare's refusal of missing or infinite values, with the columns named and one button: leave the
    cells out (Prepare reads the values unlogged, then flags and subsets them through SCIMAP Pro)."""
    try:
        found = nonfinite_counts(path, kwargs.get("markers"))
    except Exception:  # noqa: BLE001 -- the refusal still offers the fix
        found = {"columns": {}, "cells": 0}
    columns, cells = found["columns"], found["cells"]
    named = ", ".join(f"{c} ({n:,})" for c, n in list(columns.items())[:4])
    if len(columns) > 4:
        named += f" and {len(columns) - 4} more"
    head = ("1 cell has missing or infinite values" if cells == 1 else f"{cells:,} cells have missing or infinite values"
            if cells else "Some cells have missing or infinite values")
    label = ("Leave that cell out" if cells == 1 else f"Leave the {cells:,} cells out" if cells
             else "Leave those cells out")
    why = " ".join(n for n in (notes or ()) if "read as missing" in n)
    cut = _cut_off_of(original) if original else None
    if cut:
        why = (f"{Path(original).name}: {cut} " + why).strip()
    return RunError("non_finite_values", head + (f": {named}." if named else ".") +
                    (f" {why}" if why else "") +
                    " They cannot be logged. Leave them out (the values are read as they are and each step logs "
                    "them), or fix the table.",
                    {"columns": columns, "cells": cells, "where": "X"},
                    action={"label": label, "kind": "prepare_params", "params": {"log": False}})


def _cut_off_of(path) -> str | None:
    """`table_inspect._cut_off` of a delimited file: its last row stopping short, in words."""
    try:
        from plexora.plugins.scimap.server import table_inspect

        header, delimiter = table_inspect._delimited_header(Path(path))
        return table_inspect._cut_off(Path(path), delimiter, len(header)) if header else None
    except Exception:  # noqa: BLE001 -- only a better reason; the refusal stands without it
        return None


def log_default(info) -> bool:
    """Whether Prepare logs a flat table's values when nobody chose: yes
    unless they look logged already (`ctx.values_of`). The viewer's
    `log_transformed` switch is not asked: it says the viewer applies log1p
    as it reads, which is the opposite of the values being logged."""
    return not _already_logged(ctx.values_of(info))


def target(context, folder, file=None):
    """`(path, mode)` of the working file for a context and a results folder.

    `file` "copy" never works on the project's own file (the agent API's
    copy/same choice, proposal A11); "same" or None keeps the rule below."""
    if not folder:
        return "", ""
    if context["kind"] == "project":
        info = ctx.table_of(context["projects"][0])
        if info.get("has_table") and info["type"] in ctx.ANNDATA:
            # The project's own AnnData is the working file when the results
            # go beside it: one copy of the data, and the viewer reads the
            # same columns the notebook writes.
            src = Path(info["src"])
            beside = {str(src.parent), str(src.parent / ctx.RESULTS_DIRNAME)}
            # A project that is one image's share of a table (`subset`) is
            # copied: used in place, every step would read the whole table.
            share = bool((info.get("subset") or {}).get("column"))
            if folder in beside and src.suffix == ".h5ad" and os.access(src, os.W_OK) and not share \
                    and file != "copy":
                return str(src), "in_place"
            return str(Path(folder) / f"{safe_name(context['name'])}.h5ad"), "copy"
        return str(Path(folder) / f"{safe_name(context['name'])}.h5ad"), "convert"
    return str(Path(folder) / f"{safe_name(context['name'])}.h5ad"), "concatenate"


# -- doing it -------------------------------------------------------------


def _read_project(sm, info, sample=None, say=None, options=None):
    """One project's table as an in-memory AnnData with `imageid` set."""
    import anndata as ad
    import numpy as np

    say = say or (lambda m: None)
    name = info["project"]
    if info["type"] in ctx.TABULAR:
        src = info["src"]
        cleanup = None
        if info["type"] == "parquet":
            # SCIMAP Pro's reader reads CSV; a Parquet table goes through a
            # temporary CSV, which the provenance names.
            import polars as pl

            say(f"Converting {info['file']} to CSV for the reader")
            handle, tmp = tempfile.mkstemp(suffix=".csv", prefix="scimap-")
            os.close(handle)
            pl.read_parquet(src).write_csv(tmp)
            src, cleanup = tmp, tmp
        notes = []
        if cleanup is None and needs_copy(src):
            # SCIMAP Pro's reader reads commas; a tab, semicolon or decimal-comma table (or one with a blank
            # column name) is written again as one first, as Parquet is.
            say(f"Converting {info['file']} to CSV for the reader")
            src, notes = reader_copy(src)
            cleanup = src
        roles = info["roles"]
        options = options or {}
        log = options.get("log")
        if log is None:
            log = log_default(info)
        values = ctx.values_of(info) if options.get("rescale") else None
        if values and _already_logged(values):
            log = False  # logged already: read as it is, then given the logged layout (`_on_log_scale`)
        # Marker-name cleanup is the reader's own: `removeStringFromName`
        # strips one piece of text from every marker name, `removeDna` drops
        # the nuclear stains. Markers are chosen by their names in the table.
        kwargs = dict(cellId=roles.get("cell_id") or None, xColumn=roles.get("x") or None,
                      yColumn=roles.get("y") or None,
                      customImageid=info.get("image_name") or name, removeDna=bool(options.get("drop_dna")), log=bool(log),
                      verbose=False, progress=False)
        if options.get("strip"):
            kwargs["removeStringFromName"] = str(options["strip"])
        # The cells' spacing, on every position of the table: the reader may
        # read only a sample, and a sample's cells sit further apart.
        spaced = _table_spacing(info)
        markers = [m for m in (options.get("markers") or []) if m in info["markers"]] or info["markers"]
        stains = []
        if options.get("drop_dna"):
            # SCIMAP Pro's own list of channels that are no marker is left out
            # of the markers; they stay in the table as metadata columns.
            out = set(non_marker_channels(markers, options.get("strip")))
            kept = [m for m in markers if m not in out]
            stains = [m for m in markers if m in out] if kept else []
            markers = kept or markers
        if markers:
            kwargs["markers"] = list(markers)
        elif roles.get("x"):
            kwargs["split"] = roles["x"]
        if sample:
            kwargs["randomSample"] = int(sample)
        say(f"Reading {info['file']}")
        copied_clean = False
        try:
            try:
                adata = sm.io.readIntensityTable(src, **kwargs)
            except ValueError:
                if copied_clean:
                    raise
                # The reader refused the table as written (text among a marker's numbers, most often):
                # read once more from a clean copy, text in a number column read as missing and said so.
                numeric = [c for c in [*(kwargs.get("markers") or ()), roles.get("x"), roles.get("y")] if c]
                copied, more = reader_copy(src, numeric=numeric)
                if cleanup:
                    Path(cleanup).unlink(missing_ok=True)
                src, cleanup, copied_clean = copied, copied, True
                notes = [*notes, *more]
                adata = sm.io.readIntensityTable(src, **kwargs)
        except Exception as exc:
            if type(exc).__name__ == "NonFiniteError" and kwargs.get("log"):
                # QA-R5-09: name the columns and the cells, and offer to leave them out (read unlogged, then
                # Prepare's own flag-and-subset) rather than tell the person to call a function.
                raise nonfinite_offer(src, kwargs, notes, original=info.get("src")) from exc
            raise
        finally:
            if cleanup:
                Path(cleanup).unlink(missing_ok=True)
        adata = _keep_subset(sm, adata, info)
        if values and _already_logged(values):
            _on_log_scale(adata, values)
            notes = [*notes, f"{info['file']} holds logged values: kept as they are, not logged again."]
            rescaled = values
        else:
            rescaled = None
        _set_images(adata, info)
        shared = _unique_cells(adata, info, roles.get("cell_id") or "CellID")
        if shared:
            notes = [*notes, shared]
        twice = [str(v) for v in adata.var_names if re.search(r"_duplicated_\d+$", str(v))]
        if twice:
            # The reader keeps a column the table names twice, renamed.
            notes = [*notes, f"{info['file']} names {len(twice)} column{'s' if len(twice) != 1 else ''} twice: "
                             f"the second is read as {', '.join(twice[:4])}{', …' if len(twice) > 4 else ''}."]
        call = {"function": "io.readIntensityTable", "file": info["file"],
                "kwargs": {k: v for k, v in kwargs.items() if k not in ("verbose", "progress")},
                "spacing": _named(spaced, info.get("image_name") or name)}
        if stains:
            call["stains"] = stains
        if rescaled:
            call["on_log_scale"] = rescaled  # the exported script restores the same layout
        if not roles.get("cell_id"):
            notes = [*notes, f"{info['file']} has no cell ID column: its cells are numbered 1 to {adata.n_obs:,}."]
        if notes:
            call["notes"] = notes
        # No cell ID column: the reader numbered the cells in a new CellID column.
        return adata, roles.get("cell_id") or "CellID", call
    if info["type"] in ctx.RUNS:
        return _read_xenium(sm, info, sample=sample, say=say)
    # AnnData: read it, and give it the columns every step expects.
    say(f"Reading {info['file']}")
    adata = sm.io.init(ctx.anndata_path(info), streamData=False, verbose=False)
    if getattr(adata, "is_lazy", False):
        # A zarr table (an AnnData store, a SpatialData table) opens on disk
        # whatever streamData says; SCIMAP Pro's own compute() loads it.
        adata = adata.compute()
    roles = info["roles"]
    adata = _keep_subset(sm, adata, info)
    notes = []
    if not adata.var_names.is_unique:
        # Two features under one name cannot be told apart by any step, and the join refuses them.
        twice = sorted({str(v) for v in adata.var_names[adata.var_names.duplicated()]})
        adata.var_names_make_unique()
        notes.append(f"{info['file']} names {len(twice)} feature{'s' if len(twice) != 1 else ''} twice "
                     f"({', '.join(twice[:4])}{', …' if len(twice) > 4 else ''}): the second of each is "
                     f"numbered (CD3-1).")
    blank = [c for c in adata.obs.columns if not str(c).strip()]
    if blank:
        adata.obs = adata.obs.rename(columns={c: f"column_{i + 1}" for i, c in enumerate(adata.obs.columns)
                                              if not str(c).strip()})
        notes.append(f"{info['file']} has {len(blank)} column{'s' if len(blank) != 1 else ''} with no name: "
                     f"named column_N after its place.")
    if (options or {}).get("rescale"):
        values = ctx.values_of(info)
        if values in ("raw", "logged"):
            _on_log_scale(adata, values)
            notes.append(f"{info['file']}: " + ("logged values kept, not logged again." if values == "logged"
                                                else "raw values logged (log1p), the originals kept in raw."))
    left = markers_left_out(adata.var_names, options)
    if left:
        say(f"Leaving out {len(left)} marker{'s' if len(left) != 1 else ''}")
        adata = _leave_out_markers(sm, adata, left)
    stains = [m for m in left if m in set(non_marker_channels(left))] if (options or {}).get("drop_dna") else []
    _set_images(adata, info)
    shared = _unique_cells(adata, info, roles.get("cell_id") or "CellID")
    if shared:
        notes.append(shared)
    for role, column in (("x", X_COLUMN), ("y", Y_COLUMN)):
        source = roles.get(role)
        if source and source != column and source in adata.obs.columns:
            # The chosen column wins (this is the notebook's copy, not the file).
            adata.obs[column] = adata.obs[source].astype(float)
        elif column in adata.obs.columns:
            continue
        elif "spatial" in adata.obsm:
            adata.obs[column] = np.asarray(adata.obsm["spatial"])[:, 0 if role == "x" else 1]
    spaced = _obs_spacing(adata.obs)
    if sample and adata.n_obs > int(sample):
        adata = sm.pp.subsample(adata, n=int(sample), method="uniform", groupBy=IMAGE_COLUMN,
                                randomState=0, verbose=False, progress=False)
    cell = info.get("obs_id_field") or roles.get("cell_id")
    if not cell:
        # An .h5ad whose project names no cell-id role (S&Q's own output) still holds its CellID, the mask's label:
        # recorded, so the Image overlay keys each cell by it rather than by its place among the rows (2026-12-22).
        cell = next((c for c in ("CellID", "cellid", "cell_id", "Cell ID", "CellId") if c in adata.obs.columns), None)
    call = {"function": "io.init", "file": info["file"], "spacing": _named(spaced, info.get("image_name") or name)}
    if left:
        call["markers_left_out"] = left
    if stains:
        call["stains"] = stains
    if notes:
        call["notes"] = notes
    return adata, cell, call


def common_names(per) -> set:
    """The markers every table read holds: those the join keeps."""
    names = None
    for _, adata, _ in per:
        here = set(map(str, adata.var_names))
        names = here if names is None else names & here
    return names or set()


def constant_markers(adata) -> list:
    """The markers with one value in every cell of a table (zero, most often: a channel that failed or was
    never acquired), judged on the intensities (`raw` when the table has it). Such a marker separates no
    cells; the data card names it and offers to leave it out."""
    import numpy as np
    import scipy.sparse as sparse

    X = adata.raw.X if adata.raw is not None and adata.raw.n_vars == adata.n_vars else adata.X
    if adata.n_obs == 0 or adata.n_vars == 0:
        return []
    if sparse.issparse(X):
        top, low = X.max(axis=0).toarray().ravel(), X.min(axis=0).toarray().ravel()
    else:
        values = np.asarray(X, dtype=np.float64)
        with np.errstate(invalid="ignore"):
            top, low = np.nanmax(values, axis=0), np.nanmin(values, axis=0)
    return [str(n) for n, a, b in zip(adata.var_names, top, low) if np.isfinite(a) and a == b]


def rename_markers(adata, info, options) -> dict:
    """Preprocess's marker renames on one table just read: `options["rename"]`
    is keyed by the table's own names, and a flat table's reader has already
    removed `strip` from them, so each is looked up both ways. Returns
    {name as read: new name} for what was renamed."""
    from plexora.server.models import marker_names

    rename = (options or {}).get("rename") or {}
    if not rename:
        return {}
    strip = (options or {}).get("strip") if info.get("type") in ctx.TABULAR else None
    names = {str(v) for v in adata.var_names}
    applied = {}
    for old, new in rename.items():
        old, new = str(old), str(new).strip()
        key = old if old in names else (old.replace(strip, "") if strip else None)
        if key in names and new and key != new:
            applied[key] = new
    try:
        marker_names.rename_anndata(adata, applied)
    except marker_names.RenameError as exc:
        raise RunError("invalid_input", f"The marker names could not be applied: {exc}") from exc
    return applied


def _read_xenium(sm, info, sample=None, say=None):
    """A Xenium project, read from its run by SCIMAP Pro's readXenium: the
    genes from cell_feature_matrix, positions (µm) and areas from
    cells.parquet. Plexora's own cell id (the mask label the viewer draws) is
    carried beside Xenium's, so a step's result lands on the right cells."""
    say = say or (lambda m: None)
    name = info["project"]
    say(f"Reading the Xenium run {info['file']}")
    kwargs = dict(imageId=name, useSpatialdata=False)
    adata = sm.io.readXenium(info["run"], verbose=False, progress=False, **kwargs)
    role = (info.get("roles") or {}).get("cell_id")
    cell = None
    if role and role != "cell_id":
        try:
            import polars as pl

            ids = pl.read_parquet(info["src"], columns=["cell_id", role]).to_pandas()
            mapping = dict(zip(ids["cell_id"].astype(str), ids[role]))
            values = [mapping.get(str(c)) for c in adata.obs_names]
            if all(v is not None for v in values):
                adata.obs[role] = values
                cell = role
        except Exception:  # noqa: BLE001 -- without the ids, results are not drawn on the image
            cell = None
    adata = _keep_subset(sm, adata, info)
    spaced = _obs_spacing(adata.obs, obsm=adata.obsm)
    if sample and adata.n_obs > int(sample):
        adata = sm.pp.subsample(adata, n=int(sample), method="uniform", groupBy=IMAGE_COLUMN,
                                randomState=0, verbose=False, progress=False)
    return adata, cell, {"function": "io.readXenium", "file": info["file"], "kwargs": kwargs,
                         "spacing": _named(spaced, name)}


# -- the cells' spacing, on every position -------------------------------------


def _named(spaced, project):
    """A one-image spacing (no image column: one group) is named after the project."""
    if not spaced:
        return None
    per = spaced.get("per_image") or {}
    if list(per) == ["0"]:
        spaced = {**spaced, "per_image": {project: per["0"]}}
    return spaced


def _obs_spacing(obs, obsm=None, x=X_COLUMN, y=Y_COLUMN, image=IMAGE_COLUMN):
    """`facts.spacing` of an in-memory table's positions, before any sampling."""
    import numpy as np

    from plexora.plugins.scimap.server import facts

    try:
        if x in obs.columns and y in obs.columns:
            xy = np.column_stack([obs[x].to_numpy(dtype=float), obs[y].to_numpy(dtype=float)])
        elif obsm is not None and "spatial" in obsm:
            xy = np.asarray(obsm["spatial"], dtype=float)[:, :2]
        else:
            return None
        groups = obs[image].astype(str).to_numpy() if image in obs.columns else None
        return facts.spacing(xy, groups)
    except Exception:  # noqa: BLE001 -- positions that cannot be read give no spacing
        return None


def _table_spacing(info):
    """`facts.spacing` of a flat table's every position (two or three columns read, never the markers)."""
    import numpy as np

    from plexora.plugins.scimap.server import facts

    roles = info.get("roles") or {}
    x, y = roles.get("x"), roles.get("y")
    if not x or not y:
        return None
    subset = info.get("subset") or {}
    image = None if subset.get("column") or info.get("single_image") else roles.get("image_id")
    columns = [c for c in dict.fromkeys([x, y, image, subset.get("column")]) if c]
    try:
        import polars as pl

        if info.get("type") == "parquet":
            frame = pl.read_parquet(info["src"], columns=columns)
        else:
            from plexora.server.models.adapters.flat_table import delimited_options

            frame = pl.read_csv(info["src"], columns=columns, **delimited_options(Path(info["src"])))
        if subset.get("column") and subset.get("value") is not None:
            frame = frame.filter(pl.col(subset["column"]).cast(pl.Utf8) == str(subset["value"]))
        xy = np.column_stack([frame[x].cast(pl.Float64, strict=False).to_numpy(),
                              frame[y].cast(pl.Float64, strict=False).to_numpy()])
        groups = frame[image].cast(pl.Utf8).to_numpy() if image else None
        return facts.spacing(xy, groups)
    except Exception:  # noqa: BLE001
        return None


def obs_columns(path, names):
    """The obs columns of an h5ad among `names` (those it has), as a DataFrame in the file's row order (not
    indexed by cell name). Only these columns are read; a layout anndata's element reader cannot take
    apart is read whole."""
    import pandas as pd

    names = [str(c) for c in dict.fromkeys(names) if c]
    repair(path)
    try:
        import h5py
        from anndata.io import read_elem

        with h5py.File(str(path), "r") as f:
            group = f["obs"]
            order = [str(c) for c in group.attrs["column-order"]]
            found = {c: read_elem(group[c]) for c in names if c in order}
        return pd.DataFrame(found, columns=[c for c in names if c in found])
    except Exception:  # noqa: BLE001
        import anndata as ad

        backed = ad.read_h5ad(str(path), backed="r")
        try:
            return backed.obs[[c for c in names if c in backed.obs.columns]]
        finally:
            backed.file.close()


def _file_spacing(path, x, y, image):
    """`facts.spacing` of a file's positions, read from its obs (two or three columns)."""
    try:
        obs = obs_columns(path, (x, y, image))
    except KeyError:
        return None
    spaced = _obs_spacing(obs, x=x or X_COLUMN, y=y or Y_COLUMN, image=image or IMAGE_COLUMN)
    return {**spaced, "measured": "every position in the file"} if spaced else None


def _joined_spacing(calls):
    """One spacing for the working file from each reader call's: every image's, and their median."""
    import numpy as np

    per, cells = {}, 0
    for call in calls:
        spaced = call.get("spacing") or {}
        per.update(spaced.get("per_image") or {})
        cells += int(spaced.get("cells") or 0)
    if not per:
        return None
    return {"median": float(np.median(list(per.values()))), "per_image": per, "cells": cells,
            "measured": "every position, before any sampling"}


def _reader_facts(path) -> dict:
    """What the SCIMAP Pro reader recorded in the file (`catalog.dataset.readerRecord`), as the working record keeps
    it: the coordinates' unit and scale, what each matrix holds, the controls set aside. `{}` when the
    installed SCIMAP Pro cannot say."""
    try:
        import scimappro as sm

        found = sm.catalog.dataset.readerRecord(str(path))
    except Exception:  # noqa: BLE001 -- an older SCIMAP Pro records nothing
        return {}
    return _reader_fields(found)


def _reader_fields(found) -> dict:
    found = found or {}
    out = {}
    if found.get("reader"):
        out["reader"] = found["reader"]
    if found.get("coordinate_unit") in ("um", "px"):
        out["coordinates"] = found["coordinate_unit"]
        out["coordinates_from"] = "reader"
    if found.get("microns_per_unit"):
        out["microns_per_unit"] = float(found["microns_per_unit"])
    if found.get("matrix"):
        out["matrix"] = {str(k): str(v) for k, v in found["matrix"].items()}
    controls = found.get("controls")
    if controls and controls.get("names"):
        out["controls"] = {"n": len(controls["names"]), "names": list(controls["names"])[:500],
                           "where": controls.get("where"), "types": sorted(set(controls.get("types") or ()))}
    return out


_FILE_ENDINGS = (".ome.tiff", ".ome.tif", ".ome.zarr", ".csv.gz", ".tsv.gz", ".txt.gz", ".csv", ".tsv", ".txt",
                 ".parquet", ".h5ad", ".zarr", ".tiff", ".tif", ".qptiff", ".svs", ".ndpi", ".czi")


def _stem(file) -> str:
    """A file's name without its extension: `LSP11321--mccellpose_cell.csv` -> `LSP11321--mccellpose_cell`."""
    name = Path(str(file or "")).name
    for ending in _FILE_ENDINGS:
        if name.lower().endswith(ending):
            return name[: -len(ending)]
    return Path(name).stem


def image_names(infos) -> dict:
    """`{project: image value}` for the projects that are one image with no image column: the image file's
    name without its extension, or the table file's when the project has no image (owner 2026-12-10), not
    the project's name, which Plexora may have made unique ("... 5"). The project's name instead when two files share a name, or the name is another
    project's. A table with an image column, or one image's share of a table, is named as before."""
    from collections import Counter

    stems = {}
    for info in infos:
        roles = info.get("roles") or {}
        if (info.get("subset") or {}).get("column") or roles.get("image_id") or info.get("type") in ctx.RUNS:
            continue
        image = (info.get("image") or {}).get("src") if isinstance(info.get("image"), dict) else None
        stems[info["project"]] = _stem(image or info.get("file"))
    count = Counter(stems.values())
    projects = {i["project"] for i in infos}
    return {p: s if s and count[s] == 1 and (s == p or s not in projects) else p for p, s in stems.items()}


def _set_images(adata, info):
    """`imageid`, which every step groups by and the viewer finds a project's
    cells with: the project's own name when it is one image -- no image
    column, or a project that is one image's share of a table (`subset`) --
    else the image column the person chose. A table's own column that
    happens to be called imageid is kept as `imageid_table`."""
    roles = info.get("roles") or {}
    image = roles.get("image_id")
    obs = adata.obs
    if image and not (info.get("subset") or {}).get("column") and image in obs.columns:
        values = obs[image].astype(str).to_numpy()
    else:
        values = info.get("image_name") or info["project"]
        if IMAGE_COLUMN in obs.columns and image != IMAGE_COLUMN:
            # Only a column the table brought: the reader writes imageid =
            # the project's name itself (customImageid).
            had = obs[IMAGE_COLUMN].astype(str)
            if (had != values).any():
                obs[IMAGE_COLUMN + "_table"] = had
    obs[IMAGE_COLUMN] = values


def _unique_cells(adata, info, cell_column) -> str | None:
    """Every cell its own name, which the join and every step key cells by. A table of several images that
    numbers each image's cells from 1 is named image_ID (the reader named them after the file alone); IDs a
    table gives twice in one image are numbered, and said: the viewer cannot tell those cells apart."""
    import numpy as np
    import pandas as pd

    if adata.obs_names.is_unique:
        return None
    obs = adata.obs
    ids = (obs[cell_column].astype(str).to_numpy() if cell_column in obs.columns
           else np.asarray(adata.obs_names, dtype=str))
    images = obs[IMAGE_COLUMN].astype(str).to_numpy()
    adata.obs_names = pd.Index([f"{i}_{c}" for i, c in zip(images, ids)])
    if adata.obs_names.is_unique:
        return None
    twice = int(adata.obs_names.duplicated(keep=False).sum())
    adata.obs_names_make_unique()
    return (f"{info.get('file') or info['project']}: {twice:,} cells share a cell ID with another cell of the same "
            "image. They are kept and numbered apart here, but the image viewer cannot tell them apart.")


def _keep_subset(sm, adata, info):
    """A project that is part of a table (`subset: {column, value}`) keeps only
    its own cells, dropped by `pp.dropFeatures`."""
    subset = info.get("subset") or {}
    column, value = subset.get("column"), subset.get("value")
    if not column or column not in adata.obs.columns or value is None:
        return adata
    other = adata.obs_names[adata.obs[column].astype(str) != str(value)]
    if not len(other):
        return adata
    out = sm.pp.dropFeatures(adata, dropCells=list(other), verbose=False, progress=False)
    return out if out is not None else adata


_partial = threading.local()


def discard_partial() -> bool:
    """Remove the temporary file a Prepare stopped on this thread left."""
    tmp = getattr(_partial, "path", None)
    _partial.path = None
    if tmp is None:
        return False
    try:
        Path(tmp).unlink(missing_ok=True)
    except OSError:
        return False
    return True


def _text_with_blanks(adata) -> None:
    """Text columns with empty cells as categories, in place: a column of notes or IDs with one blank cannot be
    written to .h5ad as plain text, and stopped the whole table from being prepared."""
    import pandas as pd

    for name in list(adata.obs.columns):
        column = adata.obs[name]
        if isinstance(column.dtype, pd.CategoricalDtype) or pd.api.types.is_numeric_dtype(column) \
                or not column.isna().any():
            continue
        if pd.api.types.is_string_dtype(column) or column.dtype == object:
            adata.obs[name] = pd.Categorical(column.map(str, na_action="ignore").astype(object))


def prepare(context: dict, results_dir: str, *, sample=None, say=None, options=None, settle=None,
            previous=None, pieces_draft=None) -> dict:
    """Make the working file. Runs on the runner thread (it imports SCIMAP Pro
    and its reader is numba-backed). Returns the working record.

    `settle` is called just before the finished temporary file replaces the
    working file: until then a Cancel may stop it anywhere (QA-DATA-09)."""
    from plexora.plugins.scimap.server.adapter import licence_refusal, scimappro

    say = say or (lambda m: None)
    folder = check_folder(results_dir)
    # A table a data node holds is read from a copy here, fetched again only when the node's file changed.
    from plexora.plugins.scimap.server import fetch

    for name in context["projects"]:
        if ctx.table_of(name).get("on_node"):
            fetch.local_copy(name, folder, say)
    planned = plan(context, folder, options)
    if planned["problems"]:
        raise RunError("invalid_input", " ".join(planned["problems"]))
    path, mode, beside = planned["path"], planned["mode"], planned["beside"]
    sm = scimappro()
    from scimappro._license._errors import LicenseError

    infos = [ctx.table_of(name) for name in context["projects"]]
    named = image_names(infos)
    if previous and previous.get("images"):
        # Prepared before: its images keep their names, which its sample details, QC decisions, gates and
        # regions are keyed by. Only a first Prepare names them after their files.
        before = {p: v for v, p in (previous.get("image_projects") or {}).items()}
        named = {p: before.get(p, p) for p in named}
    infos = [{**i, "image_name": named[i["project"]]} if i["project"] in named else i for i in infos]
    started = time.time()
    if mode == "in_place":
        info = infos[0]
        import anndata as ad

        backed = ad.read_h5ad(path, backed="r")
        try:
            obs_columns = list(backed.obs.columns)
        finally:
            backed.file.close()
        image = info["roles"].get("image_id")
        if IMAGE_COLUMN not in obs_columns and not (image and image in obs_columns):
            mode = "copy"
            path, beside = _never_over(str(Path(folder) / f"{safe_name(context['name'])}.h5ad"), options)
        else:
            if settle is not None:
                settle()  # in place: the user's own file, never stopped half-way
            record = _record(context, mode, path, infos, [{"function": "in place", "file": info["file"]}],
                             None, image if IMAGE_COLUMN not in obs_columns else IMAGE_COLUMN, started)
            x, y = info["roles"].get("x"), info["roles"].get("y")
            if x and y and x in obs_columns and y in obs_columns:
                # Read in place: the record points at the chosen columns.
                from plexora.plugins.scimap.server.settings import _unit_of

                record.update(x_column=x, y_column=y, coordinates=_unit_of(x) or _unit_of(y) or "px")
            # The file's own reader record says the unit better than a column's name does.
            record.update(_reader_facts(path))
            record["spacing"] = _file_spacing(path, record.get("x_column"), record.get("y_column"),
                                              record["image_column"])
            metadata = (options or {}).get("metadata")
            if metadata and metadata.get("columns"):
                record.update(_add_metadata(path, metadata, record["image_column"], say))
            record.update(_pieces(path, previous, record, say, metadata, pieces_draft))
            return _placed({**record, **describe(path, refresh=True, image_column=record["image_column"])})
    # Marker names across the tables (panel.py): the person's renames, then the names written differently
    # ("cd3", "Ki-67", "CD8a ") matched, so the join keeps them. A table's chosen markers are its own names.
    matching = None
    if len(infos) > 1:
        from plexora.plugins.scimap.server import panel

        matching = panel.plan({i["project"]: [str(m) for m in i.get("markers") or ()] for i in infos},
                              rename=(options or {}).get("rename"), keep_apart=(options or {}).get("keep_apart"),
                              strip=(options or {}).get("strip"), suggest=False)
    try:
        per = []
        calls = []
        renamed, called = {}, {}
        left_by_you, constant = set(), {}
        each = None
        if sample and len(infos) > 1:
            each = max(1, int(sample) // len(infos))
        # Tables on different scales, log1p on (`mixed_scales`): each one read onto the log scale, never a
        # logged one logged twice.
        rescale = bool((options or {}).get("log")) and len(infos) > 1 and bool(
            mixed_scales([{**i, "values": ctx.values_of(i)} for i in infos]))
        for info in infos:
            table_options = {**(options or {}), "rescale": True} if rescale else options
            if matching is not None:
                own = matching["renames"].get(info["project"], {})
                table_options = {**(table_options or {}), "rename": own}
                chosen = (options or {}).get("markers")
                if chosen:
                    back = {new: old for old, new in own.items()}
                    table_options["markers"] = [back.get(m, m) for m in chosen]
            adata, cell_col, call = _read_project(sm, info, sample=each or sample, say=say,
                                                  options=table_options)
            _text_with_blanks(adata)
            applied = rename_markers(adata, info, table_options)
            renamed.update(applied)
            called[info["project"]] = markernames.recorded(
                info, adata.var_names, applied, (options or {}).get("strip") if info.get("type") in ctx.TABULAR else None)
            # Markers the person left out from the data card (`leave_out`), named as the working file has them.
            out = [m for m in (options or {}).get("leave_out") or () if m in set(map(str, adata.var_names))]
            if out and len(out) < adata.n_vars:
                adata = _leave_out_markers(sm, adata, out)
                left_by_you.update(out)
            for marker in constant_markers(adata):
                constant.setdefault(marker, []).append(info.get("image_name") or info["project"])
            per.append((info, adata, cell_col))
            calls.append(call)
    except LicenseError as exc:
        raise licence_refusal(exc) from exc
    dropped = []
    was_free = not os.path.exists(path)
    # SCIMAP Pro reads a path by its ending: the temporary file ends in .h5ad.
    tmp = Path(path).with_name(Path(path).stem + ".part.h5ad")
    tmp.unlink(missing_ok=True)
    _partial.path = tmp
    if len(per) == 1:
        adata = per[0][1]
        cell_col = per[0][2]
        adata.obs[IMAGE_COLUMN] = adata.obs[IMAGE_COLUMN].astype(str).astype("category")
        say("Writing the working file")
        sm.io.writeH5ad(adata, outputDir=str(tmp), overwrite=True, verbose=False, progress=False)
    else:
        common = set(per[0][1].var_names)
        for _, a, _ in per[1:]:
            common &= set(a.var_names)
        everything = set().union(*[set(a.var_names) for _, a, _ in per])
        dropped = sorted(everything - common)
        cell_cols = {c for _, _, c in per}
        cell_col = cell_cols.pop() if len(cell_cols) == 1 else "CellID"
        parts = []
        for _, a, c in per:
            if c != cell_col and c in a.obs.columns:
                a.obs[cell_col] = a.obs[c]
            a.obs[IMAGE_COLUMN] = a.obs[IMAGE_COLUMN].astype(str).astype("category")
            # SCIMAP Pro 0.1.29's concatenate turns an integer obs column into
            # float64 (booleans too) so a missing value fits, but passes the type where it
            # wants a dtype and fails (_store/_views.py ConcatTable.obsValues).
            # The same conversion, made here, until a release carries the fix
            # (SCIMAP Pro branch fix/concat-int-obs); then this loop can go.
            for column in a.obs.columns:
                if a.obs[column].dtype.kind in "iub":
                    a.obs[column] = a.obs[column].astype("float64")
            parts.append(a)
        # SCIMAP Pro joins and writes the file in one go (on disk, sparse
        # where the matrix is), keyed by project so cell names stay unique.
        say("Joining the projects")
        sm.tl.concatenate(parts, join="inner", imageId=IMAGE_COLUMN,
                          keys=[info["project"] for info, _, _ in per],
                          outputDir=str(tmp), verbose=False, progress=False)
    # The temporary file is a workspace of its own before anything writes into it (sample details, the tissue
    # pieces): it holds the same cells as the working file, so the bridge would otherwise take it for that one and
    # record those writes against it -- and a Prepare stopped before the rename left later steps reading
    # "imageid was changed outside Plexora" on a file nothing had touched (2026-12-11).
    from plexora.plugins.scimap.server import sharing

    sharing.fresh_identity(str(tmp))
    record = _record(context, mode, path, infos, calls, cell_col, IMAGE_COLUMN, started,
                     dropped=dropped, sample=sample)
    if renamed:
        # As applied to the names the reader gave (after any text was removed):
        # the exported script renames with exactly this.
        record["renamed"] = renamed
    if any(called.values()):
        # Which marker is which in the viewer, where the gates are (markernames.py).
        record["marker_names"] = {p: held for p, held in called.items() if held}
    if left_by_you:
        record["markers_left_out"] = sorted(left_by_you)
    # Markers with one value in every cell of a table, and the tables (the data card names them).
    kept = common_names(per)
    constant = {m: tables for m, tables in constant.items() if m in kept}
    if constant:
        record["constant_markers"] = constant
    stains = sorted({m for c in calls for m in c.pop("stains", None) or ()})
    if stains:
        # Set aside as no marker (`drop_dna`): kept as metadata, named on the data card.
        record["stains_left_out"] = stains
    if matching is not None and matching["matched"]:
        # Matched without asking (written differently), shown on the Preprocess step and the data card.
        record["matched"] = matching["matched"]
    notes = [n for c in calls for n in (c.pop("notes", None) or ())]
    if notes:
        # What reading changed to read the tables at all (a separator, a blank name, text among numbers).
        record["read_notes"] = notes
    # Images named after their file: which project each is (images.build reads it).
    linked = {v: p for p, v in named.items() if v != p}
    if linked:
        record["image_projects"] = linked
    if calls and all(c.get("function") == "io.readXenium" for c in calls):
        # readXenium writes centroids in microns.
        record["coordinates"] = "um"
    # The reader's own record, kept in the file by SCIMAP Pro (one unit for a
    # join of runs that agree): the unit, what each matrix holds, the controls.
    record.update(_reader_facts(tmp))
    # The values' type as stored: the exported script casts to it right after
    # reading, or float64 in memory clusters differently (POWER-USER-02).
    record["dtype"] = stored_dtype(tmp)
    record["spacing"] = _joined_spacing(calls)
    for call in calls:
        call.pop("spacing", None)
    reads = [(c, i) for c, i in zip(calls, infos) if c.get("function") == "io.readIntensityTable"]
    if reads and len(reads) == len(calls):
        record["x_logged"] = all(bool(c["kwargs"].get("log")) or ctx.values_of(i) == "logged"
                                 for c, i in reads)
    metadata = (options or {}).get("metadata")
    if metadata and metadata.get("columns"):
        # Rows the sheet keeps under a project's name go to the image Prepare named after its file.
        from plexora.plugins.scimap.server import samples as _samples

        metadata = _samples.rekey(metadata, {p: v for v, p in (record.get("image_projects") or {}).items()})
        record.update(_add_metadata(str(tmp), metadata, IMAGE_COLUMN, say))
    record.update(_pieces(str(tmp), previous, record, say, metadata, pieces_draft, joined=len(infos) > 1))
    if was_free and os.path.exists(path):
        # Another library's Prepare took the name while this one ran.
        path, beside = sharing.free_path(path), True
        record.update(path=path, file=Path(path).name)
    if beside:
        record["beside"] = True
    write_record(str(tmp), record)
    # A file read from another one may carry its spatialbridge workspace id;
    # this one is a new file and gets its own (ARCHITECT-R4-04).
    if settle is not None:
        settle()  # from here on a Cancel waits for the end (the rename is not undone)
    os.replace(tmp, path)
    _partial.path = None
    sharing.fresh_identity(path)
    return _placed({**record, **describe(path, refresh=True)})


def _placed(work) -> dict:
    """The working record, with `positions: false` when the file has no X and Y: prepared for
    expression-only steps, and every tool that reads positions off (`pieces.no_positions`)."""
    from plexora.plugins.scimap.server import pieces

    if not pieces.has_coords(work):
        work["positions"] = False
    return work


def _pieces(path, previous, record, say, metadata=None, draft=None, joined=False) -> dict:
    """The tissue pieces of the file this Prepare made (pieces.py): found with SCIMAP Pro's
    `sp.detectSections` from where the cells sit, so its card can ask what they are before any step measures
    an image, and the answers a working file carried before applied again, so a new Prepare does not lose the
    split. The record's `pieces_found`, and `pieces`, `image_pieces`, `piece_projects` when applied.
    `joined`: the file joins several projects, each image of it a project's own."""
    from plexora.plugins.scimap.server import pieces

    image_column = record.get("image_column") or IMAGE_COLUMN
    found = pieces.detect(path, image_column, record.get("x_column") or X_COLUMN,
                          record.get("y_column") or Y_COLUMN, say=say, joined=joined)
    out = dict(found)
    pieces_before = (previous or {}).get("pieces")
    if not pieces_before and not (previous or {}).get("images") and found["pieces_found"].get("piece"):
        # The first Prepare: the answers given on the setup's Tissue pieces step before the data was made
        # (piecesearly.py), found again in this file under the same names; an image nobody answered takes the
        # preselected one (pieces.DEFAULT), as the step showed it.
        multi = (pieces.found(path, {"pieces": found["pieces_found"]}) or {}).get("multi") or []
        if multi:
            pieces_before = {"answers": pieces.with_default(pieces.clean_answers(draft or {}, multi), multi)}
    if pieces_before:
        carried = {**pieces_before, "piece_projects": (previous or {}).get("piece_projects") or {}}
        out.update(pieces.reapply(path, carried, image_column, found=found["pieces_found"], say=say,
                                  metadata=metadata))
    if out.get("piece_projects"):
        # A split piece's pixel size is its own viewer project's, as set there since (pieceprojects.sizes).
        from plexora.plugins.scimap.server import pieceprojects

        held = record.get("pixel_size") if isinstance(record.get("pixel_size"), dict) else {}
        out["pixel_size"] = {**held, **pieceprojects.sizes(out["piece_projects"].values())}
    return out


def stored_dtype(path) -> str | None:
    """The type the file stores `X` in (`float32`), or None when it cannot
    be read."""
    try:
        import h5py

        with h5py.File(str(path), "r") as f:
            node = f["X"]
            if isinstance(node, h5py.Group):  # sparse: X/data
                node = node["data"]
            return str(node.dtype)
    except Exception:  # noqa: BLE001 -- not an h5ad, or no X
        return None


def _add_metadata(path, metadata, image_column, say):
    """The sample metadata, written by SCIMAP Pro; when the installed release
    cannot, the data is still prepared and the record says why."""
    from plexora.plugins.scimap.server import install, samples

    if not install.supports("metadata"):
        return {"metadata": [], "metadata_note": install.why_not("metadata")}
    say("Adding the sample metadata")
    return {"metadata": samples.write_into(path, metadata, image_column)}


#: Where the record lives in the file. `uns["plexora"]` is the viewer's own
#: (the ROI panel writes regions there, as a mapping); a string under that key
#: made the panel refuse to save. Files written before 0.0.62 keep it there,
#: and are still read (`RECORD_KEYS`).
RECORD_KEY = "plexora_analysis"
RECORD_KEYS = (RECORD_KEY, "plexora")


def write_record(path, record):
    """`uns["plexora_analysis"]`: what made this file, one JSON string (h5ad
    cannot hold a list of records; it reads the same in Jupyter), written by
    SCIMAP Pro's store."""
    from scimappro._store import openTable

    table = openTable(str(path), path="", writable=True)
    try:
        table.writeUns(RECORD_KEY, json.dumps(_uns_safe(record)))
    finally:
        table.close()


def read_record(path) -> dict:
    """`uns["plexora_analysis"]` of a file, `{}` when it has none."""
    from scimappro._store import openTable

    table = openTable(str(path), path="", writable=False)
    try:
        for key in RECORD_KEYS:
            if table.hasUns(key):
                value = table.uns(key)
                if isinstance(value, str):
                    return json.loads(value)
        return {}
    finally:
        table.close()


def update_record(path, **fields):
    """Merge `fields` into the file's record (the caller holds `writing(path)`)."""
    write_record(path, {**read_record(path), **fields})


def _record(context, mode, path, infos, calls, cell_col, image_col, started, *, dropped=(), sample=None):
    from plexora.plugins.scimap.server import store

    pixel = {i["project"]: i.get("pixel_size") for i in infos}
    return {
        "path": str(path),
        "file": Path(path).name,
        "results_dir": str(Path(path).parent),
        "mode": mode,
        "cell_column": cell_col,
        "image_column": image_col,
        "x_column": X_COLUMN,
        "y_column": Y_COLUMN,
        "coordinates": "px",
        "pixel_size": pixel,
        # What X holds, set by `prepare` from the reader calls: log1p values
        # (Prepare logged them, or they were logged already) or not. None for
        # a file read as it is; `_matrix_facts` then looks at the values.
        "x_logged": None,
        "markers_dropped": list(dropped),
        "sample": int(sample) if sample else None,
        "sources": [{"project": i["project"], "type": i.get("type"), "file": i.get("file")} for i in infos],
        "calls": calls,
        "prepared_at": time.time(),
        # With `prepared_at`, how a notebook tells its own file from another library's (sharing.ours).
        "library": store.library_id(),
        "seconds": round(time.time() - started, 2),
    }


def _uns_safe(record):
    """`uns["plexora"]`: no absolute paths of this computer (the file may be
    shared)."""
    def clean(value):
        if isinstance(value, dict):
            return {str(k): clean(v) for k, v in value.items() if v is not None}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value if v is not None]
        return value
    safe = {k: v for k, v in record.items() if k not in ("path", "results_dir")}
    return clean(safe)


# -- reading it back ------------------------------------------------------


def describe(path, refresh=False, image_column=None, keep=None) -> dict:
    """`{n_cells, markers, images, image_counts, columns: [{name, kind,
    categories, n}]}` for the working file, cached on its modification time.

    `images` are the values of `image_column`: the column the working record
    names (an AnnData used in place keeps its own, such as `section_id`),
    `imageid` when none is given.

    `keep` is a notebook's folder for readings (`keep.folder`): the
    description is kept there too, so the first open after a restart does
    not read the file again."""
    from plexora.plugins.scimap.server import keep as _keep

    path = str(path)
    image_column = str(image_column or IMAGE_COLUMN)
    try:
        stamp = os.stat(path).st_mtime_ns
    except FileNotFoundError:
        return {"exists": False}
    key = (path, image_column)
    name = f"describe:{image_column}:{path}"
    with _meta_lock:
        hit = _meta_cache.get(key)
    if hit and hit[0] == stamp and not refresh:
        if keep is not None:
            _keep.save(keep, name, _kept_key(path, stamp, image_column), hit[1])
        return hit[1]
    if keep is not None and not refresh:
        kept = _keep.load(keep, name, _kept_key(path, stamp, image_column))
        if isinstance(kept, dict) and kept.get("mtime") == stamp:
            with _meta_lock:
                _meta_cache[key] = (stamp, kept)
            return kept
    lock = _file_lock(path)
    if hit is None:
        lock.acquire()
    elif not lock.acquire(blocking=False):
        return hit[1]  # a step is writing: the last description stands
    try:
        if not refresh:
            with _meta_lock:
                again = _meta_cache.get(key)
            if again and again[0] == stamp and again is not hit:
                return again[1]  # another reader described it while this one waited
        info = _describe(path, stamp, image_column)
    finally:
        lock.release()
    if keep is not None:
        _keep.save(keep, name, _kept_key(path, stamp, image_column), info)
    return info


def _kept_key(path, stamp, image_column):
    """The key a description is kept on disk under: the file as `keep.file_key` names it, at `stamp`."""
    from plexora.plugins.scimap.server import keep as _keep

    found = _keep.file_key(path)
    if found is None or found[1] != stamp:
        return None  # the file moved on since `stamp`: keep nothing
    return [*found, image_column]


def repair(path) -> bool:
    """Repair a working `.h5ad` whose obs/var lists a column SCIMAP Pro was
    still writing under a scratch name (`.scimappro-writing`): with anndata
    0.14, SCIMAP Pro up to 0.1.36 left one behind on every new column, and
    anndata then refuses to read the file at all. SCIMAP Pro does the repair
    (it owns the scratch-name scheme); one that cannot leaves the file as it
    is. Returns whether the file was repaired."""
    if not str(path).lower().endswith(".h5ad"):
        return False
    try:
        from scimappro._store._h5ad import repairStaging
    except ImportError:
        return False
    try:
        return bool(repairStaging(path))
    except Exception:  # noqa: BLE001 -- the read that follows says what is wrong
        return False


def _describe(path, stamp, image_column=IMAGE_COLUMN) -> dict:
    repair(path)
    try:
        info = _describe_parts(path, stamp, image_column)
    except Exception:  # noqa: BLE001 -- a layout anndata's element reader cannot take apart: read it whole
        info = _describe_backed(path, stamp, image_column)
    with _meta_lock:
        _meta_cache[(path, image_column)] = (stamp, info)
    return info


def _describe_parts(path, stamp, image_column) -> dict:
    """`_describe` from the parts it needs, read with h5py: obs, the var names, the keys of obsm, obsp, uns
    and layers, the few uns values it reads (colours, the record) and the first rows of X. A backed
    `read_h5ad` reads every graph, layer, embedding and uns value besides (seconds on a large file)."""
    import h5py
    import pandas as pd
    from anndata.io import read_elem, sparse_dataset

    with h5py.File(path, "r") as f:
        # obs column by column, as anndata reads it, without the cell names (the index) nothing here reads.
        group = f["obs"]
        order = [str(c) for c in group.attrs["column-order"]]
        obs = pd.DataFrame({c: read_elem(group[c]) for c in order}, columns=order)
        if not order:
            obs = pd.DataFrame(index=pd.RangeIndex(group[group.attrs["_index"]].shape[0]))
        var = f["var"]
        index = var.attrs["_index"]
        markers = [str(v) for v in read_elem(var[index])]
        uns = f["uns"] if "uns" in f else None
        values = {}

        def uns_get(key):
            if uns is None or key not in uns:
                return None
            if key not in values:
                values[key] = read_elem(uns[key])
            return values[key]

        def keys(name):
            return [str(k) for k in f[name].keys()] if name in f else []

        n_obs = int(obs.shape[0])

        def sample():
            node = f["X"]
            rows = min(n_obs, 2000)
            return sparse_dataset(node)[:rows] if isinstance(node, h5py.Group) else node[:rows]

        info = {"exists": True, "n_cells": n_obs, "markers": markers,
                # The graphs too: a step whose graph is gone needs fixing (QA-R5-06).
                **_obs_facts(obs, uns_get, image_column), "obsm": keys("obsm"), "obsp": keys("obsp"),
                "uns": keys("uns"), "mtime": stamp, "size": os.path.getsize(path),
                **_matrix_facts_of("raw" in f, keys("layers"), uns_get, sample)}
    return info


def _describe_backed(path, stamp, image_column) -> dict:
    import anndata as ad

    backed = ad.read_h5ad(path, backed="r")
    try:
        def uns_get(key):
            return backed.uns.get(key) if key in backed.uns else None

        info = {"exists": True, "n_cells": int(backed.n_obs), "markers": [str(v) for v in backed.var_names],
                **_obs_facts(backed.obs, uns_get, image_column), "obsm": [str(k) for k in backed.obsm.keys()],
                "obsp": [str(k) for k in backed.obsp.keys()],
                "uns": [str(k) for k in backed.uns.keys()], "mtime": stamp,
                "size": os.path.getsize(path), **_matrix_facts(backed)}
    finally:
        backed.file.close()
    return info


#: A text column with up to this many values is always a grouping.
GROUPS_ALWAYS = 200
#: The most values a grouping may have: past GROUPS_ALWAYS only when each value averages GROUP_MIN_CELLS cells.
GROUPS_MAX = 5000
GROUP_MIN_CELLS = 20


def _grouping(counts) -> bool:
    """Whether a text column groups cells (a category) or names them (an id). A fixed 200 hid a 300-cluster
    result, and the image column of a 1,000-image cohort, from every picker; a cell id column (one cell per
    value) stays an id."""
    n = len(counts)
    if n <= GROUPS_ALWAYS:
        return True
    return n <= GROUPS_MAX and int(counts.sum()) >= GROUP_MIN_CELLS * n


def _obs_facts(obs, uns_get, image_column) -> dict:
    """`{columns, images, image_counts}` of `describe`, from obs; `uns_get(key)` reads one uns value (a
    column's stored colours) or None."""
    import pandas as pd

    from plexora.plugins.scimap.server import palette

    columns = []
    for name in obs.columns:
        series = obs[name]
        if isinstance(series.dtype, pd.CategoricalDtype) or series.dtype == object or \
                pd.api.types.is_bool_dtype(series):
            # Missing values are not a group: a label column leaves the
            # cells nobody labelled empty, and "nan" is not a label.
            counts = _text_counts(series, dropna=True)
            if _grouping(counts):
                stored = uns_get(f"{name}_colors")
                columns.append({"name": str(name), "kind": "category", "n": int(len(counts)),
                                "categories": [str(c) for c in _natural(counts.index)],
                                "colors": palette.assign(palette.distinct(series), None if stored is None
                                                         else [str(v) for v in list(stored)])})
            else:
                columns.append({"name": str(name), "kind": "id", "n": int(len(counts))})
        elif numbered := _numbered_groups(series, obs[image_column] if image_column in obs.columns else None):
            columns.append({"name": str(name), "kind": "category", "n": len(numbered), "categories": numbered,
                            "colors": palette.assign(numbered, None)})
        else:
            columns.append({"name": str(name), "kind": "number"})
    image_counts = {}
    if image_column in obs.columns:
        image_counts = {str(k): int(v) for k, v in _text_counts(obs[image_column]).items()}
    return {"images": sorted(image_counts), "image_counts": image_counts, "columns": columns}


#: The most groups of samples a column of whole numbers stands for (0 and 1, stage 1 to 4); more is an amount.
NUMBERED_GROUPS = 4


def _numbered_groups(series, images) -> list | None:
    """The groups a column of whole numbers holds when each image has one of them and some image shares its own
    ("responder" as 0 and 1), as text; else None: a number of each cell, or an amount of each patient."""
    import numpy as np

    if images is None or str(series.name) == str(images.name):
        return None
    values = np.asarray(series, dtype=float) if series.dtype.kind in "iuf" else None
    if values is None or not len(values):
        return None
    # A few cells settle it for nearly every column, before any is read whole.
    some = np.unique(values[:: max(1, len(values) // 200)])
    some = some[np.isfinite(some)]
    if len(some) > NUMBERED_GROUPS or (some % 1).any():
        return None
    held = series.dropna()
    found = np.sort(held.unique())
    if not 2 <= len(found) <= NUMBERED_GROUPS or not np.isfinite(found.astype(float)).all() or (found % 1).any():
        return None
    of = held.groupby(images[held.index].astype(str).to_numpy(), observed=True).nunique()
    return [f"{v:g}" for v in found] if len(of) > len(found) and int(of.max()) == 1 else None


def _text_counts(series, dropna=False):
    """`series.astype(str).value_counts()` (of `series.dropna()` when `dropna`): the same counts in the
    same order -- most cells first, a tie in the order the values first appear. A categorical is counted
    on its codes, so its few categories are turned into text rather than every cell."""
    import numpy as np
    import pandas as pd

    if not isinstance(series.dtype, pd.CategoricalDtype):
        return (series.dropna() if dropna else series).astype(str).value_counts()
    codes = np.asarray(series.cat.codes, dtype=np.int64)
    if dropna:
        codes = codes[codes >= 0]
    slots = len(series.cat.categories) + 1  # slot 0: missing
    tally = np.bincount(codes + 1, minlength=slots)
    first = np.full(slots, len(codes), dtype=np.int64)
    np.minimum.at(first, codes + 1, np.arange(len(codes), dtype=np.int64))
    present = np.flatnonzero(tally)
    present = present[np.argsort(first[present], kind="stable")]
    counts = tally[present]
    present = present - 1
    names = pd.Series(pd.Categorical.from_codes(present, dtype=series.dtype)).astype(str)
    keep = names.notna().to_numpy()
    out = pd.Series(counts[keep], index=pd.Index(names[keep].to_numpy(), dtype=names.dtype), name="count")
    if not out.index.is_unique:  # two categories that read as the same text are one value
        out = out.groupby(level=0, sort=False).sum()
    return out.sort_values(ascending=False, kind="stable")


def _matrix_facts(backed) -> dict:
    has_raw = backed.raw is not None
    layers = [k for k in (backed.layers.keys() if backed.layers is not None else []) if k is not None]

    def uns_get(key):
        return backed.uns.get(key)

    def sample():
        return backed.X[: min(int(backed.n_obs), 2000)]

    return _matrix_facts_of(has_raw, layers, uns_get, sample)


def _matrix_facts_of(has_raw, layer_keys, uns_get, sample) -> dict:
    """Which expression matrix the analysis functions should read, and whether
    it still needs logging.

    `tl.cluster` and `tl.umap` default to `layer='raw', log=True`: the raw
    intensities, logged on the fly. That is what a CSV prepared here holds
    (`readIntensityTable(log=True)` keeps them in `.raw`). An AnnData made
    anywhere else may carry no raw layer, and the default then refuses with
    "This dataset has no raw layer" -- so the steps pass `layer` and `log`
    explicitly from these facts. `uns_get(key)` reads one uns value (None
    when absent); `sample()` the first rows of X.
    """
    layer_keys = [k for k in layer_keys if k is not None]
    has_raw = has_raw or "raw" in layer_keys
    logged, centred = None, False
    try:
        record = next((uns_get(k) for k in RECORD_KEYS if isinstance(uns_get(k), str)), None) \
            or uns_get("plexora")
        if isinstance(record, str):
            import json

            record = json.loads(record)
        if isinstance(record, dict):
            logged = record.get("x_logged")
            if logged is None:
                # A record written before `x_logged`: its `log_transformed` was
                # the viewer's switch, not what X holds; the reader call says.
                reads = [c for c in record.get("calls") or () if c.get("function") == "io.readIntensityTable"]
                if reads and all((c.get("kwargs") or {}).get("log") for c in reads):
                    logged = True
    except Exception:  # noqa: BLE001
        logged = None
    if logged is None:
        try:
            import numpy as np

            rows = sample()
            rows = rows.toarray() if hasattr(rows, "toarray") else np.asarray(rows)
            finite = rows[np.isfinite(rows)]
            # log1p of 16-bit intensities stays under ~11; raw intensities do not.
            logged = bool(finite.size) and float(finite.min()) >= 0 and float(finite.max()) <= 30
            # z-scores, a batch-corrected matrix: many negatives (SCIMAP Pro's own bar).
            centred = bool(finite.size) and float((finite < 0).mean()) > 0.01
        except Exception:  # noqa: BLE001
            logged = False
    # A key of None is the reader's name for X itself, not a layer.
    named = [str(k) for k in layer_keys if str(k) != "raw"]
    layers = (["raw"] if has_raw else []) + ["X"] + named
    return {"raw": bool(has_raw), "x_logged": bool(logged), "layers": layers, **({"x_centred": True} if centred else {})}


def _natural(values):
    """The order every plot, legend and the viewer give a column's groups, so a
    group keeps its colour everywhere (results.natural, shared)."""
    from plexora.plugins.scimap.server.results import natural

    return natural(values)
