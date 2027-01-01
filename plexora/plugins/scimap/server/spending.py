"""What a model call can cost, counted before it is made, so that a budget is kept and not found broken afterwards.

A call costs what it sends and what it writes. What it sends is cheap while the provider still holds the conversation
from the call before, and full price once it does not: after five minutes away a conversation is sent, and paid for,
from its first word. That is how a background job with 10 credits spent 14 on its first two calls (live test,
2026-12-31).

    rate(rows)               micro-USD for one plain token sent, read off the calls this notebook was charged for
    sending(rows, size)      what sending `size` tokens to a conversation now can cost
    fits(...)                the request, cut to what the budget pays for; None when it does not pay for an answer
    a_move(rows, cid)        what one move of a run can cost before its first answer, or in all

`rows` are the conversation trace's model calls (`plexora.intelligence.loop.usage.calls`), oldest first.

That trace is also the notebook's one ledger of what the gateway charged it. The conversation's own calls are written
there by its runner; every other call made for the notebook (a second reading, Ideas, gating on the images) is made or
written down here, so the Usage page, the totals, a run's budget and what the assistant is told all read one record.

    ask(notebook_id, request, key, ...)   a model call beside the conversation, made and written to the ledger
    noted(notebook_id, micro, task, ...)  a charge something else made for this notebook, written to the ledger
    charged(notebook_id, ...)             what the ledger holds, in micro-USD: the notebook, or one conversation
    settle(notebook_id)                   the charge of each call a stop cut, asked of the gateway and written down
    unknown(notebook_id, ...)             how many stopped calls still have no charge
    by_conversation(notebook_id)          the same, for each conversation
"""

from __future__ import annotations

import dataclasses
import logging
import time

log = logging.getLogger("plexora.scimap.spending")

#: What a token costs against a plain one sent: read from the provider's cache, written to it, written by the model.
#: The proportions of the models that answer turns; the price itself is read off this notebook's own calls.
READ, WRITE, OUTPUT = 0.1, 1.25, 5.0
#: Micro-USD for a plain token where this notebook has no charged call to read it from.
USUAL_RATE = 4.0
#: Seconds the provider surely still holds a conversation (five minutes, less the time a call takes).
HELD_S = 240
#: Tokens a conversation's first call sends (instructions, tools, the notebook in outline, the message) where none was
#: started here yet.
START = 14_000
#: Tokens a move's own message and a step's result add.
ADDED = 1_500
#: Tokens an answer usually takes, and the room a call must have for one to be worth making.
ANSWER, ROOM = 400, 1_000
#: The calls a move needs to come to something: look, run a step, read it, answer.
MOVE_CALLS = 4
#: Tokens a second reading sends: its instructions, the record and the draft.
READING = 7_000
#: The calls a charge is read off: the newest.
NEWEST = 20
#: Said with the last call a budget pays for, where the model reads it last.
LAST = ("[The budget pays for this call and no other. Call no tool: answer now from what you have, and say what is "
        "still open.]")


#: A ledger row of a call made beside a conversation (`kind`), and the row of one no conversation asked for (`run_id`).
ASIDE, NOTEBOOK = "aside", "notebook"


def _ledger(notebook_id):
    from plexora.plugins.scimap.server import assistant, store

    return assistant._trace_at(store.notebook_dir(notebook_id) / "assistant")  # noqa: SLF001


def noted(notebook_id, micro, task, *, conversation=None, response=None, turn=None) -> int:
    """A charge written to the notebook's ledger: `micro` micro-USD for `task`, in `conversation` when one asked for
    it. `turn`: the notebook's conversations (`assistant.NotebookChat`) when the turn under way made the call: it is
    said there as a `usage` event, which the turn's own count and a run's budget read. What was charged. A ledger that
    cannot be written never fails the call that was paid."""
    micro = int(micro or 0)
    try:
        held, usage = _ledger(notebook_id), getattr(response, "usage", None)
        if held is not None:
            held.call(conversation or NOTEBOOK, kind=ASIDE, task=task, charged_micro=micro,
                      price_micro=int(getattr(response, "price_micro", 0) or micro),
                      cost_micro=getattr(response, "cost_micro", None), model=getattr(response, "model", None),
                      provider=getattr(response, "provider", None),
                      gateway_request_id=getattr(response, "gateway_request_id", None),
                      latency_ms=int(getattr(response, "latency_ms", 0) or 0),
                      input_uncached=int(getattr(usage, "input_uncached", 0) or 0),
                      cache_read=int(getattr(usage, "cache_read", 0) or 0),
                      cache_write=int(getattr(usage, "cache_write", 0) or 0),
                      output_tokens=int(getattr(usage, "output_tokens", 0) or 0))
    except Exception:  # noqa: BLE001
        log.warning("a charge of %s was not written to the ledger of %s", micro, notebook_id, exc_info=True)
    if turn is not None and conversation and micro:
        turn.store.append_event(conversation, {"event": "usage", "charged_micro": micro, "aside": task, "agent": task})
    return micro


