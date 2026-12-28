"""Whole-image runs, each in its own process, each kept in a folder.

`<data_root>/.jobs/segquant/<job id>/`:

- `job.json`: what was asked, written once.
- `status.json`: rewritten by the worker about once a second
  (state, stage, message, progress, heartbeat, files).
- `CANCEL`: created to stop it; SCIMAP Pro stops at the next tile and keeps
  what it finished, so the same run started again resumes.
- `result.json`: the end.

A server restart loses only the Popen handle: a job whose status still says
running but whose pid is gone reads as `interrupted`. One run at a time per
machine; a second one queues behind it.

After a restart `adopt()` (once, when the routes load) picks up what the last
server left: a run still going is watched until its process ends and then
finished as `_reap` would have (masks renamed, attached to its project); a run
that ended while no server watched is finished now; the runs of a dataset run
that never started are queued again, in their order.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from plexora.plugins.segquant.server import kept, runtime

_lock = threading.Lock()
_procs: dict[str, subprocess.Popen] = {}
_queue: list[str] = []
#: Runs a previous server started that are still going: job id -> pid.
_adopted: dict[str, int] = {}
_finishing: set[str] = set()
_adopt_once = threading.Lock()
_adopted_already = False
FINISHED = ("done", "failed", "cancelled", "interrupted")


def root() -> Path:
    from plexora import paths

    return paths.data_root() / ".jobs" / "segquant"


def _folder(job_id: str) -> Path:
    if not job_id or "/" in job_id or "\\" in job_id or job_id.startswith("."):
        raise KeyError(job_id)
    return root() / job_id


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _pid_alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    return True


def submit(spec: dict) -> str:
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    folder = _folder(job_id)
    folder.mkdir(parents=True, exist_ok=False)
    spec = {**spec, "id": job_id, "createdAt": time.time()}
    (folder / "job.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
    with _lock:
        _queue.append(job_id)
    _pump()
    return job_id


def _pump():
    """Start the next queued run when nothing is running."""
    with _lock:
        if any(p.poll() is None for p in _procs.values()):
            return
        if any(_pid_alive(pid) for pid in _adopted.values()):
            return
        while _queue:
            job_id = _queue.pop(0)
            folder = _folder(job_id)
            if (folder / "CANCEL").exists():
                (folder / "result.json").write_text(json.dumps({"state": "cancelled"}), encoding="utf-8")
                kept.ended(job_id)
                continue
            exe, _ = runtime.python()
            if exe is None:
                (folder / "result.json").write_text(json.dumps(
                    {"state": "failed", "error": "Segmentation is not set up."}), encoding="utf-8")
                kept.ended(job_id)
                continue
            log = open(folder / "worker.log", "w", encoding="utf-8")  # noqa: SIM115 - the child owns it
            proc = subprocess.Popen([exe, str(runtime.WORKER), "--run", str(folder)],
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                    env=runtime.child_env((_read(folder / "job.json") or {}).get("model")),
                                    **runtime.popen_kwargs())
            log.close()
            _procs[job_id] = proc
            threading.Thread(target=_reap, args=(job_id, proc), daemon=True,
                             name=f"segquant-{job_id}").start()
            return


def _reap(job_id: str, proc: subprocess.Popen):
    proc.wait()
    _finish(job_id)
    _pump()


def _finish(job_id: str):
    """What follows a run's end, once: the chosen name, then the project."""
    with _lock:
        if job_id in _finishing:
            return
        _finishing.add(job_id)
    kept.ended(job_id)
    if (_read(_folder(job_id) / "job.json") or {}).get("kind") == "train":
        return      # a fine-tuning run leaves a model, nothing to name or attach
    try:
        _rename_masks(job_id)
    except Exception:  # noqa: BLE001 - the files keep SCIMAP Pro's names; the run still stands
        logging.getLogger(__name__).exception("segquant: could not rename the masks of %s", job_id)
    try:
        from plexora.plugins.segquant.server import attach

        attach.automatically(get(job_id), _folder(job_id))
    except Exception:  # noqa: BLE001 - the run's files stay; the page can still attach them
        logging.getLogger(__name__).exception("segquant: could not attach %s", job_id)


def adopt():
    """Pick up what a previous server left (see the module's docstring). Once per process."""
    global _adopted_already
    with _adopt_once:
        if _adopted_already:
            return
        _adopted_already = True
    if not root().is_dir():
        return
    try:
        _adopt()
    except Exception:  # noqa: BLE001 - never stops the plugin from loading
        logging.getLogger(__name__).exception("segquant: could not pick up earlier runs")


