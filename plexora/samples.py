"""Sample projects a new user can open with one press: what they are, where they come from, and putting
one into this Plexora.

A sample is one `.plexora` file (a whole project, image included) pinned here by size and sha256, made by
`tools/samples/build_exemplar.py` and hosted with Plexora's other public files. Opening it downloads the
file into the data folder's `Example data/`, checks it, and imports it with the ordinary project import
(server/models/bundles.py), so it arrives as a project like any other and can be deleted like one.

On the website the page fetches the file itself and hands it to the import dialog
(services/tutorials.js); everything here is for a Plexora with its own disk.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from plexora import links, paths

#: Where the files are, and the variable that names a mirror instead (for a firewalled site, or a test).
BASE_URL = links.SAMPLES_URL
ENV_URL = "PLEXORA_SAMPLES_URL"

#: The samples, by id. `bytes` and `sha256` pin the file; a download that differs is thrown away.
SAMPLES = {
    "exemplar-001": {
        "title": "exemplar-001",
        "summary": "A 12-channel CyCIF image of human tissue from the MCMICRO exemplar data, with its "
                   "cell segmentation and a table of 11,201 cells.",
        "file": "exemplar-001.plexora",
        "path": "exemplar-001/v1/",
        "bytes": 48383420,
        "sha256": "d615d4f909a3bdd5e6ec5e9457d5b95e9d62d5acca880924d82ff44fd039c9ea",
        "attribution": "",
    },
}

_job_lock = threading.Lock()
_job: dict = {"state": "idle"}
_cancel = threading.Event()


class UnknownSample(KeyError):
    pass


def base_url(sample_id: str) -> str:
    from plexora.vision import model_files

    return model_files.release_base(BASE_URL, ENV_URL) + SAMPLES[sample_id]["path"]


def folder() -> Path:
    """Where sample files are kept: a plain name, as the first-run tour opens it in the file browser."""
    return paths.data_root() / "Example data"


def local_file(sample_id: str):
    """The sample's file here, once downloaded; else None (checked by size, not by hash, for speed)."""
    path = folder() / SAMPLES[sample_id]["file"]
    try:
        return str(path) if path.stat().st_size == SAMPLES[sample_id]["bytes"] else None
    except OSError:
        return None


def _recorded() -> dict:
    stored = paths.read_settings().get("samples")
    return stored if isinstance(stored, dict) else {}


def installed(sample_id: str):
    """The project this sample was imported as, while it still exists; else None."""
    name = _recorded().get(sample_id)
    if not name:
        return None
    from plexora import get_config_names

    return name if name in get_config_names() else None


def describe() -> dict:
    """Every sample with its size and whether it is here already, and the running job."""
    with _job_lock:
        job = dict(_job)
    out = []
    for sid, sample in SAMPLES.items():
        out.append({"id": sid, "title": sample["title"], "summary": sample["summary"],
                    "bytes": sample["bytes"], "attribution": sample["attribution"],
                    "sha256": sample["sha256"], "file": sample["file"],
                    "project": installed(sid), "url": base_url(sid) + sample["file"],
                    "local": local_file(sid)})
    return {"samples": out, "job": job, "available": True, "folder": str(folder())}


def _set(**fields):
    with _job_lock:
        _job.update(fields)


def _run(sample_id: str, fresh: bool, fetch_only: bool = False):
    from plexora.server.models import bundles
    from plexora.vision import model_files

    sample = SAMPLES[sample_id]
    files = {sample["file"]: {"sha256": sample["sha256"], "bytes": sample["bytes"]}}
    try:
        _set(state="downloading", done=0, total=sample["bytes"], error=None, project=None)
        model_files.download(folder(), files, base_url(sample_id),
                             progress=lambda done, total, _name: _set(done=done, total=total),
                             cancelled=_cancel.is_set)
        if fetch_only:
            _set(state="fetched", path=str(folder() / sample["file"]))
            return
        _set(state="importing")
        bundle = folder() / sample["file"]
        if fresh:
            name = bundles.import_bundle(str(bundle))
        else:
            result = bundles.apply(str(bundle))
            projects = result.get("projects") or []
            name = projects[0].get("target") if projects else None
        if not name:
            raise RuntimeError("the sample could not be imported")
        with paths.settings_lock():
            settings = paths.read_settings()
            recorded = settings.get("samples") if isinstance(settings.get("samples"), dict) else {}
            settings["samples"] = {**recorded, sample_id: name}
            paths.write_settings(settings)
        _set(state="done", project=name)
    except model_files.DownloadCancelled:
        _set(state="cancelled")
    except Exception as exc:  # noqa: BLE001 -- the page shows the reason; nothing half-made is kept
        _set(state="failed", error=str(exc) or exc.__class__.__name__)


def install(sample_id: str, *, fresh: bool = False, fetch_only: bool = False) -> dict:
    """Start putting the sample into this Plexora (or say where it already is). Returns the job.
    `fetch_only` downloads the file into `folder()` and stops there (the tour then opens it with Browse)."""
    if sample_id not in SAMPLES:
        raise UnknownSample(sample_id)
    if fetch_only and local_file(sample_id):
        with _job_lock:
            if _job.get("state") not in ("downloading", "importing"):
                _job.clear()
                _job.update(state="fetched", sample=sample_id, path=local_file(sample_id), done=0, total=0)
            return dict(_job)
    existing = None if (fresh or fetch_only) else installed(sample_id)
    with _job_lock:
        if _job.get("state") in ("downloading", "importing"):
            return dict(_job)
        if existing:
            _job.clear()
            _job.update(state="done", sample=sample_id, project=existing, done=0, total=0)
            return dict(_job)
        _job.clear()
        _job.update(state="downloading", sample=sample_id, done=0, total=SAMPLES[sample_id]["bytes"])
    _cancel.clear()
    threading.Thread(target=_run, args=(sample_id, fresh, fetch_only), name=f"sample-{sample_id}", daemon=True).start()
    return describe()["job"]


def cancel() -> dict:
    _cancel.set()
    return describe()["job"]


def on_website() -> bool:
    return os.environ.get("PLEXORA_BACKEND") == "browser"


__all__ = ["SAMPLES", "UnknownSample", "base_url", "cancel", "describe", "folder", "install", "installed",
           "local_file"]