def ask(notebook_id, request, key, *, conversation=None, turn=None):
    """One model call for the notebook that is not a conversation's own: made, and written to the ledger."""
    from plexora.plugins.scimap.server import assistant

    response = assistant._gateway().messages(request, idempotency_key=key)  # noqa: SLF001
    noted(notebook_id, getattr(response, "charged_micro", 0), request.task, conversation=conversation, response=response,
          turn=turn)
    return response


#: What the runner writes on a call a stop cut before the gateway settled it (`spatialagents.runner._cut_call`), and
#: what it is once its charge was read.
UNSETTLED, STOPPED = "stopped_charge_unknown", "stopped"
#: Seconds before the gateway is asked again about calls it could not tell, the calls asked about in one go, and the
#: seconds one answer is waited for.
ASK_AGAIN_S, ASKED_AT_ONCE, ASK_WAIT_S = 60, 20, 8
_asked_at: dict = {}


def _trace_file(notebook_id):
    from plexora.plugins.scimap.server import store

    return store.notebook_dir(notebook_id) / "assistant" / "trace.sqlite"


def _unsettled(notebook_id, *, conversation=None, start=None) -> list:
    from plexora.intelligence.loop import usage

    return [r for r in usage.calls(_trace_file(notebook_id), conversation=conversation, start=start)["model"]
            if r.get("problem") == UNSETTLED and r.get("charged_micro") is None]


def unknown(notebook_id, *, conversation=None, start=None) -> int:
    """How many calls a stop cut whose charge the ledger does not hold yet. The gateway charges such a call after the
    client has gone: it is never counted as free, and no charge is made up for it."""
    try:
        return len(_unsettled(notebook_id, conversation=conversation, start=start))
    except Exception:  # noqa: BLE001 -- no trace yet
        return 0


def settle(notebook_id, *, now=None) -> int:
    """Ask the gateway what it charged each call a stop cut (`GET /v1/ai/requests/<id>`), and write it to the ledger.
    How many were settled. Nothing is asked where no such call is waiting, or within `ASK_AGAIN_S` of the last try;
    a gateway that cannot be reached leaves the rows as they are. The Usage page was 10% under the gateway's own count
    in a test where turns were stopped (2027-01-01)."""
    import json
    import sqlite3
    from contextlib import closing

    try:
        waiting = [r for r in _unsettled(notebook_id) if r.get("gateway_request_id")]
    except Exception:  # noqa: BLE001 -- no trace yet
        return 0
    now = time.time() if now is None else now
    if not waiting or now - _asked_at.get(notebook_id, 0) < ASK_AGAIN_S:
        return 0
    _asked_at[notebook_id] = now
    found = {}
    try:
        from plexora.plugins.scimap.server import assistant

        gateway = assistant._gateway()  # noqa: SLF001
        for row in waiting[-ASKED_AT_ONCE:]:
            with gateway.open("GET", f"/v1/ai/requests/{row['gateway_request_id']}", None, None, ASK_WAIT_S) as response:
                told = json.loads(response.read(1024 * 1024).decode("utf-8"))
            if told.get("finished_at_ms") is not None and told.get("charged_micro") is not None:
                found[row["id"]] = (int(told["charged_micro"]), int(told.get("price_micro") or told["charged_micro"]))
    except Exception as exc:  # noqa: BLE001 -- offline, refused or gone: asked again later
        log.info("the stopped calls of %s were not settled: %s", notebook_id, exc)
    if found:
        try:
            with closing(sqlite3.connect(_trace_file(notebook_id), timeout=30)) as db, db:
                db.executemany("UPDATE model_calls SET charged_micro = ?, price_micro = ?, problem = ? "
                               "WHERE id = ? AND charged_micro IS NULL",
                               [(charge, price, STOPPED, row_id) for row_id, (charge, price) in found.items()])
        except sqlite3.Error:
            log.warning("the charges of %s stopped calls of %s were not written", len(found), notebook_id, exc_info=True)
            return 0
    return len(found)


def charged(notebook_id, *, conversation=None, start=None) -> int:
    """What the gateway charged this notebook, in micro-USD, as its ledger holds it: every kind of call."""
    from plexora.intelligence.loop import usage
    from plexora.plugins.scimap.server import store

    found = usage.calls(store.notebook_dir(notebook_id) / "assistant" / "trace.sqlite", conversation=conversation, start=start)
    return sum(int(r.get("charged_micro") or 0) for r in found["model"])


def by_conversation(notebook_id) -> dict:
    """`{conversation: micro-USD}`: what each was charged, as the ledger holds it."""
    from plexora.intelligence.loop import usage
    from plexora.plugins.scimap.server import store

    out = {}
    for row in usage.calls(store.notebook_dir(notebook_id) / "assistant" / "trace.sqlite")["model"]:
        out[row.get("run_id")] = out.get(row.get("run_id"), 0) + int(row.get("charged_micro") or 0)
    return out


def rows_of(chat) -> list:
    """The model calls of a notebook's conversations, oldest first. A call made beside them says nothing of what a
    conversation's next one costs."""
    from plexora.intelligence.loop import usage

    return [r for r in usage.calls(chat.root / "trace.sqlite")["model"] if r.get("kind") != ASIDE]


