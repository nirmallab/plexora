"""A run: the assistant works an objective by itself, one move at a time, within a budget, while the person can watch,
steer or pause it.

    offer(id)              what the "Research this" sheet shows: the objective, the questions it could pursue (and why
                           one cannot be), the credits there are
    start(id, ...)         objective, questions, budget: the run begins, in the conversation that is open
    control(id, do, ...)   pause | resume | steer {text} | undo | add {credits} | finish
    state(id)              what the message box's strip shows

One move is one assistant turn on one question, limited to what is left of the budget. Code chooses the move: the
first question not yet settled, unless the person steered it. It stops by itself when

    the budget is spent             "Stopped at the budget"
    every question is settled       "Finished"
    two moves changed nothing       "Finished": nothing more comes from going on the same way
    what is left waits for a person an approval it asked for

Every move is kept in the run's ledger (move, question, credits, seconds, steps, how it ended): the budget reads it, and
the person can open it.
"""

from __future__ import annotations

import logging
import statistics
import threading
import time
import uuid

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.runs")

KEY = "run"
BUDGETS = (10, 25, 50)
#: A question is settled when each of its main hypotheses has one of these words.
SETTLED = ("supported", "one_cohort", "against", "mixed", "too_little")
#: Moves in a row that changed nothing before the run stops.
STILL = 2
#: The most moves a run makes, whatever its budget.
MOST_MOVES = 12
#: What a move is told: the steps of one question, at most this many.
MOVE_STEPS = 4
ORIGIN = "run"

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
    main = [h for h in q["hypotheses"] if h.get("role", "main") == "main"] or q["hypotheses"]
    return bool(main) and all(h.get("shown") in SETTLED for h in main)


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
    now = state(notebook_id)
    if now and now["state"] in ("working", "waiting", "paused"):
        raise RunError("busy", "A run is under way. Finish it first.")
    if not credits.state(assistant._GATEWAY)["can_send"]:  # noqa: SLF001
        raise RunError("no_credit", "There are no credits to run with.")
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


def _end(run, why) -> None:
    run.update(state="spent" if why == "budget" else "finished",
               ended=why, ended_at=_now(), move=None)


# -- the moves -------------------------------------------------------------------------------


def _next(run, asked, held=frozenset()) -> tuple:
    """The next move: what the person steered it to, else the first chosen question not yet settled and not held up
    by a task for the person (`held`)."""
    if run.get("steer"):
        return "steer", None, run["steer"]["text"]
    by_id = {q["id"]: q for q in asked}
    for qid in run["questions"]:
        q = by_id.get(qid)
        if q is not None and not _settled(q) and qid not in held:
            tries = sum(1 for m in run["moves"] if m.get("question") == qid)
            return "question", q, _message(run, q, tries)
    return None, None, None


def _message(run, q, tries) -> str:
    said = [f"[A run on the objective: {run['objective']}. Work by yourself; the person is not waiting on this "
            f"message.] Work on this question: {q['text']}"]
    if q["hypotheses"]:
        said.append("Its hypotheses: " + "; ".join(f"{h['text']} ({h['word']})" for h in q["hypotheses"]) + ".")
    if tries:
        said.append("It was worked on before and is still open: test what could explain it away, or how robust it "
                    "is (leave one patient out, another radius), instead of repeating the same analysis.")
    said.append(f"At most {MOVE_STEPS} analyses, then say in a few sentences where it stands.")
    return " ".join(said)


def _words(kind, q, text) -> str:
    if kind == "steer":
        return text[:120]
    return f"Working on: {q['text']}"


def _status(asked, ids) -> dict:
    return {q["id"]: [h.get("shown") for h in q["hypotheses"]] for q in asked if q["id"] in ids}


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


def _open(run, asked) -> list:
    by_id = {q["id"]: q for q in asked}
    return [i for i in run["questions"] if i in by_id and not _settled(by_id[i])]


def after_task(notebook_id) -> None:
    """A task was answered: a run that waited only for the person goes on."""
    from plexora.plugins.scimap.server import jobs

    run = _load(notebook_id)
    if run and run["state"] == "waiting" and run.get("ended") == "tasks" and jobs.on(notebook_id, "pick_up"):
        _change(notebook_id, lambda r: r.update(state="working", ended=None))
        _go(notebook_id, run["id"])


