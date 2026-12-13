"""Which Python runs sm.im, and the one worker kept warm for previews.

The interpreter is resolved in this order:

1. `PLEXORA_SEGMENT_PYTHON` -- a node, an HPC module, a CUDA conda env.
2. The `python` saved under Settings (`segquant.python`).
3. This interpreter with the folder Set up segmentation installed
   (`setup.site_dir()`) first on the worker's path.
4. This interpreter, when it imports `scimappro.im` and torch.

None of them means "Set up segmentation": the page offers the button that
installs it (`setup`). Plexora's own process never imports torch.

`PLEXORA_SEGMENT_PYTHONPATH`, when set, is put in front of the worker's
PYTHONPATH (a SCIMAP Pro checkout that is not installed).
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

WORKER = Path(__file__).resolve().parent.parent / "worker.py"
INSTALL_LINE = 'pip install "scimappro[segment]"'  # for a Python of the person's own
IDLE_SECONDS = 600


def _settings() -> dict:
    from plexora import paths

    return dict(paths.read_settings().get("segquant") or {})


def _imports_here() -> bool:
    import importlib.util

    return bool(importlib.util.find_spec("torch")) and bool(importlib.util.find_spec("scimappro"))


def python() -> tuple[str | None, str]:
    """The segmentation interpreter and where it came from."""
    env = os.environ.get("PLEXORA_SEGMENT_PYTHON", "").strip()
    if env:
        return env, "PLEXORA_SEGMENT_PYTHON"
    saved = (_settings().get("python") or "").strip()
    if saved:
        return saved, "settings"
    from plexora.plugins.segquant.server import setup

    if setup.installed():
        return sys.executable, "setup"
    if _imports_here():
        return sys.executable, "plexora"
    return None, "none"


def child_env() -> dict:
    env = dict(os.environ)
    first = [os.environ.get("PLEXORA_SEGMENT_PYTHONPATH", "").strip()]
    if python()[1] == "setup":
        from plexora.plugins.segquant.server import setup

        first.append(str(setup.site_dir()))
    first = [p for p in first if p]
    if first:
        env["PYTHONPATH"] = os.pathsep.join([*first, *([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])])
    env.setdefault("PYTHONUNBUFFERED", "1")
    # The worker renders nothing; SCIMAP Pro must not try a notebook widget.
    env.setdefault("MPLBACKEND", "Agg")
    return env


def popen_kwargs() -> dict:
    try:
        from plexora._subprocess import popen_kwargs as core

        return dict(core())
    except Exception:  # noqa: BLE001 - only hides a console window on Windows
        return {}


class WorkerError(RuntimeError):
    """A request the worker answered with an error; `kind` is its exception type."""

    def __init__(self, message: str, kind: str = "RuntimeError"):
        super().__init__(message)
        self.kind = kind


class Worker:
    """One long-lived worker process, one request at a time.

    Previews are serialised on purpose: the model sits in one process and
    one GPU, and the latest request is the one the user is waiting for, so a
    caller passes `supersede` to drop a queued preview nobody will look at.
    """

    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._used = 0.0
        self._python = None
        self._hello = None
        self._generation = {}

    # -- lifecycle ----------------------------------------------------------

    def _start(self):
        exe, origin = python()
        if exe is None:
            raise WorkerError("Segmentation is not set up: no Python with SCIMAP Pro and torch.",
                              "NotSetUp")
        self._proc = subprocess.Popen(
            [exe, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL if not os.environ.get("PLEXORA_SEGMENT_DEBUG") else None,
            text=True, bufsize=1, env=child_env(), **popen_kwargs())
        self._python = (exe, origin)
        self._hello = None

    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    def idle_check(self):
        if self.alive() and time.monotonic() - self._used > IDLE_SECONDS and not self._lock.locked():
            with self._lock:
                self.stop()

    # -- requests -------------------------------------------------------------

    def call(self, op: str, args: dict | None = None, *, supersede: str | None = None,
             timeout: float = 3600):
        """Send one request and wait for its reply.

        With `supersede`, a call that is still waiting for the lock when a
        newer call with the same key arrives gives up with `Superseded`.
        """
        token = None
        if supersede:
            token = self._generation[supersede] = object()
        with self._lock:
            if supersede and self._generation.get(supersede) is not token:
                raise WorkerError("A newer request replaced this one.", "Superseded")
            if not self.alive() or python() != self._python:
                self.stop()
                self._start()
            ident = next(self._ids)
            self._used = time.monotonic()
            try:
                self._proc.stdin.write(json.dumps({"id": ident, "op": op, "args": args or {}}) + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as error:
                self.stop()
                raise WorkerError(f"The segmentation worker stopped: {error}", "WorkerDied") from error
            deadline = time.monotonic() + timeout
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    code = self._proc.poll()
                    self.stop()
                    raise WorkerError(f"The segmentation worker stopped (exit {code}).", "WorkerDied")
                try:
                    reply = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if reply.get("id") == ident:
                    break
                if time.monotonic() > deadline:  # pragma: no cover - a stuck worker
                    self.stop()
                    raise WorkerError("The segmentation worker did not answer.", "Timeout")
            self._used = time.monotonic()
        if not reply.get("ok"):
            raise WorkerError(reply.get("error") or "failed", reply.get("type") or "RuntimeError")
        return reply.get("result")

    def hello(self) -> dict:
        if self._hello is None or not self.alive():
            self._hello = self.call("hello")
        return self._hello


_worker = Worker()
_models_cache: dict = {}


def worker() -> Worker:
    return _worker


def status() -> dict:
    """What the page needs to know before anything runs: can it, and with what."""
    exe, origin = python()
    out = {"python": exe, "origin": origin, "install": INSTALL_LINE, "ready": False}
    if exe is None:
        return out
    try:
        hello = _worker.hello()
    except WorkerError as error:
        out["error"] = str(error)
        return out
    out.update(hello=hello)
    out["ready"] = bool(hello.get("im")) and bool(hello.get("torch"))
    if not hello.get("im"):
        out["error"] = hello.get("error") or "This SCIMAP Pro has no sm.im; update it."
    elif not hello.get("torch"):
        out["error"] = "torch is not installed in this Python."
    return out


def models(refresh: bool = False) -> list[dict]:
    exe = python()
    if refresh or _models_cache.get("python") != exe:
        _models_cache.update(python=exe, models=_worker.call("models"))
    return _models_cache["models"]


def forget_models():
    _models_cache.clear()
