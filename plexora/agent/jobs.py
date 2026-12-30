"""Long work as jobs: submitted at once, run on a thread, reported until done.

A capability declared `execution="job"` does not run inside the call that
asked for it. `registry.invoke` validates it, checks its permissions and
requirements exactly as for any other call, and then hands it here: the call
returns `{job_id}` at once and the handler runs on its own daemon thread --
never inside a Waitress worker, whose pool is the viewer's. The handler reports
progress through `call.progress(done, total, message)` and stops when
`call.check_cancelled()` raises; its receipt and audit line are the ones any
write leaves.

Every job is a JSON record under `<data_root>/.agent/jobs/<job_id>.json`,
written at submit, as it progresses (throttled) and when it ends, so a
restarted MCP process can still say what became of a job -- and says
`interrupted` for one whose process died under it, rather than `running`
forever.

The jobs directory is resolved when a job is submitted and handed to its
thread: a thread that outlives a test must not resolve `data_root()` after the
test's root has gone (it would write into the developer's real install).
"""

from __future__ import annotations

import inspect
import json
import os
import threading
import time
import uuid
from pathlib import Path

from plexora import _work
from plexora.agent.audit import now_iso
from plexora.agent.errors import as_agent_error

TERMINAL = ("done", "failed", "cancelled", "interrupted")
STATUSES = ("queued", "running", *TERMINAL)

#: Finished jobs kept in memory per store; their files stay on disk.
MAX_JOBS = 200

#: Progress is written to disk at most this often, unless its message changes.
PERSIST_INTERVAL_S = 0.5

_PRIVATE = ("_cancel", "_done", "_thread", "_folder", "_last_persist", "_steps", "_told")

#: Told every public record as it is written (`observe`). The website's page
#: answers `GET /agent/v1/jobs/<id>` from what it was told while its worker is
#: busy running that very job (plexora/browser/cooperative.py).
_OBSERVERS: list = []
#: `probe(job_id)` -> whether the job was asked to stop by a route that could
#: not run while the job held the worker (the website: the page flags it in
#: shared memory). None everywhere a cancel arrives as a request.
_CANCEL_PROBE = None


def observe(function) -> None:
    """Call `function(public_record)` whenever a job's record is written."""
    if function not in _OBSERVERS:
        _OBSERVERS.append(function)


def set_cancel_probe(probe) -> None:
    global _CANCEL_PROBE
    _CANCEL_PROBE = probe


def cancel_requested(record: dict) -> bool:
    """Whether `record`'s job was asked to stop, by `cancel` or the probe."""
    if record["_cancel"].is_set():
        return True
    if _CANCEL_PROBE is not None and _CANCEL_PROBE(record["job_id"]):
        record["_cancel"].set()
        return True
    return False


class JobCancelled(Exception):
    """Raised inside a job's handler by `call.check_cancelled()`."""


def new_job_id() -> str:
    return f"job_{uuid.uuid4().hex[:12]}"


