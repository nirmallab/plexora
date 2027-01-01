"""The run ledger: one entry per move, kept as an event of the study's record.

    record(store, move)           keep one move (once: the same `id` is never kept twice)
    discarded(store, steps, ...)  a person removed steps a move had made
    moves(reader, ...)            the moves, oldest first, each with what later became of its steps
    totals(moves)                 what they cost together, by role and by kind
    changed(reader, start, end)   the claims whose word moved between two moments

A move is

    id            unique; a conversation's turn is `<conversation>:<turn>`
    kind          question | steer | turn | review | interrupted | job
    role          analyst | reader | scout | reviewer (`roles.ROLES`)
    run           the run it belongs to, or None for a turn a person asked for
    question      the question it worked on, when it had one
    conversation  where it ran (and `notebook`, whose trace has its calls)
    at, seconds   when it started (seconds since the epoch) and how long it took
    credits       what it spent
    tokens        {input, cache_read, cache_write, output}, from the trace
    calls         model calls made
    steps         the step (cell) ids it made
    refused       calls it made that were turned away (a tool refused, a model answer refused)
    changed       the claims whose word it moved

The ledger is the record's log (`move.recorded` changes no projection), so it is never a second store: a replay
keeps it, and "what was tried" reads it. Nothing in it is evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone

from ..record.store import actorOf

KINDS = ("question", "steer", "turn", "review", "interrupted", "job")
TOKENS = ("input", "cache_read", "cache_write", "output")
RECORDED, DISCARDED = "move.recorded", "move.discarded"


def _iso(seconds) -> str:
    return datetime.fromtimestamp(float(seconds), timezone.utc).isoformat(timespec="milliseconds")


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clean(move: dict) -> dict:
    kind = move.get("kind") or "turn"
    tokens = move.get("tokens") or {}
    return {"id": str(move["id"])[:160], "kind": kind if kind in KINDS else "turn",
            "role": str(move.get("role") or "analyst")[:20], "run": move.get("run"),
            "question": move.get("question"), "conversation": move.get("conversation"),
            "notebook": move.get("notebook"),
            "at": round(_number(move.get("at")), 3), "seconds": round(_number(move.get("seconds")), 1),
            "credits": round(_number(move.get("credits")), 4),
            "tokens": {k: int(_number(tokens.get(k))) for k in TOKENS},
            "calls": int(_number(move.get("calls"))),
            "steps": [str(s) for s in move.get("steps") or ()][:50],
            "refused": int(_number(move.get("refused"))),
            "changed": [str(c) for c in move.get("changed") or ()][:50],
            "text": str(move.get("text") or "")[:200] or None,
            "ended": str(move.get("ended") or "done")[:40]}


def record(store, move: dict, *, by="system") -> dict:
    """Keep one move; `{id, revision}`, the revision None when it was kept before."""
    if not move.get("id"):
        raise ValueError("a move needs an id")
    body = _clean(move)
    _, revision = store.transact(f"move:{body['id']}", lambda tx: tx.emit(RECORDED, body), actor=actorOf(by))
    return {"id": body["id"], "revision": revision}


def discarded(store, steps, *, by="person", why: str = "removed") -> dict:
    """A person took away steps (cells) a move made: the moves that made them show them as discarded."""
    steps = sorted({str(s) for s in steps or () if s})
    if not steps:
        return {"revision": None}
    actor = actorOf(by)
    body = {"steps": steps, "why": str(why or "removed")[:80], "by": actor}
    _, revision = store.transact(f"discard:{','.join(steps)}:{store.revision()}",
                                 lambda tx: tx.emit(DISCARDED, body), actor=actor)
    return {"revision": revision}


def moves(reader, *, run=None, conversation=None, since: int = 0) -> list:
    """The moves, oldest first; each also says which of its steps were later discarded (`discarded`) and which stay
    (`kept`)."""
    gone = set()
    out = []
    for event in reader.events(since, types=(RECORDED, DISCARDED)):
        payload = event.get("payload") or {}
        if event["event_type"] == DISCARDED:
            gone |= set(payload.get("steps") or ())
            continue
        if run is not None and payload.get("run") != run:
            continue
        if conversation is not None and payload.get("conversation") != conversation:
            continue
        out.append({**payload, "revision": event["revision"]})
    for move in out:
        steps = move.get("steps") or []
        move["discarded"] = [s for s in steps if s in gone]
        move["kept"] = [s for s in steps if s not in gone]
    return out


def totals(moves_) -> dict:
    """`{moves, credits, seconds, calls, tokens, refused, steps, kept, discarded, changed, by_role, by_kind}`."""
    def blank():
        return {"moves": 0, "credits": 0.0, "seconds": 0.0, "calls": 0, "refused": 0, "steps": 0, "kept": 0,
                "discarded": 0, "changed": 0, "tokens": dict.fromkeys(TOKENS, 0)}

    def add(into, move):
        into["moves"] += 1
        into["credits"] = round(into["credits"] + _number(move.get("credits")), 4)
        into["seconds"] = round(into["seconds"] + _number(move.get("seconds")), 1)
        into["calls"] += int(_number(move.get("calls")))
        into["refused"] += int(_number(move.get("refused")))
        into["steps"] += len(move.get("steps") or ())
        into["kept"] += len(move.get("kept", move.get("steps")) or ())
        into["discarded"] += len(move.get("discarded") or ())
        into["changed"] += 1 if move.get("changed") else 0
        for k in TOKENS:
            into["tokens"][k] += int(_number((move.get("tokens") or {}).get(k)))

    whole, by_role, by_kind = blank(), {}, {}
    for move in moves_ or ():
        add(whole, move)
        add(by_role.setdefault(move.get("role") or "analyst", blank()), move)
        add(by_kind.setdefault(move.get("kind") or "turn", blank()), move)
    return {**whole, "by_role": by_role, "by_kind": by_kind}


def _revision_at(reader, moment) -> int:
    """The last revision written at or before `moment` (seconds since the epoch)."""
    at = _iso(moment)
    found = 0
    for row in reader.revisions(0):
        if str(row["at"]) <= at:
            found = int(row["revision"])
        else:
            break
    return found


def changed(reader, start, end) -> list:
    """The claims whose word at `end` is not their word at `start` (seconds since the epoch)."""
    before, after = _revision_at(reader, start), _revision_at(reader, end)
    if after <= before:
        return []

    def word(history, revision):
        held = [a for a in history if int(a["revision"]) <= revision]
        return held[-1]["status"] if held else "untested"

    out = []
    for claim in reader.claims():
        history = sorted(reader.assessments(claim["node_id"] if "node_id" in claim else claim["id"], history=True),
                         key=lambda a: int(a["revision"]))
        history = [a for a in history if a.get("scope_fp") == claim.get("scope_fp")] or history
        if word(history, before) != word(history, after):
            out.append(claim.get("id") or claim.get("node_id"))
    return out


__all__ = ["KINDS", "changed", "discarded", "moves", "record", "totals"]
