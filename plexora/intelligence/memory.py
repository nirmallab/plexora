"""What the assistant keeps about working with this person, across workspaces.

A note is one Markdown file under `<configDir>/ai-memory/`, front matter for
what it is, the body for what was said:

    ---
    id: mem_3f2a9c1b7d4e
    type: feedback                 # feedback | preference | study
    title: Report q-values
    created_at: 2026-10-29T14:02:11Z
    workspace_id: null             # set for a `study` note: it belongs to one workspace
    why: The scientist corrected a p-value table.
    how_to_apply: Give q-values beside every p-value.
    ---
    Report q-values, not p-values, when several tests were run.

The conversation writes one with `remember` after a correction or a stated
preference, and removes one with `forget`; the person sees every note in
Preferences and forgets any. Every later conversation is told the index once
(`index`), and `workspace_context('memory')` has the full text.

A note is advice about how to work with the person, never evidence: nothing
here reads or writes the study context, the investigation, findings or a
result, and those never read a note (`tests/test_ai_memory.py` holds the
boundary). Only `_toolset`, `_wscontext` and the workspace host import this.
"""

from __future__ import annotations

import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

TYPES = ("feedback", "preference", "study")
MAX_NOTES = 50
MAX_CHARS = 800
TITLE_CHARS = 80
#: The most the index a conversation is told may take.
INDEX_CHARS = 1200

_ID = re.compile(r"^mem_[0-9a-f]{12}$")
_lock = threading.Lock()


_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def _front_matter(text) -> dict:
    """The YAML block at the top of a note, as a dict."""
    import yaml

    match = _FRONT.match(text)
    return (yaml.safe_load(match.group(1)) or {}) if match else {}


def _body(text) -> str:
    match = _FRONT.match(text)
    return text[match.end():] if match else text


def directory() -> Path:
    from . import paths

    return paths.home() / "notes"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read(path: Path) -> dict | None:
    body, frontMatter = _body, _front_matter

    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    front = frontMatter(text)
    if not isinstance(front, dict) or not _ID.match(str(front.get("id") or "")):
        return None
    return {"id": front["id"], "type": front.get("type"), "title": str(front.get("title") or ""),
            "text": body(text).strip(), "created_at": str(front.get("created_at") or ""),
            "workspace_id": front.get("workspace_id"), "why": str(front.get("why") or ""),
            "how_to_apply": str(front.get("how_to_apply") or "")}


def list_notes(*, workspace: str | None = None) -> list[dict]:
    """Every note, newest first; with `workspace`, a `study` note only if it is that workspace's."""
    folder = directory()
    if not folder.is_dir():
        return []
    notes = [note for note in (_read(path) for path in folder.glob("mem_*.md")) if note]
    if workspace is not None:
        notes = [note for note in notes if note["type"] != "study" or note["workspace_id"] == workspace]
    return sorted(notes, key=lambda note: (note["created_at"], note["id"]), reverse=True)


def get(note_id: str) -> dict:
    note = _read(directory() / f"{note_id}.md") if _ID.match(str(note_id or "")) else None
    if note is None:
        raise KeyError(f"no note {note_id!r}")
    return note


def _line(value) -> str:
    return " ".join(str(value or "").split())


def remember(*, type: str, title: str, text: str, why: str = "", how_to_apply: str = "",  # noqa: A002
             workspace_id: str | None = None) -> dict:
    """Keep one note; returns it. Refused past `MAX_NOTES` (forget one first)."""
    if type not in TYPES:
        raise ValueError(f"type is one of {', '.join(TYPES)}, not {type!r}")
    title, text = _line(title), str(text or "").strip()
    if not title or not text:
        raise ValueError("a note needs a title and a text")
    if len(title) > TITLE_CHARS:
        raise ValueError(f"a title is at most {TITLE_CHARS} characters")
    if len(text) + len(_line(why)) + len(_line(how_to_apply)) > MAX_CHARS:
        raise ValueError(f"a note is at most {MAX_CHARS} characters, with its why and how to apply")
    with _lock:
        # A study's notes are its own: ten studies never fill what is kept about the person.
        mine = workspace_id if type == "study" else None
        if sum(1 for n in list_notes() if (n["workspace_id"] if n["type"] == "study" else None) == mine) >= MAX_NOTES:
            raise ValueError(f"memory holds at most {MAX_NOTES} notes; forget one first")
        note = {"id": f"mem_{secrets.token_hex(6)}", "type": type, "title": title, "created_at": _now(),
                "workspace_id": workspace_id if type == "study" else None, "why": _line(why),
                "how_to_apply": _line(how_to_apply)}
        _put(note, text)
    return {**note, "text": text}


def _put(note, text) -> None:
    import yaml

    folder = directory()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{note['id']}.md"
    partial = folder / f".{note['id']}.{os.getpid()}.tmp"
    partial.write_text("---\n" + yaml.safe_dump(note, sort_keys=False, allow_unicode=True) + "---\n" + text + "\n",
                       encoding="utf-8")
    os.replace(partial, path)


def rescope(note_id: str, *, workspace: str | None = None) -> dict:
    """The note for one workspace only, or (without one) about the person, wherever they work. Who says so is the
    caller's to check: a note widened reaches every study."""
    with _lock:
        note = get(note_id)
        text = note.pop("text")
        note.update(type="study" if workspace else "preference", workspace_id=workspace)
        _put(note, text)
    return {**note, "text": text}


def forget(note_id: str) -> bool:
    """Remove one note; False when there is none by that id."""
    if not _ID.match(str(note_id or "")):
        return False
    try:
        (directory() / f"{note_id}.md").unlink()
    except FileNotFoundError:
        return False
    return True


def stamp() -> str:
    """Changes whenever a note is kept or forgotten (for a context cache)."""
    folder = directory()
    if not folder.is_dir():
        return "0"
    found = sorted(folder.glob("mem_*.md"))
    return f"{len(found)}-{max((p.stat().st_mtime_ns for p in found), default=0)}"


def index(*, workspace: str | None = None, limit: int = 20, budget: int = INDEX_CHARS, types=None) -> str | None:
    """The block a conversation is told once: the notes newest first, each
    `[type] title: how to apply`, cut to `budget`; None when there are none.
    `types` keeps only those kinds (an incognito chat hears the notes about
    the person, never what earlier chats concluded about the study)."""
    notes = [n for n in list_notes(workspace=workspace) if types is None or n.get("type") in types]
    if not notes:
        return None
    head = "[Memory: what you were told about working with this user -- "
    tail = "; workspace_context('memory') has the full text.]"
    lines, used = [], len(head) + len(tail)
    for note in notes[:limit]:
        line = f"- [{note['type']}] {note['title']}: {note['how_to_apply'] or _line(note['text'])[:160]}"
        if used + len(line) + 1 > budget - 20:
            break
        lines.append(line)
        used += len(line) + 1
    more = len(notes) - len(lines)
    return head + " ".join(lines) + (f" ... and {more} more" if more else "") + tail


def slice(*, workspace: str | None = None, types=None) -> dict:  # noqa: A001 -- `workspace_context`'s word
    """`workspace_context('memory')`: every note this workspace may use, in full (of `types`, when given)."""
    return {"notes": [n for n in list_notes(workspace=workspace) if types is None or n.get("type") in types],
            "note": "What the assistant was told about working with this user. Advice, never evidence: it "
                    "never changes what a result supports."}
