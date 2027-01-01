"""A run: the assistant works an objective by itself, one move at a time, within a budget, while the person can watch,
steer or pause it.

    offer(id)              what the "Research this" sheet shows: the objective, the questions it could pursue (and why
                           one cannot be), the credits there are
    start(id, ...)         objective, questions, budget: the run begins, in the conversation that is open
    control(id, do, ...)   pause | resume | steer {text} | undo | add {credits} | finish
    state(id)              what the message box's strip shows

The assistant leads. A run is one or more stretches of its work, each a turn as long as it takes: it is told what the run is
for, where each question stands, what the record shows as open and what is left to spend, and decides what to do, with
every tool a person's message gives it. Its conclusions are read by a second scientist before a stretch ends (review.py).
It goes on for as long as it says what it will do next ("[next] ..."), and ends where it leaves that out.

Code does what needs no judgment: a result whose inputs changed is brought up to date and a test written down is run, free
and without the model (`_upkeep`); the budget and what needs a yes are held; and a run is ended for (`agenda.stop`):

    the budget is spent                     "Stopped at the budget": what the next call can cost is counted before
                                            it is made, in a stretch (`Turn.within`) as between two (spending.py)
    what is left waits on the person        it waits; a task answered starts it again
    two stretches left nothing behind       no step, no changed word, no new test
    the person stopped it, or wrote         a background job ends, recorded as that (`by_person`, `gave_way`); their
                                            own run pauses

A stretch changed something when a word moved or a hypothesis, a declared test or an objection was added or settled. Every
stretch and every step of code's is a move, kept in the run's ledger (move, question, who made it, credits, seconds, steps,
how it ended): the budget reads it, and the person can open it.
"""

from __future__ import annotations

import contextlib
import logging
import math
import statistics
import threading
import time
import uuid

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.runs")

KEY = "run"
BUDGETS = (10, 25, 50)
#: The most analyses of one stretch: its end is where the work is read again and the budget looked at.
STRETCH_STEPS = 12
#: The moves code makes by itself, needing no judgment (`_upkeep`), and the open points a stretch is told of.
UPKEEP, OPEN_POINTS = ("rerun", "test"), 6
ORIGIN = "run"
#: The longest a run of the person's waits for a background job to stop: a model call ends at its next words.
GIVE_WAY_S = 30

_lock = threading.Lock()
_threads: dict = {}


def _now() -> float:
    return time.time()


def _load(notebook_id) -> dict | None:
    from plexora.plugins.scimap.server import store

    return store.get_meta(notebook_id, KEY, None)


def _change(notebook_id, fn) -> dict:
    from plexora.plugins.scimap.server import store

    return store.update_meta(notebook_id, KEY, lambda run: fn(run) or run, None)


def _settled(q) -> bool:
    """Whether nothing is left to work on, by the agenda's one rule (`agenda.moves.settled`): a person closed the
    question, every main hypothesis a person has not set aside has its word, or a question with no hypothesis was
    answered by a description. What a person rejected or closed is never reopened by a run or a job."""
    from plexora.intelligence.agenda import moves

    return moves.settled(q)


def _questions(notebook_id) -> list:
    """The questions as they are now: the turns that ended are read first, so a move's answer counts."""
    from plexora.plugins.scimap.server import asked, questions

    asked.catch_up(notebook_id)
    return questions.ledger(notebook_id)["questions"]


def _left(credits_state) -> float | None:
    if not credits_state.get("can_send"):
        return 0.0
    left = credits_state.get("credits")
    return float(left) if isinstance(left, (int, float)) else None


def offer(notebook_id) -> dict:
    """What a run could pursue: the open questions first, then the opportunities that can be tested here. One that
    needs data this notebook lacks is listed with why, and cannot be chosen."""
    from plexora.plugins.scimap.server import assistant, credits, notes, opportunities

    asked = _questions(notebook_id)
    rows = [{"id": q["id"], "text": q["text"], "kind": "question", "can": True, "why": None, "on": True}
            for q in asked if not _settled(q)]
    for o in opportunities.listing(notebook_id):
        rows.append({"id": o["id"], "text": o["question"] or o["text"], "kind": "idea", "can": not o["needs"],
                     "why": o["needs"] or None, "on": False})
    objective = ((notes.card(notebook_id) if _study() else {}).get("objective") or {}).get("text")
    return {"objective": objective, "questions": rows, "budgets": list(BUDGETS),
            "credits": _left(credits.state(assistant._GATEWAY)), "run": state(notebook_id)}  # noqa: SLF001


