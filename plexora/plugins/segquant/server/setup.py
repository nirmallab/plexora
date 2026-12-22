"""Set up segmentation from the page: install, check, download InstanSeg.

The page used to answer "not set up" with a pip line to type. Now one button
does it in the background, in three stages:

1. **Install.** pip installs what is missing into a folder of Plexora's own,
   `paths.segment_runtime_dir()/site`, never into the Python Plexora runs in:
   the desktop app's is read-only, and a lab's environment is not ours to
   change. With SCIMAP Pro's `im` already importable here only the `segment`
   extra's own requirements (torch) are installed; otherwise
   `scimappro[segment]` with everything it needs. pip writes to a fresh
   folder that replaces the old one only when it finished, so a failed or
   cancelled install leaves the last good one in place.
2. **Check.** The worker starts on the new folder and must import
   `scimappro.im` and torch.
3. **InstanSeg.** Its weights are downloaded, so the first preview does not
   stop to fetch them (owner, 2026-12-13).

One setup runs at a time. The runtime folder is found by `runtime.python()`,
after `PLEXORA_SEGMENT_PYTHON` and Settings, before this interpreter.
"""

from __future__ import annotations

import collections
import importlib.metadata
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

#: The first SCIMAP Pro with sm.im. Installed when this Python has none.
MIN_SCIMAPPRO = "0.1.40"
DEFAULT_MODEL = "instanseg-fluorescence"
#: torch 2.16 no longer has `torch.jit.load`, through which SCIMAP Pro loads
#: InstanSeg's TorchScript weights: a setup that took the newest torch
#: finished, then every preview failed with "module 'torch.jit' has no
#: attribute 'load'" (2026-12-21). SCIMAP Pro reads TorchScript on 2.16 from
#: scimappro a631318 (2026-12-22, after 0.1.45): once a release with it is
#: out, raise MIN_SCIMAPPRO to that release and drop this cap.
TORCH_CAP = "torch<2.16"
STAGES = (
    ("install", "Install PyTorch and SCIMAP Pro's segmentation"),
    ("check", "Check that it loads"),
    ("model", "Download InstanSeg"),
)
_LOG_LINES = 200

_lock = threading.Lock()
_job: "SetupJob | None" = None


def runtime_dir() -> Path:
    from plexora import paths

    return paths.segment_runtime_dir()


def site_dir() -> Path:
    """The folder the worker puts first on its path once setup has finished."""
    return runtime_dir() / "site"


def installed() -> bool:
    return (site_dir() / ".complete").is_file()


def _has_im_here() -> bool:
    try:
        return importlib.util.find_spec("scimappro.im") is not None
    except (ImportError, ValueError):
        return False


def _segment_extra() -> list[str]:
    """The `segment` extra's requirements of the SCIMAP Pro installed here."""
    out = []
    for line in importlib.metadata.requires("scimappro") or []:
        requirement, _, marker = line.partition(";")
        if re.search(r"""extra\s*==\s*["']segment["']""", marker):
            out.append(requirement.strip())
    return out


def requirements() -> list[str]:
    """What pip is asked for: torch when SCIMAP Pro's sm.im is already here,
    else SCIMAP Pro itself with the segment extra.

    `PLEXORA_SEGMENT_REQUIREMENT` replaces both, for testing an unreleased
    SCIMAP Pro: `scimappro[segment] @ git+file:///path/to/scimappro@main`
    builds it from a clean copy of that branch."""
    override = os.environ.get("PLEXORA_SEGMENT_REQUIREMENT", "").strip()
    if override:
        return [override]
    if _has_im_here():
        extra = _segment_extra()
        if extra:
            return [*extra, TORCH_CAP]
    return [f"scimappro[segment]>={MIN_SCIMAPPRO}", TORCH_CAP]


def pip_command(target: Path, specs: list[str]) -> list[str]:
    """argv installing `specs` into `target`, with pip, or uv where this
    Python has no pip (a uv-made venv)."""
    if importlib.util.find_spec("pip") is None and shutil.which("uv"):
        return [shutil.which("uv"), "pip", "install", "--python", sys.executable,
                "--target", str(target), *specs]
    return [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
            "--no-input", "--target", str(target), *specs]


#: pip's lines worth showing while it works.
_SHOWN = re.compile(r"^(Collecting|Downloading|Installing|Successfully|Building|ERROR|error)", re.I)


def _pip_failure(log: list[str], code: int, specs: list[str]) -> str:
    """pip's failure as one sentence for the page; the whole output stays in the log."""
    last = next((l.strip() for l in reversed(log) if l.strip().lower().startswith("error")), "")
    if "no matching distribution" in last.lower() and any(s.startswith("scimappro") for s in specs):
        return (f"No SCIMAP Pro with segmentation is published yet ({MIN_SCIMAPPRO} or newer is needed). "
                "Use your own Python with SCIMAP Pro's segmentation meanwhile.")
    if "no matching distribution" in last.lower():
        return f"pip found no version of {', '.join(specs)} for this computer."
    if last:
        return last[6:].strip() if last.lower().startswith("error:") else last
    return f"pip stopped with exit code {code}."


