"""One SCIMAP Pro run at a time, in order, on one thread.

SCIMAP Pro's kernels are numba `parallel=True` and numba's thread pool is not
re-entrant: two analyses in one process corrupt each other. So every run --
a Run button, Run all, an agent's call -- is a job in this one FIFO queue, run
by one long-lived worker thread. The page shows what a step is waiting behind.

The thread is also what makes runs fast after the first:

* **Settings once, on this thread.** `scimappro.settings.override` is a
  contextvar, so it is applied inside the worker -- every core the licence
  allows (`maxWorkers`), progress bars and chatter off.
* **Warm before it is needed.** SCIMAP Pro's first UMAP spends ~10 s
  compiling numba kernels. `warm()` -- called when a notebook page opens --
  imports SCIMAP Pro and runs a tiny clustering and embedding on synthetic
  cells, so that cost is paid while the user is still reading the page.
* **Matplotlib never draws a window.** `Agg` is selected before SCIMAP Pro is
  imported; plots are drawn by the page from returned data.

Cancelling a queued job removes it. Cancelling a running one is cooperative:
it stops at the next stage boundary (`check()`), and a result already written
out of core is dropped again, so a cancelled step leaves nothing behind.
"""

from __future__ import annotations

import collections
import logging
import os
import secrets
import threading
import time
import traceback

from plexora.plugins.scimap.server.adapter import RunError

_log = logging.getLogger(__name__)


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, kind, work, *, notebook_id=None, cell_id=None, label="", key=None):
        self.id = "job_" + secrets.token_hex(6)
        self.kind = kind
        # A draw's cache key: a second request for the same figure shares the
        # queued job (`submit`), and the job is dropped when no request waits
        # on it any more (`release`) (ARCHITECTURE-R5-07).
        self.key = key
        self.waiters = 0
        self.work = work
        self.notebook_id = notebook_id
        self.cell_id = cell_id
        self.label = label
        self.status = "queued"
        self.stage = ""
        # The review check the running call serves (Check quality), for the cell's checklist.
        self.quality_check = None
        self.created_at = time.time()
        self.started_at = None
        self.finished_at = None
        self.error = None
        self.result = None
        self.cancel_requested = False
        self.done = threading.Event()
        # What SCIMAP Pro reports while the job runs (`sample_progress`).
        self.progress = None
        self._samples = collections.deque(maxlen=30)
        self._eta = None
        # The runner thread's id while the job is inside `interruptible`.
        self._interrupt_tid = None
        # Called once with the job when it has ended, however it did (usage.py counts runs with it).
        self.ended = None
        #: Where in the source it failed, as telemetry may say it (agent_hooks.place_of).
        self.failed_at = None

    def failed_with(self, exc):
        from plexora.telemetry import agent_hooks

        try:
            self.failed_at = (*agent_hooks.place_of(exc), "none")
        except Exception:  # noqa: BLE001 -- counting a failure never changes it
            _log.debug("a failure's place was not found", exc_info=True)

    def finish(self):
        """The job has ended: say so once, then let whoever waits go on."""
        ended, self.ended = self.ended, None
        if ended is not None:
            try:
                ended(self)
            except Exception:  # noqa: BLE001 -- counting a run never changes it
                _log.debug("the end of a job was not told", exc_info=True)
        self.done.set()

    def say(self, stage):
        """A stage boundary: record what is happening, and stop here if asked."""
        self.stage = str(stage)
        self.check()

    def check(self):
        if self.cancel_requested:
            raise Cancelled()

    def to_dict(self, ahead=0):
        out = {"id": self.id, "kind": self.kind, "status": self.status, "stage": self.stage,
               "notebook_id": self.notebook_id, "cell_id": self.cell_id, "label": self.label,
               "ahead": ahead, "created_at": self.created_at, "started_at": self.started_at,
               "finished_at": self.finished_at, "error": self.error,
               "cancel_requested": self.cancel_requested}
        if self.status == "running":
            out["progress"] = self.progress or {"stage": self.stage, "elapsed": _elapsed(self), "check": self.quality_check}
        return out


