"""What the notebook's intelligence learns, for a notebook: the run ledger, cost by role, and lessons.

    note_move(notebook_id, run, move)   one move of a run, into the study's ledger (runs.py, after each move)
    note_turn(notebook_id, cid, turn)   one turn a person asked for, the same way (assistant.py, when a turn ends)
    harvest(notebook_id)                lessons from what a person corrected since the last look (free, by code)
    before_ops / after_ops              a person removed steps the assistant had added: the ledger and a lesson say so
    lessons(notebook_id)                the study's lessons and the ones that hold across studies
    promote(lesson_id, scope)           a person says a lesson holds beyond its study
    usage(notebook_id)                  the ledger's totals by role and kind, and what each conversation's calls cost

The engine does the work (`plexora.intelligence.loop`, `plexora.intelligence.lessons`); this module finds the
study's record, the conversations' trace and the profile. Nothing here calls a model or spends credits, and nothing
raises into what called it: a notebook works the same without its ledger.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger("plexora.scimap.learning")

#: The most moves `usage` lists, newest last.
MOST_MOVES = 50


def _held(notebook_id):
    from plexora.plugins.scimap.server import study

    try:
        if not study.available():
            return None, None
        study_id = study.of(notebook_id)
        return (study.store_of(study_id), study_id) if study_id else (None, None)
    except Exception:  # noqa: BLE001
        log.debug("no study record for %s", notebook_id, exc_info=True)
        return None, None


def _ensure(notebook_id):
    """The study's record, made when the notebook has none yet (it has something to keep now)."""
    from plexora.plugins.scimap.server import study

    try:
        if not study.available():
            return None, None
        study_id = study.ensure(notebook_id)
        return study.store_of(study_id), study_id
    except Exception:  # noqa: BLE001
        log.debug("no study record for %s", notebook_id, exc_info=True)
        return None, None


def _trace(notebook_id):
    from plexora.plugins.scimap.server import store

    try:
        return store.notebook_dir(notebook_id) / "assistant" / "trace.sqlite"
    except Exception:  # noqa: BLE001
        return None


def pool():
    from plexora.intelligence.lessons import Pool

    return Pool()


def _profile(held):
    from plexora.intelligence.profile import store as profiles

    try:
        return profiles.current(held)
    except Exception:  # noqa: BLE001
        return None


def _filled(notebook_id, move) -> dict:
    """The move with what its calls cost, read from the conversation's trace, where the move did not say."""
    from plexora.intelligence.loop import usage

    path = _trace(notebook_id)
    if path is None or not move.get("conversation"):
        return move
    got = usage.for_move(path, move)
    out = dict(move)
    if not out.get("tokens"):
        out["tokens"] = got["tokens"]
    if not out.get("calls"):
        out["calls"] = got["calls"]
    out["refused"] = int(out.get("refused") or 0) + got["refused"] + got["tools_failed"]
    return out


# -- the ledger ---------------------------------------------------------------------------------------------------


def note_move(notebook_id, run, move) -> None:
    """One move of a run, kept in the study's ledger. `run` is the run (`runs._load`), `move` the entry runs.py keeps
    in it (`at` is when it ended, `seconds` how long it took)."""
    try:
        held, _ = _ensure(notebook_id)
        if held is None:
            return
        from plexora.intelligence.loop import ledger

        ended = float(move.get("at") or time.time())
        seconds = float(move.get("seconds") or 0)
        started = ended - seconds
        index = len((run or {}).get("moves") or ())
        entry = {"id": f"{(run or {}).get('id') or 'run'}:{index}:{int(started)}", "kind": move.get("kind") or "question",
                 # A move code made (a step, no model) is not the analyst's.
                 "role": "code" if move.get("by") == "code" else "analyst",
                 "run": (run or {}).get("id"), "question": move.get("question"),
                 "conversation": (run or {}).get("conversation"), "notebook": notebook_id, "at": started,
                 "seconds": seconds, "credits": move.get("credits"),
                 "steps": move.get("step_ids") or _last_turn_steps(notebook_id, (run or {}).get("conversation")),
                 "text": move.get("text"), "ended": move.get("ended"),
                 "changed": ledger.changed(held, started, ended) if move.get("changed") else []}
        ledger.record(held, _filled(notebook_id, entry), by="system")
        harvest(notebook_id)
    except Exception:  # noqa: BLE001 -- the run goes on without its ledger entry
        log.warning("a move of %s was not put in the ledger", notebook_id, exc_info=True)


