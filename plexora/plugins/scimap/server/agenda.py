"""The notebook's agenda: what is next, computed by the engine (`plexora.intelligence.agenda`) from the ledger.

    situation(id, asked=None)     what the engine reads: the questions as the ledger has them, the tasks, the steps
    compute(id, asked=None)       every move open now, best first, with the limits and the stuck questions
    view(id)                      what the page reads: "Next" (up to three moves) and the rest
    mark(id, do, move)            pin | unpin | dismiss | restore: the only things kept (`agenda` in the notebook)
    act(id, move, by)             make a code move: run a declared test, a check or a first-look step. No model, no
                                  credits. Returns `{steps, state, error}`

A run (runs.py) asks `compute` for its next move each time and stops by `agenda.stop`.
"""

from __future__ import annotations

import logging

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.agenda")

KEY = "agenda"
MARKS = ("pin", "unpin", "dismiss", "restore")
#: Most moves the page is sent besides "Next".
LISTED = 30

#: The heading over a refusal of a move: never the one meant for a setting.
MOVE_REFUSED = "That move can't be made"


def _marks(notebook_id) -> dict:
    from plexora.plugins.scimap.server import store

    held = store.get_meta(notebook_id, KEY, None) or {}
    return {"pinned": list(held.get("pinned") or ()), "dismissed": list(held.get("dismissed") or ())}


def _tasks(notebook_id) -> list:
    from plexora.plugins.scimap.server import study, tasks

    if not study.available():
        return []
    try:
        return [{"id": n["id"], "title": n.get("title"), "blocks": list((n.get("props") or {}).get("blocks") or ())}
                for n in tasks._held(notebook_id).nodes("task") if n.get("state") == "open"]  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the agenda stands without them
        return []


def _steps(notebook_id) -> list:
    from plexora.plugins.scimap.server import store

    return [{"tool": c.get("tool"), "params": c.get("params") or {}, "state": c.get("state")}
            for c in store.load(notebook_id).get("cells") or [] if c.get("tool")]


def _facts(notebook_id) -> dict:
    from plexora.plugins.scimap.server import agentsteps, registry

    out = {"tools": [t if isinstance(t, str) else (t.get("id") or t.get("tool")) for t in registry.offered()]}
    try:
        out["labels"] = any(len(v) > 1 for v in agentsteps.labelled(notebook_id).values())
    except Exception:  # noqa: BLE001 -- without it, the steps that need labels are left out of the first look
        out["labels"] = False
    return out


def _gaps(notebook_id) -> list:
    from plexora.plugins.scimap.server import profile

    try:
        return [{"key": f"{g.get('kind')}:{','.join(g.get('about') or ())}", "text": g["what"]}
                for g in profile.gaps(notebook_id) or () if g.get("then") == "lookup"]
    except Exception:  # noqa: BLE001
        return []


def _ideas(notebook_id) -> list:
    from plexora.plugins.scimap.server import opportunities

    try:
        return [{"id": o["id"], "text": o.get("question") or o["text"]} for o in opportunities.listing(notebook_id)
                if not o.get("needs")][:5]
    except Exception:  # noqa: BLE001
        return []


def _holdout(notebook_id) -> bool:
    """Whether patients were set aside for confirmation in this notebook's study."""
    try:
        from plexora.plugins.scimap.server import holdout
    except ImportError:
        return False
    try:
        return bool(holdout.held(notebook_id))
    except Exception:  # noqa: BLE001
        return False


def _row(h) -> dict:
    return {k: h.get(k) for k in ("id", "text", "role", "status", "shown", "test", "from_idea", "trend", "held")} | {
        "objections": [{k: o.get(k) for k in ("id", "text", "state", "by", "rule_out", "limits")}
                       for o in h.get("objections") or ()]}


def questions_of(asked) -> list:
    """The ledger's questions as the engine reads them."""
    return [{"id": q["id"], "text": q["text"], "state": q.get("state") or "open", "answer": q.get("answer"),
             "hypotheses": [_row(h) for h in q.get("hypotheses") or ()]} for q in asked]


def situation(notebook_id, asked=None, *, full=True) -> dict:
    """What the engine reads. `asked`: the ledger's questions when the caller has them. `full=False` leaves out what
    only the page's list needs (lookups and ideas)."""
    from plexora.plugins.scimap.server import tasks

    if asked is None:
        from plexora.plugins.scimap.server import runs

        asked = runs._questions(notebook_id)  # noqa: SLF001
    out = {"questions": questions_of(asked), "held": sorted(tasks.blocked(notebook_id)), "tasks": _tasks(notebook_id),
           "steps": _steps(notebook_id), "facts": _facts(notebook_id), "holdout": _holdout(notebook_id),
           **_marks(notebook_id)}
    if full:
        out.update(gaps=_gaps(notebook_id), ideas=_ideas(notebook_id))
    return out


def compute(notebook_id, asked=None, *, full=True) -> dict:
    from plexora.intelligence.agenda import moves

    return moves.compute(situation(notebook_id, asked, full=full))