def _loop(notebook_id, run_id) -> None:
    from plexora.plugins.scimap.server import assistant, credits, jobs, tasks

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
        left = run["budget"] - run["used"]
        if left <= 0 or (run["moves"] and left < move_cost(run["moves"])):
            # A move limits new analyses, not what one turn costs: one that likely overruns is not started.
            _change(notebook_id, lambda r: _end(r, "budget"))
            return
        held = tasks.blocked(notebook_id)
        kind, q, text = _next(run, asked, held)
        if kind is None:
            if any(qid in held for qid in _open(run, asked)):
                # Everything left waits for the person: the run goes on when a task is answered (after_task).
                _change(notebook_id, lambda r: r.update(state="waiting", ended="tasks", move=None))
            else:
                _change(notebook_id, lambda r: _end(r, "settled"))
            return
        if len(run["moves"]) >= MOST_MOVES or _still(run):
            _change(notebook_id, lambda r: _end(r, "no_progress"))
            return
        if not credits.state(assistant._GATEWAY, refresh=True)["can_send"]:  # noqa: SLF001
            _change(notebook_id, lambda r: _end(r, "budget"))
            return
        before = _status(asked, run["questions"])
        # It works in the conversation that is open: what that one had cost before is not the run's.
        cid = run.get("conversation") or chat.current()
        cid = cid if cid and chat.store.exists(cid) else None
        spent_before = _charged(chat, cid)
        limits = {**chat.settings()["limits"], "steps": MOVE_STEPS, "credits": max(1, int(left))}
        started = time.monotonic()
        _change(notebook_id, lambda r: r.update(move=_words(kind, q, text), move_from=spent_before,
                                                steer=None if kind == "steer" else r.get("steer")))
        sent = chat.ask(text, conversation_id=cid, limits=limits, origin=ORIGIN, question=q["id"] if q else None,
                        said=_words(kind, q, text) if kind != "steer" else None)
        cid = sent["conversation_id"]
        _change(notebook_id, lambda r: r.update(conversation=cid))
        while not chat.wait(cid, 1.0):
            # An approval it asked for holds the move: the run waits for the person, then goes on.
            asking = _pending(chat, cid)
            now = _change(notebook_id, lambda r, asking=asking: r.update(state="waiting") if asking and r
                          and r["id"] == run_id and r["state"] == "working" else r.update(state="working") if not asking
                          and r and r["id"] == run_id and r["state"] == "waiting" else None) or {}
            if now.get("id") != run_id:
                return
        spent = max(0.0, (_charged(chat, cid) - spent_before) / credits.CREDIT_MICRO)
        after_asked = _questions(notebook_id)
        after = _status(after_asked, run["questions"])
        steps = _steps(chat, cid)
        move = {"at": _now(), "kind": kind, "question": q["id"] if q else None, "text": _words(kind, q, text),
                "credits": round(spent, 2), "seconds": round(time.monotonic() - started, 1), "steps": steps,
                "changed": after != before, "ended": "done"}

        def keep(r, move=move, spent=spent):
            if r is None or r["id"] != run_id:
                return
            r["moves"].append(move)
            r["used"] = round(r["used"] + spent, 2)
            r["move"] = None
            if r["state"] == "waiting":
                r["state"] = "working"

        _change(notebook_id, keep)


def move_cost(moves) -> float:
    """What a move has cost: the median of the moves given that spent anything, 0 when none did."""
    paid = [float(m.get("credits") or 0) for m in moves or [] if (m.get("credits") or 0) > 0]
    return statistics.median(paid) if paid else 0.0


def _still(run) -> bool:
    last = run["moves"][-STILL:]
    return len(last) == STILL and not any(m["changed"] or m["steps"] for m in last) and not run.get("steer")


def _charged(chat, cid) -> int:
    if not cid or not chat.store.exists(cid):
        return 0
    return int(chat.store.load(cid).get("charged_micro") or 0)


def _pending(chat, cid) -> bool:
    approvals = chat.store.control(cid).get("approvals") or {}
    return any(a.get("status") == "pending" for a in approvals.values())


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
                used += max(0.0, (_charged(chat, run["conversation"]) - run["move_from"]) / credits.CREDIT_MICRO)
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
    had spent stays spent."""
    from plexora.plugins.scimap.server import assistant, credits

    run = _load(notebook_id)
    if run and run["state"] == "working":
        lost = 0.0
        if run.get("move") and run.get("move_from") is not None and run.get("conversation"):
            chat = assistant.service(notebook_id)
            lost = max(0.0, (_charged(chat, run["conversation"]) - run["move_from"]) / credits.CREDIT_MICRO)

        def again(r):
            if lost:
                r["moves"].append({"at": _now(), "kind": "interrupted", "question": None, "text": r["move"],
                                   "credits": round(lost, 2), "seconds": 0, "steps": 1, "changed": False,
                                   "ended": "interrupted"})
                r["used"] = round(r["used"] + lost, 2)
            r["move"] = r["move_from"] = None

        _change(notebook_id, again)
        _go(notebook_id, run["id"])
