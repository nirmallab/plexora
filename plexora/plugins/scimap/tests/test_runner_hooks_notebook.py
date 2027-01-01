"""The notebook's hooks into the runner (assistant.profile): the study card in place of compacted turns, and the
answer check before the turn ends, with the first answer set aside on the page; and a task left in the conversation."""

from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("scimappro")
runner = pytest.importorskip("spatialagents.runner")

from plexora.plugins.scimap.server import assistant, questions  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

HOOKS = {f.name for f in dataclasses.fields(runner.ChatProfile)} >= {"summarize", "check_answer"}
needs_hooks = pytest.mark.skipif(not HOOKS, reason="a spatialagents without the runner hooks")


@needs_hooks
def test_compacted_turns_give_way_to_the_study_card_with_its_question(world):  # noqa: F811
    q = questions.record(world.id, "question", text="Do macrophages avoid the tumor?")["question"]
    questions.record(world.id, "hypothesis", question=q, text="Macrophages sit farther from tumor cells than chance")
    made_profile = assistant.profile(world.id)
    card = made_profile.summarize([])
    assert "Do macrophages avoid the tumor?" in card and len(card) <= assistant.CARD_CHARS
    # Without a notebook there is no card: the runner's own summary.
    assert assistant.profile().summarize is None


@needs_hooks
def test_the_answer_check_runs_before_the_turn_ends_unless_switched_off(world, monkeypatch):  # noqa: F811
    check = assistant.profile(world.id).check_answer
    assert check is not None
    from plexora.plugins.scimap.server import answercheck

    said = "B cells are more frequent in the responder arm than in the other [step 2]."
    monkeypatch.setattr(answercheck, "after_answer", lambda nb, text, facts=None: {"sentences": [{"text": said}], "doubts": [
        {"text": said, "rule": "direction", "outcome": "contradicted", "why": "It is the other way round: lower in responders. So in step 2."}]} if "B cells" in text else None)
    note = check(said)
    assert note.startswith("[Before this answer is shown") and "It is the other way round" in note
    assert check("I could not find anything to say.") is None
    assert assistant.short_why(assistant._DOUBTED.pop(world.id)) == "it is the other way round: lower in responders"  # noqa: SLF001
    monkeypatch.setattr(assistant, "ANSWER_RETRY", False)
    assert assistant.profile(world.id).check_answer is None


@needs_hooks
def test_a_first_answer_its_steps_contradict_is_set_aside_and_written_again(world):  # noqa: F811
    said = world.settled(world.ask("Do responders have fewer macrophages at the tumor edge?"))
    events = said["events"]
    kinds = [e["event"] for e in events]
    assert "revising" in kinds and "set_aside" in kinds, kinds
    aside = next(e for e in events if e["event"] == "set_aside")
    assert aside["why"].startswith("it is the other way round") and aside["doubts"]
    texts = [e["text"] for e in events if e["event"] == "text"]
    assert "more frequent in the responder" in texts[0] and "more frequent in the responder" not in texts[-1]
    # The revised answer is the one its steps are cited for, and the one a summary cell is made of.
    assert kinds.index("set_aside") < len(kinds) - 1 - kinds[::-1].index("text")


def test_a_task_left_for_the_person_is_named_in_the_conversation(world):  # noqa: F811
    from plexora.plugins.scimap.server import study, tasks

    if not study.available():
        pytest.skip("a SCIMAP Pro without the study record")
    said = world.settled(world.ask("Are these follicles?"))
    left = [e["task"] for e in said["events"] if e["event"] == "task"]
    assert len(left) == 3
    assert left[0] == tasks._id(world.id, "Are these B cell areas follicles?")  # noqa: SLF001
    listed = {t["id"] for t in world.get("/tasks").json["tasks"]["open"]}
    assert set(left) <= listed
