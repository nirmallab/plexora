"""What a study remembers beside its questions (server/notes.py, study_routes.py) and its ideas in the record
(record.keep_ideas): who may write what, and what the assistant is told of it."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, assistant, ideas, notes, record, store, study  # noqa: E402
from plexora.plugins.scimap.server.adapter import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

ASSISTANT = {"kind": "assistant", "conversation": "cv_1"}


@pytest.fixture
def fresh(world):  # noqa: F811
    """The notebook in a study of its own that nothing was said in."""
    study.left(world.id)
    return world


def _study(world, **body):  # noqa: F811
    said = world.post("/study", **body)
    assert said.status_code == 200, said.json
    return said.json


def test_a_person_says_what_the_study_is_for_and_the_assistant_is_told(fresh):
    before = fresh.get("/study").json
    assert before["study"] is None and before["objective"] is None and before["design"] == []
    assert "study" not in agentsteps.outline(fresh.id)
    _study(fresh, do="objective", text="Find what separates responders", success="A difference in both cohorts")
    said = _study(fresh, do="objective", text="Find which neighbors separate responders", why="Shares were not enough")
    assert said["objective"]["text"].startswith("Find which neighbors") and said["objective"]["why"]
    _study(fresh, do="name", text="Response study")
    assert fresh.get("/study").json["study"]["title"] == "Response study"
    assert agentsteps.outline(fresh.id)["study"] == {"objective": "Find which neighbors separate responders"}
    # Only the page's route sets it: the tool has no word for it.
    with pytest.raises(RunError):
        notes.say(fresh.id, "objective", text="Something else", by=ASSISTANT)


def test_a_decision_needs_its_reason_says_who_made_it_and_can_be_taken_back(fresh):
    assert fresh.post("/study", do="decide", text="Leave out patient P04").status_code == 400
    made = notes.say(fresh.id, "decide", text="Leave out patient P04", why="Half of the tissue is folded",
                     instead=["Keep it"], by=ASSISTANT)
    held = fresh.get("/study").json["decisions"]
    assert [(d["text"], d["by"]["kind"], d["state"]) for d in held] == [("Leave out patient P04", "model", "made")]
    line = agentsteps.outline(fresh.id)["study"]["decided"][0]
    assert "folded" in line and made["id"] in line
    _study(fresh, do="reverse", id=made["id"], why="The folds were cut out")
    assert fresh.get("/study").json["decisions"][0]["state"] == "reversed"
    assert "study" not in agentsteps.outline(fresh.id)


def test_what_failed_is_kept_once(fresh):
    for _ in range(2):
        notes.say(fresh.id, "learn", text="CD163 gates found no macrophages", applies="this panel", by=ASSISTANT)
    held = fresh.get("/study").json["lessons"]
    assert len(held) == 1 and held[0]["times"] == 2
    assert agentsteps.outline(fresh.id)["study"]["did_not_work"] == ["CD163 gates found no macrophages (this panel)"]


@pytest.mark.parametrize("quote, said, kept", [
    ("always give me medians", ["Please always give me medians, not means."], True),
    ("always give me medians", ["How many T cells are there?"], False),
    (None, ["Please always give me medians, not means."], False),
    ("medians", ["Please always give me medians, not means."], False),  # one word is found in anything
])
def test_a_note_about_the_person_needs_their_own_words(fresh, quote, said, kept):
    def write():
        return notes.say(fresh.id, "remember", text="Give medians, not means", about="work", quote=quote, said=said,
                         by=ASSISTANT)

    if not kept:
        with pytest.raises(RunError, match="Only the person"):
            write()
        assert notes.people() == []
        return
    first = write()
    assert write() == {"id": first["id"], "new": False, "kept_for": "every study"}  # said twice, kept once
    assert "medians" in notes.person_index()
    notes.say(fresh.id, "forget", id=first["id"], by=ASSISTANT)
    assert notes.people() == []
    with pytest.raises(RunError):
        notes.say(fresh.id, "forget", id=first["id"], by=ASSISTANT)


def test_through_a_conversation_the_quote_is_looked_for_in_what_the_person_wrote(fresh, monkeypatch):
    told = []

    def writes(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_write_down", {
                "do": "remember", "about": "work", "text": "Give medians", "quote": "always give me medians"}))
        told.append(demo_assistant.results(body))
        return "Noted."

    def later(body, state):
        told.append(str(body["messages"]))
        return "Yes."

    brain = demo_assistant.Brain([("medians", writes), ("averages", writes), ("hello", later)])
    answers = demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, packet, body: answers(brain, packet, body))
    fresh.settled(fresh.ask("I like averages"))
    assert "Only the person" in str(told[-1]) and notes.people() == []
    chat = fresh.ask("From now on always give me medians please")
    fresh.settled(chat)
    assert [n["text"] for n in notes.people()] == ["Give medians"], told[-1]
    # Any other conversation is told, once.
    fresh.post("/assistant/choose", conversation=None)
    other = fresh.ask("hello")
    fresh.settled(other)
    fresh.settled(fresh.ask("hello again", conversation=other))
    assert told[-1].count("asked you to remember") == 1
    assert "scimap.study.note" in assistant.OWN


def test_whether_two_notebooks_hold_the_same_patients_is_the_persons_to_say(fresh):
    _study(fresh, do="name", text="Two notebooks")
    other = fresh.post("/duplicate").json["notebook_id"]
    try:
        study.join(other, study.of(fresh.id))
        title = store.load(other)["title"]
        with pytest.raises(RunError, match="Only the person"):
            notes.say(fresh.id, "patients", notebook=other, patients="different", by=ASSISTANT)
        said = _study(fresh, do="patients", notebook=other, patients="different")
        assert said["patients"] == [{"notebook": other, "title": title, "patients": "different", "said_by": "person"}]
        notes.say(fresh.id, "patients", notebook=other, patients="same", quote="these are the same patients",
                  said=["Careful, these are the same patients as in the first."], by=ASSISTANT)
        assert fresh.get("/study").json["patients"][0]["patients"] == "same"
        assert agentsteps.outline(fresh.id)["study"]["also_in_this_study"] == [f"{title}: the same patients"]
        assert fresh.post("/study", do="patients", notebook="nothing", patients="same").status_code == 400
        found = fresh.client.get("/plugins/scimap/api/studies").json["studies"]
        assert len(next(s for s in found if s["title"] == "Two notebooks")["notebooks"]) == 2
    finally:
        store.delete(other)


def test_ideas_are_kept_in_the_study_and_say_what_became_of_them(fresh):
    idea = {"id": ideas.idea_id("B cells help"), "text": "B cells help", "question": "Do B cells help?", "kind": "prediction",
            "why": "They sit together", "basis": [], "sources": [], "tool": None, "by": "assistant"}
    other = {**idea, "id": ideas.idea_id("Tregs hinder"), "text": "Tregs hinder"}
    ideas._change(fresh.id, lambda book: book.update(ideas=[idea, other], dismissed=[], started={}, past={}))  # noqa: SLF001
    held = study.store_of(study.of(fresh.id))
    states = lambda: {n["text"]: n["state"] for n in held.nodes("opportunity")}  # noqa: E731
    assert states() == {"B cells help": "open", "Tregs hinder": "open"}
    at = held.revision()
    ideas._change(fresh.id, lambda book: book.update(auto=False))  # noqa: SLF001
    assert held.revision() == at  # nothing about the ideas changed
    ideas.act(fresh.id, other["id"], "dismiss")
    made = ideas.act(fresh.id, idea["id"], "test")
    assert states() == {"B cells help": "taken_up", "Tregs hinder": "dismissed"}
    node = next(n for n in held.nodes("opportunity") if n["text"] == "B cells help")
    assert [e["dst"] for e in held.edgesFrom(node["id"], "became")] == [made["question"]]
    ideas._change(fresh.id, lambda book: book.update(ideas=[], dismissed=[], started={}, past={}))  # noqa: SLF001
    assert states() == {}


def test_an_older_scimap_pro_keeps_no_study_and_nothing_breaks(fresh, monkeypatch):
    monkeypatch.setattr(study, "available", lambda: False)
    said = fresh.get("/study").json
    assert said["available"] is False and said["objective"] is None
    assert fresh.post("/study", do="objective", text="Anything").status_code >= 400
    assert "study" not in agentsteps.outline(fresh.id)
    ideas._change(fresh.id, lambda book: book.update(auto=True))  # noqa: SLF001
    assert record.load(fresh.id)["questions"] == []


def test_a_notebook_whose_file_is_gone_leaves_no_empty_study_behind(fresh, monkeypatch):
    from plexora.plugins.scimap.server import credits, jobs, store, study

    before = study._read()["studies"]
    with pytest.raises(store.UnknownNotebook):
        study.ensure("nb_000000000000")
    monkeypatch.setattr(credits, "entitled", lambda: True)
    monkeypatch.setattr(store, "list_all", lambda: [{"id": "nb_000000000000"}])
    monkeypatch.setattr(jobs, "_tick_one", lambda *a: pytest.fail("there is no notebook to look at"))
    assert jobs.tick() == []
    assert study._read()["studies"] == before
