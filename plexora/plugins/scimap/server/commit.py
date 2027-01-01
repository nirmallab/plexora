"""Two-phase commit of a step's writes on the spatialbridge workspace (proposal A3).

A streamed SCIMAP Pro run writes each element straight into the working file,
one call at a time, so a step can never be "one flush". Instead a step's
writes go through three phases (ADVQA-R4-01, ARCHITECT-R4-09):

1. **keep current**: the result the step is about to replace is copied out
   into its version folder (`notebooks._keep_current`, `versions.save`),
   layers and graphs included, after checking that the file still holds what
   that run wrote (ARCHITECT-R4-06);
2. **pending**: a `writing:<run_id>` record goes into the bridge workspace
   (`workspace.json`, under `plexora_writing`) for the whole step, naming the
   sections it may write, their stamps before, and the kept copy;
3. **commit**: after the last call the record is removed. The content stamps
   themselves were committed by each call's `workspace.writing` block.

A run that raises is rolled back at once (`Writing.rollback`). A run whose
process died leaves its record behind; reconcile (`recover`) puts the kept
copy back, drops what the run added, and the step reads Interrupted
(QA-STATE-03). No second stamp store: the bridge's section stamps are the
only record of what is in the file (ARCHITECT-R4-01).

Every other Plexora write to the working file (a version put back, a dropped
result) is committed through the bridge with `committed`, so the stamps never
lag a write Plexora made itself (ADVQA-R4-02).
"""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path

#: Where the step records live in the bridge's `workspace.json`.
KEY = "plexora_writing"
WRITER = "plexora"


def _bridge():
    try:
        from spatialbridge import workspace as _workspace
    except ImportError:
        return None
    return _workspace


def workspace(path, create=True):
    """The bridge workspace of the working file at `path` (None without the bridge)."""
    bridge = _bridge()
    if bridge is None or not path or not Path(path).exists():
        return None
    if create:
        # ensure() records `path` as the workspace's file on this computer:
        # a copy made outside Plexora gets its own workspace first.
        from plexora.plugins.scimap.server import sharing

        sharing.split_copy(path)
    from plexora.plugins.scimap.server import working

    try:
        # Both open the file: in the file's turn, so that no step begins writing beside the open read.
        with working.read_turn(path):
            return bridge.ensure(str(path), producer="scimappro") if create else bridge.find(str(path))
    except Exception:  # noqa: BLE001 -- a run never needs the bridge
        return None


def observe(path) -> list:
    """Record writes to the working file that bypassed the bridge (opens the
    file; never on a view poll). Returns the sections they touched."""
    ws = workspace(path, create=False)
    if ws is None:
        return []
    from plexora.plugins.scimap.server import working

    try:
        with working.read_turn(path):
            return ws.observe(str(path)) or []
    except Exception:  # noqa: BLE001
        return []


#: `{path: (size, mtime_ns)}` of each working file as last checked by `outside`.
_SEEN: dict = {}


def _workspace_mtime(ws_id, path):
    """mtime_ns of the bridge's `workspace.json` for the file: from its id
    when the notebook knows it (no file opened), else found from the file."""
    bridge = _bridge()
    if bridge is None:
        return None, None
    ws = None
    if ws_id:
        with contextlib.suppress(Exception):
            ws = bridge.open_workspace(ws_id)
    if ws is None:
        ws = workspace(path, create=False)
    if ws is None:
        return None, None
    try:
        return ws, ws.path.stat().st_mtime_ns
    except OSError:
        return ws, None