def _elapsed(job):
    return round(time.time() - job.started_at, 1) if job.started_at else 0.0


def _raise_in(tid, exc_type):
    """Raise `exc_type` in thread `tid` at its next Python line (None clears
    one not yet raised)."""
    import ctypes

    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(tid),
                                               ctypes.py_object(exc_type) if exc_type else None)


class interruptible:
    """Work inside may be stopped at any Python line by Cancel, not only at a
    stage boundary: for work whose output is a temporary file thrown away on
    the way out (Prepare writes `<name>.part.h5ad` and renames it only after
    this block). A long write inside SCIMAP Pro then stops within a moment
    of Cancel (QA-DATA-09). Never wrap a write into a file someone reads."""

    def __init__(self, job):
        self.job = job

    def __enter__(self):
        with _cond:
            self.job._interrupt_tid = threading.get_ident()
        self.job.check()
        return self

    def close(self):
        """End the stoppable part early (before a rename that is not undone)."""
        with _cond:
            tid, self.job._interrupt_tid = self.job._interrupt_tid, None
        if tid is not None:
            _raise_in(tid, None)  # a Cancel that arrived on the way out
        self.job.check()  # ...is honoured here, before the rename

    def __exit__(self, *exc):
        with _cond:
            tid, self.job._interrupt_tid = self.job._interrupt_tid, None
        if tid is not None:
            _raise_in(tid, None)
        return False


def _reader():
    """SCIMAP Pro's thread-safe reader of its live tasks, or None (a release
    that tracks progress only while drawing it)."""
    import sys

    sm = sys.modules.get("scimappro")
    if sm is None:
        return None
    for owner, name in (("settings", "progressSnapshot"), ("_exec.progress", "snapshot")):
        try:
            module = sm
            for part in owner.split("."):
                module = getattr(module, part)
            fn = getattr(module, name, None)
            if callable(fn):
                return fn
        except AttributeError:
            continue
    return None


#: ETA only once this much is done and the rate has held for this many samples.
ETA_MIN_FRACTION = 0.05
ETA_SAMPLES = 5


def progress_of(job, tasks, now=None) -> dict:
    """`{stage, step, count, total, unit, fraction, elapsed, eta_seconds, stable}`
    from SCIMAP Pro's live tasks: the innermost one with a count, the
    outermost one for the step index. ETA only when the total is known, the
    rate has been steady over the last samples and enough is done; it never
    grows (a slower rate holds the last estimate, counting down)."""
    now = now or time.time()
    tasks = [t for t in tasks or [] if isinstance(t, dict)]
    out = {"stage": job.stage, "step": None, "count": None, "total": None, "unit": None,
           "fraction": None, "elapsed": round(now - job.started_at, 1) if job.started_at else 0.0,
           "eta_seconds": None, "stable": False, "check": getattr(job, "quality_check", None)}
    if tasks:
        outer = tasks[0]
        step = outer.get("step") if isinstance(outer.get("step"), dict) else None
        if step and step.get("total"):
            out["step"] = {"index": step.get("index"), "total": step.get("total"), "key": step.get("key") or outer.get("key")}
        # SCIMAP Pro's entries hold their stages; the innermost counted one says most.
        flat = []
        for task in tasks:
            flat.append(task)
            flat.extend(s for s in task.get("stages") or [] if isinstance(s, dict))
        counted = next((t for t in reversed(flat) if t.get("total")), None)
        if counted:
            out.update(count=counted.get("count"), total=counted.get("total"), unit=counted.get("unit"))
            words = counted.get("description") or counted.get("stage")
            if words:
                out["stage"] = str(words)
            try:
                out["fraction"] = max(0.0, min(1.0, float(counted.get("count") or 0) / float(counted["total"])))
            except (TypeError, ValueError, ZeroDivisionError):
                out["fraction"] = None
        elif tasks[-1].get("description") or tasks[-1].get("stage"):
            out["stage"] = str(tasks[-1].get("description") or tasks[-1]["stage"])
    fraction = out["fraction"]
    if fraction is not None:
        if job._samples and fraction < job._samples[-1][1]:
            job._samples.clear()  # a new counted stage: its own rate
            job._eta = None
        job._samples.append((now, fraction))
        recent = list(job._samples)[-ETA_SAMPLES:]
        if len(recent) >= ETA_SAMPLES and fraction >= ETA_MIN_FRACTION:
            rates = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(recent, recent[1:]) if b[0] > a[0]]
            mean = sum(rates) / len(rates) if rates else 0.0
            if mean > 0 and all(abs(r - mean) <= 0.6 * mean for r in rates):
                eta = (1.0 - fraction) / mean
                if job._eta is not None:
                    held = max(0.0, job._eta[0] - (now - job._eta[1]))
                    eta = min(eta, held)
                job._eta = (eta, now)
                out.update(eta_seconds=round(eta), stable=True)
    return out


