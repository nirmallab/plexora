"""What the model calls cost, by role and by move, read from a conversation's local trace.

    calls(path, conversation=..., start=..., end=...)   the model and tool calls, as rows
    summary(path, conversation=..., start=..., end=...) {calls, tokens, credits, refused, tools_failed, by_role}
    for_move(path, move)                                the same for one move's time and conversation
    by_move(path, moves)                                every move with what its calls cost

The trace is the runner's (`spatialagents.trace`): one row per model call (`model_calls`: the task it was called as,
tokens, what was charged, a refused answer's `problem`) and per tool call (`tool_calls`: whether it worked), keyed by
the conversation (`run_id`). A role is the task the call was made as (`roles.TASKS`); a call to keep the cache warm is
counted as `keep_warm`, and a task no role is named for under its own name.

Read only: nothing here writes the trace. A trace that is missing, or older than a column, gives what it has.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from plexora.ai.credits import CREDIT_MICRO  # the one value of a credit, in micro-USD

from .. import roles
from .ledger import TOKENS

_ROLE_OF = {task: role for role, task in roles.TASKS.items()}


def role_of(task, kind=None) -> str:
    """The role a call with this gateway task was made as: `plexora.chat.critic` -> reviewer."""
    if kind == "keep_warm":
        return "keep_warm"
    if not task:
        return "analyst"
    text = str(task)
    for name, role in _ROLE_OF.items():
        if text == name or text.endswith("." + name):
            return role
    return text


def _open(path):
    path = Path(path)
    if not path.is_file():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)


def _columns(db, table) -> set:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def calls(path, *, conversation=None, start=None, end=None) -> dict:
    """`{model: [...], tools: [...]}`, each row a dict, oldest first. `start`/`end`: seconds since the epoch."""
    out = {"model": [], "tools": []}
    db = _open(path)
    if db is None:
        return out
    with closing(db):
        db.row_factory = sqlite3.Row
        for table, key in (("model_calls", "model"), ("tool_calls", "tools")):
            try:
                have = _columns(db, table)
            except sqlite3.Error:
                continue
            if not have:
                continue
            where, args = [], []
            if conversation is not None:
                where.append("run_id = ?")
                args.append(str(conversation))
            if start is not None:
                where.append("at >= ?")
                args.append(float(start))
            if end is not None:
                where.append("at <= ?")
                args.append(float(end))
            sql = f"SELECT * FROM {table}" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id"
            out[key] = [dict(r) for r in db.execute(sql, args)]
    return out


def _blank() -> dict:
    return {"calls": 0, "tokens": dict.fromkeys(TOKENS, 0), "credits": 0.0, "refused": 0}


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _tally(rows) -> dict:
    whole, by_role = _blank(), {}
    for row in rows["model"]:
        for into in (whole, by_role.setdefault(role_of(row.get("task"), row.get("kind")), _blank())):
            into["calls"] += 1
            into["tokens"]["input"] += _int(row.get("input_uncached"))
            into["tokens"]["cache_read"] += _int(row.get("cache_read"))
            into["tokens"]["cache_write"] += _int(row.get("cache_write"))
            into["tokens"]["output"] += _int(row.get("output_tokens"))
            into["credits"] = round(into["credits"] + _int(row.get("charged_micro")) / CREDIT_MICRO, 4)
            if row.get("problem") or row.get("valid") == 0:
                into["refused"] += 1
    failed = sum(1 for row in rows["tools"] if row.get("ok") == 0)
    return {**whole, "tools": len(rows["tools"]), "tools_failed": failed, "by_role": by_role}


def summary(path, *, conversation=None, start=None, end=None) -> dict:
    """What the calls cost together and by role."""
    return _tally(calls(path, conversation=conversation, start=start, end=end))


def for_move(path, move: dict) -> dict:
    """What one move's calls cost: its conversation, from when it started to when it ended."""
    at = float(move.get("at") or 0)
    end = at + float(move.get("seconds") or 0) + 1.0 if at else None
    return summary(path, conversation=move.get("conversation"), start=at or None, end=end)


def by_move(path, moves) -> list:
    """Each move with `usage`: what its calls cost, read from the trace."""
    return [{**m, "usage": for_move(path, m)} for m in moves or ()]


__all__ = ["by_move", "calls", "for_move", "role_of", "summary"]