def _sent(row) -> int:
    return sum(int(row.get(k) or 0) for k in ("input_uncached", "cache_read", "cache_write"))


def rate(rows) -> float:
    """The dearest of the newest calls: a model changed for a dearer one shows at its first call."""
    found = [float(r.get("charged_micro") or 0) / weight for r in rows[-NEWEST:]
             if (weight := int(r.get("input_uncached") or 0) + READ * int(r.get("cache_read") or 0)
                 + WRITE * int(r.get("cache_write") or 0) + OUTPUT * int(r.get("output_tokens") or 0)) > 0]
    return max(found, default=0.0) or USUAL_RATE


def _own(rows, cid) -> list:
    return [r for r in rows if r.get("run_id") == cid and not r.get("worker") and r.get("kind") != "keep_warm"]


def size(rows, cid=None) -> int:
    """About how many tokens the next message to `cid` sends, or the first of a new conversation. A call that sent
    nothing it was told of (one Stop cut) measures nothing: read as a first call of 0 tokens, it gave the next job a
    budget its first call did not fit."""
    rows = [r for r in rows if _sent(r)]
    own = _own(rows, cid) if cid else []
    if own:
        return _sent(own[-1]) + int(own[-1].get("output_tokens") or 0) + ADDED
    first, seen = None, set()
    for row in rows:
        if row.get("run_id") not in seen and not row.get("worker"):
            seen.add(row.get("run_id"))
            first = row
    return START if first is None else _sent(first)


def sending(rows, cid, tokens, now=None) -> float:
    """What `tokens` sent to `cid` now can cost, in micro-USD: full price unless the provider still holds most of it."""
    own = [r for r in _own(rows, cid) if _sent(r)]
    held = 0
    if own and (time.time() if now is None else now) - float(own[-1].get("at") or 0) < HELD_S:
        held = _sent(own[-1])
        held = held if held <= tokens else 0  # shorter than it was: compacted, so the held words no longer match
    return rate(rows) * (READ * held + WRITE * (tokens - held))


def next_one(rows, tokens, answer=ANSWER) -> float:
    """What one more call costs while the conversation, now `tokens` long, is held."""
    return rate(rows) * (READ * tokens + WRITE * ADDED + OUTPUT * answer)


def a_reading(rows) -> float:
    """What a second reading of a conclusion (review.py) can cost: the record and the draft, sent once, and its points."""
    return rate(rows) * (WRITE * READING + OUTPUT * ROOM)


def a_move(rows, cid=None, calls=MOVE_CALLS, now=None) -> float:
    """What a move can cost: its first call at full price where the conversation is not held, then the others."""
    tokens = size(rows, cid)
    first = sending(rows, cid, tokens, now) + rate(rows) * OUTPUT * ANSWER
    return first + sum(next_one(rows, tokens + n * ADDED) for n in range(1, calls))


def fits(request, left, rows, cid, tokens, now=None) -> tuple:
    """`(request, last)`: the request with no more room to write than `left` micro-USD pays for, and whether it is the
    last one they pay for, which the model is told. `(None, True)`: what is left does not pay for an answer."""
    price = rate(rows)
    room = int((left - sending(rows, cid, tokens, now)) / (price * OUTPUT))
    if room < ROOM:
        return None, True
    request = dataclasses.replace(request, max_tokens=min(request.max_tokens, room))
    after = left - sending(rows, cid, tokens, now) - price * OUTPUT * ANSWER
    last = after < next_one(rows, tokens, ROOM)
    if last:
        messages = list(request.messages)
        said = messages[-1]
        content = said["content"] if isinstance(said["content"], list) else [{"type": "text", "text": said["content"]}]
        messages[-1] = {**said, "content": [*content, {"type": "text", "text": LAST}]}
        request = dataclasses.replace(request, messages=messages)
    return request, last


def measured(chat, cid, request) -> int:
    """The tokens of a request, as the provider counts them: by character, times what this conversation measured."""
    from spatialagents import cache_plan
    from spatialagents.runner import _tokens

    return int((cache_plan.expected_tokens([request.tools or [], request.system]) + _tokens(request.messages))
               * float(chat.runner(cid).token_ratio))


class Counted:
    """A notebook's gateway client that asks the turn first: a call its budget does not pay for is not made, and the
    turn ends there, keeping its steps."""

    def __init__(self, chat, inner):
        self._chat, self._inner = chat, inner

    def messages(self, request, **options):
        cid = (request.context or {}).get("session_id")
        turn = self._chat._turns.get(cid)  # noqa: SLF001
        if turn is not None and turn.budget is not None:
            request = turn.within(request)
        return self._inner.messages(request, **options)

    def __getattr__(self, name):
        return getattr(self._inner, name)


__all__ = ["ASIDE", "NOTEBOOK", "Counted", "a_move", "a_reading", "ask", "by_conversation", "charged", "fits", "measured", "next_one", "noted",
           "rate", "rows_of", "sending", "size"]