def sample_progress(job):
    """One sample of the running job's progress (the sampler calls it at 1 Hz)."""
    read = _reader()
    try:
        tasks = read() if read else []
    except Exception:  # noqa: BLE001 -- a reader that fails reports nothing
        tasks = []
    job.progress = progress_of(job, tasks)


def _sampler(job):
    while not job.done.wait(1.0):
        if job.status == "running":
            sample_progress(job)


_cond = threading.Condition()
_queue: collections.deque = collections.deque()
_jobs: dict = {}
_current: list = [None]
_thread: list = [None]
_warmed = threading.Event()
_warm_queued = [False]
_FINISHED_KEEP = 200


_stopping = threading.Event()
_exit_hook = [False]

#: Seconds Plexora waits at quit for a running step to stop.
STOP_SECONDS = float(os.environ.get("PLEXORA_RUNNER_STOP_SECONDS", "15"))


def _ensure_thread():
    with _cond:
        if _thread[0] is not None and _thread[0].is_alive():
            return
        thread = threading.Thread(target=_loop, name="scimap-runner", daemon=True)
        _thread[0] = thread
        thread.start()
        _install_exit_hook()


def _install_exit_hook():
    """At quit, before `atexit`: stop the runner (QA-STATE-05). Python's
    thread-shutdown hooks run first in finalisation, while threads still run."""
    if _exit_hook[0]:
        return
    _exit_hook[0] = True
    register = getattr(threading, "_register_atexit", None)
    try:
        if register is not None:
            register(_at_exit)
            return
    except RuntimeError:  # finalisation already started
        return
    import atexit

    atexit.register(_at_exit)


def stop(timeout=STOP_SECONDS) -> bool:
    """Stop taking jobs, cancel the queued ones and ask the running one to
    stop; wait up to `timeout` seconds. True when nothing runs any more."""
    _stopping.set()
    with _cond:
        for job in list(_queue):
            cancel(job.id)
        current = _current[0]
    if current is not None:
        cancel(current.id)
    deadline = time.time() + max(0.0, timeout)
    while time.time() < deadline:
        with _cond:
            if _current[0] is None:
                return True
        time.sleep(0.05)
    with _cond:
        return _current[0] is None


def _at_exit(exit_fn=os._exit):
    """A step still writing after the wait holds the HDF5 file lock in a
    daemon thread, and Python's finalisation then hangs for ever on it, with
    the file locked for every later Plexora. So run the exit handlers now and
    leave without finalising."""
    if stop():
        return
    _log.warning("A SCIMAP step was still running at quit; leaving without waiting for it.")
    try:
        import atexit

        atexit._run_exitfuncs()  # noqa: SLF001 -- the clean-up the hard exit would skip
    except Exception:  # noqa: BLE001
        pass
    try:
        import sys

        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    exit_fn(0)


def stopping() -> bool:
    return _stopping.is_set()