def _last_turn_steps(notebook_id, cid) -> list:
    """The steps (cell ids) the conversation's last turn made."""
    if not cid:
        return []
    try:
        from plexora.plugins.scimap.server import assistant

        if not assistant.exists(notebook_id):
            return []
        events = assistant.service(notebook_id).store.events(cid, 0)
    except Exception:  # noqa: BLE001
        return []
    last = max((e.get("turn") or 0 for e in events if e.get("event") == "anchor"), default=0)
    return list(dict.fromkeys(e["cell_id"] for e in events if e.get("event") == "step" and e.get("turn") == last
                              and e.get("stage") == "started" and e.get("cell_id")))


def _origin(chat, cid) -> str | None:
    for event in reversed(chat.store.events(cid, 0)):
        if event.get("event") == "anchor":  # the turn's start says who began it; its message does not
            return event.get("origin")
    return None


def note_turn(notebook_id, chat, cid, turn) -> None:
    """A turn a person asked for, kept in the ledger when it ends. A run's own turns are kept by the run (`note_move`),
    with the question it worked on."""
    try:
        if turn is None or _origin(chat, cid) == "run":
            return
        held, _ = _held(notebook_id)
        if held is None:
            return
        from plexora.intelligence.loop import ledger
        from plexora.plugins.scimap.server import credits

        ended = time.time()
        seconds = max(0.0, time.monotonic() - float(turn.started))
        started = ended - seconds
        entry = {"id": f"{cid}:{turn.number}", "kind": "turn", "role": "analyst", "conversation": cid,
                 "notebook": notebook_id, "at": started, "seconds": seconds,
                 "credits": float(turn.charged or 0) / credits.CREDIT_MICRO, "steps": list(turn.steps),
                 "refused": sum(int(n) for n in (turn.refused or {}).values()),
                 "changed": ledger.changed(held, started, ended)}
        ledger.record(held, _filled(notebook_id, entry), by="system")
        harvest(notebook_id)
    except Exception:  # noqa: BLE001 -- the turn is over whatever becomes of its ledger entry
        log.warning("a turn of %s was not put in the ledger", notebook_id, exc_info=True)


# -- lessons ------------------------------------------------------------------------------------------------------


def harvest(notebook_id) -> list:
    """Lessons from what a person corrected since the last look, kept in the study and observed across studies.
    Free. Off when the study's "Note lessons" switch is."""
    try:
        from plexora.plugins.scimap.server import jobs

        if not jobs.on(notebook_id, "lessons"):
            return []
        held, study_id = _held(notebook_id)
        if held is None:
            return []
        from plexora.intelligence import lessons as _lessons

        return _lessons.harvest(held, profile=_profile(held), study_id=study_id, pool=pool())
    except Exception:  # noqa: BLE001
        log.warning("no lessons were read for %s", notebook_id, exc_info=True)
        return []


def _step_of(cell) -> dict:
    from plexora.plugins.scimap.server import registry, tools

    tool = cell.get("tool")
    try:
        functions = [f.get("key") or f.get("name") for f in registry.functions(tool)]
    except Exception:  # noqa: BLE001
        functions = []
    return {"cell": cell["id"], "tool": tool, "name": (tools.TOOLS.get(tool) or {}).get("name") or tool,
            "function": next((f for f in functions if f), None)}


def before_ops(notebook_id, ops) -> list:
    """The steps the assistant added that these operations remove: read before they are gone."""
    try:
        gone = {str(op.get("id")) for op in ops or () if isinstance(op, dict) and op.get("op") == "remove_cell"}
        if not gone:
            return []
        from plexora.plugins.scimap.server import store

        return [_step_of(c) for c in store.load(notebook_id).get("cells") or ()
                if c.get("id") in gone and isinstance(c.get("by"), dict) and c["by"].get("kind") != "person"]
    except Exception:  # noqa: BLE001
        log.debug("the removed steps of %s were not read", notebook_id, exc_info=True)
        return []


