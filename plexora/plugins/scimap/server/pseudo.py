"""Pseudo-steps (proposal A6, RC-6): every write is a run.

Labelling cells by hand and saving Sample details change the data, but they
are not analysis steps a person adds and runs. Each is still recorded the way
a step's run is: a run record with a version, its parent, the effective call
SCIMAP Pro made (what an export replays), the bridge stamp it wrote, and,
for a label, the chosen cells kept in the version folder. History, lineage
("changed by Label cells v2") and export read them like any other run.

A pseudo-step lives in `document["pseudo"]`, not among the cells: it is never
queued, never outdated and never drawn as a step. One per label column
(`label_cells`), one per notebook (`sample_details`).
"""

from __future__ import annotations

import hashlib
import secrets
import time

#: The pseudo tools, by id: their name in history and lineage, and the call.
TOOLS = {
    "label_cells": {"name": "Label cells", "call": "tl.labelCells"},
    "sample_details": {"name": "Sample details", "call": "tl.addMetadata"},
}

#: What every test over a hand-drawn label must say (BEGINNER-R4-12, owner D5).
DRAWN_BY_HAND = "Groups drawn by hand on this data: this describes them, it does not test them."


def step_id(tool, key=None) -> str:
    """A stable cell-shaped id (`c_` + 8 hex), so the step routes take it."""
    return "c_" + hashlib.sha1(f"{tool}:{key or ''}".encode()).hexdigest()[:8]


def folder_of(tool, key=None) -> str:
    """A pseudo-step's folder under the notebook's, from its tool and key."""
    return f"pseudo/{tool}" + (f"-{_slug(key)}" if key else "")


def find(document, cell_id) -> dict | None:
    return next((p for p in document.get("pseudo") or [] if p.get("id") == cell_id), None)


def step(document, tool, key=None) -> dict:
    """The pseudo-step, made on first use (in `document`, to be saved)."""
    pid = step_id(tool, key)
    found = find(document, pid)
    if found is not None:
        return found
    made = {"id": pid, "tool": tool, "pseudo": True, "key": key, "params": {}, "run": None,
            "folder": folder_of(tool, key)}
    document.setdefault("pseudo", []).append(made)
    return made


def _slug(text) -> str:
    from plexora.plugins.scimap.server import store

    return store.slug(str(text), "column")


def new_run_id() -> str:
    return "run_" + secrets.token_hex(6)


def record(notebook_id, tool, key, *, run_id, params, effective, started=None, extra=None,
           files=None) -> dict:
    """Record one done run of a pseudo-step: version (max + 1, taken under the
    store's lock), parent (the version on show), the effective call, and
    `files` ({name: bytes-writer(path)}) kept in its version folder."""
    from plexora.plugins.scimap.server import notebooks, store, versions

    out = {}

    def change(doc):
        pseudo = step(doc, tool, key)
        known = notebooks._versions(notebook_id, pseudo["id"])  # noqa: SLF001
        version = max([r["version"] for r in known] or [0]) + 1
        shown = pseudo.get("run") or {}
        run = {"run_id": run_id, "cell_id": pseudo["id"], "tool": tool, "version": version,
               "parent": shown.get("version"), "status": "done",
               "started_at": started or time.time(), "finished_at": time.time(),
               "params": dict(params or {}), "effective": dict(effective or {}),
               "software": notebooks.software(), **(extra or {})}
        dest = versions.version_dir(store.notebook_dir(notebook_id), pseudo["folder"], version)
        for name, write in (files or {}).items():
            dest.mkdir(parents=True, exist_ok=True)
            write(dest / name)
            run.setdefault("files", []).append(name)
        store.put_run(notebook_id, run)
        versions.write_params(dest, run)
        pseudo["run"] = {**run, "previous": {k: v for k, v in shown.items() if k != "previous"} or None}
        pseudo["params"] = dict(params or {})
        out.update(run)
    store.mutate(notebook_id, change)
    return out


def drawn_by_hand(document, column) -> bool:
    """Whether `column` holds labels drawn by hand in this notebook: a test
    grouped by it describes, it does not test (BEGINNER-R4-12, read by A7)."""
    found = find(document, step_id("label_cells", column))
    run = (found or {}).get("run") or {}
    return bool(run.get("drawn_by_hand"))


def public(document) -> list:
    """The pseudo-steps for the page and the agent: name, version, when."""
    out = []
    for p in document.get("pseudo") or []:
        run = p.get("run") or {}
        out.append({"id": p["id"], "tool": p["tool"], "name": TOOLS.get(p["tool"], {}).get("name"),
                    "key": p.get("key"), "version": run.get("version"), "run_id": run.get("run_id"),
                    "at": run.get("finished_at"), "drawn_by_hand": bool(run.get("drawn_by_hand"))})
    return out
