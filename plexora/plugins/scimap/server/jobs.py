"""Background jobs: what a study's intelligence does by itself while Plexora is open, each a switch, on by default
(owner, 2026-12-27), with one monthly limit on what the paid ones spend.

    keep_going      a run goes on with its page closed (off: it pauses after its move)
    pick_up         a run that waited for the person goes on when they answer a task
    rerun           steps that went out of date run again, when the notebook is not open
    open_questions  an open question nobody is working on gets a short run, within the month's limit
    papers          the notebooks' own "read papers after an answer" (ideas.py), the same switch

    lessons         what a person corrects (a hypothesis rejected, a doubt settled, a step of the assistant's removed, the
                    profile corrected) becomes a lesson, by code (learning.py)

Three more are listed and cannot be switched on yet, with why: reading new files, re-rating opportunities (worked out
each time they are shown), and looking for public data. They come with the parts they need.

A job never does what needs a yes: that waits in For you, and a question is not taken up where the notebook asks before
each step. A paid run is started only when what it can cost fits the month and `JOB_MOST`, keeps to its budget before
each call (spending.py), and ends when the person writes a message. Everything a job did is kept in the study's ledger, which
"While you were away" reads (`away`). Jobs run only while Plexora is open; a notebook whose page is open is left to
the person. A page behind other tabs says so: it counts as open for an hour after it was last looked at.

Kept per study in `jobs.json` in its folder: switches, the hours, the ledger, and when the person was last here. The
limit, and what was spent this month, are one for all studies (`purse.json` beside them): one wallet pays.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import math
import threading
import time

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.jobs")

#: key, name, what it costs, whether it can run in this version (or why not).
JOBS = (
    ("keep_going", "Keep going with the page closed", "Within the run\u2019s budget", None),
    ("pick_up", "Pick up after a task you finish", "Credits", None),
    ("rerun", "Rerun what went out of date", "Free", None),
    ("files", "Read new files in the study\u2019s folders", "Credits to interpret", "Comes with reading folders"),
    ("open_questions", "Work on open questions", "Credits", None),
    ("rerate", "Re-rate opportunities", "Free", "Always up to date: worked out each time they are shown"),
    ("papers", "Read papers for new findings", "Credits", None),
    ("lessons", "Note lessons from your corrections", "Free", None),
    ("public", "Look for public data that could test a question", "Search is free", "Comes with public data"),
)
NAMES = {k: name for k, name, _c, _w in JOBS}
#: The jobs in which the assistant works by itself: none runs in execution mode (`assistant.WORK_MODES`).
AI_JOBS = ("pick_up", "open_questions", "papers")
#: Whether jobs run before anybody switched one: the master switch and each job's own (the critic's is its own).
ON_AT_FIRST = True
LIMIT = 100
LIMITS = (1, 5000)
#: The hours a paid job may run: any time, or nights (8 PM to 7 AM, this computer's time).
HOURS = {"any": None, "nights": (20, 7)}
#: Seconds without the page before the person counts as away, and before a closed notebook is worked on.
AWAY_S = 300
#: A page that is open behind other tabs is left to the person this long after they last looked at it; a page counts
#: as open this long after it last said so (a browser lets a hidden page speak once a minute).
HIDDEN_S, OPEN_S = 3600, 150
#: A paid run a job starts, in credits: what it usually gets, the most it may get where a move costs more than that,
#: and the least worth starting.
JOB_BUDGET, JOB_MOST, JOB_MIN = 10, 20, 3
#: A question a job worked on is not worked on again by a job for this long.
AGAIN_S = 24 * 3600
TICK_S = 30
LEDGER = 200

_lock = threading.RLock()
_seen: dict = {}
_open: dict = {}
_ticker = None


def _study(notebook_id) -> str | None:
    from plexora.plugins.scimap.server import study

    return study.ensure(notebook_id) if study.available() else None


def _path(study_id):
    from plexora.plugins.scimap.server import study

    return study.folder(study_id) / "jobs.json"


def _read(study_id) -> dict:
    try:
        kept = json.loads(_path(study_id).read_text())
    except (OSError, ValueError):
        kept = {}
    return {"on": kept.get("on", ON_AT_FIRST), "jobs": kept.get("jobs") or {},
            "hours": kept.get("hours") if kept.get("hours") in HOURS else "any", "ledger": kept.get("ledger") or [],
            "last": kept.get("last"), "away_from": kept.get("away_from"), "tried": kept.get("tried") or {},
            "move_cost": float(kept.get("move_cost") or 0)}


def _change(study_id, fn) -> dict:
    with _lock:
        kept = _read(study_id)
        fn(kept)
        kept["ledger"] = kept["ledger"][-LEDGER:]
        path = _path(study_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(kept, default=str))
        tmp.replace(path)
        return kept


# -- the month, for all studies -------------------------------------------------------------------


def _purse_path():
    from plexora.plugins.scimap.server import study

    return study.root() / "purse.json"


def _purse() -> dict:
    """`{limit, month, spent}`: what paid jobs may spend each month and have spent this one, whichever study it was
    for. The first reading adds up what each study kept by itself, under the lowest limit one of them had."""
    month = _dt.datetime.now().strftime("%Y-%m")
    try:
        kept = json.loads(_purse_path().read_text())
    except (OSError, ValueError):
        kept = _from_studies()
    if kept.get("month") != month:
        kept.update(month=month, spent=0.0)
    return {"limit": int(kept.get("limit") or LIMIT), "month": month, "spent": float(kept.get("spent") or 0)}


def _from_studies() -> dict:
    now = _dt.datetime.now()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    spent, limits = 0.0, []
    for path in _purse_path().parent.glob("*/jobs.json"):
        try:
            kept = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        spent += sum(float(e.get("credits") or 0) for e in kept.get("ledger") or () if (e.get("at") or 0) >= start)
        if kept.get("limit"):
            limits.append(int(kept["limit"]))
    return {"limit": min(limits, default=LIMIT), "month": now.strftime("%Y-%m"), "spent": spent}


def _purse_change(fn) -> None:
    with _lock:
        kept = _purse()
        fn(kept)
        path = _purse_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(kept))
        tmp.replace(path)


def charge(study_id, entry) -> None:
    """A line of a study's ledger; what it cost counts toward the month."""
    spent = float(entry.get("credits") or 0)
    if spent:  # before the line is in the ledger, which a first reading adds up
        _purse_change(lambda k: k.update(spent=round(k["spent"] + spent, 2)))
    _change(study_id, lambda k: k["ledger"].append(entry))