def _study() -> bool:
    from plexora.plugins.scimap.server import study

    return study.available()


def start(notebook_id, objective, chosen, budget, new=(), job=None) -> dict:
    """Begin a run on `chosen` (question ids, or ideas, which become questions first) and `new` (questions written in
    the sheet) within `budget` credits."""
    from plexora.plugins.scimap.server import asked, assistant, credits, ideas, notes, questions

    objective = str(objective or "").strip()
    if not objective:
        raise RunError("invalid_input", "Write what the run is for first.")
    try:
        budget = int(budget)
    except (TypeError, ValueError):
        raise RunError("invalid_input", "The budget is a whole number of credits.") from None
    if budget < 1 or budget > 2000:
        raise RunError("invalid_input", "The budget is between 1 and 2,000 credits.")
    if not job:
        give_way(notebook_id, wait=True)
    now = state(notebook_id)
    if now and now["state"] in ("working", "waiting", "paused"):
        raise RunError("busy", "A run is under way. Finish it first.")
    if not credits.state(assistant._GATEWAY)["can_send"]:  # noqa: SLF001
        raise RunError("no_credit", "There are no credits to run with.")
    if not job and (need := math.ceil(_least(notebook_id))) > budget:
        raise RunError("invalid_input", f"The first step here can cost {need} credits. Give the run more than that.")
    offered = {r["id"]: r for r in offer(notebook_id)["questions"]}
    picked = []
    for one in chosen or ():
        row = offered.get(one)
        if row is None or not row["can"]:
            continue
        if row["kind"] == "idea":
            found = ideas.find(notebook_id, one) or {}
            made = questions.record(notebook_id, "question", text=row["text"], by={"kind": "person"})
            if found.get("text"):
                questions.record(notebook_id, "hypothesis", question=made["question"], text=found["text"],
                                 role="main", by={"kind": "person"})
            ideas.act(notebook_id, one, "started")
            picked.append(made["question"])
        else:
            picked.append(one)
    for text in new or ():
        text = str(text or "").strip()
        if text:
            # Asked before in the same words: the same question, not a second one.
            made = asked._question_for(notebook_id, {"kind": "person"}, (asked.question_in(text) or text)[:300])  # noqa: SLF001
            if made not in picked:
                picked.append(made)
    if not picked:
        raise RunError("invalid_input", "Choose at least one question it can work on.")
    if _study() and not job:  # a background job works to the objective there is, and never writes one
        current = (notes.card(notebook_id).get("objective") or {}).get("text")
        if current != objective:
            notes.objective(notebook_id, objective)
    run = {"id": f"run_{uuid.uuid4().hex[:8]}", "objective": objective, "questions": picked, "budget": budget,
           "used": 0.0, "state": "working", "started_at": _now(), "ended_at": None, "ended": None,
           "conversation": None, "move": None, "steer": None, "moves": [], "job": job, "noted": 0, "settled_before":
               [q["id"] for q in _questions(notebook_id) if _settled(q)]}
    from plexora.plugins.scimap.server import store

    store.put_meta(notebook_id, KEY, run)
    _go(notebook_id, run["id"])
    return state(notebook_id)


def _go(notebook_id, run_id) -> None:
    from plexora import _work

    with _lock:
        held = _threads.get(notebook_id)
        if held is not None and held.is_alive():
            return
        _threads[notebook_id] = _work.spawn(_work_on, notebook_id, run_id, name=f"scimap-run-{notebook_id}")