class SetupJob:
    def __init__(self):
        self.state = "running"
        self.stage = "install"
        self.stages = {key: "waiting" for key, _ in STAGES}
        self.line = ""
        self.log = collections.deque(maxlen=_LOG_LINES)
        self.error = None
        self.started = time.time()
        self.finished = None
        self.requirements = requirements()
        self._proc = None
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, name="segquant-setup", daemon=True)

    # -- the stages -------------------------------------------------------------

    def _install(self):
        root = runtime_dir()
        root.mkdir(parents=True, exist_ok=True)
        partial = root / f"site.partial-{os.getpid()}-{int(self.started)}"
        shutil.rmtree(partial, ignore_errors=True)
        argv = pip_command(partial, self.requirements)
        self.log.append("$ " + " ".join(argv))
        env = dict(os.environ, PIP_NO_INPUT="1", PYTHONUNBUFFERED="1")
        from plexora.plugins.segquant.server.runtime import popen_kwargs

        # stdin=DEVNULL: in the desktop app this process's stdin is the shell's
        # lifeline pipe, and a pip that inherited it hung at start (_lifetime).
        self._proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, bufsize=1, env=env,
                                      **popen_kwargs())
        for raw in self._proc.stdout:
            line = raw.rstrip()
            if not line:
                continue
            self.log.append(line)
            if _SHOWN.match(line.strip()):
                self.line = line.strip()[:160]
        code = self._proc.wait()
        self._proc = None
        if self._cancel.is_set():
            shutil.rmtree(partial, ignore_errors=True)
            raise _Cancelled()
        if code != 0:
            shutil.rmtree(partial, ignore_errors=True)
            raise RuntimeError(_pip_failure(list(self.log), code, self.requirements))
        (partial / ".complete").write_text(" ".join(self.requirements) + "\n")
        final = site_dir()
        old = root / f"site.old-{int(time.time())}"
        if final.exists():
            final.rename(old)
        partial.rename(final)
        shutil.rmtree(old, ignore_errors=True)

    def _check(self):
        from plexora.plugins.segquant.server import runtime

        runtime.worker().stop()
        runtime.forget_models()
        status = runtime.status()
        if not status.get("ready"):
            raise RuntimeError(status.get("error") or "The installed packages do not load.")

    def _model(self):
        from plexora.plugins.segquant.server import runtime

        runtime.worker().call("install", {"model": DEFAULT_MODEL}, timeout=1800)
        runtime.forget_models()

    def _run(self):
        steps = {"install": self._install, "check": self._check, "model": self._model}
        try:
            for key, _ in STAGES:
                if self._cancel.is_set():
                    raise _Cancelled()
                self.stage = key
                self.stages[key] = "running"
                if key == "install" and not self.requirements:
                    self.stages[key] = "done"
                    continue
                steps[key]()
                self.stages[key] = "done"
            self.state = "done"
        except _Cancelled:
            self.stages[self.stage] = "cancelled"
            self.state = "cancelled"
        except Exception as error:  # noqa: BLE001 - shown on the page as it is
            self.stages[self.stage] = "failed"
            self.state = "failed"
            self.error = str(error) or type(error).__name__
            self.log.append(f"{type(error).__name__}: {error}")
        finally:
            self.finished = time.time()
            try:
                from plexora.plugins.scimap.server import licence

                licence.forget()  # SCIMAP Pro may have arrived with this install
            except Exception:  # noqa: BLE001
                pass

    def start(self):
        self._thread.start()

    def cancel(self):
        self._cancel.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "stage": self.stage,
            "stages": [{"key": k, "label": label, "state": self.stages[k]} for k, label in STAGES],
            "line": self.line,
            "error": self.error,
            "log": list(self.log)[-40:],
            "requirements": self.requirements,
            "seconds": round((self.finished or time.time()) - self.started),
        }


class _Cancelled(Exception):
    pass


def start() -> dict:
    global _job
    with _lock:
        if _job is not None and _job.state == "running":
            return _job.snapshot()
        _job = SetupJob()
        _job.start()
        return _job.snapshot()


def snapshot() -> dict | None:
    return _job.snapshot() if _job is not None else None


def cancel() -> dict | None:
    if _job is not None and _job.state == "running":
        _job.cancel()
    return snapshot()


def reset_for_tests():
    global _job
    if _job is not None and _job.state == "running":
        _job.cancel()
        _job._thread.join(timeout=10)  # noqa: SLF001
    _job = None