def _adopt():
    from plexora.plugins.segquant.server import attach

    for folder in sorted(p for p in root().iterdir() if p.is_dir() and (p / "job.json").exists()):
        job_id = folder.name
        with _lock:
            proc = _procs.get(job_id)
            if (proc is not None and proc.poll() is None) or job_id in _queue:
                continue
        result = _read(folder / "result.json")
        status = _read(folder / "status.json") or {}
        if result is not None:
            if result.get("state") == "done" and not attach.read(folder):
                threading.Thread(target=_finish, args=(job_id,), daemon=True, name=f"segquant-finish-{job_id}").start()
            continue
        pid = status.get("pid")
        if status.get("state", "running") == "running" and _pid_alive(pid):
            with _lock:
                _adopted[job_id] = int(pid)
            threading.Thread(target=_watch, args=(job_id, int(pid)), daemon=True, name=f"segquant-adopt-{job_id}").start()
    # A dataset run's images that never started: queued again, in their order.
    if _batches().is_dir():
        for path in sorted(_batches().glob("*.json"), key=lambda q: q.stat().st_mtime):
            record = _read(path) or {}
            for job_id in record.get("jobs") or []:
                try:
                    folder = _folder(job_id)
                except KeyError:
                    continue
                untouched = (folder / "job.json").exists() and not (folder / "status.json").exists() \
                    and not (folder / "result.json").exists() and not (folder / "CANCEL").exists()
                with _lock:
                    if untouched and job_id not in _queue and job_id not in _procs and job_id not in _adopted:
                        _queue.append(job_id)
    _pump()


def _watch(job_id: str, pid: int):
    """A run a previous server started: wait for its process, then finish it."""
    while _pid_alive(pid):
        time.sleep(2)
    with _lock:
        _adopted.pop(job_id, None)
    _finish(job_id)
    _pump()


def _rename_masks(job_id: str):
    """A name chosen on the page: SCIMAP Pro names the masks after the image,
    so they take the chosen name here, before the run is attached."""
    folder = _folder(job_id)
    spec = _read(folder / "job.json") or {}
    planned = spec.get("planned") or {}
    result = _read(folder / "result.json")
    if not planned.get("custom") or not result or result.get("state") != "done":
        return
    old, new = planned.get("defaultStem"), planned.get("stem")
    promised = planned.get("files") or {}
    files = result.get("files") or {}
    for kind in ("cells", "nuclei", "masks"):
        path = files.get(kind)
        if not path or not Path(path).name.startswith(old):
            continue
        source = Path(path)
        # The name the page showed; SCIMAP Pro's own "_2" (its default name
        # was taken) says nothing about whether the chosen one is.
        target = (source.with_name(Path(promised[kind]).name) if promised.get(kind)
                  else source.with_name(new + source.name[len(old):]))
        if target.exists() and not spec.get("replace"):
            stem, n = target.name, 2
            ending = next((e for e in (".ome.tif", ".masks.zarr") if stem.endswith(e)), target.suffix)
            base = stem[: -len(ending)]
            while (target.parent / f"{base}_{n}{ending}").exists():
                n += 1
            target = target.parent / f"{base}_{n}{ending}"
        elif target.exists():
            if target.is_dir():
                import shutil

                shutil.rmtree(target)
            else:
                target.unlink()
        os.replace(source, target)
        files[kind] = str(target)
    result["files"] = files
    (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")


# -- dataset runs -------------------------------------------------------------
#
# One run per image, queued one after another like any other run; the batch
# file only says which runs belong together and which images were left out.


def _batches() -> Path:
    return root() / "batches"


def new_batch_id() -> str:
    return "b" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def _batch_path(batch_id: str) -> Path:
    if not batch_id or not all(c.isalnum() or c == "-" for c in batch_id):
        raise KeyError(batch_id)
    return _batches() / f"{batch_id}.json"


def save_batch(batch_id: str, dataset: dict, job_ids: list[str], skipped: list[dict], started_from: str,
               kind: str = "segment"):
    _batches().mkdir(parents=True, exist_ok=True)
    record = {"id": batch_id, "dataset": dataset, "jobs": job_ids, "skipped": skipped,
              "startedFrom": started_from, "createdAt": time.time(), "kind": kind}
    _batch_path(batch_id).write_text(json.dumps(record, indent=1), encoding="utf-8")


def batch(batch_id: str) -> dict:
    record = _read(_batch_path(batch_id))
    if record is None:
        raise KeyError(batch_id)
    runs = []
    for job_id in record["jobs"]:
        try:
            runs.append(get(job_id))
        except KeyError:
            runs.append({"id": job_id, "state": "interrupted", "error": "The run's folder is gone."})
    states = [r.get("state") for r in runs]
    finished = all(s in FINISHED for s in states)
    return {**record, "runs": runs, "finished": finished,
            "counts": {s: states.count(s) for s in set(states)},
            "state": ("done" if finished and all(s == "done" for s in states) else
                      "finished" if finished else "running")}


def active_batch(project_name: str) -> dict | None:
    """The newest dataset run still going that holds `project_name`, for a page
    opened on any of its images; None when there is none."""
    folder = _batches()
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob("*.json"), key=lambda q: q.stat().st_mtime, reverse=True):
        record = _read(path) or {}
        if project_name not in ((record.get("dataset") or {}).get("projects") or []):
            continue
        try:
            state = batch(record["id"])
        except (KeyError, TypeError):
            continue
        if not state["finished"]:
            return state
    return None


