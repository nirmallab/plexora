"""The bulk pass's stage, kept beside the session record rather than in it.

The pass reports where it is every couple of seconds (`bulk._progress_announcer`).
It used to write that into the session record under the session's lock, and
skip the report whenever the lock was busy -- which, with AutoQC's lanes
waiting on the session, was always: the agent panel stood on one stage for
ten minutes while the pass went on (LSP35766A, 2026-12-01, "stain check:
drawing NKG2A, 22/68" long after the stain checks were done). A report now
never waits for the session: the stage is kept in this process, and in
`bulk_progress.json` in the session's folder for a status read by another
process, and `QCEngine.progress` folds it in while the pass runs. The tabs
are told with the counts of the last progress any look at the session took
(`remember`), refreshed by every look.
"""

from __future__ import annotations

import json
import threading

FILE = "bulk_progress.json"

_LOCK = threading.Lock()
#: session id -> the pass's stage {stage, message, done, total}.
_STAGES: dict = {}
#: session id -> (progress, images): the newest `QCEngine.progress`.
_LAST: dict = {}


def _path(store, session_id):
    return store.folder(session_id) / FILE


def write(store, session_id, stage: dict) -> None:
    from plexora.agent.sessions.store import atomic_write

    with _LOCK:
        _STAGES[session_id] = dict(stage)
    try:
        atomic_write(_path(store, session_id), json.dumps(stage, default=str))
    except OSError:
        pass                     # this process still has it; a report is best effort


def read(store, session_id) -> dict | None:
    with _LOCK:
        stage = _STAGES.get(session_id)
    if stage is not None:
        return dict(stage)
    try:
        return json.loads(_path(store, session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def clear(store, session_id) -> None:
    with _LOCK:
        _STAGES.pop(session_id, None)
        _LAST.pop(session_id, None)
    try:
        _path(store, session_id).unlink()
    except OSError:
        pass


def remember(session_id, progress: dict, images) -> None:
    with _LOCK:
        _LAST[session_id] = (dict(progress), list(images or ()))


def last(session_id):
    """(progress, images) of the newest look at the session in this process,
    or None."""
    with _LOCK:
        found = _LAST.get(session_id)
    return None if found is None else (dict(found[0]), list(found[1]))