def control(notebook_id, do, *, text=None, credits=None) -> dict:
    run = _load(notebook_id)
    if not run:
        raise RunError("invalid_input", "There is no run here.")
    if do == "pause":
        # The move under way ends first: its steps and answer are kept.
        _change(notebook_id, lambda r: r.update(state="paused") if r["state"] in ("working", "waiting") else None)
    elif do == "resume":
        if run["state"] == "paused" or (run["state"] == "waiting" and run.get("ended") == "tasks"):
            _change(notebook_id, lambda r: r.update(state="working", ended=None))
            _go(notebook_id, run["id"])
    elif do == "steer":
        said = str(text or "").strip()
        if not said:
            raise RunError("invalid_input", "Say what it should do next.")
        _change(notebook_id, lambda r: r.update(steer={"text": said[:400], "at": _now()}))
        if run["state"] in ("finished", "spent"):
            _change(notebook_id, lambda r: r.update(state="working", ended=None, ended_at=None))
            _go(notebook_id, run["id"])
    elif do == "undo":
        _change(notebook_id, lambda r: r.update(steer=None))
    elif do == "add":
        try:
            more = int(credits)
        except (TypeError, ValueError):
            raise RunError("invalid_input", "Add a whole number of credits.") from None
        if more < 1:
            raise RunError("invalid_input", "Add at least one credit.")
        _change(notebook_id, lambda r: r.update(budget=r["budget"] + more))
        if run["state"] == "spent":
            _change(notebook_id, lambda r: r.update(state="working", ended=None, ended_at=None))
            _go(notebook_id, run["id"])
    elif do == "finish":
        _stop_turn(notebook_id, run)
        _change(notebook_id, lambda r: _end(r, "by_person") if r["state"] not in ("finished",) else None)
    else:
        raise RunError("invalid_input", "A run can be paused, resumed, steered, given more credits or finished.")
    return state(notebook_id)


def _stop_turn(notebook_id, run) -> None:
    from plexora.plugins.scimap.server import assistant

    cid = run.get("conversation")
    if cid and assistant.exists(notebook_id):
        chat = assistant.service(notebook_id)
        if chat.running(cid):
            chat.control(cid, "stop")


def give_way(notebook_id, wait=False) -> bool:
    """The person wrote, or starts a run of their own: a background job under way stops for them, now, and is recorded
    as having given way. Its steps and what it found are kept. `wait`: until its thread has ended."""
    run = _load(notebook_id)
    if not run or not run.get("job") or run["state"] not in ("working", "waiting", "paused"):
        return False
    with _lock:
        held = _threads.get(notebook_id)
    if not wait and (held is None or not held.is_alive()):
        return False  # nothing of it is under way
    _change(notebook_id, lambda r: _end(r, "gave_way") if r["id"] == run["id"] and r["state"] != "finished" else None)
    _stop_turn(notebook_id, _load(notebook_id))
    if wait and held is not None:
        held.join(GIVE_WAY_S)
    return True


def _end(run, why) -> None:
    run.update(state="spent" if why == "budget" else "finished",
               ended=why, ended_at=_now(), move=None)


# -- the work --------------------------------------------------------------------------------


def _tried(run) -> dict:
    """`{move id: {times, changed}}` of the moves this run made."""
    out: dict = {}
    for m in run.get("moves") or ():
        if m.get("move"):
            held = out.setdefault(m["move"], {"times": 0, "changed": False})
            held["times"] += 1
            held["changed"] = held["changed"] or bool(m.get("changed"))
    return out


def _upkeep(run, found) -> dict | None:
    """The agenda's next move that needs no judgment: a result brought up to date after something it was made from has
    changed, and a test written down and not run. Code makes it, free; what it means is the assistant's."""
    from plexora.intelligence.agenda import moves

    return moves.pick([m for m in found["moves"] if m["by"] == "code" and m["kind"] in UPKEEP],
                      questions=run["questions"], tried=_tried(run))


def _open_points(run, found) -> list:
    """What the record shows as open on the run's questions, best first: where there is work, not what to do."""
    out = [f"{m['title']} ({m['why'].rstrip('.')})" for m in found["moves"]
           if m.get("question") in run["questions"] and not m.get("waiting") and m["kind"] not in UPKEEP]
    return list(dict.fromkeys(out))[:OPEN_POINTS]