def after_ops(notebook_id, removed) -> None:
    """A person removed steps the assistant had added: the moves that made them show them as discarded, and each is a
    lesson for this study."""
    if not removed:
        return
    try:
        held, study_id = _held(notebook_id)
        if held is None:
            return
        from plexora.intelligence import lessons as _lessons
        from plexora.intelligence.loop import ledger
        from plexora.plugins.scimap.server import jobs

        ledger.discarded(held, [s["cell"] for s in removed], by="person")
        if jobs.on(notebook_id, "lessons"):
            profile, shared = _profile(held), pool()
            for step in removed:
                made = _lessons.removed_step(held, step, profile=profile)
                node = held.node(made["id"]) if made.get("id") else None
                if node is not None:
                    shared.observe(study_id, node)
    except Exception:  # noqa: BLE001
        log.warning("the removed steps of %s were not noted", notebook_id, exc_info=True)


def lessons(notebook_id) -> dict:
    """`{study: [...], shared: [...], everywhere: [...]}`: this study's lessons, the ones other studies showed too that
    bear on it, and every lesson kept across studies (for the person to promote or forget)."""
    harvest(notebook_id)
    held, study_id = _held(notebook_id)
    own = []
    if held is not None:
        for node in held.nodes("lesson"):
            props = node.get("props") or {}
            own.append({"id": node["id"], "text": node["text"], "kind": node.get("kind"), "scope": props.get("scope"),
                        "signal": props.get("signal"), "function": props.get("function"),
                        "applies": props.get("applies"), "times": props.get("times")})
    shared = pool()
    return {"study": own, "shared": [{"id": n["id"], "text": n["text"], **n["props"]}
                                     for n in shared.shared(besides=study_id)],
            "everywhere": shared.listing()}


def promote(lesson_id, scope="data_kind") -> dict:
    """A person's word that a lesson holds beyond its study."""
    from plexora.plugins.scimap.server.adapter import RunError

    try:
        return pool().promote(lesson_id, scope=scope, by="person")
    except KeyError:
        raise RunError("invalid_input", "There is no such lesson.") from None
    except ValueError:
        raise RunError("invalid_input", "A lesson holds for data of this kind or everywhere.") from None


def forget(lesson_id) -> bool:
    return pool().forget(lesson_id)


def shared_for(notebook_id) -> list:
    """The lessons from other studies a card may read for this notebook's study."""
    try:
        _, study_id = _held(notebook_id)
        return pool().shared(besides=study_id)
    except Exception:  # noqa: BLE001
        return []


# -- cost ---------------------------------------------------------------------------------------------------------


def usage(notebook_id, conversation=None) -> dict:
    """The study's moves, by role and by kind, from its ledger of moves; and what this notebook was charged, in all
    and by role, from its ledger of model calls (`totals.credits`, `calls`): every call, the reviewer's, the reader's
    and the ones no move stands for included."""
    from plexora.intelligence.loop import ledger
    from plexora.intelligence.loop import usage as _usage

    from plexora.plugins.scimap.server import spending

    spending.settle(notebook_id)
    held, _ = _held(notebook_id)
    moves = ledger.moves(held, conversation=conversation) if held is not None else []
    path = _trace(notebook_id)
    calls = _usage.summary(path, conversation=conversation) if path is not None else None
    return {"totals": _as_charged(ledger.totals(moves), calls), "moves": moves[-MOST_MOVES:], "calls": calls}


def _as_charged(totals, calls) -> dict:
    """The moves' totals with the credits and calls the notebook's ledger of model calls holds (spending.py): a move
    knows its turn's own calls, and the ledger every call the gateway charged, a round of Ideas among them. One number
    is shown everywhere. Credits by kind of move are left out: no move stands for the calls made outside one."""
    if not calls:
        return totals
    out = {**totals, "credits": round(calls["credits"], 4), "calls": calls["calls"],
           "by_role": {k: dict(v) for k, v in totals["by_role"].items()},
           "by_kind": {k: {f: n for f, n in v.items() if f != "credits"} for k, v in totals["by_kind"].items()}}
    for role in {*out["by_role"], *calls["by_role"]}:
        paid = calls["by_role"].get(role) or {"credits": 0.0, "calls": 0}
        into = out["by_role"].setdefault(role, {"moves": 0})
        into.update(credits=round(paid["credits"], 4), calls=paid["calls"])
    return out



