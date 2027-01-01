"""Studies: the research a notebook belongs to, and where its record is kept.

A study sits above notebooks. It has a folder, `paths.scimap_root()/studies/<id>/`, with one record in it
(`study.sqlite`, SCIMAP Pro's investigation store: questions, hypotheses, evidence, decisions, lessons), and any
number of notebooks. A notebook that nobody put in a study gets one of its own the first time it has something to
record, so work in a single notebook is as it was.

    of(notebook_id)            its study's id, or None before it has one
    ensure(notebook_id)        the same, made when there is none
    store_of(study_id)         the open record
    join(notebook_id, study)   move a notebook into a study: its questions and results follow
    left(notebook_id)          the notebook was deleted

"Project" already means an image in Plexora, so this is a study everywhere, in code and on the page.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from plexora.plugins.scimap.server.adapter import RunError

_ID = re.compile(r"^st_[0-9a-f]{12}$")
_lock = threading.RLock()
_open: dict = {}


def root() -> Path:
    from plexora import paths

    return paths.scimap_root() / "studies"


def folder(study_id) -> Path:
    if not _ID.match(str(study_id or "")):
        raise RunError("invalid_input", "There is no such study.")
    return root() / study_id


def _read() -> dict:
    try:
        held = json.loads((root() / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        held = {}
    held = held if isinstance(held, dict) else {}
    return {"studies": dict(held.get("studies") or {}), "notebooks": dict(held.get("notebooks") or {})}


def _write(index) -> None:
    path = root() / "index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".json.part")
    part.write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")
    part.replace(path)


def available() -> bool:
    """Whether a study's record can be kept: the record is Plexora's own, and reads each result through SCIMAP Pro."""
    from plexora.intelligence import _scimappro

    return _scimappro.available()


# -- which study a notebook is in ---------------------------------------------------------------


def of(notebook_id) -> str | None:
    found = _read()["notebooks"].get(str(notebook_id))
    return found if found and (root() / found).is_dir() else None


def ensure(notebook_id) -> str:
    """The notebook's study, made for it alone when it has none."""
    with _lock:
        found = of(notebook_id)
        return found or create(notebooks=[notebook_id])["id"]


def create(title=None, notebooks=()) -> dict:
    """A new study. `title` None: named after its first notebook wherever it is shown."""
    from plexora.plugins.scimap.server import store

    # Before anything is made: a notebook whose file is gone left an empty study behind at every try.
    missing = next((n for n in notebooks if not store.exists(n)), None)
    if missing is not None:
        raise store.UnknownNotebook(missing)
    with _lock:
        index = _read()
        study_id = f"st_{secrets.token_hex(6)}"
        folder(study_id).mkdir(parents=True, exist_ok=True)
        index["studies"][study_id] = {"title": " ".join(str(title or "").split())[:200] or None,
                                      "created_at": time.time()}
        _write(index)
        for notebook_id in notebooks:
            join(notebook_id, study_id)
        return get(study_id)


def get(study_id) -> dict:
    """`{id, title, created_at, notebooks: [{id, title}]}`."""
    from plexora.plugins.scimap.server import store

    index = _read()
    held = index["studies"].get(study_id)
    if held is None:
        raise RunError("invalid_input", "That study is no longer here.")
    mine = []
    for notebook_id in sorted(n for n, s in index["notebooks"].items() if s == study_id):
        try:
            document = store.load(notebook_id)
        except KeyError:
            continue
        mine.append({"id": notebook_id, "title": document.get("title") or "Untitled notebook",
                     "created_at": document.get("created_at") or 0})
    mine.sort(key=lambda n: n["created_at"])
    title = held.get("title") or (mine[0]["title"] if mine else "Untitled study")
    return {"id": study_id, "title": title, "created_at": held.get("created_at"), "notebooks": mine}


def every() -> list:
    """Every study with a notebook left in it, newest first."""
    out = [get(s) for s in _read()["studies"]]
    return sorted((s for s in out if s["notebooks"]), key=lambda s: -(s["created_at"] or 0))


def rename(study_id, title) -> dict:
    title = " ".join(str(title or "").split())[:200]
    if not title:
        raise RunError("invalid_input", "Give the study a name.")
    with _lock:
        index = _read()
        if study_id not in index["studies"]:
            raise RunError("invalid_input", "That study is no longer here.")
        index["studies"][study_id]["title"] = title
        _write(index)
    return get(study_id)


def join(notebook_id, study_id) -> dict:
    """Put a notebook in a study. Its questions move with it; its results are read again into the new record, where
    the same patients in two notebooks count once."""
    from plexora.plugins.scimap.server import door, record, store

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    with _lock:
        index = _read()
        if study_id not in index["studies"]:
            raise RunError("invalid_input", "That study is no longer here.")
        before = index["notebooks"].get(notebook_id)
        if before == study_id:
            return get(study_id)
        book = record.load(notebook_id) if before else None
        thought = record.load_ideas(notebook_id) if before else None
        if before:
            door.leave(notebook_id, before)
        index["notebooks"][notebook_id] = study_id
        _write(index)
        if book is not None:
            record.put(notebook_id, book)
        if thought is not None:
            record.keep_ideas(notebook_id, thought)
        if before:
            if before not in _read()["notebooks"].values():
                from plexora.plugins.scimap.server import notes

                notes.moved(before, study_id)
            _tidy(before)
    return get(study_id)


def left(notebook_id) -> None:
    """A deleted notebook: a study of its own goes with it; a shared one keeps what was learned, its results marked
    as gone."""
    from plexora.plugins.scimap.server import door

    with _lock:
        study_id = _read()["notebooks"].get(notebook_id)
        if study_id is None:
            return
        door.leave(notebook_id, study_id)
        index = _read()
        index["notebooks"].pop(notebook_id, None)
        _write(index)
        _tidy(study_id)


def _tidy(study_id) -> None:
    """Remove a study nothing is in any more, unless somebody gave it a name: that one was meant to be kept."""
    index = _read()
    if study_id in index["notebooks"].values() or (index["studies"].get(study_id) or {}).get("title"):
        return
    from plexora.plugins.scimap.server import notes

    notes.moved(study_id, None)
    close(study_id)
    shutil.rmtree(folder(study_id), ignore_errors=True)
    index["studies"].pop(study_id, None)
    _write(index)


# -- its record ---------------------------------------------------------------------------------


def store_of(study_id):
    """The study's record, opened once in this process."""
    from plexora.intelligence.record import mapping
    from plexora.intelligence.record.store import InquiryStore

    path = (folder(study_id) / "study.sqlite").resolve()
    with _lock:
        held = _open.get(path)
        if held is None or held._db is None:  # noqa: SLF001 -- closed under us
            held = _open[path] = InquiryStore(path)
            if not held.mappings():
                held.transact("mappings:seed", mapping.sync, actor={"kind": "system", "name": "scimappro"})
        return held


def close(study_id=None) -> None:
    """Close one study's record, or every one."""
    with _lock:
        for path in [p for p in _open if study_id is None or p.parent.name == study_id]:
            _open.pop(path).close()
