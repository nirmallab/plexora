"""When a run stops. Whether the work is done is the assistant's to say: it goes on for as long as it names what it will
do next. Code ends a run only for what is no judgment; the first of these that holds:

    budget       what is left would not pay for a stretch like the ones so far      state spent
    settled      every chosen question has its answer before the work began,       state finished
                 or the assistant ended it there
    tasks        the assistant ended it and what is open waits on the person,      state waiting
                 or nothing but that is left
    as_far       the assistant ended it with a question open                       state finished
    no_progress  the last `STILL` stretches left nothing behind, or `MOST` were    state finished
                 made

A stretch is one turn of the assistant's: as many steps as it takes. It left something behind when a step was made, a word
moved, a hypothesis or a declared test was added or an objection was dealt with (`fingerprint` is one way to see the last
three). What a person rejected or closed is never reopened: those questions are settled here.
"""

from __future__ import annotations

from ..record._text import digest
from .moves import settled

STILL = 2
MOST = 12
STATES = {"budget": "spent", "settled": "finished", "tasks": "waiting", "as_far": "finished", "no_progress": "finished"}


def fingerprint(questions) -> str:
    """What counts as a change to a run: each question's words, hypotheses, declared tests and open objections."""
    return digest([[q.get("id"), q.get("state"), [[h.get("id"), h.get("shown"), h.get("status"), bool(h.get("test")),
                                                   sorted(o.get("id") for o in h.get("objections") or ()
                                                          if o.get("state") == "open")]
                                                  for h in q.get("hypotheses") or ()]]
                   for q in questions or ()], 8)


def check(*, questions, chosen, stretches, left=None, cost=0.0, held=(), steered=False, unread=False,
          still: int = STILL, most: int = MOST) -> dict | None:
    """`{ended, state}` when the run stops now, else None.

    `questions`: as the situation has them; `chosen`: the run's question ids; `stretches`: the assistant's so far, each
    `{changed, steps, next, ended}`, `next` being what it said it would go on with (None: it is done); `left`: credits
    left (None when not counted); `cost`: what a stretch has cost; `held`: question ids waiting on a task; `steered`: what
    a person said to do is next; `unread`: code made steps since the assistant last worked, which it has not read: a
    result is not an answer until somebody has weighed it."""
    by_id, made = {q["id"]: q for q in questions or ()}, list(stretches or ())
    if left is not None and (left <= 0 or left < cost):
        return _end("budget")
    if steered:
        return None
    open_ = [i for i in chosen if i in by_id and not settled(by_id[i])]
    waits = bool(open_) and all(i in set(held) for i in open_)
    if len(made) >= most:
        return _end("no_progress")
    if unread:
        return None
    if not made:
        return _end("settled") if not open_ else _end("tasks") if waits else None
    last = made[-1]
    if not last.get("next") and last.get("ended") in (None, "done"):
        return _end("settled" if not open_ else "tasks" if any(i in set(held) for i in open_) else "as_far")
    if len(made) >= still and not any(m.get("changed") or m.get("steps") for m in made[-still:]):
        return _end("no_progress")
    return None


def _end(why) -> dict:
    return {"ended": why, "state": STATES[why]}


__all__ = ["MOST", "STILL", "check", "fingerprint"]
