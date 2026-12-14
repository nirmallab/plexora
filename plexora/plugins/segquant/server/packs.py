"""Models SCIMAP Pro does not download, installed by Plexora with one click.

Owner, 2026-12-13: Cellpose-SAM, Cellpose 3, StarDist and CellSAM install with
a button once the person ticks "I have a licence to use these weights"; the
licence shows small beside it. Mesmer stays manual: DeepCell needs Python 3.10
or older, which is another environment.

Each model family is a PACK, its own folder beside the segmentation runtime:

    <runtime>/models/<pack>/site/       the package and what it needs that the
                                        runtime lacks (never torch again)
    <runtime>/models/<pack>/weights/    the weights, from the official source
    <runtime>/models/<pack>/pack.json   what was installed, and when

A pack goes on the worker's PYTHONPATH after the runtime, so the runtime's own
torch and numpy win. Cellpose 3 and Cellpose 4 are both `cellpose`, so a worker
holds one of the two: `paths_for(model)` picks the one the model needs and the
worker restarts to swap (runtime.Worker).

Installing never touches the runtime or the Python Plexora runs in: pip is first
asked what it WOULD install with the runtime on its path (a dry-run report), and
exactly that list then goes into the pack with `--target --no-deps`. (A plain
`--prefix` install would uninstall an older copy it finds in Plexora's own
environment to upgrade it.)

The weights are fetched where each package's own code fetches them (Cellpose's
`_MODEL_URL`, the StarDist model releases, CellSAM's users.deepcell.org with
the person's token), then registered with SCIMAP Pro (`models("register")`),
which records them for that listed model.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

PACKS = {
    "cellpose4": {"title": "Cellpose 4", "packages": ["cellpose>=4,<5"], "imports": "cellpose"},
    "cellpose3": {"title": "Cellpose 3", "packages": ["cellpose==3.0.9"], "imports": "cellpose"},
    "stardist": {"title": "StarDist", "packages": ["stardist", "tensorflow"], "imports": "stardist"},
    "cellsam": {"title": "CellSAM", "packages": ["git+https://github.com/vanvalenlab/cellSAM.git"],
                "imports": "cellSAM"},
}

#: Packs that provide the same import name: one worker holds one of them.
CONFLICTS = [{"cellpose4", "cellpose3"}]

_STARDIST = "https://github.com/stardist/stardist-models/releases/download/v0.1/"

#: model id -> its pack and its weights. `url` is where the package's own code
#: downloads them from; `unzip` extracts a model folder; `fetch` runs the
#: package's own downloader (CellSAM, behind a token).
MODELS = {
    "cellpose": {"pack": "cellpose4", "weights": {
        "url": "https://huggingface.co/mouseland/cellpose-sam/resolve/main/cpsam", "file": "cpsam"}},
    "cellpose3-cyto3": {"pack": "cellpose3", "weights": {
        "url": "https://www.cellpose.org/models/cyto3", "file": "cyto3"}},
    "cellpose3-nuclei": {"pack": "cellpose3", "weights": {
        "url": "https://www.cellpose.org/models/nucleitorch_0", "file": "nucleitorch_0"}},
    "stardist-versatile-fluo": {"pack": "stardist", "weights": {
        "url": _STARDIST + "python_2D_versatile_fluo.zip", "file": "2D_versatile_fluo", "unzip": True}},
    "stardist-versatile-he": {"pack": "stardist", "weights": {
        "url": _STARDIST + "python_2D_versatile_he.zip", "file": "2D_versatile_he", "unzip": True}},
    "cellsam": {"pack": "cellsam", "token": {"name": "DeepCell access token",
                                             "where": "https://users.deepcell.org"},
                "weights": {"fetch": "cellsam", "file": "cellsam_general.pt"}},
}

#: Models that cannot be one click, and why (shown instead of the button).
MANUAL = {
    "mesmer": "DeepCell, which runs Mesmer, needs Python 3.10 or older, so Mesmer runs in an "
              "environment of its own (SCIMAPPRO_MESMER_PYTHON). Follow the steps below.",
}

STAGES = [("packages", "Installing the package"), ("weights", "Downloading the weights"),
          ("register", "Adding it to SCIMAP Pro")]
_LOG_LINES = 400
_SHOWN = re.compile(r"^(Collecting|Downloading|Installing|Successfully|Building|ERROR|error)", re.I)


# -- where things are --------------------------------------------------------------


def root() -> Path:
    from plexora.plugins.segquant.server import setup

    return setup.runtime_dir() / "models"


def pack_dir(pack: str) -> Path:
    if pack not in PACKS:
        raise KeyError(pack)
    return root() / pack


def pack_site(pack: str) -> Path:
    return pack_dir(pack) / "site"


def pack_installed(pack: str) -> bool:
    return (pack_dir(pack) / "pack.json").is_file() and pack_site(pack).is_dir()


def installed_packs() -> list[str]:
    return [p for p in PACKS if pack_installed(p)]


def paths_for(model: str | None = None, holding: list[str] | None = None) -> list[str]:
    """The pack folders a worker running `model` needs on its path.

    Every installed pack, except that of two conflicting packs only one is
    taken: the model's own, else the one the worker already holds, else the
    first installed. Packs come after the runtime on the path.
    """
    wanted = MODELS.get(model or "", {}).get("pack")
    chosen = []
    for pack in installed_packs():
        rivals = next((group - {pack} for group in CONFLICTS if pack in group), set())
        rivals = {r for r in rivals if pack_installed(r)}
        if rivals:
            if wanted in rivals:
                continue
            if wanted != pack and any(str(pack_site(r)) in (holding or []) for r in rivals):
                continue
            if wanted != pack and any(r in chosen for r in rivals):
                continue
        chosen.append(pack)
    return [str(pack_site(p)) for p in chosen]


def describe(model: dict) -> dict:
    """What the page needs to offer one click for a listed model."""
    mid = model.get("id")
    if mid in MANUAL:
        return {"oneClick": False, "manual": MANUAL[mid]}
    recipe = MODELS.get(mid)
    if not recipe:
        return {"oneClick": False}
    pack = recipe["pack"]
    return {"oneClick": True, "pack": pack, "packTitle": PACKS[pack]["title"],
            "packInstalled": pack_installed(pack), "token": recipe.get("token")}


# -- the install ---------------------------------------------------------------------


class _Cancelled(Exception):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class GetJob:
    """One model, start to finish: its pack (unless there), its weights, the registration."""

    def __init__(self, model: dict, token: str | None = None):
        recipe = MODELS[model["id"]]
        self.model = model
        self.recipe = recipe
        self.pack = recipe["pack"]
        self._token = token or None  # in memory only, for the child that downloads; never written
        self.state = "running"
        self.stage = STAGES[0][0]
        self.stages = {key: "waiting" for key, _ in STAGES}
        self.line = ""
        self.fraction = None
        self.log = collections.deque(maxlen=_LOG_LINES)
        self.error = None
        self.note = None
        self.started = time.time()
        self.finished = None
        self._proc = None
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"segquant-get-{model['id']}", daemon=True)

    # -- helpers ------------------------------------------------------------------

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "<token>") if self._token else text

    def _say(self, line: str):
        line = self._scrub(line.rstrip())
        if not line:
            return
        self.log.append(line)
        if _SHOWN.match(line.strip()):
            self.line = line.strip()[:160]

    def _child(self, argv: list[str], env: dict) -> int:
        from plexora.plugins.segquant.server.runtime import popen_kwargs

        self._say("$ " + " ".join(argv))
        self._proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                      bufsize=1, env=env, **popen_kwargs())
        for raw in self._proc.stdout:
            self._say(raw)
        code = self._proc.wait()
        self._proc = None
        if self._cancel.is_set():
            raise _Cancelled()
        return code

    def _pip_env(self) -> dict:
        from plexora.plugins.segquant.server import runtime

        # The segmentation Python's own path (the runtime, for Plexora's set-up
        # one), with no pack on it: pip plans only what that Python lacks.
        env = runtime.child_env(extra=[])
        env["PYTHONPATH"] = os.pathsep.join(p for p in env.get("PYTHONPATH", "").split(os.pathsep)
                                            if p and str(root()) not in p)
        env.update(PIP_NO_INPUT="1", PYTHONUNBUFFERED="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
        return env

    def _python(self) -> str:
        from plexora.plugins.segquant.server import runtime

        exe = runtime.python()[0]
        if not exe:
            raise RuntimeError("Segmentation is not set up.")
        return exe

    def _has_pip(self, exe: str) -> bool:
        from plexora.plugins.segquant.server.runtime import popen_kwargs

        return subprocess.run([exe, "-c", "import pip"], capture_output=True, env=self._pip_env(),
                              **popen_kwargs()).returncode == 0

    def _plan(self, exe: str, specs: list[str], scratch: Path) -> list[str]:
        """Exact pins of what installing `specs` would add to this Python."""
        from plexora.plugins.segquant.server.setup import _pip_failure

        if self._has_pip(exe):
            report = scratch / "report.json"
            code = self._child([exe, "-m", "pip", "install", "--dry-run", "--quiet", "--report", str(report),
                                "--prefix", str(scratch / "prefix"), *specs], self._pip_env())
            if code != 0:
                raise RuntimeError(_pip_failure(list(self.log), code, specs))
            pins = []
            for item in json.loads(report.read_text(encoding="utf-8")).get("install") or []:
                meta, info = item.get("metadata") or {}, item.get("download_info") or {}
                vcs = info.get("vcs_info") or {}
                pins.append(f"{meta['name']} @ git+{info['url']}@{vcs['commit_id']}" if vcs.get("commit_id")
                            else f"{meta['name']}=={meta['version']}")
            return pins
        uv = shutil.which("uv")
        if not uv:
            raise RuntimeError("The segmentation Python has no pip, and uv is not on this computer.")
        start = len(self.log)
        code = self._child([uv, "pip", "install", "--python", exe, "--dry-run", *specs], self._pip_env())
        if code != 0:
            raise RuntimeError(_pip_failure(list(self.log), code, specs))
        lines = list(self.log)[start:]
        return [line.strip()[2:].strip() for line in lines if line.strip().startswith("+ ")]

    def _install_pins(self, exe: str, pins: list[str], target: Path) -> int:
        if self._has_pip(exe):
            return self._child([exe, "-m", "pip", "install", "--no-deps", "--target", str(target), *pins], self._pip_env())
        return self._child([shutil.which("uv"), "pip", "install", "--python", exe, "--no-deps", "--target", str(target), *pins],
                           self._pip_env())

    # -- the stages ---------------------------------------------------------------

    def _packages(self):
        if pack_installed(self.pack):
            return
        from plexora.plugins.segquant.server.setup import _pip_failure

        specs = PACKS[self.pack]["packages"]
        exe = self._python()
        folder = pack_dir(self.pack)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="plan-", dir=folder) as scratch:
            pins = self._plan(exe, specs, Path(scratch))
        self._say("Plan: " + ", ".join(pins))
        partial = folder / f"site.partial-{os.getpid()}-{int(self.started)}"
        shutil.rmtree(partial, ignore_errors=True)
        if pins:
            code = self._install_pins(exe, pins, partial)
            if code != 0:
                shutil.rmtree(partial, ignore_errors=True)
                raise RuntimeError(_pip_failure(list(self.log), code, specs))
        else:
            partial.mkdir(parents=True)
        site = pack_site(self.pack)
        shutil.rmtree(site, ignore_errors=True)
        partial.rename(site)
        # It loads, beside the runtime, in a child: a broken install says so here, not in the first preview.
        from plexora.plugins.segquant.server import runtime

        env = runtime.child_env(extra=[str(site)])
        code = self._child([exe, "-c", f"import {PACKS[self.pack]['imports']}"], env)
        if code != 0:
            shutil.rmtree(site, ignore_errors=True)
            raise RuntimeError(f"{PACKS[self.pack]['title']} was installed but does not load: {self.line or 'see the log'}")
        (pack_dir(self.pack) / "pack.json").write_text(json.dumps(
            {"pack": self.pack, "packages": specs, "installed": pins, "at": time.time()}, indent=1), encoding="utf-8")

    def _download(self, url: str, target: Path):
        part = target.with_name(target.name + ".part")
        request = urllib.request.Request(url, headers={"User-Agent": "Plexora"})
        with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:  # noqa: S310 - fixed https URLs
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if self._cancel.is_set():
                    out.close()
                    part.unlink(missing_ok=True)
                    raise _Cancelled()
                block = response.read(1 << 20)
                if not block:
                    break
                out.write(block)
                done += len(block)
                self.fraction = done / total if total else None
                self.line = f"{done / 1e6:,.0f} of {total / 1e6:,.0f} MB" if total else f"{done / 1e6:,.0f} MB"
        os.replace(part, target)

    def _weights(self) -> Path:
        spec = self.recipe["weights"]
        folder = pack_dir(self.pack) / "weights"
        folder.mkdir(parents=True, exist_ok=True)
        if spec.get("fetch") == "cellsam":
            return self._cellsam(folder, spec)
        target = folder / spec["file"]
        if spec.get("unzip"):
            if not (target / "config.json").is_file():
                archive = folder / (spec["file"] + ".zip")
                self._download(spec["url"], archive)
                shutil.rmtree(target, ignore_errors=True)
                with zipfile.ZipFile(archive) as zipped:
                    zipped.extractall(target)
                archive.unlink(missing_ok=True)
                # Some archives hold the model folder one level down.
                inner = next((p.parent for p in target.rglob("config.json")), target)
                if inner != target:
                    holding = folder / (spec["file"] + ".tmp")
                    inner.rename(holding)
                    shutil.rmtree(target)
                    holding.rename(target)
            return target
        if not target.is_file():
            self._download(spec["url"], target)
        known = (self.model.get("source") or {}).get("knownWeightsSha256") or []
        if known and _sha256(target) not in known:
            self.note = ("These weights differ from the ones SCIMAP Pro's licence review looked at; "
                         "the source may have published a newer version.")
        return target

    def _cellsam(self, folder: Path, spec: dict) -> Path:
        """CellSAM's own downloader, with the person's token in the child's environment only."""
        if not self._token:
            raise RuntimeError("CellSAM's weights need a DeepCell access token.")
        home = pack_dir(self.pack) / "home"
        found = list(home.rglob(spec["file"])) if home.exists() else []
        if not found:
            from plexora.plugins.segquant.server import runtime

            env = runtime.child_env(extra=[str(pack_site(self.pack))])
            env.update(DEEPCELL_ACCESS_TOKEN=self._token, HOME=str(home), USERPROFILE=str(home))
            home.mkdir(parents=True, exist_ok=True)
            self.line = "Asking users.deepcell.org for the weights"
            code = self._child([self._python(), "-c", "from cellSAM.model import get_model; get_model()"], env)
            found = list(home.rglob(spec["file"]))
            if code != 0 or not found:
                last = next((l for l in reversed(self.log) if "token" in l.lower() or "error" in l.lower()), "")
                raise RuntimeError(last.strip() or "CellSAM's weights could not be downloaded.")
        target = folder / spec["file"]
        shutil.copyfile(found[0], target)
        return target

    def _register(self, weights: Path):
        from plexora.plugins.segquant.server import runtime

        runtime.worker().call("register", {"model": self.model["id"], "path": str(weights)}, timeout=600)
        terms = runtime.worker().call("terms", {"model": self.model["id"]}, timeout=120) or {}
        # The tick on the page is the person's acknowledgement of these terms.
        if terms.get("needsAcknowledgement") and not terms.get("acknowledged") and terms.get("termsId"):
            runtime.worker().call("acknowledge", {"model": self.model["id"], "termsId": terms["termsId"]}, timeout=120)
        runtime.forget_models()

    def _run(self):
        try:
            weights = None
            for key, _ in STAGES:
                if self._cancel.is_set():
                    raise _Cancelled()
                self.stage = key
                self.stages[key] = "running"
                self.fraction = None
                if key == "packages":
                    self._packages()
                elif key == "weights":
                    weights = self._weights()
                else:
                    self._register(weights)
                self.stages[key] = "done"
            self.state = "done"
        except _Cancelled:
            self.stages[self.stage] = "cancelled"
            self.state = "cancelled"
        except Exception as error:  # noqa: BLE001 - shown on the page as it is
            self.stages[self.stage] = "failed"
            self.state = "failed"
            self.error = self._scrub(str(error) or type(error).__name__)
            self.log.append(self._scrub(f"{type(error).__name__}: {error}"))
        finally:
            self._token = None
            self.finished = time.time()

    def start(self):
        self._thread.start()

    def cancel(self):
        self._cancel.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def snapshot(self) -> dict:
        return {
            "model": self.model["id"], "pack": self.pack, "state": self.state, "stage": self.stage,
            "stages": [{"key": k, "label": label, "state": self.stages[k]} for k, label in STAGES],
            "line": self.line, "fraction": self.fraction, "error": self.error, "note": self.note,
            "log": list(self.log)[-40:], "seconds": round((self.finished or time.time()) - self.started),
        }


_lock = threading.Lock()
_job: GetJob | None = None


def start(model: dict, token: str | None = None) -> dict:
    global _job
    with _lock:
        if _job is not None and _job.state == "running":
            if _job.model["id"] != model["id"]:
                raise RuntimeError(f"{_job.model.get('title') or _job.model['id']} is still installing.")
            return _job.snapshot()
        _job = GetJob(model, token)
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