def _message(run, asked, found, held=()) -> str:
    """One stretch of a run, as the assistant is told it: what the run is for, where each question stands, what the
    record shows as open, what is left to spend. What to do is not said: it is the assistant's to decide."""
    first = not any(m.get("by") == "model" for m in run.get("moves") or ())
    said = [f"[A run, {'begun' if first else 'going on'}. The objective: {run['objective']}. The work is yours: nobody waits for this message or "
            f"answers before the run ends. About {max(1, int(run['budget'] - run['used']))} credits are left.]"]
    for q in asked:
        if q["id"] not in run["questions"]:
            continue
        ideas = "; ".join(f"{h['text']} ({h['word']})" for h in q["hypotheses"])
        said.append(f"- {q['text']}" + (f" So far: {ideas}." if ideas else "")
                    + (" It waits for the person." if q["id"] in held else ""))
    points = _open_points(run, found)
    if points:
        said.append("Open in the record, to take up, change or leave: " + "; ".join(points) + ".")
    going = (run.get("moves") or [{}])[-1].get("next")
    if going:
        said.append(f"You said you would go on with: {going}")
    said.append("Work until each question is answered as well as this data allows. What only the person can do, leave for them "
                "(scimap_ask_person) and go on with the rest.")
    return "\n".join(said)


#: Said last with every message of a run, in place of what a person's message gets (`assistant.BRIEFLY`).
BRIEFLY = ("[Answer in plain words, at most 120: what each question's answer is now, and what it rests on. Then, only if "
           "another stretch of work could still change an answer and is worth its cost, a last line: [next] and what you will "
           "do. Without that line the run ends, so leave it out when you are done or cannot get further, and say which.]")


def _words(run, asked) -> str:
    """What the strip says a stretch is about: what it said it would go on with, else the questions."""
    if run.get("steer"):
        return run["steer"]["text"][:120]
    going = (run.get("moves") or [{}])[-1].get("next")
    if going:
        return going[:160]
    mine = [q for q in asked if q["id"] in run["questions"]]
    open_ = [q["text"] for q in mine if not _settled(q)] or [q["text"] for q in mine]
    return f"Working on: {open_[0]}" if len(open_) == 1 else f"Working on {len(open_)} questions"


def _status(asked, ids) -> str:
    """What counts as a change: words, hypotheses, declared tests and open objections of the run's questions."""
    from plexora.intelligence.agenda import stop
    from plexora.plugins.scimap.server import agenda

    return stop.fingerprint(agenda.questions_of([q for q in asked if q["id"] in ids]))


def _work_on(notebook_id, run_id) -> None:
    """The run's loop, in its own thread: a move, then the stop rules, until one holds or the person pauses it."""
    try:
        _loop(notebook_id, run_id)
        _ledger(notebook_id, run_id)
    except Exception as exc:  # noqa: BLE001 -- the run says why it ended instead of hanging
        log.exception("the run of %s ended on an error", notebook_id)
        _change(notebook_id, lambda r: _end(r, "error") or r.update(error=str(exc)[:300]) if r and r["id"] == run_id
                else None)


def _ledger(notebook_id, run_id) -> None:
    """A run a background job started: its new moves go into the study's ledger, once."""
    from plexora.plugins.scimap.server import jobs

    run = _load(notebook_id)
    if not run or run["id"] != run_id or not run.get("job"):
        return
    jobs.after_run(notebook_id, {**run, "moves": run["moves"][run.get("noted") or 0:]})
    _change(notebook_id, lambda r: r.update(noted=len(r["moves"])))


def after_task(notebook_id) -> None:
    """A task was answered: a run that waited only for the person goes on."""
    from plexora.plugins.scimap.server import jobs

    run = _load(notebook_id)
    if run and run["state"] == "waiting" and run.get("ended") == "tasks" and jobs.on(notebook_id, "pick_up"):
        _change(notebook_id, lambda r: r.update(state="working", ended=None))
        _go(notebook_id, run["id"])