def month_left() -> float:
    """What paid jobs may still spend this month, over all studies."""
    with _lock:
        kept = _purse()
    return kept["limit"] - kept["spent"]


def on(notebook_id, job) -> bool:
    """Whether `job` may run for this notebook's study: its switch and the master switch."""
    from plexora.plugins.scimap.server import assistant

    if job in AI_JOBS and assistant.executes(notebook_id):
        return False  # execution mode: the assistant does what it is asked, and nothing by itself
    study_id = _study(notebook_id)
    if study_id is None:
        return job in ("keep_going", "pick_up")  # what a run did before there were switches
    kept = _read(study_id)
    if job == "papers":
        from plexora.plugins.scimap.server import ideas

        return bool(kept["on"]) and bool(ideas.load(notebook_id).get("auto", ideas.AUTO_AT_FIRST))
    return bool(kept["on"]) and bool(kept["jobs"].get(job, ON_AT_FIRST))


def _in_hours(kept, now=None) -> bool:
    span = HOURS.get(kept["hours"])
    if not span:
        return True
    hour = _dt.datetime.fromtimestamp(now or time.time()).hour
    start, end = span
    return hour >= start or hour < end if start > end else start <= hour < end


def state(notebook_id) -> dict:
    study_id = _study(notebook_id)
    if study_id is None:
        return {"available": False}
    kept = _read(study_id)
    from plexora.plugins.scimap.server import ideas

    rows = []
    for key, name, cost, why in JOBS:
        value = bool(ideas.load(notebook_id).get("auto", ideas.AUTO_AT_FIRST)) if key == "papers" \
            else bool(kept["jobs"].get(key, ON_AT_FIRST))
        waits = ASKS_FIRST if key == "open_questions" and _asks_first(notebook_id) else None
        rows.append({"key": key, "name": name, "cost": cost, "on": value if why is None else key == "rerate",
                     "can": why is None, "why": why or waits})
    purse = _purse()
    return {"available": True, "on": kept["on"], "limit": purse["limit"], "used": round(purse["spent"], 2),
            "hours": kept["hours"], "jobs": rows}