def submit(job: Job, front: bool = False) -> Job:
    """Queue `job`. `front` puts it next in line, for the short jobs a page is
    waiting on (drawing a figure), never ahead of the one already running."""
    if _stopping.is_set():
        raise RunError("interrupted", "Plexora is closing.")
    # Every SCIMAP Pro call in Plexora is a job, so this is the one gate
    # (owner, 2026-12-13: a SCIMAP Pro licence, no Starter).
    from plexora.plugins.scimap.server import licence

    licence.require()
    _ensure_thread()
    with _cond:
        if job.key is not None:
            # The same figure already queued or drawing: wait on that one.
            for live in list(_queue) + ([_current[0]] if _current[0] else []):
                if live.key == job.key and not live.cancel_requested and live.status in ("queued", "running"):
                    live.waiters += 1
                    return live
            job.waiters += 1
        _jobs[job.id] = job
        if front:
            _queue.appendleft(job)
        else:
            _queue.append(job)
        _prune()
        _cond.notify_all()
    return job


#: Jobs that only draw what a run stored: never a reason to hold a step's
#: checks back (`active(..., draws=False)`).
DRAW_KINDS = frozenset({"figures", "view", "figure_file"})


def release(job: Job) -> None:
    """A request has stopped waiting on a keyed job (`submit`). When no
    request waits any more and it has not started, it is dropped: nobody is
    left to show it (ARCHITECTURE-R5-07)."""
    if job.key is None:
        return
    with _cond:  # an RLock: `cancel` takes it again, so no request attaches in between
        job.waiters = max(0, job.waiters - 1)
        if job.waiters == 0 and job.status == "queued":
            cancel(job.id)


def _prune():
    finished = [j for j in _jobs.values() if j.status in ("done", "failed", "cancelled")]
    if len(finished) > _FINISHED_KEEP:
        for job in sorted(finished, key=lambda j: j.finished_at or 0)[:len(finished) - _FINISHED_KEEP]:
            _jobs.pop(job.id, None)


def get(job_id):
    with _cond:
        job = _jobs.get(job_id)
        if job is None:
            return None
        return job.to_dict(ahead=_ahead(job))


def _ahead(job):
    if job.status != "queued":
        return 0
    position = 0
    if _current[0] is not None:
        position += 1
    for queued in _queue:
        if queued is job:
            break
        if queued.kind != "warm":
            position += 1
    return position


def active(notebook_id=None, draws=True) -> list:
    with _cond:
        out = []
        for job in list(_queue) + ([_current[0]] if _current[0] else []):
            if job.kind == "warm" or (not draws and job.kind in DRAW_KINDS):
                continue
            if notebook_id and job.notebook_id != notebook_id:
                continue
            out.append(job.to_dict(ahead=_ahead(job)))
        return out


def find(notebook_id, cell_id):
    """The queued or running job of one step, or None."""
    with _cond:
        for job in list(_queue) + ([_current[0]] if _current[0] else []):
            if job.notebook_id == notebook_id and job.cell_id == cell_id and job.kind != "warm":
                return job
    return None


def cancel(job_id) -> bool:
    with _cond:
        job = _jobs.get(job_id)
        if job is None or job.status in ("done", "failed", "cancelled"):
            return False
        job.cancel_requested = True
        if job.status == "queued" and job in _queue:
            _queue.remove(job)
            job.status = "cancelled"
            job.finished_at = time.time()
            job.finish()
        elif job.status == "running" and job._interrupt_tid is not None:
            # Inside `interruptible`: stop now, not at the next stage.
            _raise_in(job._interrupt_tid, Cancelled)
        return True


def wait(job_id, timeout=None):
    job = _jobs.get(job_id)
    if job is not None:
        job.done.wait(timeout)
    return get(job_id)


def _loop():
    configured = False
    while True:
        with _cond:
            while not _queue:
                _cond.wait()
            job = _queue.popleft()
            if job.cancel_requested:
                job.status = "cancelled"
                job.finished_at = time.time()
                job.finish()
                continue
            _current[0] = job
            job.status = "running"
            job.started_at = time.time()
        if job.kind != "warm":
            threading.Thread(target=_sampler, args=(job,), name="scimap-progress", daemon=True).start()
        try:
            if not configured:
                _configure_thread()
                configured = True
            with _settings():
                job.result = job.work(job)
            job.status = "done"
        except Cancelled:
            job.status = "cancelled"
        except RunError as exc:
            from plexora.plugins.scimap.server import errors

            job.failed_with(exc)
            job.status = "failed"
            job.error = errors.with_title(exc).to_dict()
        except Exception as exc:  # noqa: BLE001 -- a run's failure is the page's to show
            from plexora.plugins.scimap.server import errors

            _log.exception("SCIMAP run failed")
            job.failed_with(exc)
            job.status = "failed"
            err = errors.translate(exc, log=False)
            err.detail = {**(err.detail or {}), "traceback": traceback.format_exc()[-4000:]}
            job.error = err.to_dict()
        finally:
            job.finished_at = time.time()
            with _cond:
                _current[0] = None
            job.finish()