def view(notebook_id) -> dict:
    """`{next, moves, limits, cannot, tasks}`: "Next" is up to three moves anyone can start, each with why. Works
    without credits."""
    from plexora.intelligence.agenda import moves

    found = compute(notebook_id)
    said = {m["id"]: m.get("message") for m in found["moves"]}
    listed = [{k: m.get(k) for k in ("id", "kind", "tier", "title", "why", "by", "question", "hypothesis", "pinned",
                                      "waiting", "objection", "message")} | {"tier_name": moves.TIERS[m["tier"]]}
              for m in found["moves"][:LISTED]]
    # A model move is started by sending what it is told to do; `hidden`: the dismissed moves that would be open.
    return {"next": [m | {"message": said.get(m["id"])} for m in moves.first(found["moves"])], "moves": listed,
            "limits": found["limits"], "cannot": found["cannot"], "tasks": found["tasks"],
            "hidden": found.get("hidden") or []}


def mark(notebook_id, do, move_id) -> dict:
    """A person pins a move (it comes first while it stays the same), dismisses it, or takes either back."""
    from plexora.plugins.scimap.server import store

    if do not in MARKS:
        raise RunError("invalid_input", "A move can be pinned, unpinned, dismissed or restored.", title=MOVE_REFUSED)
    move_id = str(move_id or "").strip()
    if not move_id.startswith("mv_"):
        raise RunError("invalid_input", "Say which move.", title=MOVE_REFUSED)

    def change(held):
        held = {"pinned": list((held or {}).get("pinned") or ()), "dismissed": list((held or {}).get("dismissed") or ())}
        for key in ("pinned", "dismissed"):
            held[key] = [m for m in held[key] if m != move_id]
        if do == "pin":
            held["pinned"].insert(0, move_id)
        elif do == "dismiss":
            held["dismissed"].append(move_id)
        held["dismissed"] = held["dismissed"][-200:]
        return held

    store.update_meta(notebook_id, KEY, change, None)
    return view(notebook_id)


#: The part of SCIMAP Pro's guides a model move reads (`retrieve.HEADINGS`).
GUIDE = {"frame": "frame", "rival": "frame", "predict": "frame", "check": "check", "robust": "check",
         "confirm": "judge"}
GUIDE_CHARS = 1_200


def guide(notebook_id, move, question_text="") -> str:
    """What a model move should know, found by code from the study's profile: the section of the guide for this kind
    of move, and what this kind of data cannot show. Empty when nothing is known."""
    kind = GUIDE.get(move.get("kind"))
    if not kind:
        return ""
    try:
        from plexora.intelligence.profile import retrieve

        from plexora.plugins.scimap.server import profile

        found = profile.of(notebook_id)
        if not found:
            return ""
        got = retrieve.for_move(found, {"kind": kind, "text": f"{question_text} {move.get('title') or ''}".strip()},
                                skills=_skills(), markers=profile._markers(), skill_chars=GUIDE_CHARS,  # noqa: SLF001
                                marker_chars=0, limit_chars=500, source_chars=0)
    except Exception:  # noqa: BLE001 -- the move is told what to do without it
        log.debug("nothing was retrieved for a move", exc_info=True)
        return ""
    parts = []
    skill = got.get("skill") or {}
    if skill.get("text"):
        parts.append(f"From the guide ({skill.get('name')}, {skill.get('section')}): {skill['text']}")
    for limit in got.get("limits") or ():
        parts.append(f"What this data cannot show: {limit.get('text') if isinstance(limit, dict) else limit}")
    return " ".join(parts)


_loaded = None


def _skills() -> dict:
    global _loaded
    if _loaded is None:
        from plexora.intelligence.profile import retrieve

        _loaded = retrieve.load_skills()
    return _loaded


def act(notebook_id, move, *, by=None) -> dict:
    """Make a code move. A declared test runs through `questions.test` (its step is reused or run again); a check or a
    first-look step is an ordinary step. `{steps, state, error}`: `steps` counts the steps that ran, not the ones
    reused as they were. A move that is not code's is refused."""
    from plexora.plugins.scimap.server import agentsteps, questions

    if move.get("by") != "code" or not move.get("do"):
        raise RunError("invalid_input", "Only a step can be made without the assistant.", title=MOVE_REFUSED)
    do, made = move["do"], []
    by = by or {"kind": "agent", "name": "run"}

    def heard(cell_id, stage):
        if stage == "started":
            made.append(cell_id)

    try:
        if do.get("test"):
            said = questions.test(notebook_id, do["test"], by=by, on_step=heard)
            state = said.get("status_of_step") or said.get("status")
        else:
            said = agentsteps.analyze(notebook_id, do["tool"], do.get("params") or None, confirm=True, by=by,
                                      on_step=heard)
            state = said.get("status")
        return {"steps": len(set(made)), "state": state, "error": None}
    except RunError as exc:
        return {"steps": len(set(made)), "state": "failed", "error": str(exc)[:300]}


__all__ = ["KEY", "act", "compute", "mark", "questions_of", "situation", "view"]