def cancel_batch(batch_id: str) -> dict:
    record = _read(_batch_path(batch_id))
    if record is None:
        raise KeyError(batch_id)
    for job_id in record["jobs"]:
        try:
            if get(job_id).get("state") not in FINISHED:
                cancel(job_id)
        except KeyError:
            continue
    return batch(batch_id)


def get(job_id: str) -> dict:
    folder = _folder(job_id)
    spec = _read(folder / "job.json")
    if spec is None:
        raise KeyError(job_id)
    status = _read(folder / "status.json") or {}
    result = _read(folder / "result.json")
    out = {"id": job_id, "project": spec.get("project"), "label": spec.get("label"),
           "createdAt": spec.get("createdAt"), "kind": spec.get("kind") or "segment",
           "model": spec.get("model"), "outputs": spec.get("planned")}
    with _lock:
        queued = job_id in _queue
        proc = _procs.get(job_id)
    if result is not None:
        out.update(state=result.get("state"), error=result.get("error"), errorType=result.get("type"),
                   files=result.get("files") or {})
        if result.get("report") is not None:
            out["report"] = result["report"]
    elif queued:
        out.update(state="queued")
    elif status:
        state = status.get("state", "running")
        alive = (proc is not None and proc.poll() is None) or _pid_alive(status.get("pid"))
        if state == "running" and not alive:
            state = "interrupted"
        out.update(state=state, error=status.get("error"), files=status.get("files") or {})
    else:
        out.update(state="starting" if proc is not None and proc.poll() is None else "interrupted")
    from plexora.plugins.segquant.server import attach

    out["attached"] = attach.read(folder)
    out.update(stage=status.get("stage"), message=status.get("message"),
               progress=status.get("progress"), steps=status.get("steps"),
               startedAt=status.get("startedAt"),
               cancelling=(folder / "CANCEL").exists() and out.get("state") not in FINISHED)
    return out


def cancel(job_id: str) -> dict:
    folder = _folder(job_id)
    if not (folder / "job.json").exists():
        raise KeyError(job_id)
    (folder / "CANCEL").touch()
    with _lock:
        if job_id in _queue:
            _queue.remove(job_id)
            (folder / "result.json").write_text(json.dumps({"state": "cancelled"}), encoding="utf-8")
            kept.ended(job_id)
    return get(job_id)


def listing(project: str | None = None, limit: int = 20) -> list[dict]:
    base = root()
    if not base.exists():
        return []
    out = []
    for folder in sorted(base.iterdir(), reverse=True):
        if not (folder / "job.json").exists():
            continue
        spec = _read(folder / "job.json") or {}
        if project and spec.get("project") != project:
            continue
        if spec.get("kind") == "train":
            continue    # fine-tuning runs are listed by training.py
        try:
            out.append(get(folder.name))
        except KeyError:
            continue
        if len(out) >= limit:
            break
    return out


def shutdown():
    """Stop running children (desktop quit). Each one resumes when started again."""
    with _lock:
        procs = list(_procs.items())
    for job_id, proc in procs:
        if proc.poll() is None:
            try:
                (_folder(job_id) / "CANCEL").touch()
            except OSError:
                pass