def outside(path, ws_id=None) -> list:
    """Writes to the working file made outside a commit (a script, the SCIMAP
    Pro agent, h5py): one stat of the file, compared with the bridge's last
    commit (every commit and observe rewrites `workspace.json` after the
    file). Only when the file moved after it is the file observed, which
    re-stamps what changed as "external". Returns the sections observed
    changed (ARCHITECTURE-R5-05, QA-R5-05). Never while a step writes it."""
    from plexora.plugins.scimap.server import working

    try:
        st = os.stat(path)
    except OSError:
        return []
    now = (st.st_size, st.st_mtime_ns)
    key = str(path)
    if _SEEN.get(key) == now:
        return []
    # Under the file's lock from here: finding the workspace can open the file, and a read open without the lock made
    # the step that began then fail ("Another program has the data file open", 2027-01-01).
    lock = working.read_lock(path, wait=0.5)
    if lock is None:
        return []
    try:
        ws, committed_at = _workspace_mtime(ws_id, path)
        if ws is None:
            _SEEN[key] = now
            return []
        if committed_at is not None and st.st_mtime_ns <= committed_at:
            _SEEN[key] = now
            return []
        if any(alive(r) for r in records(ws).values()):
            return []  # a step is writing it: its commit records the change
        found = ws.observe(str(path)) or []
    except Exception:  # noqa: BLE001 -- the next focus looks again
        found = []
    finally:
        lock.release()
    with contextlib.suppress(OSError):
        st = os.stat(path)
        _SEEN[key] = (st.st_size, st.st_mtime_ns)
    return [s for s in found if s != "file"] or found


def execution_id(run_id) -> str | None:
    """The bridge execution id of a run's writes (adapter.execute uses the same)."""
    return f"ex_scimap_{run_id}" if run_id else None


def _stamps(path, sections) -> dict:
    """`{section: stamp}` read from the file itself (None: not in it)."""
    if not sections:
        return {}
    try:
        from spatialbridge import _store

        from plexora.plugins.scimap.server import working

        with working.read_turn(path):
            return _store.stamps(str(path), "", list(sections))
    except Exception:  # noqa: BLE001
        return {}


def section_records(ws) -> dict:
    """`{section: record}` of the bridge workspace as it is now (empty without one)."""
    if ws is None:
        return {}
    try:
        return {k: dict(v) for k, v in (ws.read().get("sections") or {}).items()}
    except Exception:  # noqa: BLE001
        return {}


def keep_unchanged(ws, before, execution) -> list:
    """After a call committed every section of the file: put back the record
    of each section whose content stamp the call did not change. A section a
    call only read keeps the writer that made it, so a notebook that read a
    graph is never named as the one that changed it (QA-R5-15). Returns the
    sections put back."""
    if ws is None or not before or not execution:
        return []
    kept = []
    try:
        with ws._edit() as data:  # noqa: SLF001 -- the bridge's locked read-modify-write
            sections = data.get("sections") or {}
            for key, now in sections.items():
                old = before.get(key)
                if (old and now.get("execution_id") == execution and old.get("execution_id") != execution
                        and now.get("stamp") and now.get("stamp") == old.get("stamp")):
                    sections[key] = old
                    kept.append(key)
    except Exception:  # noqa: BLE001 -- attribution only; the write itself is committed
        return []
    return kept


def records(ws) -> dict:
    """`{run_id: record}` of the steps writing (or that died writing) into `ws`."""
    if ws is None:
        return {}
    try:
        return dict(ws.read().get(KEY) or {})
    except Exception:  # noqa: BLE001
        return {}


def _set(ws, run_id, record=None) -> None:
    # The bridge's own locked read-modify-write of workspace.json; every other
    # key of the record is kept as it is.
    with ws._edit() as data:  # noqa: SLF001
        held = dict(data.get(KEY) or {})
        if record is None:
            held.pop(run_id, None)
        else:
            held[run_id] = record
        if held:
            data[KEY] = held
        else:
            data.pop(KEY, None)


def _journal(ws, kind, record, **detail) -> None:
    with contextlib.suppress(Exception):
        ws.journal({"kind": kind, "workspace_id": ws.id, "revision": ws.revision, "producer": WRITER,
                    "execution_id": execution_id(record.get("run_id")), "time": time.time(),
                    "detail": {"run_id": record.get("run_id"), "notebook": record.get("notebook"),
                               "cell": record.get("cell"), **detail}})


