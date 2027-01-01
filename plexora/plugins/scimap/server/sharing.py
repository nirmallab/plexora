"""Working files shared between notebooks, and copies of them (proposal A4, owner D1).

A notebook made on data that already has a working file asks "Make a copy of
the data" or "Use the same data". A copy is made at once (a filesystem clone
when the disk allows it) and gets a **fresh spatialbridge workspace id** before
anything opens it through the bridge, so the two files never share one
workspace record (ARCHITECT-R4-04). The notebook's recorded reads are moved to
the new workspace in the same step, so its states stay as they were
(ADVQA-R4-06).

When notebooks share one file, this module is the file-level registry: which
notebooks use it, which of them read or wrote a column. A delete, a restore
and a label undo ask it first, so one notebook never drops or restores over
another's data (ADVQA-R4-05). Run all reserves the file for its whole chain
(BEGINNER-R4-03).

The registry is computed from the notebooks themselves (their working paths
and runs), never kept as a second record that could disagree with them.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

#: The two answers to "This data already has a working file".
COPY, SAME = "copy", "same"


# -- copies ---------------------------------------------------------------------


def _clonefile(src, dst) -> bool:
    """APFS clonefile: a copy that takes no time and no disk until written."""
    if sys.platform != "darwin":
        return False
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.dylib", use_errno=True)
        return libc.clonefile(os.fsencode(str(src)), os.fsencode(str(dst)), 0) == 0
    except Exception:  # noqa: BLE001 -- no clone: copy instead
        return False


def clone(src, dst) -> str:
    """Copy `src` to `dst` (which must not exist): a clone when the file
    system can, else a plain copy. Returns how: "clone" or "copy"."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.stem + ".part" + dst.suffix)
    part.unlink(missing_ok=True)
    how = "clone" if _clonefile(src, part) else "copy"
    if how == "copy":
        shutil.copyfile(src, part)
    os.replace(part, dst)
    return how


#: How long a new id waits for a page's read of the file to end (seconds).
STAMP_WAIT = 15.0


def _stamped(_workspace, path, wid) -> bool:
    """Write the id, in the file's turn. HDF5 refuses a write beside an open read, and a subset rebuilt while
    its plots were on screen kept its parent's id for that reason: the parent's record then took the subset's
    content, and every step on the parent read as changed (2026-12-29)."""
    from plexora.plugins.scimap.server import working

    until = time.time() + STAMP_WAIT
    lock = working._file_lock(path)  # noqa: SLF001
    held = lock.acquire(timeout=STAMP_WAIT)
    try:
        while not _workspace._stamp_identity(path, "", wid):  # noqa: SLF001
            if time.time() > until or not path.is_file() or not os.access(path, os.W_OK):
                return False
            time.sleep(0.1)
        return True
    finally:
        if held:
            lock.release()


def fresh_identity(path) -> str | None:
    """Give the file at `path` a new spatialbridge workspace id, before its
    first `ensure()`. Every copy of a working file needs one: the id is stored
    in the file, so a copy would otherwise be the same workspace as its
    original. Returns the new id (None without the bridge, or for a file that
    cannot be written)."""
    try:
        from spatialbridge import workspace as _workspace
    except ImportError:
        return None
    wid = "ws-" + uuid.uuid4().hex
    path = Path(path).resolve()
    if not _stamped(_workspace, path, wid):
        return None
    # The bridge's content index still names the original for this content
    # (a copy has the same cells and features), and a first ensure() of an id
    # with no record moves the indexed workspace over to it -- the original
    # would lose its record. Point the index at the new id, then make its
    # record at once.
    try:
        _workspace._index_set(_workspace.identity(path, "")["content_id"], wid)  # noqa: SLF001
        _workspace.ensure(str(path), producer="scimappro")
    except Exception:  # noqa: BLE001 -- the id is in the file; the record comes on first use
        pass
    return wid


def own_path(results_dir, context_name, title) -> str:
    """Where a notebook's own copy of the working file goes: beside the
    shared one, named after the notebook, never over an existing file."""
    from plexora.plugins.scimap.server import store, working

    base = Path(results_dir) / f"{working.safe_name(context_name)}_{store.slug(title, 'copy')}"
    candidate, i = base.with_suffix(".h5ad"), 2
    while candidate.exists():
        candidate, i = Path(f"{base}-{i}.h5ad"), i + 1
    return str(candidate)


