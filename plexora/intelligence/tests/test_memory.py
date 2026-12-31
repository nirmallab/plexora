"""What the assistant remembers about working with a person (`memory.py`).

A note is a file under `<paths.home()>/notes/`, written by the conversation's
`remember` and removed by `forget`. What is pinned: a note round-trips through
its file; the caps hold; the index a conversation is told is newest first and
within its budget; and memory touches no evidence.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from plexora.intelligence import memory, paths


def test_a_note_round_trips_through_its_file_and_forget():
    assert memory.list_notes() == [] and memory.index() is None
    note = memory.remember(type="feedback", title="Report q-values", text="Report q-values, not p-values.",
                           why="Several tests were run.", how_to_apply="Give q beside every p.")
    path = paths.home() / "notes" / f"{note['id']}.md"
    assert path.is_file() and path.read_text().startswith("---\nid: " + note["id"])
    [kept] = memory.list_notes()
    assert kept == {**note, "workspace_id": None}
    assert memory.get(note["id"])["text"] == "Report q-values, not p-values."
    study = memory.remember(type="study", title="Patients", text="Two images per patient.", workspace_id="ws_a")
    assert study["workspace_id"] == "ws_a"
    assert [n["id"] for n in memory.list_notes(workspace="ws_b")] == [note["id"]]
    assert {n["id"] for n in memory.list_notes(workspace="ws_a")} == {note["id"], study["id"]}
    before = memory.stamp()
    assert memory.forget(note["id"]) is True and memory.forget(note["id"]) is False
    assert memory.forget("../../etc/passwd") is False and memory.stamp() != before
    with pytest.raises(KeyError):
        memory.get(note["id"])


def test_the_caps_refuse_the_51st_note_and_801_chars_and_an_unknown_type():
    with pytest.raises(ValueError, match="type is one of"):
        memory.remember(type="fact", title="t", text="x")
    with pytest.raises(ValueError, match="at most 800"):
        memory.remember(type="feedback", title="t", text="x" * 801)
    with pytest.raises(ValueError, match="at most 80"):
        memory.remember(type="feedback", title="t" * 81, text="x")
    with pytest.raises(ValueError, match="title and a text"):
        memory.remember(type="feedback", title=" ", text="x")
    for n in range(memory.MAX_NOTES):
        memory.remember(type="preference", title=f"n{n}", text="x")
    with pytest.raises(ValueError, match="forget one first"):
        memory.remember(type="preference", title="one more", text="x")


def test_the_index_is_newest_first_within_its_budget(monkeypatch):
    stamps = iter(f"2026-10-29T10:{n:02d}:00Z" for n in range(60))
    monkeypatch.setattr(memory, "_now", lambda: next(stamps))
    for n in range(30):
        memory.remember(type="preference", title=f"note {n}", text="y" * 300, how_to_apply=f"do {n} " * 8)
    told = memory.index()
    assert told.startswith("[Memory: what you were told about working with this user -- - [preference] note 29:")
    assert told.endswith("workspace_context('memory') has the full text.]")
    assert len(told) <= memory.INDEX_CHARS and "and " in told and "more" in told
    assert told.index("note 29") < told.index("note 28")
    assert memory.slice()["notes"][0]["title"] == "note 29"


def test_memory_touches_no_evidence():
    tree = ast.parse(Path(memory.__file__).read_text(encoding="utf-8"))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                 for alias in node.names}
    for evidence in ("record", "lookups", "host", "_scimappro"):
        assert not any(evidence in name.split(".") for name in imported), evidence
    strings = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    assert not any(name in text for text in strings for name in ("context.json", "findings.json", "inquiry"))
