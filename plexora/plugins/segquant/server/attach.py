"""A finished run's mask and table become the project's own, together.

Owner, 2026-12-12: images that are segmented and quantified go into a project
by themselves; a project that already has a mask or a table has them
replaced by the new pair (owner, 2026-12-12). This happens as soon as the run
finishes, on the server, whether or not the page is open. The old files are
not deleted; the record says that something was replaced.

What happened is kept in the job folder as `attached.json`, with the pair
the project had before (`previous`), so a Revert can put that pair back
(a proposal: the owner asked for Revert, not for the restore).

Three more ways in, for mask correction and Revert (`edit.py`):

- `reattach`: the run's files were rewritten in place by a correction; the
  project is pointed at them again so the viewer converts and shows them.
- `current`: the project's own mask and table paths, as its record has them.
- `undo`: take the run's pair off the project; the earlier pair goes back
  when its files are still there, else the project is left with none.
"""

from __future__ import annotations

import json
import logging
import os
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


def _same(a, b) -> bool:
    if not a or not b:
        return False
    try:
        return os.path.realpath(str(a)) == os.path.realpath(str(b))
    except (OSError, ValueError):
        return str(a) == str(b)


def current(project_name: str) -> dict:
    """{"mask", "table"}: the paths the project's record names now (None for none)."""
    from plexora.server.models.project import Project

    record = Project.find(project_name)
    if record is None:
        raise KeyError(project_name)
    seg = record.segmentation
    data = record.dataset
    return {"mask": (seg.source if seg is not None else None) or None,
            "table": (data.src if data is not None else None) or None}


def mask_and_table(job: dict) -> tuple[str | None, str | None]:
    files = job.get("files") or {}
    mask = files.get("cells") or files.get("masks")
    if files.get("masks") and not files.get("cells"):
        mask = str(Path(files["masks"]) / "labels" / f"{job['label']}_cells")
    # A run that measured a mask it was given: that mask goes with its table.
    return mask or files.get("inputCells"), files.get("table")


def given_mask(job: dict) -> bool:
    """Whether the run measured a mask it was given and wrote none of its own."""
    files = job.get("files") or {}
    return bool(files.get("inputCells")) and not (files.get("cells") or files.get("masks"))


def _notify(project_name: str, hard: bool = True):
    """Tell open viewers of the project. Hard: reload the page (a new mask). Soft:
    re-read the record and layers in place (the same files, corrected)."""
    from plexora.api import notify_viewers

    try:
        notify_viewers(project_name, "core", "reload", {"hard": True} if hard else {})
    except Exception:  # noqa: BLE001 - a tab that misses it gets the mask at its next load
        _log.debug("segquant: notify_viewers failed", exc_info=True)


def holds(job: dict, folder: Path, now: dict | None = None) -> dict:
    """{"mask", "table"}: whether the project shows this run's file now -- the
    run's own path, or what the project's record named right after attaching
    it (`held`: Plexora keeps its own copy of a CSV table)."""
    mask, table = mask_and_table(job)
    held = (read(folder) or {}).get("held") or {}
    if now is None:
        try:
            now = current(job["project"])
        except KeyError:
            return {"mask": False, "table": False}
    return {"mask": _same(now["mask"], mask) or _same(now["mask"], held.get("mask")),
            "table": _same(now["table"], table) or _same(now["table"], held.get("table"))}


def _originals(now: dict) -> dict:
    """The pair the project shows, as files on disk: a pair another run
    attached is that run's own files (the record may name Plexora's copy)."""
    from plexora.plugins.segquant.server import jobs

    out = dict(now)
    base = jobs.root()
    if not base.exists():
        return out
    for run in base.iterdir():
        record = read(run) or {}
        held = record.get("held") or {}
        for kind in ("mask", "table"):
            if now.get(kind) and (_same(now[kind], held.get(kind)) or _same(now[kind], record.get(kind))):
                out[kind] = record.get(kind) or now[kind]
    return out