#: Why open questions are left alone in a notebook whose steps wait for a yes.
ASKS_FIRST = "Waits while this notebook asks before each step"


def _asks_first(notebook_id) -> bool:
    """Whether a step would wait for the person's yes in this notebook (runs.asks_first)."""
    from plexora.plugins.scimap.server import assistant, runs

    return assistant.available()[0] and runs.asks_first(assistant.service(notebook_id))


def configure(notebook_id, given) -> dict:
    study_id = _study(notebook_id)
    if study_id is None:
        raise RunError("not_available", "This SCIMAP Pro keeps no study record.")
    can = {k for k, _n, _c, why in JOBS if why is None}
    limit = None
    if "limit" in given:
        try:
            limit = int(given["limit"])
        except (TypeError, ValueError):
            raise RunError("invalid_input", "The limit is a whole number of credits.") from None
        if not LIMITS[0] <= limit <= LIMITS[1]:
            raise RunError("invalid_input", f"The limit is between {LIMITS[0]} and {LIMITS[1]:,} credits a month.")

    def change(kept):
        if "on" in given:
            kept["on"] = bool(given["on"])
        if "hours" in given:
            if given["hours"] not in HOURS:
                raise RunError("invalid_input", "The hours are any or nights.")
            kept["hours"] = given["hours"]
        for key, value in (given.get("jobs") or {}).items():
            if key not in can:
                raise RunError("invalid_input", f"{NAMES.get(key, key)} cannot be switched here.")
            if key != "papers":
                kept["jobs"][key] = bool(value)

    _change(study_id, change)
    if limit is not None:
        _purse_change(lambda k: k.update(limit=limit))
    if "papers" in (given.get("jobs") or {}):
        from plexora.plugins.scimap.server import ideas, study

        for one in [n["id"] for n in study.get(study_id)["notebooks"]]:
            ideas.act(one, "", "auto", bool(given["jobs"]["papers"]))
    return state(notebook_id)


# -- the person, here or away --------------------------------------------------------------------


def saw(notebook_id, shown=True) -> None:
    """The notebook's page asked for something: the person is here. Back after `AWAY_S`, what happened since is told
    once (`away`). A page that is not `shown` (behind other tabs) is open, and nobody is looking at it."""
    now = time.time()
    with _lock:
        _open[notebook_id] = now
        if shown:
            _seen[notebook_id] = now
    if not shown:
        return
    study_id = _study(notebook_id)
    if study_id is None:
        return
    kept = _read(study_id)
    if kept["last"] and now - kept["last"] < 20:
        return  # asked often while open: written down every so often only

    def change(k):
        if k["last"] and now - k["last"] > AWAY_S and not k["away_from"]:
            k["away_from"] = k["last"]
        k["last"] = now

    _change(study_id, change)


def here(notebook_id, seconds=None) -> bool:
    """Whether the notebook's page was open in the last `seconds` (`AWAY_S`, read now: a demo shortens it)."""
    with _lock:
        at = _seen.get(notebook_id)
    return at is not None and time.time() - at < (AWAY_S if seconds is None else seconds)


def page_open(notebook_id) -> bool:
    """Whether the notebook's page is open, looked at or behind other tabs."""
    with _lock:
        at = _open.get(notebook_id)
    return at is not None and time.time() - at < OPEN_S


def _left_to_them(notebook_id, kept) -> bool:
    """Whether a job keeps off this notebook: its page is looked at, or open and looked at within the hour."""
    if here(notebook_id):
        return True
    looked = max(_seen.get(notebook_id) or 0, float(kept["last"] or 0))
    return page_open(notebook_id) and time.time() - looked < HIDDEN_S