#: The roles of the usage page, in order, each with what it does. A role the trace names besides these shows under its
#: own name, after them.
ROLES = (("analyst", "Analyst", "Answers and runs the moves"), ("reviewer", "Reviewer", "Reads a conclusion before you do"),
         ("reader", "Reader", "Reads papers"), ("scout", "Scout", "Finds opportunities"),
         ("keep_warm", "Keeping ready", "Holds what was read between calls"),
         ("code", "Code", "Steps run without a model"))
#: The page's window: this week.
WEEK = 7 * 86400


def spend(notebook_id, *, since=None) -> dict:
    """The usage page: each role's calls, credits and failed calls this week, and the totals. A call the person stopped
    is counted as stopped, never as failed. Calls come from this
    notebook's conversations (`loop.usage`); code moves, which call no model, from the study's ledger."""
    from plexora.intelligence import roles as _roles
    from plexora.intelligence.loop import ledger
    from plexora.intelligence.loop import usage as _usage

    from plexora.plugins.scimap.server import spending

    start = time.time() - WEEK if since is None else float(since)
    path = _trace(notebook_id)
    spending.settle(notebook_id)
    rows = _usage.calls(path, start=start) if path is not None and path.exists() else {"model": [], "tools": []}
    tally, waiting, stopped = {}, 0, 0
    for row in rows["model"]:
        if row.get("problem") == spending.UNSETTLED and row.get("charged_micro") is None:
            waiting += 1    # a call a stop cut: the gateway charges it later, and its row says so, not 0
            continue
        into = tally.setdefault(_usage.role_of(row.get("task"), row.get("kind")), {"calls": 0, "credits": 0.0, "failed": 0})
        into["calls"] += 1
        into["credits"] += float(row.get("charged_micro") or 0) / _usage.CREDIT_MICRO
        if row.get("problem") in (spending.STOPPED, spending.UNSETTLED):
            stopped += 1    # the person pressed Stop: nothing failed
        elif row.get("problem") or row.get("valid") == 0:
            into["failed"] += 1
    for row in rows["tools"]:
        if row.get("ok") == 0:
            role = row.get("agent") if row.get("agent") in _roles.ROLES else "analyst"
            tally.setdefault(role, {"calls": 0, "credits": 0.0, "failed": 0})["failed"] += 1
    held, _ = _held(notebook_id)
    code = [m for m in (ledger.moves(held) if held is not None else []) if m.get("role") == "code"
            and float(m.get("at") or 0) >= start]
    if code:
        tally["code"] = {"calls": len(code), "credits": 0.0, "failed": 0}
    known = {key: (word, does) for key, word, does in ROLES}
    order = [key for key, *_ in ROLES if key in tally or key in ("analyst", "reviewer", "reader", "scout", "code")]
    order += sorted(k for k in tally if k not in known)
    out = []
    for key in order:
        got = tally.get(key) or {"calls": 0, "credits": 0.0, "failed": 0}
        word, does = known.get(key, (key.replace("_", " ").capitalize(), ""))
        out.append({"role": key, "word": word, "does": does, "calls": got["calls"],
                    "credits": round(got["credits"], 1), "failed": got["failed"]})
    total = {"credits": round(sum(r["credits"] for r in out), 1), "calls": sum(r["calls"] for r in out) + waiting,
             "failed": sum(r["failed"] for r in out)}
    if waiting:
        out.append({"role": "stopped", "word": "Stopped, charge not yet known", "does": "The gateway charges a stopped call afterwards",
                    "calls": waiting, "credits": None, "failed": 0})
    return {"rows": out, **total, "since": start, **({"stopped": stopped + waiting} if stopped + waiting else {}),
            **({"charge_not_yet_known": waiting} if waiting else {})}


#: Where a lesson came from, by what raised it, else by its kind.
FROM = {"claim_rejected": "You rejected a hypothesis", "doubt_settled": "You settled a doubt",
        "profile_corrected": "You corrected what the study is",
        "step_removed": "You removed a step the assistant added",
        "failed": "It did not work", "uninformative": "It told nothing", "misleading": "It misled",
        "not_measurable": "It could not be measured", "corrected": "You corrected it"}
SCOPE_WORDS = {"study": "This study only", "data_kind": "Used in other studies of this kind",
               "everywhere": "Used in every study"}


def _entry_of(entries, node_id):
    return next((e for e in entries if node_id in (e.get("seen") or ()) or e.get("id") == node_id), None)