def use(job: dict, folder: Path, replaced: bool = False, previous: dict | None = None,
        hard: bool = True) -> dict:
    """Attach the run's cells mask and table to its project. Raises ValueError."""
    from plexora import datasets

    mask, table = mask_and_table(job)
    if not mask or not table:
        raise ValueError("This run left no cell mask and table to use.")
    if previous is None:
        # What the project had before this pair: kept so a Revert can put it
        # back. The run's own pair (attached again) is not "before".
        earlier = read(folder) or {}
        try:
            now = current(job["project"])
        except KeyError:
            now = {"mask": None, "table": None}
        mine = holds(job, folder, now)
        if given_mask(job):
            # The mask it measured is the person's, on the project before the run: a Revert leaves it there.
            mine["mask"] = False
        before, kept = _originals(now), earlier.get("previous") or {}
        previous = {kind: kept.get(kind) if mine[kind] else before[kind] for kind in ("mask", "table")}
    datasets.configure_project(job["project"], segmentation=mask, data=table, cell_id="CellID",
                               x="X_centroid", y="Y_centroid")
    try:
        held = current(job["project"])
    except KeyError:
        held = {"mask": mask, "table": table}
    _notify(job["project"], hard=hard)
    return _record(folder, state="attached", mask=mask, table=table, replaced=replaced,
                   previous=previous, held=held)


def reattach(job: dict, folder: Path, hard: bool = True) -> dict:
    """Point the project at the run's (corrected) files again; keeps the record's facts.

    `hard=False` for corrections saved from Review: the paths are the same, so an
    open page re-reads the record in place and reloads only the mask's tiles
    (segquantEdit.js) instead of the whole page."""
    earlier = read(folder) or {}
    # The same paths, other bytes: the loaded project still holds the old mask
    # open and its tiles cached under the current load generation, so the tiles
    # the page asks for next would be the old mask's -- the screen one save
    # behind. Re-read it (a new generation) before the open pages are told.
    _reread(job["project"])
    return use(job, folder, replaced=bool(earlier.get("replaced")), previous=earlier.get("previous"), hard=hard)


def _reread(project_name: str):
    from plexora.api import features

    try:
        features.reload_if_loaded(project_name)
    except Exception:  # noqa: BLE001 - the page's next load reads the files either way
        _log.debug("segquant: re-reading %s failed", project_name, exc_info=True)


def undo(job: dict, folder: Path, take_mask: bool = True, take_table: bool = True) -> dict:
    """Take this run's mask and table off its project.

    Only what the project still has from this run is taken off: a mask or a
    table attached since (another run, another file) stays. The pair from
    before this run goes back when its files exist (proposal, not stated by
    the owner); otherwise the project is left without a mask, or a table.
    Returns what was done: {"mask": ..., "table": ...} each "restored",
    "removed" or "kept".
    """
    from plexora import datasets
    from plexora.server.routes.import_routes import attach_segmentation, replace_project_data

    name = job["project"]
    earlier = read(folder) or {}
    previous = earlier.get("previous") or {}
    try:
        now = current(name)
    except KeyError:
        return {"mask": "gone", "table": "gone"}
    out = {"mask": "kept", "table": "kept"}
    back_mask = previous.get("mask") if previous.get("mask") and Path(previous["mask"]).exists() else None
    back_table = previous.get("table") if previous.get("table") and Path(previous["table"]).exists() else None
    mine = holds(job, folder, now)
    ours_mask = take_mask and mine["mask"]
    ours_table = take_table and mine["table"]
    if ours_mask:
        if back_mask:
            datasets.configure_project(name, segmentation=back_mask)
            out["mask"] = "restored"
        else:
            attach_segmentation(name, None)
            out["mask"] = "removed"
    if ours_table:
        if back_table:
            try:
                datasets.configure_project(name, data=back_table, cell_id="CellID",
                                           x="X_centroid", y="Y_centroid")
            except ValueError:
                # A table of the person's own with other column names: let
                # Plexora read its columns as it does for any new table.
                datasets.configure_project(name, data=back_table)
            out["table"] = "restored"
        else:
            replace_project_data(name, None)
            out["table"] = "removed"
    if ours_mask or ours_table:
        # Unlike an attach, nothing converts afterwards to make the server
        # re-read the project: without this it keeps serving (and holding
        # open) the files Revert is about to delete.
        from plexora.api import features

        try:
            features.reload_if_loaded(name)
        except Exception:  # noqa: BLE001 - the next open reads the record afresh
            _log.debug("segquant: reloading %s after undo failed", name, exc_info=True)
        _notify(name)
    out["previous"] = {"mask": back_mask, "table": back_table}
    return out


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
