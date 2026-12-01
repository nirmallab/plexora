"""A session on disk: the record, its packets, its decisions, and who holds it.

    <data_root>/.agent/sessions/<kind>/<session_id>/
        session.json      the record (atomic writes)
        control.json      pause / take-over, written by the viewer's route
        decisions.jsonl   every packet issued and every answer applied
        packets/<id>.json the outstanding (and recent) packets
        packets/<id>/     their images, as sent
        report.html       the review report, once written
        .lock             the process driving the session (pid)

The thread that runs a session's bulk job and the tool calls answering its
packets are in one process; `lock` serialises them. A second process that
tries to drive the same session is refused (`conflict`) while the first is
alive, and takes over when it is not.

The store is spatialagents' (`spatialagents.sessions`), which Plexora's
conversations are kept in too; this is Plexora's binding of it: rooted under
Plexora's data directory, naming Plexora in what a second driver is told, and
pointing an unknown session id at `gating_session_status`.

session.json is read and written with orjson, and a save that would write the
bytes the record was read from writes nothing. Every `engine_for` block loads
the whole record and saves it, and a QC session with a few hundred candidates
keeps ~20 MB of masks and outlines in it: with the standard library a block
cost ~0.5 s of CPU under the session's lock and the GIL, and 32 AutoQC lanes
asking "anything for me?" kept the lock busy for good -- the bulk pass's
merges and progress waited behind them, and the run looked stuck
(LSP35766A, 2026-12-01). orjson writes the same JSON for everything a record
holds (`_encode`); what it cannot (an integer past 64 bits) falls back to the
standard library, and so does reading a file it refuses (NaN, which older
builds could write and orjson never does: it writes null).
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import orjson
from spatialagents import sessions as _sessions
from spatialagents.sessions import KEEP_DAYS, KEEP_SESSIONS, SessionBusy, atomic_write, new_session_id

from plexora.agent.errors import AgentError

__all__ = ["KEEP_DAYS", "KEEP_SESSIONS", "SessionBusy", "SessionStore", "atomic_write", "new_session_id"]

#: As `json.dumps(record, default=str)` wrote: int, float, bool and None keys
#: as strings, a datetime or a dataclass through `default` (str), never
#: orjson's own forms of them.
_OPTIONS = orjson.OPT_NON_STR_KEYS | orjson.OPT_PASSTHROUGH_DATETIME | orjson.OPT_PASSTHROUGH_DATACLASS


def _default(value):
    # A float subclass (numpy.float64) is a number to the standard library,
    # and orjson hands it here: kept a number. Anything else is str'd, as
    # `default=str` did (numpy.int64 -> "5", a set -> "{1}").
    if isinstance(value, float):
        return float(value)
    return str(value)


def _encode(record) -> bytes:
    try:
        return orjson.dumps(record, default=_default, option=_OPTIONS)
    except (TypeError, orjson.JSONEncodeError):
        return json.dumps(record, default=str, ensure_ascii=False).encode("utf-8")


def _decode(raw: bytes) -> dict:
    try:
        return orjson.loads(raw)
    except orjson.JSONDecodeError:
        return json.loads(raw.decode("utf-8"))


class _Record(dict):
    """A record as it was read: a dict that keeps the bytes it came from, so
    saving it unchanged writes nothing (`SessionStore.save`)."""


def _atomic_write_bytes(path: Path, data: bytes):
    """`atomic_write` for bytes: whole or not at all, retried while Windows
    refuses to replace a file another thread has open (WinError 5/32)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    for attempt in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 39:
                raise
            time.sleep(0.005 * (attempt + 1))


class SessionStore(_sessions.SessionStore):
    """The sessions of one kind under one data root."""

    HOLDER = "another Plexora process"
    LIST_HINT = "gating_session_status lists the sessions"

    def __init__(self, kind: str, root: Path | None = None):
        if root is None:
            from plexora import paths

            root = paths.agent_root() / "sessions" / kind
        super().__init__(kind, root)

    # -- the record -----------------------------------------------------------

    def load(self, session_id) -> dict:
        path = self.folder(session_id) / "session.json"
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raise AgentError("invalid_input", f"no {self.kind} session {session_id!r}",
                             detail={"hint": self.LIST_HINT} if self.LIST_HINT else None) from None
        record = _Record(_decode(raw))
        record._loaded = raw
        return record

    def save(self, record: dict):
        """Write `record`, unless it is the record as read: then nothing is
        written and `updated_at` stays (it says when the session last changed)."""
        path = self.folder(record["session_id"]) / "session.json"
        loaded = getattr(record, "_loaded", None)
        if loaded is not None and _encode(record) == loaded:
            return
        record["updated_at"] = time.time()
        data = _encode(record)
        _atomic_write_bytes(path, data)
        if isinstance(record, _Record):
            record._loaded = data

    # -- control.json, across processes ------------------------------------

    def _control_lock(self, session_id):
        """Held for each read-modify-write of control.json. The viewer's
        control route and the engine driving the session (often another
        process, `plexora mcp serve`) both rewrite it; unlocked, a pause, stop
        or limit answer written between the other side's read and write was
        lost (audit ai-agent-core-6)."""
        from plexora import _process_lock

        path = self.folder(session_id) / "control.json.lock"
        return _process_lock.lock_for(("session-control", str(path)), lambda: path)

    def set_control(self, session_id, **changes) -> dict:
        with self._control_lock(session_id):
            return super().set_control(session_id, **changes)

    def update_control(self, session_id, change) -> dict:
        """`set_control` with the changes worked out from control.json as it
        is under the lock: `change(control) -> dict of changes`. For a change
        that depends on what is stored (merging a limit answer)."""
        with self._control_lock(session_id):
            return super().set_control(session_id, **(change(self.control(session_id)) or {}))