def free_path(path) -> str:
    """`path`, or the next name beside it (`cohort-2.h5ad`) that no file has."""
    path = Path(path)
    candidate, i = path, 2
    while candidate.exists():
        candidate, i = path.with_name(f"{path.stem}-{i}{path.suffix}"), i + 1
    return str(candidate)


def made_by(path) -> dict | None:
    """`{prepared_at, library}` of the Prepare that made the file, as the file itself says; None when it says nothing
    (or cannot be read). Read without SCIMAP Pro: the page asks it for the Output card."""
    import json

    from plexora.plugins.scimap.server import working

    try:
        import h5py

        with working.read_turn(path), h5py.File(str(path), "r") as root:
            for key in working.RECORD_KEYS:
                node = root.get(f"uns/{key}")
                if isinstance(node, h5py.Dataset):
                    value = node[()]
                    held = json.loads(value.decode() if isinstance(value, bytes) else value)
                    return {"prepared_at": held.get("prepared_at"), "library": held.get("library")}
    except Exception:  # noqa: BLE001 -- not one of ours, or not readable now
        pass
    return None


def ours(path) -> bool:
    """Whether the file is the one a notebook of this library prepared: the notebook's record and the file name the
    same Prepare. A path alone does not say it. Two libraries on tables in one folder name their files alike, and one's
    Prepare wrote over the other's results (2026-12-31)."""
    kept = [(u["document"].get("working") or {}) for u in users(path)]
    times = {w["prepared_at"] for w in kept if w.get("prepared_at") and _real(w.get("path")) == _real(path)}
    made = made_by(path)
    return bool(times) and (made is None or made["prepared_at"] in times)


def from_here(path) -> bool:
    """Whether this library made the file, a notebook still on it or not: a new notebook on the data may open on it."""
    from plexora.plugins.scimap.server import store

    return (made_by(path) or {}).get("library") == store.library_id() or ours(path)


def size_of(path) -> int:
    try:
        return int(os.stat(path).st_size)
    except OSError:
        return 0


def split_copy(path) -> str | None:
    """A file whose bridge workspace this computer records at another file
    that still exists is a copy made outside Plexora (Finder, `cp -r` of a
    results folder): the id it carries is its original's. Left so, opening
    either file moves the workspace's location to it, and every notebook on
    the other reads this file's state -- a UMAP the other wrote shows as no
    longer in the file. Give this one a fresh id and move the tokens of the
    notebooks on it there (ARCHITECT-R4-04 for copies Plexora did not make).
    Returns the new id, or None when the file is no copy (or cannot be
    written: it is tried again on the next open)."""
    try:
        from spatialbridge import _store
        from spatialbridge import workspace as _workspace
    except ImportError:
        return None
    here = Path(path).resolve()
    try:
        with _store.open_table(here, "") as root:
            stored = _store.read_uns(root, "spatialbridge", default=None)
        old = str(stored.get("workspace_id") or "") if isinstance(stored, dict) else ""
        if not old:
            return None
        recorded = _workspace.open_workspace(old).location()
        if Path(recorded) == here or not Path(recorded).is_file() or os.path.samefile(recorded, here):
            return None
    except Exception:  # noqa: BLE001 -- no record, no location here: nothing to split
        return None
    new = fresh_identity(here)
    if not new:
        return None
    from plexora.plugins.scimap.server import store

    for user in users(here):
        try:
            store.mutate(user["id"], lambda d: rebind(d, old, new, on=here))
        except Exception:  # noqa: BLE001 -- that notebook's states say "run again"
            pass
    return new


def _works_on(document, path) -> set:
    """The ids of the steps whose data is the file at `path`."""
    here = os.path.realpath(str(path))
    files = {str(d["id"]): os.path.realpath(str(d["path"])) for d in document.get("data") or []
             if isinstance(d, dict) and d.get("id") and d.get("path")}
    main = (document.get("working") or {}).get("path")
    if main:
        files.setdefault("main", os.path.realpath(str(main)))
    return {c["id"] for c in document.get("cells") or [] if files.get(str(c.get("data_id") or "main")) == here}