def alive(record) -> bool:
    """Whether the process that wrote `record` may still be writing."""
    bridge = _bridge()
    host = bridge.hostname() if bridge else None
    if record.get("host") and host and record["host"] != host:
        return True  # another computer: it cannot be told from here
    pid = record.get("pid")
    if pid == os.getpid():
        from plexora.plugins.scimap.server import runner

        job = runner.get(record.get("job")) if record.get("job") else None
        return bool(job and job.get("status") in ("queued", "running"))
    try:
        return bool(bridge._pid_alive(pid)) if bridge and pid else False  # noqa: SLF001
    except Exception:  # noqa: BLE001
        return False


class Writing:
    """One step's pending write (phase 2). `commit()` or `rollback()` ends it."""

    def __init__(self, ws, path, record):
        self.ws, self.path, self.record = ws, path, record
        self.open = True

    def commit(self) -> None:
        if not self.open:
            return
        self.open = False
        _set(self.ws, self.record["run_id"])
        _journal(self.ws, "run.committed", self.record)
        if self.record.get("shared"):
            import shutil

            shutil.rmtree(self.record["shared"], ignore_errors=True)

    def rollback(self) -> dict:
        if not self.open:
            return {}
        self.open = False
        return recover(self.ws, self.path, self.record)


def keep_shared(path, sections, kept, dest) -> str | None:
    """Copy the `uns` sections a step is about to rewrite that are in the file now and not in its own kept
    version -- another step's record it rewrites in passing (Cell types rescales into Gate's `uns:gates`) -- into
    `dest`, so a run that stops half-way puts them back too. Small by kind (uns). Returns the folder, or None
    when there is nothing such to keep."""
    from plexora.plugins.scimap.server import versions

    own = set(versions.sections_of(kept)) if kept and versions.is_saved(kept) else set()
    present = {s for s, stamp in _stamps(path, [s for s in sections if str(s).startswith("uns:")]).items() if stamp}
    wanted = sorted(present - own)
    if not wanted:
        return None
    try:
        saved = versions.save(path, [versions.spec_of(s) for s in wanted], "before", Path(dest))
    except Exception:  # noqa: BLE001 -- the run goes on; recovery then says what it could not put back
        return None
    return None if saved.get("refused") or not saved.get("saved") else str(dest)


def begin(path, *, run_id, notebook_id, cell_id, job_id=None, sections=(), kept=None, version=None,
          restores=None, shared=None):
    """Phase 2: mark the step `writing:<run_id>` in the bridge for its whole
    sequence of calls. `kept` is the folder the replaced result was copied
    to (`version` its number, `restores` its run id); `shared` the folder of
    the other sections it rewrites (`keep_shared`). Returns a `Writing`, or
    None without the bridge."""
    ws = workspace(path)
    if ws is None:
        return None
    sections = sorted(set(s for s in sections if s))
    bridge = _bridge()
    record = {"writer": f"writing:{run_id}", "run_id": run_id, "notebook": notebook_id, "cell": cell_id,
              "job": job_id, "sections": sections, "before": _stamps(path, sections),
              "kept": str(kept) if kept else None, "version": version, "restores": restores,
              "shared": str(shared) if shared else None,
              "pid": os.getpid(), "host": bridge.hostname(), "since": time.time()}
    try:
        _set(ws, run_id, record)
    except Exception:  # noqa: BLE001 -- a run never needs the bridge
        return None
    _journal(ws, "run.writing", record, sections=sections)
    return Writing(ws, path, record)


@contextlib.contextmanager
def committed(path, sections, *, run_id=None, what="write"):
    """A write Plexora makes to the working file outside a SCIMAP Pro call
    (a version put back, a result dropped), committed through the bridge so
    its content stamps are current at once."""
    ws = workspace(path)
    if ws is None:
        yield
        return
    keys = sorted(set(s for s in sections if s)) or "all"
    with ws.writing(keys, WRITER, execution_id=execution_id(run_id), detail={"what": what}):
        yield


