"""Sample projects a new user can open with one press: what they are, where they come from, and putting
one into this Plexora.

A sample comes two ways, each pinned here by size and sha256 and hosted with Plexora's other public
files: a folder of the four files a user's own data would be (`tools/samples/build_exemplar_folder.py`),
and the same project as one `.plexora` file for the website (`tools/samples/build_exemplar.py`). Opening
it here downloads the example folder's zip into the data folder's `Example data/`, checks it, unpacks it into its own folder
(an image, its cell mask, its cell table and markers.csv) and imports that folder as the home page's
Folder > Browse would, so it arrives as a project like any other and can be deleted like one.

On the website the page fetches the file itself and hands it to the import dialog
(services/tutorials.js); everything here is for a Plexora with its own disk.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from plexora import links, paths

log = logging.getLogger(__name__)

#: Where the files are, and the variable that names a mirror instead (for a firewalled site, or a test).
BASE_URL = links.SAMPLES_URL
ENV_URL = "PLEXORA_SAMPLES_URL"

#: The samples, by id. `bytes` and `sha256` pin each file; a download that differs is thrown away.
#: `file` is the whole project as one `.plexora` file (the website imports it); `folder` is the same data
#: as the four files a user's own would be -- image, cell mask, cell table, markers.csv -- zipped, which
#: a Plexora with its own disk unpacks into `Example data/<name>/` for the tour to open with Browse.
SAMPLES = {
    "exemplar-001": {
        "title": "exemplar-001",
        "summary": "A 12-channel CyCIF image of human tissue from the MCMICRO exemplar data, with its "
                   "cell segmentation and a table of 11,201 cells.",
        "file": "exemplar-001.plexora",
        "path": "exemplar-001/v1/",
        "bytes": 36395396,
        "sha256": "338af5d6054b8f0f61c0cc9da4a3e679b758288890b10751c64d698e820696d0",
        "folder": {"name": "exemplar-001", "file": "exemplar-001.zip", "bytes": 74075769,
                   "sha256": "a359ed6d47a7117f14b98542d211c0f77c39ca58afb0b8ff367d1aa83a746a8a"},
        "attribution": "",
    },
}

#: Written into an unpacked example folder once every file is out of the zip.
_UNPACKED = ".plexora-sample"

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


def local_folder(sample_id: str):
    """The sample's unpacked folder here (image, mask, table, markers.csv); else None."""
    spec = SAMPLES[sample_id].get("folder")
    if not spec:
        return None
    path = folder() / spec["name"]
    return str(path) if (path / _UNPACKED).is_file() else None


def local_file(sample_id: str):
    """What the tour opens here: the unpacked folder (else None)."""
    return local_folder(sample_id)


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
        spec = sample.get("folder") or {}
        out.append({"id": sid, "title": sample["title"], "summary": sample["summary"],
                    "bytes": sample["bytes"], "attribution": sample["attribution"],
                    "sha256": sample["sha256"], "file": sample["file"],
                    "project": installed(sid), "url": base_url(sid) + sample["file"],
                    "folder_bytes": spec.get("bytes"), "folder_name": spec.get("name"),
                    "local": local_folder(sid)})
    return {"samples": out, "job": job, "available": True, "folder": str(folder())}


def _set(**fields):
    with _job_lock:
        _job.update(fields)