def _loop(notebook_id, run_id) -> None:
    from plexora.intelligence.agenda import stop
    from plexora.plugins.scimap.server import agenda, assistant, credits, jobs, learning, tasks

    chat = assistant.service(notebook_id)
    while True:
        run = _load(notebook_id)
        if not run or run["id"] != run_id or run["state"] != "working":
            return
        if not run.get("job") and not jobs.on(notebook_id, "keep_going") and not jobs.page_open(notebook_id):
            # Its page was closed, and it was asked not to go on without it.
            _change(notebook_id, lambda r: r.update(state="paused", ended="page_closed", move=None))
            return
        asked = _questions(notebook_id)
        if run.get("job") and asks_first(chat):
            # Its notebook now asks before each step, and nobody is here to answer.
            _change(notebook_id, lambda r: _end(r, "asks_first"))
            return
        left = run["budget"] - run["used"]
        held = tasks.blocked(notebook_id)
        found = agenda.compute(notebook_id, asked, full=False)
        chosen = None if run.get("steer") or left <= 0 else _upkeep(run, found)
        ended = None if chosen else stop.check(
            questions=agenda.questions_of(asked), chosen=run["questions"], left=left, cost=move_cost(run["moves"]), held=held,
            stretches=[m for m in run["moves"] if m.get("by") == "model"], steered=bool(run.get("steer")),
            unread=bool(run["moves"]) and run["moves"][-1].get("by") == "code" and bool(run["moves"][-1].get("steps")))
        if ended:
            if ended["ended"] == "tasks":
                # Everything left waits for the person: the run goes on when a task is answered (after_task).
                _change(notebook_id, lambda r: r.update(state="waiting", ended="tasks", move=None))
            else:
                _change(notebook_id, lambda r, why=ended["ended"]: _end(r, why))
            return
        before = _status(asked, run["questions"])
        if chosen is not None:
            # A step, not a turn: no model and no credits.
            started = time.monotonic()
            _change(notebook_id, lambda r: r.update(move=chosen["title"][:160], move_from=None))
            did = agenda.act(notebook_id, chosen, by={"kind": "agent", "name": ORIGIN})
            after = _status(_questions(notebook_id), run["questions"])
            move = {"at": _now(), "kind": chosen["kind"], "move": chosen["id"], "by": "code",
                    "question": chosen.get("question"), "text": chosen["title"][:160], "credits": 0.0,
                    "seconds": round(time.monotonic() - started, 1), "steps": did["steps"],
                    "changed": after != before or bool(did["steps"] and did["state"] not in ("failed", "refused")),
                    "ended": "failed" if did["error"] else "done", "error": did["error"]}
            def kept(r, move=move):
                if r is not None and r["id"] == run_id:
                    r["moves"].append(move)
                    r["move"] = None

            learning.note_move(notebook_id, {**run, "conversation": None}, move)
            _change(notebook_id, kept)
            continue
        if not credits.state(assistant._GATEWAY, refresh=True)["can_send"]:  # noqa: SLF001
            _change(notebook_id, lambda r: _end(r, "budget"))
            return
        steered, words = bool(run.get("steer")), _words(run, asked)
        text = run["steer"]["text"] if steered else _message(run, asked, found, held)
        # A run on one question: its last word is that question's answer. On several, each analysis names its own.
        about = run["questions"][0] if len(run["questions"]) == 1 else None
        # A run works in the conversation that is open: what that one had cost before is not the run's. A background job
        # has one of its own, so the person's stays theirs.
        job = bool(run.get("job"))
        cid = run.get("conversation") or (None if job else chat.current())
        cid = cid if cid and chat.store.exists(cid) else None
        if _least(notebook_id, cid) > left:
            # Not even a look and an answer: nothing would come of starting.
            _change(notebook_id, lambda r: _end(r, "budget"))
            return
        mark = _last_seq(chat, cid)
        limits = {**chat.settings()["limits"], "steps": STRETCH_STEPS, "credits": max(1, int(left))}
        started = time.monotonic()
        now = _change(notebook_id, lambda r: r.update(move=words, move_from=mark, steer=None if steered else r.get("steer"))
                      if r["id"] == run_id and r["state"] == "working" else None)
        if now["id"] != run_id or now["state"] != "working":
            return  # it ended meanwhile
        sent = chat.ask(text, conversation_id=cid, limits=limits, origin=ORIGIN, question=about, budget=left, alone=job,
                        said=None if steered else words)
        cid = sent["conversation_id"]
        _change(notebook_id, lambda r: r.update(conversation=cid))
        while not chat.wait(cid, 1.0):
            # An approval it asked for holds the move: the run waits for the person, then goes on.
            asking = _pending(chat, cid)
            if asking and job:
                # Nobody is here to say yes: the call is not made, and the move goes on without it.
                for one in asking:
                    with contextlib.suppress(Exception):  # answered meanwhile
                        chat.approve(cid, one, False, by="job")
                continue
            now = _change(notebook_id, lambda r, asking=asking: r.update(state="waiting") if asking and r
                          and r["id"] == run_id and r["state"] == "working" else r.update(state="working") if not asking
                          and r and r["id"] == run_id and r["state"] == "waiting" else None) or {}
            if now.get("id") != run_id:
                return
            if now.get("state") == "finished" and not chat.store.control(cid).get("stopped"):
                chat.control(cid, "stop")  # it ended between the move's start and the move's conversation being known
        spent = _own(chat, cid, mark) / credits.CREDIT_MICRO
        after_asked = _questions(notebook_id)
        after = _status(after_asked, run["questions"])
        steps, stopped = _steps(chat, cid), _stopped(chat, cid, mark)
        move = {"at": _now(), "kind": "steer" if steered else "work", "move": None, "by": "model", "question": about,
                "text": words, "next": _going_on(chat, cid, mark),
                "credits": round(spent, 2), "seconds": round(time.monotonic() - started, 1), "steps": steps,
                "changed": after != before, "ended": stopped or "done"}
        learning.note_move(notebook_id, {**run, "conversation": cid}, move)

        def keep(r, move=move, spent=spent):
            if r is None or r["id"] != run_id:
                return
            r["moves"].append(move)
            r["used"] = round(r["used"] + spent, 2)
            r["move"] = None
            if r["state"] == "waiting":
                r["state"] = "working"
            if r["state"] != "working":
                return
            if stopped == "budget":
                _end(r, "budget")
            elif stopped and job:
                _end(r, "by_person")
            elif stopped:
                r["state"] = "paused"  # they stopped this move, not what the run is for: Go on takes it up again

        _change(notebook_id, keep)