def _atomic_json(path: Path, record: dict):
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(record, default=str, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _other_process_alive(pid) -> bool:
    """Whether `pid` is another process that is still running. The MCP process
    and the server share one jobs folder, so a job the other one is running
    must stay `running`. This process's own pid is never "other": a record of
    it that this store does not hold was left by an earlier run (the website's
    workers all report the same pid)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid == os.getpid():
        return False
    from plexora.server.models import server_records

    return server_records._alive(pid)


def public(record: dict) -> dict:
    return {key: value for key, value in record.items() if key not in _PRIVATE}


class JobStore:
    """The jobs of one data root: in memory while this process runs them, on
    disk for as long as the user keeps the files."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._jobs: dict = {}
        self._lock = threading.Lock()
        self.recover()

    # -- persistence -----------------------------------------------------

    def _path(self, job_id: str) -> Path:
        return self.folder / f"{job_id}.json"

    def _persist(self, record: dict):
        folder = record.get("_folder") or self.folder
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            _atomic_json(Path(folder) / f"{record['job_id']}.json", public(record))
        except OSError:  # pragma: no cover - a full disk must not kill the job
            pass
        record["_last_persist"] = time.monotonic()
        for observer in list(_OBSERVERS):
            try:
                observer(public(record))
            except Exception:  # noqa: BLE001 -- a watcher must not kill the job
                pass

    def _read(self, job_id: str) -> dict | None:
        path = self._path(job_id)
        if not job_id.startswith("job_") or not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def recover(self) -> list:
        """Mark on-disk jobs that were queued or running in a process that is
        not running them now as `interrupted`: not this one, and not another
        live process. Returns their ids."""
        if not self.folder.is_dir():
            return []
        marked = []
        for path in sorted(self.folder.glob("job_*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if record.get("status") not in ("queued", "running"):
                continue
            if record.get("job_id") in self._jobs:
                continue
            if _other_process_alive(record.get("pid")):
                continue
            record["status"] = "interrupted"
            record["finished_at"] = now_iso()
            record["error"] = {"code": "resource_unavailable",
                               "message": f"the process running this job (pid "
                                          f"{record.get('pid')}) stopped before it finished",
                               "detail": None, "retryable": True}
            try:
                _atomic_json(path, record)
            except OSError:  # pragma: no cover
                continue
            marked.append(record["job_id"])
        return marked

    # -- running ---------------------------------------------------------

    def submit(self, call, inp) -> dict:
        from plexora.telemetry.agent_hooks import carried

        capability = call.capability
        job_id = new_job_id()
        record = {
            "job_id": job_id, "operation_id": call.operation_id,
            "capability": capability.name, "tool": capability.tool_name,
            "project": call.project_name, "status": "queued",
            "progress": {"done": 0, "total": None, "message": "queued"},
            "submitted_at": now_iso(), "started_at": None, "finished_at": None,
            "result": None, "error": None, "pid": os.getpid(),
            "_cancel": threading.Event(), "_done": threading.Event(),
            "_folder": self.folder, "_last_persist": 0.0, "_told": carried(),
        }
        call.job = record
        call.store = self
        with self._lock:
            self._sweep()
            self._jobs[job_id] = record
        self._persist(record)
        if capability.permission != "read":
            line = {"status": "started", "operation_id": call.operation_id,
                    "capability": capability.name, "project": call.project_name,
                    "arguments": call.arguments, "job_id": job_id}
            if getattr(call.policy, "principal", None):
                line["principal"] = call.policy.principal
            if call.extras.get("origin"):
                line["origin"] = call.extras["origin"]
            call.audit.append(line)
        record["_thread"] = _work.spawn(self._run, record, call, inp,
                                        name=f"agent-job-{job_id}")
        return {"job_id": job_id, "status": "queued", "resource": f"plexora://job/{job_id}",
                "operation_id": call.operation_id,
                "next": "job_wait (streams progress) or job_get"}

    def progress(self, record: dict, done=None, total=None, message=None):
        progress = dict(record["progress"])
        changed_message = message is not None and message != progress.get("message")
        if done is not None:
            progress["done"] = done
        if total is not None:
            progress["total"] = total
        if message is not None:
            progress["message"] = message
        record["progress"] = progress
        if changed_message or time.monotonic() - record["_last_persist"] >= PERSIST_INTERVAL_S:
            self._persist(record)

    def _run(self, record, call, inp):
        from time import perf_counter

        from plexora.telemetry.agent_hooks import job_left, job_started

        started = perf_counter()
        record["status"] = "running"
        record["started_at"] = now_iso()
        record["progress"] = {**record["progress"], "message": "running"}
        self._persist(record)
        handed_on = False
        job_started(call.capability, record.pop("_told", (None, None)))
        try:
            if cancel_requested(record):
                raise JobCancelled()
            # The grants the licence had when this job was admitted: a job that
            # started on a valid licence finishes, whatever the licence does
            # meanwhile (plexora/licensing/tokens.py).
            with self._scope(call, inp):
                result = call.capability.handler(call, inp)
            if inspect.isgenerator(result):
                # A handler that hands Python back between its steps (on the
                # website: blur QC, a block a step), taken a few at a time.
                record["_steps"] = result
                handed_on = True
                self._advance(record, call, inp, started)
                return
            self._succeeded(record, result)
        except (JobCancelled, Exception) as exc:
            self._ended(record, call, exc)
        finally:
            job_left()
            if not handed_on:
                self._finished(record, call, started)

    #: Seconds of a stepped handler's steps one queued task takes (`_advance`)
    #: before the page's requests are answered.
    STEP_S = 0.1

    @staticmethod
    def _scope(call, inp):
        """The grants the licence had when the job was admitted, and its cell
        exclusions: around the handler, and around every step of one."""
        from contextlib import ExitStack

        from plexora.agent import cell_exclusions
        from plexora.licensing import tokens as license_tokens

        stack = ExitStack()
        stack.enter_context(license_tokens.admitted(call.extras.get("license_grants")))
        stack.enter_context(cell_exclusions.scope_for(inp))
        return stack

    def _advance(self, record, call, inp, started):
        """A stepped handler's steps for about `STEP_S`, then the next ones
        queued as a task of their own -- so on the website, whose one Python
        thread runs the job, the page's requests are answered between them.
        Its return, a cancel or a raise ends the job as a handler's does. A
        step holds no lock across its `yield` (blur.run_steps): a request
        that waited on one would wait on the only thread, for good."""
        steps = record["_steps"]
        try:
            if cancel_requested(record):
                raise JobCancelled()
            deadline = time.monotonic() + self.STEP_S
            with self._scope(call, inp):
                while True:
                    next(steps)
                    if time.monotonic() >= deadline:
                        break
        except StopIteration as done:
            self._succeeded(record, done.value)
        except (JobCancelled, Exception) as exc:
            steps.close()
            self._ended(record, call, exc)
        else:
            # The task `drain` joins is the one that carries the job on.
            record["_thread"] = _work.spawn(self._advance, record, call, inp, started,
                                            name=f"agent-job-{record['job_id']}")
            return
        record.pop("_steps", None)
        self._finished(record, call, started)

    @staticmethod
    def _succeeded(record, result):
        from pydantic import BaseModel

        if isinstance(result, BaseModel):
            result = result.model_dump(mode="json")
        if isinstance(result, dict):
            result = {key: value for key, value in result.items() if key != "_images"}
        record["result"] = result
        record["status"] = "done"
        # A finished job is all the way through, whatever its last report
        # said (a handler's count of steps is an estimate).
        total = record["progress"].get("total")
        total = total if total else max(1, int(record["progress"].get("done") or 0))
        record["progress"] = {**record["progress"], "done": total, "total": total,
                              "message": "done"}

    @staticmethod
    def _ended(record, call, exc):
        """A job cancelled or failed, said in its record and the audit."""
        capability = call.capability
        if isinstance(exc, JobCancelled):
            record["status"] = "cancelled"
            record["progress"] = {**record["progress"], "message": "cancelled"}
            if capability.permission != "read":
                call.audit.append({"status": "cancelled", "operation_id": call.operation_id,
                                   "capability": capability.name,
                                   "project": call.project_name, "job_id": record["job_id"]})
            return
        from plexora.telemetry.agent_hooks import job_failed

        error = as_agent_error(exc)
        job_failed(capability, exc, error.code)
        record["status"] = "failed"
        record["error"] = error.to_problem()
        if capability.permission != "read" and not call.receipted:
            call.audit.append({"status": "failed", "operation_id": call.operation_id,
                               "capability": capability.name,
                               "project": call.project_name,
                               "arguments": call.arguments, "job_id": record["job_id"],
                               "error": error.to_problem()})

    def _finished(self, record, call, started):
        from time import perf_counter

        from plexora.telemetry.agent_hooks import job_finished

        record["finished_at"] = now_iso()
        self._persist(record)
        record["_done"].set()
        job_finished(call.capability, record.get("status"), (perf_counter() - started) * 1000.0)

    # -- asking ----------------------------------------------------------

    def _record(self, job_id: str) -> dict | None:
        with self._lock:
            record = self._jobs.get(job_id)
        return record if record is not None else self._read(job_id)

    def get(self, job_id: str) -> dict | None:
        record = self._record(job_id)
        return None if record is None else public(record)

    def list(self, status=None, limit=50) -> list:
        seen = {}
        if self.folder.is_dir():
            for path in self.folder.glob("job_*.json"):
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                seen[record.get("job_id")] = record
        with self._lock:
            for job_id, record in self._jobs.items():
                seen[job_id] = public(record)
        records = [r for r in seen.values() if status is None or r.get("status") == status]
        records.sort(key=lambda r: r.get("submitted_at") or "", reverse=True)
        return records[:limit]

    def cancel(self, job_id: str) -> tuple:
        """(before, after) status. A job in another process cannot be reached;
        a finished job is left as it is."""
        with self._lock:
            record = self._jobs.get(job_id)
        if record is None:
            stored = self._read(job_id)
            return (None, None) if stored is None else (stored["status"], stored["status"])
        before = record["status"]
        if before in TERMINAL:
            return before, before
        record["_cancel"].set()
        return before, "cancelling"

    def wait(self, job_id: str, timeout_s: float) -> dict | None:
        with self._lock:
            record = self._jobs.get(job_id)
        if record is None:
            return self.get(job_id)
        _work.wait_event(record["_done"], timeout=max(0.0, float(timeout_s)))
        return public(record)

    def _sweep(self):
        finished = [job_id for job_id, record in self._jobs.items()
                    if record["status"] in TERMINAL]
        excess = len(self._jobs) - MAX_JOBS + 1
        for job_id in finished[:max(0, excess)]:
            self._jobs.pop(job_id, None)

    def threads(self) -> list:
        with self._lock:
            return [record["_thread"] for record in self._jobs.values()
                    if record.get("_thread") is not None]


_STORES: dict = {}
_STORES_LOCK = threading.Lock()


def folder() -> Path:
    from plexora import paths

    return paths.agent_root() / "jobs"


def store() -> JobStore:
    """The store for the current data root, made (and recovered) on first use."""
    where = folder()
    with _STORES_LOCK:
        found = _STORES.get(where)
        if found is None:
            found = _STORES[where] = JobStore(where)
        return found


def submit(call, inp) -> dict:
    return store().submit(call, inp)


def drain(timeout: float = 30.0) -> list:
    """Join every job thread this process started; returns those still alive."""
    deadline = time.monotonic() + timeout
    with _STORES_LOCK:
        stores = list(_STORES.values())
    alive = []
    for each in stores:
        for thread in each.threads():
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                alive.append(thread)
    return alive


def _reset_for_tests():
    global _CANCEL_PROBE
    with _STORES_LOCK:
        _STORES.clear()
    _OBSERVERS.clear()
    _CANCEL_PROBE = None