def _unpack(sample_id: str) -> str:
    """Download the folder's zip, check it, unpack it into `Example data/<name>/`; returns the folder."""
    import shutil
    import zipfile

    from plexora.vision import model_files

    spec = SAMPLES[sample_id]["folder"]
    target = folder() / spec["name"]
    if local_folder(sample_id):
        return str(target)
    files = {spec["file"]: {"sha256": spec["sha256"], "bytes": spec["bytes"]}}
    _set(state="downloading", done=0, total=spec["bytes"], error=None, project=None)
    model_files.download(folder(), files, base_url(sample_id),
                         progress=lambda done, total, _name: _set(done=done, total=total),
                         cancelled=_cancel.is_set)
    archive = folder() / spec["file"]
    _set(state="unpacking")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    prefix = spec["name"] + "/"
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            # Only the folder's own plain files, by their base names: nothing written outside it.
            if info.is_dir() or not info.filename.startswith(prefix):
                continue
            leaf = Path(info.filename[len(prefix):]).name
            if not leaf or leaf.startswith(".") or leaf != info.filename[len(prefix):]:
                continue
            with zf.open(info) as src, open(target / leaf, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
    (target / _UNPACKED).write_text(spec["sha256"], encoding="utf-8")
    archive.unlink(missing_ok=True)
    return str(target)


def example_of(paths_given) -> "str | None":
    """The sample whose unpacked folder these import paths are (all of them inside it), or None."""
    for sid, sample in SAMPLES.items():
        spec = sample.get("folder")
        if not spec:
            continue
        root = (folder() / spec["name"]).resolve()
        try:
            given = [Path(str(p)).resolve() for p in paths_given or ()]
        except (OSError, ValueError):
            continue
        if given and all(p == root or root in p.parents for p in given):
            return sid
    return None


def prepare(name: str, sample_id: str) -> None:
    """Answer, for a project made from the example folder, what each tool would otherwise ask on its
    first open -- the columns of markers.csv are the markers, every other column is metadata, the table
    is one image -- as the requirements dialog would. A tool tutorial on the example then opens straight
    into its tool. Best effort: a failure leaves the questions for the dialog."""
    import csv

    try:
        from plexora import app
        from plexora.server import plugins as registry
        from plexora.server.models.project import Project
        from plexora.server.routes import tool_routes

        root = folder() / SAMPLES[sample_id]["folder"]["name"]
        with open(root / "markers.csv", newline="", encoding="utf-8") as handle:
            markers = [row["marker_name"].strip() for row in csv.DictReader(handle) if row.get("marker_name")]
        table = next((p for p in root.glob("*.csv") if p.name != "markers.csv"), None)
        if table is None or not markers:
            return
        with open(table, newline="", encoding="utf-8") as handle:
            header = next(csv.reader(handle))
        project = Project.find(name)
        if project is None:
            return
        asked = set()
        for tool in ("gating", "cell_explorer", "qc", "roi", "figure_builder"):
            plugin = registry.find(app, tool)
            if plugin is None:
                continue
            for group in (plugin.requires.missing_from(project), plugin.requires.unconfirmed_from(project),
                          plugin.requires.optional_missing_from(project)):
                for item in group or ():
                    key = getattr(item, "key", None) or (item.get("key") if isinstance(item, dict) else None)
                    if key:
                        asked.add(key)
        payload = {"columns": {"markers": [c for c in header if c in markers],
                               "metadata": [c for c in header if c not in markers]},
                   "single_image": True, "confirm": sorted(asked)}
        Project.mutate(name, lambda p: tool_routes._apply(p, payload))
        error = tool_routes._reload_or_restore(name, project, keep_image=True)
        if error:
            log.warning("sample %s: the column answers were not kept: %s", name, error)
    except Exception:  # noqa: BLE001 -- the dialog asks instead
        log.exception("sample %s: answering the tools' questions", name)


def _run(sample_id: str, fresh: bool, fetch_only: bool = False):
    from plexora.server.models import import_sample as importer
    from plexora.vision import model_files

    try:
        path = _unpack(sample_id)
        if fetch_only:
            _set(state="fetched", path=path)
            return
        _set(state="importing", path=path)
        # The folder as the home page's Folder > Browse would bring it in: one sample, its image named
        # from markers.csv, with its mask and table.
        result = importer.import_sample([path], answers={}, name=SAMPLES[sample_id]["folder"]["name"])
        name = result.get("name") if isinstance(result, dict) else None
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
    `fetch_only` downloads and unpacks the example folder and stops there (the tour then opens it with
    Browse); otherwise the folder is imported as a project too."""
    if sample_id not in SAMPLES:
        raise UnknownSample(sample_id)
    if fetch_only and local_folder(sample_id):
        with _job_lock:
            if _job.get("state") not in ("downloading", "unpacking", "importing"):
                _job.clear()
                _job.update(state="fetched", sample=sample_id, path=local_folder(sample_id), done=0, total=0)
            return dict(_job)
    existing = None if (fresh or fetch_only) else installed(sample_id)
    with _job_lock:
        if _job.get("state") in ("downloading", "unpacking", "importing"):
            return dict(_job)
        if existing:
            _job.clear()
            _job.update(state="done", sample=sample_id, project=existing, done=0, total=0)
            return dict(_job)
        _job.clear()
        _job.update(state="downloading", sample=sample_id, done=0,
                    total=(SAMPLES[sample_id].get("folder") or {}).get("bytes") or 0)
    _cancel.clear()
    threading.Thread(target=_run, args=(sample_id, fresh, fetch_only), name=f"sample-{sample_id}", daemon=True).start()
    return describe()["job"]


def cancel() -> dict:
    _cancel.set()
    return describe()["job"]


def on_website() -> bool:
    return os.environ.get("PLEXORA_BACKEND") == "browser"


__all__ = ["SAMPLES", "UnknownSample", "base_url", "cancel", "describe", "folder", "install", "installed",
           "local_file", "local_folder", "example_of", "prepare"]