def _least(notebook_id, cid=...) -> float:
    """What the least a move can be, a look and an answer, can cost in `cid` (the open conversation), in credits."""
    from plexora.plugins.scimap.server import assistant, credits, spending

    chat = assistant.service(notebook_id)
    return spending.a_move(spending.rows_of(chat), chat.current() if cid is ... else cid, calls=2) / credits.CREDIT_MICRO


def move_cost(moves) -> float:
    """What a move has cost: the median of the moves given that spent anything, 0 when none did."""
    paid = [float(m.get("credits") or 0) for m in moves or [] if (m.get("credits") or 0) > 0]
    return statistics.median(paid) if paid else 0.0


def _charged(chat, cid) -> int:
    if not cid or not chat.store.exists(cid):
        return 0
    return int(chat.store.load(cid).get("charged_micro") or 0)


def _last_seq(chat, cid) -> int:
    """The conversation's last event: where a move starts counting from."""
    if not cid or not chat.store.exists(cid):
        return 0
    return max((int(e.get("seq") or 0) for e in chat.store.events(cid, 0)), default=0)


def _own(chat, cid, after) -> int:
    """What the run's own turns in `cid` were charged after event `after`, in micro-USD. It works in the conversation
    that is open, so a turn the person asked there meanwhile is theirs, not the run's: a turn is the run's when its
    anchor names the run as its origin."""
    if not cid or not chat.store.exists(cid):
        return 0
    mine, total = False, 0
    for e in chat.store.events(cid, int(after or 0)):
        if e.get("event") == "anchor":
            mine = e.get("origin") == ORIGIN
        elif e.get("event") == "usage" and mine:
            total += int(e.get("charged_micro") or 0)
    return total


def _going_on(chat, cid, after) -> str | None:
    """What the run's last answer after event `after` said it would go on with; None when it is done."""
    said = [e for e in chat.store.events(cid, int(after or 0)) if e.get("event") in ("text", "done") and e.get("text")]
    return (said[-1].get("next") or ("what is left" if said[-1].get("goes_on") else None)) if said else None


def _pending(chat, cid) -> list:
    """The approvals a conversation waits for."""
    approvals = chat.store.control(cid).get("approvals") or {}
    return [k for k, a in approvals.items() if a.get("status") == "pending"]


