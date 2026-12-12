"""A finished run's mask and table become the project's own, together.

Owner, 2026-12-12: images that are segmented and quantified go into a project
by themselves; a project that already has a mask or a table has them
replaced by the new pair (owner, 2026-12-12). This happens as soon as the run
finishes, on the server, whether or not the page is open. The old files are
not deleted; the record says that something was replaced.

What happened is kept in the job folder as `attached.json`.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

_log = logging.getLogger(__name__)


def _record(folder: Path, **values) -> dict:
    values["at"] = time.time()
    (folder / "attached.json").write_text(json.dumps(values), encoding="utf-8")
    return values


def read(folder: Path) -> dict | None:
    try:
        return json.loads((Path(folder) / "attached.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def use(job: dict, folder: Path, replaced: bool = False) -> dict:
    """Attach the run's cells mask and table to its project. Raises ValueError."""
    from plexora import datasets
    from plexora.api import notify_viewers

    files = job.get("files") or {}
    mask = files.get("cells") or files.get("masks")
    table = files.get("table")
    if not mask or not table:
        raise ValueError("This run left no cell mask and table to use.")
    if files.get("masks") and not files.get("cells"):
        mask = str(Path(files["masks"]) / "labels" / f"{job['label']}_cells")
    datasets.configure_project(job["project"], segmentation=mask, data=table, cell_id="CellID",
                               x="X_centroid", y="Y_centroid")
    try:
        notify_viewers(job["project"], "core", "reload", {"hard": True})
    except Exception:  # noqa: BLE001 - a tab that misses it gets the mask at its next load
        _log.debug("segquant: notify_viewers failed", exc_info=True)
    return _record(folder, state="attached", mask=mask, table=table, replaced=replaced)


def automatically(job: dict, folder: Path) -> dict:
    """Called once when a run finishes."""
    if job.get("state") != "done" or read(folder):
        return read(folder) or {}
    from plexora.plugins.segquant.server import project

    try:
        info = project.describe(job["project"])
    except KeyError:
        return _record(folder, state="skipped", reason="The project is gone.")
    try:
        return use(job, folder, replaced=bool(info.get("hasMask") or info.get("hasTable")))
    except (KeyError, ValueError) as error:
        _log.warning("segquant: attaching %s failed: %s", job.get("id"), error)
        return _record(folder, state="failed", reason=str(error))
