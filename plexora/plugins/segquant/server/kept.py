"""A whole-image run's end and what became of its mask: optional telemetry, and
the decision ledger (`plexora.decisions`).

A mask nobody looked at is not accepted. A run may end in the night, or be one
of a dataset's forty, and the page cannot say whether its outlines were looked
at, so a finished run is only a suggestion in the ledger. What a person does
about it makes it a decision: corrects it, takes the corrections back, reverts
the run, or makes it the project's own.
"""

from __future__ import annotations

import logging
import time

from plexora import decisions
from plexora.telemetry import telemetry

SLOT = "segquant.mask"
RUNS = {"segment": "segquant.mask.run", "measure": "segquant.table.run", "train": "segquant.model.train"}
#: Beside the job's files: this run's end was counted, also for a server that
#: picks the run up again after a restart.
MARK = "COUNTED"

_log = logging.getLogger(__name__)


def ended(job_id):
    """A run has ended, whichever way. Reads the job's own files, and takes
    none of `jobs`' locks: a caller may hold one."""
    try:
        _ended(job_id)
    except Exception:  # noqa: BLE001 -- the run stands
        _log.debug("segquant: could not count %s", job_id, exc_info=True)


def _ended(job_id):
    from plexora.plugins.segquant.server import jobs

    folder = jobs._folder(job_id)  # noqa: SLF001 - same plugin
    spec, result = jobs._read(folder / "job.json") or {}, jobs._read(folder / "result.json") or {}  # noqa: SLF001
    kind = spec.get("kind") or "segment"
    state = result.get("state")
    if state == "done" and kind == "segment" and spec.get("project"):
        # Before the counting: the ledger is kept with telemetry off too.
        decisions.suggest(spec["project"], "segquant.mask", job_id, job_id, slot=SLOT)
    if not telemetry.enabled or kind not in RUNS:
        return
    try:
        (folder / MARK).touch(exist_ok=False)
    except FileExistsError:
        return
    # A process that left no result crashed, or was stopped as it was asked to.
    outcome = {"done": "ok", "cancelled": "cancelled", "failed": "failed"}.get(
        state, "cancelled" if (folder / "CANCEL").exists() else "failed")
    began = (jobs._read(folder / "status.json") or {}).get("startedAt")  # noqa: SLF001
    seconds = time.time() - float(began) if began else 0.0
    telemetry.run(RUNS[kind], outcome, seconds, driver="ui", same=spec.get("project"),
                  cells=(result.get("files") or {}).get("cells_count"))


def edited(job_id, outcome, seconds):
    """Corrections were applied, refused or failed."""
    telemetry.run("segquant.mask.edit", outcome, seconds, driver="ui", same=job_id)
    project = _project(job_id) if outcome == "ok" else None
    if project:
        decisions.decided(project, "segquant.mask", job_id, decisions.ADJUSTED, slot=SLOT, value=job_id,
                          reason="redrawn")


def restored(job_id):
    """Every correction was taken back: the mask as the model made it stands."""
    telemetry.friction("segquant.mask.edit", "undo")
    decisions.keep(_project(job_id), SLOT, job_id, job_id, acted=True)


def reverted(job_id, project):
    telemetry.friction("segquant.mask.run", "undo")
    decisions.drop(project, SLOT, job_id, decisions.REVERTED, settle=True)


def used(job_id, project):
    """The person made this run's mask the project's own."""
    decisions.decided(project, "segquant.mask", job_id, decisions.ACCEPTED, slot=SLOT, value=job_id,
                      reason="approved", settle=True)


def _project(job_id):
    from plexora.plugins.segquant.server import jobs

    try:
        return (jobs._read(jobs._folder(job_id) / "job.json") or {}).get("project")  # noqa: SLF001
    except KeyError:
        return None