def note(notebook_id, job, text, *, detail=None, badge=None, credits=0.0, go=None) -> None:
    """One line of what a job did, for "While you were away"."""
    study_id = _study(notebook_id)
    if study_id is None:
        return
    entry = {"at": time.time(), "job": job, "notebook": notebook_id, "text": str(text)[:240], "detail": detail,
             "badge": badge, "credits": round(float(credits or 0), 2), "go": go}
    charge(study_id, entry)


def away(notebook_id) -> dict | None:
    """What jobs did since the person left, once: `{since, credits, rows}`; None when nothing or they are back to it."""
    from plexora.plugins.scimap.server import tasks

    study_id = _study(notebook_id)
    if study_id is None:
        return None
    kept = _read(study_id)
    since = kept["away_from"]
    if not since:
        return None
    rows = [{**e, "by": NAMES.get(e["job"], e["job"])} for e in kept["ledger"] if (e.get("at") or 0) > since]
    if not rows:
        return None
    waiting = tasks.count(notebook_id)
    return {"since": since, "credits": round(sum(float(e.get("credits") or 0) for e in rows), 2), "rows": rows,
            "tasks": waiting}


def back(notebook_id) -> None:
    """The person read what happened while they were away."""
    study_id = _study(notebook_id)
    if study_id is not None:
        _change(study_id, lambda k: k.update(away_from=None))


# -- the jobs ----------------------------------------------------------------------------------


def tick(now=None) -> list:
    """One look at every notebook: what each job finds to do, done. Returns what was started."""
    from plexora.plugins.scimap.server import credits, store

    if not credits.entitled():
        return []  # Notebook AI held back from this licence: no job runs
    done = []
    for row in store.list_all():
        if not store.exists(row["id"]):
            continue  # still listed, its file gone (a folder moved or on a drive not here)
        try:
            done += _tick_one(row["id"], now)
        except Exception:  # noqa: BLE001 -- one notebook's trouble does not stop the others
            log.warning("a background job of %s failed", row["id"], exc_info=True)
    return done


def _tick_one(notebook_id, now=None) -> list:
    from plexora.plugins.scimap.server import runner, runs

    study_id = _study(notebook_id)
    if study_id is None:
        return []
    kept = _read(study_id)
    if not kept["on"] or _left_to_them(notebook_id, kept) or runner.active(notebook_id):
        return []
    run = runs.state(notebook_id)
    if run and run["state"] in ("working", "waiting") and run["alive"]:
        return []
    if run and run["job"] and run["state"] == "working":
        runs.carry_on(notebook_id)  # Plexora closed in the middle of it: what it spent is kept, and it is over
    out = []
    if kept["jobs"].get("lessons", ON_AT_FIRST):
        out += _lessons(notebook_id)
    if kept["jobs"].get("rerun", ON_AT_FIRST):
        out += _rerun(notebook_id)
    if not out and kept["jobs"].get("open_questions", ON_AT_FIRST) and _in_hours(kept, now):
        out += _open_question(notebook_id, kept)
    return out


def _lessons(notebook_id) -> list:
    """Lessons from what was corrected since the last look. Free, and it never holds up the other jobs."""
    from plexora.plugins.scimap.server import learning

    kept = [k for k in learning.harvest(notebook_id) if k.get("new")]
    if kept:
        note(notebook_id, "lessons", f"{len(kept)} lesson{'s' if len(kept) != 1 else ''} noted from what was corrected")
    return []


def _rerun(notebook_id) -> list:
    """The steps that went out of date, run again in order, the way the page's Run all would."""
    from plexora.plugins.scimap.server import notebooks

    cells = notebooks.view(notebook_id)["notebook"]["cells"]
    stale = [(i, c) for i, c in enumerate(cells, 1) if c.get("state") == "outdated"]
    if not stale:
        return []
    queued = notebooks.run_all(notebook_id, outdated=True)
    if queued and isinstance(queued[0], dict) and queued[0].get("error"):
        return []  # what Run all refuses waits for the person
    why = next((c.get("stale") for _i, c in stale if c.get("stale")), None)
    if isinstance(why, dict):
        why = why.get("reason")
    note(notebook_id, "rerun", f"{len(stale)} step{'s' if len(stale) != 1 else ''} rerun"
         + (f" after {str(why).rstrip('.')[:1].lower() + str(why).rstrip('.')[1:]}" if isinstance(why, str) else ""),
         detail=None, go={"step": stale[0][1]["id"]})
    return [("rerun", len(stale))]


