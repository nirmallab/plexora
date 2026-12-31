"""When a run stops, by code. The first rule that holds ends it:

    budget       what is left would not pay for a move like the ones so far        state spent
    settled      every chosen question is settled                                  state finished
    tasks        what is left waits on the person (a task blocks it)                state waiting
    cannot       nothing here can move what is left (too few patients, a test       state finished
                 that does not run here, only new patients could confirm it)
    no_progress  the last `STILL` moves changed nothing, or `MOST` moves were made  state finished

A move changed something when a word moved, a hypothesis or a declared test was added, an objection was settled,
or a step was kept (the host computes `changed` that way; `fingerprint` here is one way to). So framing a question
counts, and a question with no hypotheses is not stopped after two moves for having no word yet.

What a person rejected or closed is never reopened: those questions are settled here.
"""

from __future__ import annotations

from ..record._text import digest
from .moves import settled

STILL = 2
MOST = 12
STATES = {"budget": "spent", "settled": "finished", "tasks": "waiting", "cannot": "finished",
          "no_progress": "finished"}
WORDS = {"budget": "Stopped at the budget", "settled": "Finished: every question has an answer",
         "tasks": "Waiting for you", "cannot": "Finished: the data here cannot take it further",
         "no_progress": "Finished: going on the same way changed nothing"}


def fingerprint(questions) -> str:
    """What counts as a change to a run: each question's words, hypotheses, declared tests and open objections."""
    return digest([[q.get("id"), q.get("state"), [[h.get("id"), h.get("shown"), h.get("status"), bool(h.get("test")),
                                                   sorted(o.get("id") for o in h.get("objections") or ()
                                                          if o.get("state") == "open")]
                                                  for h in q.get("hypotheses") or ()]]
                   for q in questions or ()], 8)


def check(*, questions, chosen, agenda, moves_made, left=None, move_cost=0.0, held=(), steered=False,
          still: int = STILL, most: int = MOST) -> dict | None:
    """`{ended, state, words}` when the run stops now, else None.

    `questions`: as the situation has them; `chosen`: the run's question ids; `agenda`: `moves.compute`'s result;
    `moves_made`: the run's moves so far, each with `changed`; `left`: credits left (None when not counted);
    `move_cost`: what a move has cost; `held`: question ids waiting on a task; `steered`: a person's steer is next."""
    by_id = {q["id"]: q for q in questions or ()}
    if left is not None and (left <= 0 or (moves_made and left < move_cost)):
        return _end("budget")
    if steered:
        return None
    open_ = [i for i in chosen if i in by_id and not settled(by_id[i])]
    if not open_:
        return _end("settled")
    workable = {m["question"] for m in agenda.get("moves") or () if m["by"] in ("code", "model")
                and not m.get("waiting") and m["kind"] not in ("lookup", "idea")}
    free = [i for i in open_ if i not in set(held)]
    if not free:
        return _end("tasks")
    if not any(i in workable for i in free):
        return _end("tasks") if any(i in set(held) for i in open_) else _end("cannot")
    last = list(moves_made or ())[-still:]
    if len(moves_made or ()) >= most or (len(last) == still and not any(m.get("changed") for m in last)):
        return _end("no_progress")
    return None


def _end(why) -> dict:
    return {"ended": why, "state": STATES[why], "words": WORDS[why]}


__all__ = ["MOST", "STILL", "WORDS", "check", "fingerprint"]