def rebind(document, old, new, on=None) -> int:
    """Move the notebook's recorded reads and writes from workspace `old` to
    `new` (its copy): the file's content is the same, so the states stay as
    they were (ADVQA-R4-06). `on`: only the steps on the file at that path --
    a subset that carried its parent's id is in the same notebook as the
    parent, whose steps keep theirs (2026-12-29: every step on the parent
    read "changed by baseline"). Returns how many runs moved."""
    if not old or not new or old == new:
        return 0
    moved = 0
    prefix = f"{old}|"
    only = _works_on(document, on) if on else None
    for cell in document.get("cells") or []:
        if only is not None and cell["id"] not in only:
            continue
        run = cell.get("run") or {}
        for one in (run, run.get("previous") or {}):
            lin = one.get("lineage") if isinstance(one, dict) else None
            if isinstance(lin, dict) and lin.get("file") == old:
                lin["file"] = new
                moved += 1
        accepted = cell.get("accepted")
        if isinstance(accepted, dict):
            cell["accepted"] = {(f"{new}|{k[len(prefix):]}" if str(k).startswith(prefix) else k): v
                                for k, v in accepted.items()}
    return moved


def copy_working(document, *, why="copy") -> dict:
    """Copy the notebook's working file to its own, give the copy a fresh
    bridge id, open its workspace and move the notebook's tokens to it.
    Returns the new working record. The caller saves the document."""
    from plexora.plugins.scimap.server import commit, working

    record = dict(document.get("working") or {})
    src = record.get("path")
    if not src or not Path(src).is_file():
        raise FileNotFoundError(src)
    folder = record.get("results_dir") or document.get("results_dir") or str(Path(src).parent)
    dst = own_path(folder, (document.get("context") or {}).get("name") or Path(src).stem,
                   document.get("title") or "notebook")
    # A step writing the file must not be copied half way.
    with working.writing(src):
        old = workspace_id(src)
        how = clone(src, dst)
    new = fresh_identity(dst)
    commit.workspace(dst)  # the new workspace, with the copy's content as its baseline
    rebind(document, old, new)
    users_before = [u["title"] for u in users(src, skip=document.get("id"))]
    record.update(path=dst, file=Path(dst).name, results_dir=str(Path(dst).parent),
                  mode="copy", reused=True, shared=False,
                  copied_from={"file": Path(src).name, "notebooks": users_before, "how": how,
                               "at": time.time(), "why": why, "workspace_from": old, "workspace": new})
    return record


def workspace_id(path) -> str | None:
    """The bridge workspace id stored in a file (None when it has none)."""
    try:
        from spatialbridge import workspace as _workspace

        return _workspace.identity(Path(path), "")["workspace_id"]
    except Exception:  # noqa: BLE001
        return None


# -- the file-level registry ----------------------------------------------------------


def _real(path) -> str:
    return os.path.realpath(str(path)) if path else ""


def _paths_of(document) -> set:
    from plexora.plugins.scimap.server import notebooks

    return {_real(d.get("path")) for d in notebooks.data_list(document) if d.get("path")}


def users(path, skip=None, context_id=None) -> list:
    """The notebooks whose working file (or one of whose data objects) is
    `path`: `[{id, title, document}]`, `skip` aside."""
    from plexora.plugins.scimap.server import store

    real = _real(path)
    if not real:
        return []
    out = []
    for summary in store.list_all():
        if summary["id"] == skip:
            continue
        if context_id and (summary.get("context") or {}).get("id") != context_id:
            continue
        try:
            other = store.load(summary["id"])
        except Exception:  # noqa: BLE001
            continue
        if other.get("data_choice"):
            continue  # still asking copy or same: it uses nothing yet
        if real in _paths_of(other):
            out.append({"id": other["id"], "title": other.get("title") or "Untitled notebook",
                        "document": other})
    return out


def others(document, path=None) -> list:
    """The other notebooks on this notebook's working file."""
    path = path or (document.get("working") or {}).get("path")
    return users(path, skip=document.get("id"), context_id=(document.get("context") or {}).get("id"))


def readers_elsewhere(document, names, path=None) -> dict:
    """`{name: [notebook titles]}`: the other notebooks on the file whose
    steps read one of `names`."""
    from plexora.plugins.scimap.server import lineage

    wanted = {n for n in ([names] if isinstance(names, str) else names or []) if n}
    out: dict = {}
    for other in others(document, path):
        for cell in other["document"].get("cells") or []:
            read = lineage.reads(cell) | _token_names(cell, "reads")
            for name in wanted & read:
                out.setdefault(name, [])
                if other["title"] not in out[name]:
                    out[name].append(other["title"])
    return out


