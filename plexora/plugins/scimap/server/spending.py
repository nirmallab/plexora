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
"""

from __future__ import annotations

import dataclasses
import time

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


def rows_of(chat) -> list:
    """The model calls of a notebook's conversations, oldest first."""
    from plexora.intelligence.loop import usage

    return usage.calls(chat.root / "trace.sqlite")["model"]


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
    """About how many tokens the next message to `cid` sends, or the first of a new conversation."""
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
    own = _own(rows, cid)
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


__all__ = ["Counted", "a_move", "a_reading", "fits", "measured", "next_one", "rate", "rows_of", "sending", "size"]