def _open_question(notebook_id, kept) -> list:
    """The first open question nobody is working on, a short run within what is left of the month."""
    from plexora.plugins.scimap.server import assistant, credits, notes, runs, spending, tasks

    chat = assistant.service(notebook_id)
    if runs.asks_first(chat):
        return []  # its first step would wait for a yes nobody is here to give
    most = min(int(month_left()), JOB_MOST)
    # What one move can cost, in a conversation the provider does not hold yet: one that does not fit is not started.
    need = max(spending.a_move(spending.rows_of(chat)) / credits.CREDIT_MICRO, kept["move_cost"])
    if most < max(JOB_MIN, need) or not credits.state(assistant._GATEWAY)["can_send"]:  # noqa: SLF001
        return []
    held = tasks.blocked(notebook_id)
    now = time.time()
    open_ = [q for q in runs._questions(notebook_id)  # noqa: SLF001
             if not runs._settled(q) and q["id"] not in held  # noqa: SLF001
             and now - float(kept["tried"].get(q["id"]) or 0) > AGAIN_S]
    if not open_:
        return []
    q = open_[0]
    objective = (notes.card(notebook_id).get("objective") or {}).get("text") or "Work on the open questions"
    budget = min(most, max(JOB_BUDGET, math.ceil(need)))
    runs.start(notebook_id, objective, [q["id"]], budget, job="open_questions")
    _change(_study(notebook_id), lambda k: k["tried"].update({q["id"]: now}))
    return [("open_questions", q["id"])]


#: Why a job's run ended, where somebody or something cut it short.
OVER = {"by_person": "you stopped it", "gave_way": "stopped for your message", "budget": "stopped at its budget",
        "closed": "Plexora closed", "asks_first": "this notebook now asks before each step"}


def after_run(notebook_id, run) -> None:
    """A run a job started ended: each move is a line of the ledger, with what it cost."""
    if not run or not run.get("job"):
        return
    from plexora.plugins.scimap.server import questions, runs

    cost = runs.move_cost(run.get("moves"))
    if cost:
        _change(_study(notebook_id), lambda k: k.update(move_cost=round(cost, 2)))
    words = {q["id"]: (q.get("badge") or {}).get("word") for q in questions.ledger(notebook_id)["questions"]}
    moves, over = run.get("moves") or [], OVER.get(run.get("ended"))
    if over and run["ended"] == "budget":
        over = f"stopped at its budget of {run['budget']} credits"
    for m in moves:
        word = words.get(m.get("question"))
        asked = m["text"].replace("Working on: ", "")
        said = "is now" if m.get("changed") else "still"
        text = f"\u201c{asked}\u201d {said} {word.lower()}" if word and m.get("question") else asked
        detail = [f"{m['steps']} new step{'s' if m['steps'] != 1 else ''}" if m.get("steps") else None,
                  over if m is moves[-1] else None]
        note(notebook_id, run["job"], text, detail=", ".join(d for d in detail if d) or None, badge="Changed" if m.get("changed") else None, credits=m.get("credits") or 0,
             go={"question": m.get("question")} if m.get("question") else None)
    if run.get("ended") == "tasks":
        note(notebook_id, run["job"], "Stopped: what is left needs your answer", go={"tasks": True})


def start_ticking(app=None) -> None:
    """The jobs' clock, once per process, while Plexora is open. Never in a test (tests call `tick`)."""
    global _ticker
    import os

    if os.environ.get("PYTEST_CURRENT_TEST") or (app is not None and app.config.get("TESTING")):
        return
    with _lock:
        if _ticker is not None and _ticker.is_alive():
            return

        def loop():
            while True:
                time.sleep(TICK_S)
                try:
                    tick()
                except Exception:  # noqa: BLE001 -- the clock goes on
                    log.warning("background jobs: a tick failed", exc_info=True)

        _ticker = threading.Thread(target=loop, name="scimap-jobs", daemon=True)
        _ticker.start()
