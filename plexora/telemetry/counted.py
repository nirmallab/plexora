"""Counting a capability where it is run: once when it has ended, whoever asked.

A plugin's page and an agent reach the same capability, and a job runs it on
another thread, so the handler is the one place that sees every run and how
it ended. `counted(capabilities, table)` wraps the handlers a table names;
the rest are returned as they are:

    counted(caps, {"qc.blur_run": ran("qc.focus.run"),
                   "gating.set": used("gating.gate.commit")})

The driver is the caller's own word (`policy.principal`): `viewer` is a person
at the page. `Telemetry.driver` cannot say, since `agent_hooks` sets it to
`agent` for every capability call, the page's included.

A capability run by another one (basic QC runs the focus check) is part of
that one and is not counted beside it. An undo (`undo_operation` running the
inverse call) is a `friction` of the feature undone, not another use of it.
Off, a wrapped handler costs one attribute read.
"""

from __future__ import annotations

import dataclasses
import functools
import inspect
import threading
import time
from time import perf_counter

from plexora.telemetry.client import telemetry

#: An `AgentError` that says the call was not allowed or not possible, as
#: against one that tried and failed.
REFUSED = frozenset({"permission_required", "license_required", "conflict", "invalid_input",
                     "precondition_missing", "unsupported"})

_local = threading.local()


def driver_of(call) -> str:
    return "ui" if getattr(getattr(call, "policy", None), "principal", None) == "viewer" else "agent"


def outcome_of(exc) -> str:
    if exc is None:
        return "ok"
    name = type(exc).__name__.lower()
    if "cancel" in name or isinstance(exc, (InterruptedError, GeneratorExit)):
        return "cancelled"
    return "refused" if getattr(exc, "code", None) in REFUSED else "failed"


def ran(feature, facts=None):
    """An operation: `feature.run` with its outcome and duration. `facts(call,
    inp, result)` gives more of `Telemetry.run`'s facts; a table's size and a
    volume's are added by nobody else, so keep it to what is in hand."""
    def note(call, inp, result, exc, seconds):
        more = {}
        if facts is not None and exc is None:
            try:
                more = facts(call, inp, result) or {}
            except Exception:  # noqa: BLE001 -- a fact that cannot be read is left out
                more = {}
        telemetry.run(feature, outcome_of(exc), seconds, driver=driver_of(call),
                      same=(getattr(call, "project_name", None), getattr(inp, "marker", None)), **more)
    note.feature = feature
    return note


def used(feature, how=None):
    """A gesture or a small write that went through: `feature.use`. `how` is a
    word of the schema or a function of `(inp, result)` that gives one; False
    from it means nothing was done."""
    def note(call, inp, result, exc, _seconds):
        if exc is not None:
            return
        word = how(inp, result) if callable(how) else how
        if word is not False:
            telemetry.use(feature, word, driver=driver_of(call))
    note.feature = feature
    return note


def _tell(note, call, inp, result, exc, seconds):
    try:
        if (getattr(call, "extras", None) or {}).get("undo_of"):
            if exc is None and getattr(note, "feature", None):
                telemetry.friction(note.feature, "undo")
            return
        note(call, inp, result, exc, seconds)
    except Exception:  # noqa: BLE001 -- counting never fails what it counts
        telemetry._fail()


def _wrapped(handler, note):
    if inspect.isgeneratorfunction(handler):
        @functools.wraps(handler)
        def stepped(call, inp):
            return _stepped(handler(call, inp), note, call, inp)
        return stepped

    @functools.wraps(handler)
    def run(call, inp):
        if not telemetry.enabled or getattr(_local, "busy", False):
            return handler(call, inp)
        _local.busy = True
        started = perf_counter()
        result = error = None
        try:
            result = handler(call, inp)
        except BaseException as exc:
            error = exc
            raise
        finally:
            _local.busy = False
            if not inspect.isgenerator(result):
                _tell(note, call, inp, result, error, perf_counter() - started)
        if inspect.isgenerator(result):
            return _stepped(result, note, call, inp)
        return result
    return run


def _stepped(steps, note, call, inp):
    """A handler that yields between its steps (`agent/jobs.py`): counted when
    it returns, not when it is made."""
    started = perf_counter()
    result = error = None
    try:
        result = yield from steps
        return result
    except BaseException as exc:
        error = exc
        raise
    finally:
        if telemetry.enabled:
            _tell(note, call, inp, result, error, perf_counter() - started)


def counted(capabilities, table) -> list:
    """`capabilities` with the handlers `table` names wrapped."""
    out = []
    for capability in capabilities:
        note = table.get(capability.name)
        out.append(dataclasses.replace(capability, handler=_wrapped(capability.handler, note))
                   if note is not None else capability)
    return out


class Steps:
    """Where each running session of one flow is, in this process: `feature.flow`
    wants the step before, and only the session's own calls know it. Bounded;
    a session that began in another process is not followed here."""

    def __init__(self, flow):
        self.flow = flow
        self._at: dict = {}

    def start(self, session_id):
        if telemetry.enabled and session_id:
            while len(self._at) > 200:
                self._at.pop(next(iter(self._at)))
            self._at[session_id] = ["start", time.monotonic()]

    def move(self, session_id, to):
        held = self._at.get(session_id)
        if held is None or held[0] == to:
            return
        telemetry.flow(self.flow, held[0], to)
        held[0] = to

    def end(self, session_id, completed) -> float | None:
        """The session's seconds, or None for one not followed here (or
        ended before, by an earlier call of the same)."""
        held = self._at.pop(session_id, None)
        if held is None:
            return None
        telemetry.flow(self.flow, held[0], "completed" if completed else "abandoned")
        return time.monotonic() - held[1]


def session_notes(steps, feature, step_of) -> dict:
    """`{"start", "next", "bulk", "finish"}` for the four calls a session is
    made of. `step_of(kind)` names the flow's step for a packet's kind."""
    def start(call, inp, result, exc, _seconds):
        if exc is None:
            steps.start((result or {}).get("session_id"))
        else:
            telemetry.run(feature, outcome_of(exc), 0.0, driver=driver_of(call))

    def following(call, inp, result, exc, _seconds):
        result = result if isinstance(result, dict) else {}
        packet = result.get("packet") if isinstance(result.get("packet"), dict) else result
        if exc is None and packet.get("kind"):
            steps.move(inp.session_id, step_of(packet["kind"]))

    def bulk(call, inp, result, exc, _seconds):
        if exc is None:
            steps.move(getattr(inp, "session_id", None), "checks")

    def finish(call, inp, result, exc, _seconds):
        if exc is not None:
            return
        action = (result or {}).get("action") or inp.action
        done = action in ("close", "commit")
        if done:
            steps.move(inp.session_id, "write")
        seconds = steps.end(inp.session_id, done)
        if seconds is not None:
            telemetry.run(feature, "ok" if done else "cancelled", seconds, driver=driver_of(call))
        elif action == "rollback" and "already ended" not in str((result or {}).get("note") or ""):
            telemetry.friction(feature, "undo")

    return {"start": start, "next": following, "bulk": bulk, "finish": finish}


__all__ = ["Steps", "counted", "driver_of", "outcome_of", "ran", "session_notes", "used"]