def _stopped(chat, cid, after) -> str | None:
    """Why the run's last turn was cut short: `stopped` by someone, or at its `budget`; None when it ended by itself."""
    if not any(e.get("event") == "stopped" for e in chat.store.events(cid, int(after or 0))):
        return None
    return "stopped" if chat.store.control(cid).get("stopped") else "budget"


def asks_first(chat) -> bool:
    """Whether a step of the assistant's waits for the person's yes in this notebook (or none may run at all)."""
    policy = chat.policy()
    return bool(policy.plan_mode or policy.asks("reversible_write" if chat.own_copy() else "source_file_write"))


def _steps(chat, cid) -> int:
    """The steps the conversation's last turn made."""
    events = chat.store.events(cid, 0)
    last = max((e.get("turn") or 0 for e in events if e.get("event") == "anchor"), default=0)
    return len({e["cell_id"] for e in events if e.get("event") == "step" and e.get("turn") == last
                and e.get("stage") == "started"})


# -- what the page shows -----------------------------------------------------------------------


def state(notebook_id) -> dict | None:
    """The run as the strip shows it; None when there has never been one."""
    run = _load(notebook_id)
    if not run:
        return None
    asked = {q["id"]: q for q in _questions(notebook_id)}
    rows = [{"id": i, "text": asked[i]["text"], "settled": _settled(asked[i])} for i in run["questions"] if i in asked]
    settled = sum(1 for r in rows if r["settled"])
    open_ = len(rows) - settled
    pending, used = 0, run["used"]
    if run.get("conversation"):
        from plexora.plugins.scimap.server import assistant, credits

        if assistant.exists(notebook_id):
            chat = assistant.service(notebook_id)
            control_ = chat.store.control(run["conversation"]) if chat.store.exists(run["conversation"]) else {}
            pending = sum(1 for a in (control_.get("approvals") or {}).values() if a.get("status") == "pending")
            if run.get("move") and run.get("move_from") is not None:
                # The move under way counts as it spends.
                used += _own(chat, run["conversation"], run["move_from"]) / credits.CREDIT_MICRO
    alive = False
    with _lock:
        held = _threads.get(notebook_id)
        alive = bool(held is not None and getattr(held, "is_alive", lambda: False)())
    return {"id": run["id"], "state": run["state"], "objective": run["objective"], "questions": rows,
            "settled": settled, "open": open_, "budget": run["budget"], "used": round(used, 2),
            "move": run.get("move"), "steer": run.get("steer"), "ended": run.get("ended"),
            "conversation": run.get("conversation"), "started_at": run["started_at"], "ended_at": run.get("ended_at"),
            "moves": run["moves"][-20:], "job": run.get("job"), "waiting": pending, "alive": alive, "error": run.get("error"),
            "tasks": _tasks(notebook_id)}


def _tasks(notebook_id) -> int:
    from plexora.plugins.scimap.server import tasks

    try:
        return tasks.count(notebook_id)
    except Exception:  # noqa: BLE001 -- the strip shows without it
        return 0


def carry_on(notebook_id) -> None:
    """A run that was working when Plexora stopped goes on from the record; the move under way is made again. What it
    had spent stays spent. A background job ends there: its page is open again, and the person's."""
    from plexora.plugins.scimap.server import assistant, credits

    run = _load(notebook_id)
    if run and run["state"] == "working":
        lost = 0.0
        if run.get("move") and run.get("move_from") is not None and run.get("conversation"):
            chat = assistant.service(notebook_id)
            lost = _own(chat, run["conversation"], run["move_from"]) / credits.CREDIT_MICRO

        def again(r):
            if lost:
                r["moves"].append({"at": _now(), "kind": "interrupted", "question": None, "text": r["move"],
                                   "credits": round(lost, 2), "seconds": 0, "steps": 1, "changed": False,
                                   "ended": "interrupted"})
                r["used"] = round(r["used"] + lost, 2)
            r["move"] = r["move_from"] = None
            if r.get("job"):
                _end(r, "closed")

        _change(notebook_id, again)
        if run.get("job"):
            _ledger(notebook_id, run["id"])
        else:
            _go(notebook_id, run["id"])