def writers_elsewhere(document, name, path=None) -> list:
    """The other notebooks on the file with a step that wrote `name`."""
    from plexora.plugins.scimap.server import lineage

    found = []
    for other in others(document, path):
        if name in (other["document"].get("label_columns") or []):
            found.append(other["title"])  # cells it labelled by hand
            continue
        for cell in other["document"].get("cells") or []:
            run = cell.get("run") or {}
            if name in lineage.columns_made(run) | _token_names(cell, "writes"):
                found.append(other["title"])
                break
    return found


def _token_names(cell, kind) -> set:
    lin = ((cell.get("run") or {}).get("lineage") or {})
    return {t.get("name") for t in lin.get(kind) or [] if isinstance(t, dict) and t.get("name")}


def notebook_of_run(run_id, document=None, path=None) -> str | None:
    """The title of the other notebook on the file that made run `run_id`."""
    if not run_id:
        return None
    for other in others(document or {}, path):
        for cell in other["document"].get("cells") or []:
            if run_id in run_ids(cell):
                return other["title"]
    return None


def run_ids(cell) -> set:
    """The run ids whose writes are a step's own: its run, the done result a
    failed rerun kept, and the version each of them put back (`result_of`:
    a reuse made before WP28 committed under the version's own run id,
    QA-R5-04)."""
    run = (cell or {}).get("run") or {}
    out = set()
    for one in (run, run.get("previous") or {}):
        if isinstance(one, dict):
            out |= {one.get("run_id"), one.get("result_of")}
    out.discard(None)
    return out


def writer_notebook(record, document, path=None) -> str | None:
    """The other notebook whose run wrote a bridge section (`record` is the
    section's `{writer, execution_id}`), or None."""
    execution = str((record or {}).get("execution_id") or "")
    if not execution.startswith("ex_scimap_"):
        return None
    run_id = execution[len("ex_scimap_"):]
    for cell in (document or {}).get("cells") or []:
        if run_id in run_ids(cell):
            return None
    return notebook_of_run(run_id, document, path)


# -- Run all reserves the file -------------------------------------------------------

_reservations: dict = {}
_guard = threading.Lock()
_chains: dict = {}


def _chain_lock(path) -> threading.RLock:
    key = _real(path)
    with _guard:
        lock = _chains.get(key)
        if lock is None:
            lock = _chains[key] = threading.RLock()
        return lock


@contextmanager
def chain(path, notebook_id, title):
    """Hold the file while one notebook queues its whole Run all, so two
    chains on one file cannot interleave (BEGINNER-R4-03). The reservation
    then lasts while any job of the chain is queued or running."""
    lock = _chain_lock(path)
    with lock:
        jobs: list = []
        yield jobs
        if jobs:
            with _guard:
                _reservations[_real(path)] = {"notebook_id": notebook_id, "title": title, "jobs": list(jobs)}


def reserved_by(path, notebook_id) -> str | None:
    """The title of another notebook whose Run all still holds the file."""
    from plexora.plugins.scimap.server import runner

    key = _real(path)
    with _guard:
        held = _reservations.get(key)
    if not held or held["notebook_id"] == notebook_id:
        return None
    live = {j["id"] for j in runner.active(held["notebook_id"])}
    if not live & set(held["jobs"]):
        with _guard:
            if _reservations.get(key) is held:
                _reservations.pop(key, None)
        return None
    return held["title"]


def wait_for_chain(path):
    """A single run from another notebook waits until a chain being queued
    has finished queueing (it then queues behind it)."""
    lock = _chain_lock(path)
    with lock:
        return None


# -- names for "Keep both" -------------------------------------------------------------


def keep_both_name(name, taken=(), when=None) -> str:
    """`<name>_<yymmdd>_<hhmmss>`: seconds, so two in one minute cannot
    collide; a `_2` after it if the same second is taken."""
    stamp = time.strftime("%y%m%d_%H%M%S", time.localtime(when if when is not None else time.time()))
    base = f"{name}_{stamp}"
    out, i = base, 2
    taken = set(taken or ())
    while out in taken:
        out, i = f"{base}_{i}", i + 1
    return out
