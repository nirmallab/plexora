"""What is counted of Plexora AI: turns, sessions, and what the person said to
its proposals.

A turn is one `ai.chat.turn` run: how it ended and how long the assistant
took, without the time it waited for an approval. An approval, a denial and
an undo are each one gesture and one `ai.action` decision. A gating, contrast
or QC session is one `ai.session.run`. Never a message, a tool's arguments, a
model, a token count or a charge: this module reads an event's kind and its
code, nothing else in it.

`event` is called for every event a conversation records, streamed text
included, so it looks one word up and returns.
"""

from __future__ import annotations

import contextlib
import threading
import time

from plexora.telemetry import telemetry

#: What the gateway says when the account cannot pay or is not licensed.
REFUSED = frozenset({"no_license", "license_required", "payment_required", "ai_not_entitled", "ai_disabled"})
MAX_TURNS = 256

_lock = threading.Lock()
#: conversation id -> the turn under way.
_turns: dict = {}
#: conversation id -> whether the person at the viewer sent the last message.
_people: dict = {}


def _out_of_credit(code) -> bool:
    try:
        from biocognia.codes import CREDIT_CODES
    except Exception:  # noqa: BLE001 -- an older BioCognia client
        CREDIT_CODES = ()
    return code in REFUSED or code in CREDIT_CODES


@contextlib.contextmanager
def from_the_app():
    """A capability call made by the app's own AI, or by the page for it: its transport is `web`."""
    token = telemetry.call_source.set("web")
    try:
        yield
    finally:
        telemetry.call_source.reset(token)


def sent(conversation_id, policy):
    """A message is about to be sent, under `policy`."""
    if telemetry.enabled:
        with _lock:
            if len(_people) >= MAX_TURNS:
                _people.clear()
            _people[conversation_id] = getattr(policy, "principal", None) == "viewer"


def _started(conversation_id, event):
    with _lock:
        if len(_turns) >= MAX_TURNS:
            _turns.clear()
        _turns[conversation_id] = {"at": time.monotonic(), "waited": 0.0, "asked": {}, "outcome": "failed"}


def _outcome(word):
    def note(conversation_id, event):
        # A helper agent's own end is not the turn's.
        if event.get("agent"):
            return
        turn = _turns.get(conversation_id)
        if turn is not None:
            code = event.get("reason") if event["event"] == "paused" else event.get("code")
            turn["outcome"] = "refused" if word == "failed" and _out_of_credit(code) else word
    return note


def _asked(conversation_id, event):
    turn = _turns.get(conversation_id)
    if turn is not None:
        turn["asked"][event.get("approval_id")] = time.monotonic()


def _decided(conversation_id, event):
    turn = _turns.get(conversation_id)
    if turn is not None:
        since = turn["asked"].pop(event.get("approval_id"), None)
        if since is not None:
            turn["waited"] += time.monotonic() - since
    status = event.get("status")
    if status == "approved":
        telemetry.use("ai.action.approve", driver="ui")
        telemetry.decision("ai.action", "accepted", reason="approved")
    elif status == "denied":
        telemetry.use("ai.action.deny", driver="ui")
        telemetry.decision("ai.action", "rejected", reason="denied")


def _undone(conversation_id, event):
    telemetry.use("ai.action.undo", driver="ui")
    telemetry.friction("ai.action.approve", "undo")
    telemetry.decision("ai.action", "reverted", reason="undone")


def _finished(conversation_id, event):
    with _lock:
        turn = _turns.pop(conversation_id, None)
        person = _people.pop(conversation_id, True)
    if turn is None:
        return
    outcome = turn["outcome"]
    telemetry.run("ai.chat.turn", outcome, max(0.0, time.monotonic() - turn["at"] - turn["waited"]),
                  driver="ui" if person else None,
                  # Every turn is its own: a quick answer is not a repeat of the one before.
                  same=(conversation_id, turn["at"]))


_KINDS = {
    "turn_started": _started,
    "done": _outcome("ok"),
    "stopped": _outcome("cancelled"),
    "error": _outcome("failed"),
    "paused": _outcome("failed"),
    "approval_requested": _asked,
    "approval_decided": _decided,
    "undone": _undone,
    "turn_finished": _finished,
}


def event(conversation_id, told):
    """One event of a conversation, as it is recorded."""
    if not telemetry.enabled:
        return
    kind = _KINDS.get(told.get("event"))
    if kind is None:
        return
    try:
        kind(conversation_id, told)
    except Exception:  # noqa: BLE001 -- counting never costs a turn
        pass


def session_outcome(summary) -> str:
    status = summary.get("status")
    if status == "done":
        return "ok"
    if status == "failed":
        return "refused" if _out_of_credit(summary.get("reason")) else "failed"
    # Paused, stopped or waiting: what stopped it is the person, or the account.
    return "refused" if _out_of_credit(summary.get("reason")) else "cancelled"


def session_ended(outcome, seconds, *, policy, units=None, same=None):
    """One AI session is over. `units`: how many markers or channels were asked for, when named."""
    try:
        telemetry.run("ai.session.run", outcome, seconds, markers=units, same=same,
                      driver="ui" if getattr(policy, "principal", None) == "viewer" else None)
    except Exception:  # noqa: BLE001
        pass


def _reset_for_tests():
    with _lock:
        _turns.clear()
        _people.clear()
