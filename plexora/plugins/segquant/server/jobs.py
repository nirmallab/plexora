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

from plexora.plugins.segquant.server import runtime

_lock = threading.Lock()
_procs: dict[str, subprocess.Popen] = {}
_queue: list[str] = []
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
        while _queue:
            job_id = _queue.pop(0)
            folder = _folder(job_id)
            if (folder / "CANCEL").exists():
                (folder / "result.json").write_text(json.dumps({"state": "cancelled"}), encoding="utf-8")
                continue
            exe, _ = runtime.python()
            if exe is None:
                (folder / "result.json").write_text(json.dumps(
                    {"state": "failed", "error": "Segmentation is not set up."}), encoding="utf-8")
                continue
            log = open(folder / "worker.log", "w", encoding="utf-8")  # noqa: SIM115 - the child owns it
            proc = subprocess.Popen([exe, str(runtime.WORKER), "--run", str(folder)],
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                    env=runtime.child_env(), **runtime.popen_kwargs())
            log.close()
            _procs[job_id] = proc
            threading.Thread(target=_reap, args=(job_id, proc), daemon=True,
                             name=f"segquant-{job_id}").start()
            return


def _reap(job_id: str, proc: subprocess.Popen):
    proc.wait()
    try:
        from plexora.plugins.segquant.server import attach

        attach.automatically(get(job_id), _folder(job_id))
    except Exception:  # noqa: BLE001 - the run's files stay; the page can still attach them
        logging.getLogger(__name__).exception("segquant: could not attach %s", job_id)
    _pump()


def get(job_id: str) -> dict:
    folder = _folder(job_id)
    spec = _read(folder / "job.json")
    if spec is None:
        raise KeyError(job_id)
    status = _read(folder / "status.json") or {}
    result = _read(folder / "result.json")
    out = {"id": job_id, "project": spec.get("project"), "label": spec.get("label"),
           "createdAt": spec.get("createdAt"),
           "model": spec.get("model"), "outputs": spec.get("planned")}
    with _lock:
        queued = job_id in _queue
        proc = _procs.get(job_id)
    if result is not None:
        out.update(state=result.get("state"), error=result.get("error"), errorType=result.get("type"),
                   files=result.get("files") or {})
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
