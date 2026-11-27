"""What every guided walkthrough in Plexora shares on the server: the schema checker's plumbing and the
progress op log of one guide.

Two kinds of guide run on the same client engine (`services/guideEngine.js`):

* the Analyze notebook's guided analysis (`plugins/scimap/server/guide.py`), whose steps are judged from
  the notebook's document, and
* the app's Guided Tutorials (`plexora/server/tutorials.py`), one per tool and feature, whose steps are
  judged in the page.

Both write a guide's progress as the same entry -- `{status, current, choices, bindings, steps, stack,
started}`, the shape the engine reads -- through the same operations, so the rules for merging two tabs'
writes live here once. Each owner keeps what is its own: which predicates its schema accepts, where the
entries are stored, and what the top level around them holds.

Public API: a plugin that ships its own walkthroughs may use this module.
"""

from __future__ import annotations

import re
import time

#: The operations on one guide's entry. An owner may accept more (hide, offered, ...) at its own top level.
ENTRY_OPS = ("start", "restart", "set_current", "mark", "unmark", "choose", "bind", "push", "pop", "exit")
#: How a step can be marked.
MARKS = ("done", "skipped")
#: Who marked it: already true when the guide started, the user's own action, the server's state, or a
#: press of Next.
MARKED_BY = ("baseline", "action", "state", "user")
#: Docs links: an absolute http(s) address, or a path under the docs site (`tools/thresholding`), which the
#: page turns into an address with `PlexoraHelpMenu.docsUrl`.
DOCS_PATH = re.compile(r"^[a-z0-9][a-z0-9_/-]*$")


def number(value) -> bool:
    """A real number (a bool is not one)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def now_ms() -> float:
    return time.time() * 1000.0


class Checker:
    """Collects a file's errors as `where: what`, so one pass reports every problem at once."""

    def __init__(self, where):
        self.where = where
        self.errors = []

    def err(self, text):
        self.errors.append(f"{self.where}: {text}")

    def keys(self, value, allowed, required, at):
        if not isinstance(value, dict):
            self.err(f"{at} must be a mapping")
            return False
        for key in value:
            if key not in allowed:
                self.err(f"{at}: unknown key {key!r}")
        for key in required:
            if key not in value:
                self.err(f"{at}: missing {key!r}")
        return True

    def _numbers(self, arg, allowed, where):
        if self.keys(arg, allowed, (), where):
            if not arg:
                self.err(f"{where} takes {' or '.join(sorted(allowed))}")
            for key, value in arg.items():
                if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    self.err(f"{where}.{key} must be a whole number")

    def docs(self, value, at, paths=False):
        """`[{label, url}]`, and with `paths` also `[{label, path}]` (a docs-site page)."""
        if value is None:
            return
        if not isinstance(value, list):
            self.err(f"{at} must be a list")
            return
        for i, doc in enumerate(value):
            where = f"{at}[{i}]"
            allowed = {"label", "url", "path"} if paths else {"label", "url"}
            if not self.keys(doc, allowed, ("label",), where):
                continue
            if not isinstance(doc.get("label"), str):
                self.err(f"{where}: label is text")
            has_url, has_path = "url" in doc, "path" in doc
            if has_url == has_path:
                self.err(f"{where} takes one of {'url or path' if paths else 'url'}")
            elif has_url and (not isinstance(doc["url"], str) or not doc["url"].startswith(("https://", "http://"))):
                self.err(f"{where}: url must be http(s)")
            elif has_path and (not isinstance(doc["path"], str) or not DOCS_PATH.match(doc["path"])):
                self.err(f"{where}: path is a docs page such as tools/thresholding")


# -- one guide's progress ------------------------------------------------------------------------------------------


def empty_entry() -> dict:
    return {"status": "active", "current": None, "choices": {}, "bindings": {}, "steps": {}, "stack": []}


def normal_entry(entry) -> dict:
    """A stored entry in its full shape, whatever was stored."""
    return {**empty_entry(), **(entry if isinstance(entry, dict) else {})}


def check_entry_op(op, fail) -> None:
    """Refuse an entry op that is malformed; `fail(text)` raises the owner's own error."""
    kind = op.get("op")
    if kind in ("set_current", "mark", "unmark", "bind", "push"):
        if kind == "set_current" and op.get("step") is None:
            return
        if not isinstance(op.get("step"), str) or not op["step"]:
            fail(f"{kind} needs step")
    if kind == "mark":
        if op.get("s") not in MARKS:
            fail("mark needs s: done or skipped")
        if op.get("by", "user") not in MARKED_BY:
            fail(f"mark's by is one of {', '.join(MARKED_BY)}")
        if op.get("basis") is not None and not isinstance(op["basis"], dict):
            fail("mark's basis is {cell_id, run_id} or null")
    if kind == "choose":
        for key in ("stage", "option"):
            if not isinstance(op.get(key), str) or not op[key]:
                fail(f"choose needs {key}")
    if kind == "bind" and op.get("cell") is not None and not isinstance(op["cell"], str):
        fail("bind's cell is a step id or null")


def merge_entry(entry, op, now=None) -> bool:
    """Apply one entry op to `entry` in place; False for an op that is not an entry op.

    Commutative where two tabs can disagree: a step's mark is the one with the later `at`, so the same
    writes arriving in either order leave the same entry.
    """
    kind = op.get("op")
    now = now_ms() if now is None else now
    if kind in ("start", "restart"):
        if kind == "restart":
            entry.update(empty_entry())
        if kind == "restart" or not entry.get("started") or entry.get("status") != "active":
            entry["started"] = now
        entry["status"] = "active"
    elif kind == "set_current":
        entry["current"] = op.get("step")
    elif kind == "mark":
        at = op.get("at") if number(op.get("at")) else now
        old = entry["steps"].get(op["step"])
        if old is None or not number(old.get("at")) or old["at"] <= at:
            entry["steps"][op["step"]] = {"s": op["s"], "by": op.get("by", "user"), "at": at,
                                          "basis": op.get("basis")}
    elif kind == "unmark":
        old = entry["steps"].get(op["step"])
        at = op.get("at")
        if old is not None and (not number(at) or not number(old.get("at")) or old["at"] <= at):
            entry["steps"].pop(op["step"], None)
    elif kind == "choose":
        entry["choices"][op["stage"]] = op["option"]
    elif kind == "bind":
        if op.get("cell"):
            entry["bindings"][op["step"]] = op["cell"]
        else:
            entry["bindings"].pop(op["step"], None)
    elif kind == "push":
        entry["stack"].append(op["step"])
    elif kind == "pop":
        if entry["stack"]:
            entry["current"] = entry["stack"].pop()
    elif kind == "exit":
        entry["status"] = "exited"
    else:
        return False
    return True


__all__ = ["ENTRY_OPS", "MARKS", "MARKED_BY", "Checker", "check_entry_op", "empty_entry", "merge_entry",
           "normal_entry", "now_ms", "number"]