def recover(ws, path, record) -> dict:
    """Put the file back as it was before a step that did not finish:
    restore the kept copy, drop the sections the step added, and end its
    pending record. Returns `{restored, dropped, left}`; `left` names the
    sections the step changed that could not be put back."""
    from plexora.plugins.scimap.server import adapter, versions

    sections = record.get("sections") or []
    before = record.get("before") or {}
    now = _stamps(path, sections) if Path(path).exists() else {}
    changed = [s for s in sections if now.get(s) != before.get(s)]
    out = {"restored": None, "dropped": [], "left": []}
    kept = record.get("kept")
    restored = set()
    if changed and kept and versions.is_saved(kept):
        try:
            with committed(path, versions.sections_of(kept), run_id=record.get("restores"), what="restore"):
                restored = {versions.section_of(s) for s in versions.restore(path, kept) or []}
            out["restored"] = record.get("version")
        except versions.Mismatch:
            restored = set()
        now = _stamps(path, sections)
        changed = [s for s in sections if now.get(s) != before.get(s)]
    shared = record.get("shared")
    if changed and shared and versions.is_saved(shared):
        # Another step's record the run rewrote in passing: put back as it was before the run.
        try:
            with committed(path, versions.sections_of(shared), what="restore"):
                restored |= {versions.section_of(s) for s in versions.restore(path, shared) or []}
        except versions.Mismatch:
            pass
        now = _stamps(path, sections)
        changed = [s for s in sections if now.get(s) != before.get(s)]
    # ROI labels a run was adding to a column of the data: the column goes back as it came before the copy is dropped.
    from plexora.plugins.scimap.server import regionstep

    kept_now = [s[len("obs:"):-len(regionstep.BEFORE)] for s in changed if s.startswith("obs:")
                and s.endswith(regionstep.BEFORE) and before.get(s) is None and now.get(s) is not None]
    if kept_now:
        restored |= {f"obs:{name}" for name in regionstep.put_back(path, kept_now)}
        now = _stamps(path, sections)
        changed = [s for s in sections if now.get(s) != before.get(s)]
    new = [s for s in changed if before.get(s) is None and now.get(s) is not None]
    if new:
        with committed(path, new, what="drop"):
            out["dropped"] = adapter.drop_elements(path, [versions.spec_of(s) for s in new])
    out["left"] = [s for s in changed if s not in new and s not in restored]
    if shared:
        import shutil

        shutil.rmtree(shared, ignore_errors=True)
    with contextlib.suppress(Exception):
        _set(ws, record["run_id"])
    _journal(ws, "run.recovered", record, **out)
    return out


def changed(path, run) -> list:
    """The sections a run wrote whose content is no longer what it wrote:
    `[{section, name, writer, execution_id}]`. Looks at the file (the bridge
    observes it first, so a write that bypassed the bridge counts). Empty for
    a run with no recorded writes."""
    lin = (run or {}).get("lineage") or {}
    tokens = [t for t in lin.get("writes") or [] if t.get("stamp")]
    if not (lin.get("recorded") and tokens):
        return []
    ws = workspace(path)
    if ws is None:
        return []
    with contextlib.suppress(Exception):
        ws.observe(str(path))
    try:
        sections = ws.read().get("sections") or {}
    except Exception:  # noqa: BLE001
        return []
    from plexora.plugins.scimap.server import lineage

    out = []
    for token in tokens:
        sec = lineage._sec(token)  # noqa: SLF001
        current = sections.get(sec) or {}
        if current.get("stamp") != token["stamp"]:
            out.append({"section": sec, "name": token["name"], "writer": current.get("writer"),
                        "execution_id": current.get("execution_id"), "gone": not current.get("stamp")})
    return out