def listing(notebook_id) -> list:
    """The lessons page: this study's lessons, then the ones other studies showed that bear on it. Each row says where
    it came from, how far it reaches, whether a person can still widen it, and "Needs another look" with the reason
    when what it rests on went out of date."""
    from plexora.intelligence.lessons import Pool
    from plexora.intelligence.record import lookagain

    from plexora.plugins.scimap.server import notes, research

    harvest(notebook_id)
    held, study_id = _held(notebook_id)
    shared = pool()
    # What the person told the assistant to keep: here so they can see how far each note reaches, and change it.
    told = [{"id": n["id"], "text": n["text"], "from": "You told the assistant", "at": research._at(n.get("created_at")),  # noqa: SLF001
             "scope": SCOPE_WORDS[reach], "can_widen": reach == "study", "look_again": None}
            for reach, held_notes in (("study", notes.about_data(notebook_id)), ("everywhere", notes.people()))
            for n in held_notes]
    entries = shared._read()  # noqa: SLF001 -- the page needs the entries' own studies and promotions
    out, matched = [], set()
    for node in (held.nodes("lesson") if held is not None else []):
        props = node.get("props") or {}
        entry = _entry_of(entries, node["id"])
        if entry:
            matched.add(entry["id"])
        reaches = (entry or {}).get("scope") if entry and Pool.holds(entry) else "study"
        out.append({"id": node["id"], "text": node["text"],
                    "from": FROM.get(props.get("signal")) or FROM.get(node.get("kind")) or "Kept by the assistant",
                    "at": research._at(node.get("created_at")),  # noqa: SLF001
                    "scope": SCOPE_WORDS.get(reaches, SCOPE_WORDS["data_kind"]), "can_widen": reaches == "study",
                    "look_again": lookagain.of(held, node).get("look_again")})
    for row in shared.shared(besides=study_id):
        if row["id"] in matched:
            continue
        n = int(row["props"].get("studies") or 0)
        out.append({"id": row["id"], "text": row["text"], "from": f"Kept in {n} studies" if n > 1 else "From another study",
                    "at": None, "scope": SCOPE_WORDS.get(row["props"].get("scope"), SCOPE_WORDS["data_kind"]),
                    "can_widen": False, "look_again": None})
    return told + out


def widen(notebook_id, lesson_id, scope="data_kind") -> dict:
    """A person says one of this study's lessons holds beyond it: it is observed across studies first if it was not."""
    from plexora.plugins.scimap.server.adapter import RunError

    if lesson_id.startswith("mem_"):
        from plexora.plugins.scimap.server import notes

        return notes.widen(notebook_id, lesson_id)
    held, study_id = _held(notebook_id)
    shared = pool()
    entry = _entry_of(shared._read(), lesson_id)  # noqa: SLF001
    if entry is None and held is not None and study_id:
        node = held.node(lesson_id)
        if node is not None and node.get("node_type") == "lesson" and node.get("retired_rev") is None:
            entry = shared.observe(study_id, node)
    if entry is None:
        raise RunError("invalid_input", "There is no such lesson.")
    return promote(entry["id"], scope)


def drop(notebook_id, lesson_id) -> bool:
    """A person takes a lesson away: from this study's record and from across studies."""
    if lesson_id.startswith("mem_"):
        from plexora.plugins.scimap.server import notes

        return bool(notes._forget(notebook_id, lesson_id))  # noqa: SLF001
    held, _ = _held(notebook_id)
    shared = pool()
    entry = _entry_of(shared._read(), lesson_id)  # noqa: SLF001
    gone = shared.forget(entry["id"]) if entry else False
    ids = {lesson_id, *((entry or {}).get("seen") or ())}
    if held is not None:
        from plexora.intelligence.record.store import actorOf

        live = [i for i in ids if (held.node(i) or {}).get("node_type") == "lesson"
                and (held.node(i) or {}).get("retired_rev") is None]
        if live:
            def work(tx):
                for i in live:
                    tx.emit("node.updated", {"id": i, "fields": {"state": "forgotten", "retired": True}})
            held.transact(f"lesson:forget:{lesson_id}:{time.time()}", work, actor=actorOf("person"))
            gone = True
    return gone


__all__ = ["after_ops", "before_ops", "drop", "forget", "harvest", "lessons", "listing", "note_move", "note_turn",
           "promote", "shared_for", "spend", "usage", "widen"]
