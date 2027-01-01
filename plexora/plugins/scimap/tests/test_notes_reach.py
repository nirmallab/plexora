"""How far a note reaches (server/notes.py): what a person says about this data stays with its study, how they want to
work goes with them. "Epithelial cells here are mostly normal crypts", said about one study, was told to the assistant
about another one's images (live AI test, 2026-12-31)."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, assistant, notebooks, notes, store, study  # noqa: E402
from plexora.plugins.scimap.server.adapter import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

ASSISTANT = {"kind": "assistant", "conversation": "cv_1"}
SAID = "Most epithelial cells here are normal crypts, not tumor. And always give me medians."


@pytest.fixture
def two(world):  # noqa: F811
    """This notebook in a study of its own, and another notebook in another study."""
    study.left(world.id)
    context = store.load(world.id)["context"]
    other = notebooks.create(context["kind"], context["id"], "Other study")["id"]
    study.ensure(other)
    world.other = other
    yield world
    study.left(other)
    store.delete(other)


def _remember(nb, text, quote, **more):
    return notes.say(nb, "remember", text=text, quote=quote, said=[SAID], by=ASSISTANT, **more)


def test_what_is_said_about_the_data_stays_with_its_study(two):
    made_ = _remember(two.id, "Most epithelial cells here are normal crypts", "epithelial cells here are normal crypts")
    assert made_["kept_for"] == "this study"
    assert "normal crypts" in notes.data_index(two.id) and notes.people() == []
    assert notes.data_index(two.other) == "" == notes.person_index()
    # How the person wants to work is told everywhere.
    assert _remember(two.id, "Give medians", "always give me medians", about="work")["kept_for"] == "every study"
    assert "medians" in notes.person_index() and "medians" not in notes.data_index(two.id)
    with pytest.raises(RunError, match="about"):
        _remember(two.id, "Give medians", "always give me medians", about="everything")


def test_a_note_that_names_this_data_is_never_about_every_study(two):
    """The model calls it a way of working; the cell type in it is this data's."""
    made_ = _remember(two.id, "Call macrophages normal, not tumor", "epithelial cells here are normal", about="work")
    assert made_["kept_for"] == "this study" and notes.people() == []


def test_each_conversation_is_told_its_own_studys_notes_and_keeps_them_when_its_turns_are_dropped(two, monkeypatch):
    _remember(two.id, "Most epithelial cells here are normal crypts", "epithelial cells here are normal crypts")
    _remember(two.other, "These are lymph nodes from mice", "epithelial cells here are normal crypts")
    told = []
    brain = demo_assistant.Brain([("hello", lambda body, state: told.append(str(body["messages"])) or "Yes.")])
    answers = demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, packet, body: answers(brain, packet, body))
    chat = two.ask("hello")
    two.settled(chat)
    two.settled(two.ask("hello again", conversation=chat))
    assert told[-1].count("normal crypts") == 1 and "lymph nodes" not in told[-1]
    card = assistant._card_of(two.id)(None)  # noqa: SLF001
    assert "normal crypts" in card and "lymph nodes" not in card


def test_the_person_sees_how_far_a_note_reaches_and_changes_it(two):
    note = _remember(two.id, "Most epithelial cells here are normal crypts", "epithelial cells here are normal crypts")
    row = next(r for r in two.get("/lessons").json["rows"] if r["id"] == note["id"])
    assert row["scope"] == "This study only" and row["can_widen"]
    row = next(r for r in two.post("/lessons", id=note["id"], do="promote").json["rows"] if r["id"] == note["id"])
    assert row["scope"] == "Used in every study" and not row["can_widen"]
    assert "normal crypts" in notes.person_index() and notes.data_index(two.id) == ""
    assert all(r["id"] != note["id"] for r in two.post("/lessons", id=note["id"], do="forget").json["rows"])
    assert two.post("/lessons", id=note["id"], do="forget").status_code >= 400


def test_notes_go_with_a_notebook_that_joins_another_study_and_with_a_deleted_one(two):
    _remember(two.id, "Most epithelial cells here are normal crypts", "epithelial cells here are normal crypts")
    study.join(two.id, study.of(two.other))
    assert "normal crypts" in notes.data_index(two.id) == notes.data_index(two.other)
    study.left(two.id)
    assert "normal crypts" in notes.data_index(two.other)
    study.left(two.other)
    from plexora.intelligence import memory

    assert [n for n in memory.list_notes() if n["type"] == "study"] == []


def test_what_a_person_put_right_is_not_told_as_an_approach_that_failed(two):
    notes.say(two.id, "learn", text="CD163 gates found no macrophages", by=ASSISTANT)
    from plexora.intelligence.record import study as research

    research.learn(study.store_of(study.of(two.id)), "A person rejected the hypothesis.", kind="corrected", by="system")
    told = agentsteps.outline(two.id)["study"]
    assert told["did_not_work"] == ["CD163 gates found no macrophages"]
    assert told["person_corrected"] == ["A person rejected the hypothesis."]