def _plain(exc):
    from plexora.plugins.scimap.server import errors

    text = str(exc).strip() or type(exc).__name__
    return errors.first_sentence(text)


def _configure_thread():
    """Once per worker: a non-interactive matplotlib, before SCIMAP Pro."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
    except Exception:  # noqa: BLE001 -- no matplotlib, no plots; runs still work
        pass


class _settings:
    """`scimappro.settings.override(...)` for one job, or nothing before
    SCIMAP Pro has been imported by anything (Prepare imports it itself)."""

    def __enter__(self):
        import sys

        self._cm = None
        sm = sys.modules.get("scimappro")
        if sm is None:
            try:
                from plexora.plugins.scimap.server.adapter import scimappro

                sm = scimappro()
            except RunError:
                return self
        from plexora.plugins.scimap.server import licence

        cap = licence.max_workers()
        cores = max(1, (os.cpu_count() or 2) - 1)
        workers = min(cores, cap) if cap else cores
        # Progress recorded but never drawn, where the release can.
        for extra in ({"trackProgress": True}, {}):
            try:
                self._cm = sm.settings.override(maxWorkers=workers, progress=False, verbose=False, **extra)
                self._cm.__enter__()
                break
            except Exception:  # noqa: BLE001 -- an older settings API: try without, then defaults
                self._cm = None
        return self

    def __exit__(self, *exc):
        if self._cm is not None:
            self._cm.__exit__(*exc)
        return False


def warm():
    """Pay SCIMAP Pro's import and numba compilation once, early, in the
    background. Idempotent; a no-op when SCIMAP Pro is not installed."""
    from plexora.plugins.scimap.server import install, licence

    if _warmed.is_set() or _warm_queued[0] or not install.probe()["compatible"]:
        return
    # Unlicensed, nothing runs (`submit` refuses): the page that called this still opens, on its
    # Add license card, and the next call after an activation warms it.
    if not licence.gate_open():
        return
    _warm_queued[0] = True
    try:
        submit(Job("warm", _warm_work, label="Getting SCIMAP Pro ready"))
    except Exception:
        _warm_queued[0] = False
        raise


def _warm_work(job):
    import numpy as np

    from plexora.plugins.scimap.server.adapter import scimappro

    started = time.time()
    sm = scimappro()
    try:
        import anndata as ad
        import pandas as pd

        rng = np.random.default_rng(0)
        n = 400
        X = np.log1p(rng.gamma(2.0, 40.0, (n, 6))).astype("float32")
        obs = pd.DataFrame({"imageid": ["warm"] * n, "X_centroid": rng.uniform(0, 500, n),
                            "Y_centroid": rng.uniform(0, 500, n)},
                           index=[f"c{i}" for i in range(n)])
        adata = ad.AnnData(X=X, obs=obs)
        adata.raw = adata
        adata.var_names = [f"m{i}" for i in range(6)]
        sm.tl.cluster(adata, method="leiden", label="w", verbose=False, progress=False)
        sm.tl.umap(adata, randomState=0, label="wu", verbose=False, progress=False)
        sm.sp.spatialDistance(adata, phenotype="w", verbose=False, progress=False)
    except Exception:  # noqa: BLE001 -- warming is an optimisation, never an error
        _log.debug("SCIMAP warm-up incomplete", exc_info=True)
    _warmed.set()
    return {"seconds": round(time.time() - started, 2)}


def warmed() -> bool:
    return _warmed.is_set()
