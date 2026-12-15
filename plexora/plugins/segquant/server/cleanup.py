"""A deleted project takes the files its segmentation runs wrote with it.

A run writes beside the image by default (`project.outputs`): the cell and
nuclear masks, a Zarr of masks, the quantification table. They are Plexora's
work for that project, not the person's own files, so deleting the project
with its data removes them -- and the derived mask pyramids the viewer built
beside them, and the run's own folder (its log, its edit history, the copy
kept for Revert).

What is never removed:

- a file another project still reads (a mask or table it was pointed at);
- for a run that did not finish, a planned file that was already there
  before it started: that file is the person's, the run never replaced it;
- fine-tuned models (`kind: train`), which belong to no one project;
- a mask a run was given to measure (`kind: measure`): the person's file.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

_log = logging.getLogger(__name__)


#: What a run writes; anything else in its files record is a count, a note or an input.
OUTPUT_KINDS = ("cells", "nuclei", "masks", "store", "table")


def _real(path) -> str:
    return os.path.realpath(str(path))


def _in_use() -> set:
    """Every file a remaining project reads: its image, mask and table."""
    from plexora.server.models.project import all_projects

    used = set()
    for project in all_projects():
        for path in ((project.segmentation.source if project.segmentation else None),
                     (project.dataset.src if project.dataset else None),
                     (project.image.src if getattr(project, "image", None) else None),
                     (project.image.source if getattr(project, "image", None) else None)):
            if isinstance(path, (str, os.PathLike)) and path:
                used.add(_real(path))
    return used


def run_files(job: dict, spec: dict) -> list[str]:
    """The files a run wrote: what it reports when it finished, else what it
    planned and was not there before it started."""
    from plexora.plugins.segquant.server import attach

    # The run's own outputs only: a mask it was given to measure (inputCells,
    # inputNuclei) is the person's, and stays.
    files = {k: v for k, v in (job.get("files") or {}).items() if k in OUTPUT_KINDS}
    if job.get("state") != "done":
        planned = spec.get("planned") or {}
        before = {_real(p) for p in planned.get("exists") or ()}
        for key, path in (planned.get("files") or {}).items():
            if key not in files and _real(path) not in before:
                files[key] = path
    out = [str(p) for p in files.values() if isinstance(p, str) and p]
    mask, _ = attach.mask_and_table({**job, "files": files})
    masks = [str(p) for k, p in files.items() if p and k in ("cells", "nuclei")] + ([mask] if mask else [])
    from plexora.server.utils.segmentation_pyramid import MODE_FILLED, MODE_OUTLINES, derived_output_path

    for path in masks:
        for mode in (MODE_FILLED, MODE_OUTLINES):
            out.append(str(derived_output_path(path, mode=mode)))
    return list(dict.fromkeys(out))


def _remove(path: Path) -> bool:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)
    return not path.exists()


def _stopped(jobs, job_id, wait=10.0) -> dict:
    """The run, cancelled first when it is still going, after waiting up to
    `wait` seconds for it to stop."""
    import time

    job = jobs.get(job_id)
    if job.get("state") in jobs.FINISHED:
        return job
    jobs.cancel(job_id)
    deadline = time.time() + wait
    while time.time() < deadline:
        job = jobs.get(job_id)
        if job.get("state") in jobs.FINISHED:
            break
        time.sleep(0.25)
    return job


def on_project_deleted(project: str):
    """`Plugin.project_deleted_factory`'s hook. Returns `{removed, kept}`, or
    None when the project had no runs."""
    from plexora.plugins.segquant.server import jobs

    base = jobs.root()
    if not base.exists():
        return None
    runs = []
    for folder in base.iterdir():
        spec = jobs._read(folder / "job.json") or {}  # noqa: SLF001 - same plugin
        if spec.get("project") != project or spec.get("kind") == "train":
            continue
        runs.append((folder, spec))
    if not runs:
        return None
    used = _in_use()
    removed, kept = [], []
    for folder, spec in runs:
        try:
            job = _stopped(jobs, folder.name)
        except KeyError:
            job = {"state": None, "files": {}}
        if job.get("state") not in jobs.FINISHED:
            # Still writing: its files are left rather than pulled out from
            # under it, and said.
            kept += [{"path": p, "why": "the run was still stopping"} for p in run_files(job, spec)
                     if Path(p).exists()]
            continue
        for path in run_files(job, spec):
            target = Path(path)
            if not target.exists():
                continue
            if _real(target) in used:
                kept.append({"path": str(target), "why": "another project reads it"})
                continue
            if _remove(target):
                removed.append(str(target))
            else:
                kept.append({"path": str(target), "why": "could not be removed"})
        shutil.rmtree(folder, ignore_errors=True)
    _log.info("segquant: deleted %s's run files: %d removed, %d kept", project, len(removed), len(kept))
    return {"removed": removed, "kept": kept}
