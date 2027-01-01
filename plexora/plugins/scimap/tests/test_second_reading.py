"""A conclusion is read by a second scientist before the person sees it, and the assistant answers by going on (review.py)."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents.runner")

from plexora.plugins.scimap.server import agentsteps, assistant, questions, review  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402, F401

ASK = "Is this read by another scientist?"
POINT = {"about": "Macrophages are rarer", "problem": "They may only have moved", "would_change": "The share would say nothing of the tumor.",
         "steps": [2], "check": {"tool": "interaction", "how": "beside tumor cells"}}


@pytest.fixture
def brain(world):  # noqa: F811
    from plexora.plugins.scimap.server import store

    held = world.gateway.brain
    brain = next(c.cell_contents for c in held.__closure__ if type(c.cell_contents).__name__ == "Brain")
    brain.review, brain.read[:] = {"points": [], "left_out": []}, []
    store.put_meta(world.id, review.KEY, None)
    yield brain
    brain.review = {"points": [], "left_out": []}


def test_a_check_it_names_runs_before_the_answer_is_final(world, brain):  # noqa: F811
    brain.review = {"points": [POINT], "left_out": []}
    said = world.settled(world.ask(ASK))
    assert len(brain.read) == 1, "read once: the new step tested nothing between samples"
    assert [c["tool"] for c in world.cells() if c["tool"] != "prepare"] == ["composition", "compare", "interaction"]
    texts = [e["text"] for e in said["events"] if e["event"] == "text" and e["text"]]
    assert "still sit beside tumor cells" in texts[-1] and "set_aside" in kinds(said)
    assert not review.open_points(world.id), "it was checked"
    # The page is told what is being checked, in the reader's words: the first answer stays shown meanwhile.
    aside = next(e for e in said["events"] if e["event"] == "set_aside")
    assert (aside["by"], aside["checking"], aside["why"]) == ("review", "They may only have moved", "")
    assert [(d["text"], d["why"]) for d in aside["doubts"]] == [("Macrophages are rarer", "They may only have moved")]
    # What the reading came to is in the conversation's record, for measuring; the page is not sent it.
    kept = [e for e in assistant.service(world.id).store.events(said["conversation"]) if e["event"] == "reading"]
    assert [(e["points"], e["checks"], e["left_out"], e["steps"]) for e in kept] == [(1, 1, 0, 2)]
    assert "reading" not in kinds(said)
    # While the reading runs the page's status line says so: its start and its end are events of their own, before the
    # answer is set aside.
    seen = [e.get("on") for e in said["events"] if e["event"] == "checking"]
    assert seen == [True, False] and kinds(said).index("checking") < kinds(said).index("set_aside")


def test_what_it_asked_and_nobody_ran_stays_visible_and_changes_no_word(world, brain):  # noqa: F811
    brain.review = {"points": [{**POINT, "check": None}], "left_out": []}
    before = [h["word"] for q in questions.ledger(world.id)["questions"] for h in q["hypotheses"]]
    said = world.settled(world.ask(ASK))
    checks = [e for e in said["events"] if e["event"] == "checks"][-1]
    assert [(d["rule"], d["outcome"]) for d in checks["doubts"] if d["rule"] == "review"] == [("review", "unresolved")]
    assert any("They may only have moved" in p for p in agentsteps.outline(world.id)["not_settled"])
    # Told once, with no analysis asked for, and not read again whatever the writer runs after it.
    import json

    assert len(brain.read) == 1 and kinds(said).count("set_aside") == 1
    told = json.dumps(brain.bodies[-1]["messages"])
    assert "No new analysis is asked for" in told and "the reader's claims" in told
    assert [h["word"] for q in questions.ledger(world.id)["questions"] for h in q["hypotheses"]][:len(before)] == before


def test_sound_work_costs_one_reading_and_is_not_touched(world, brain):  # noqa: F811
    said = world.settled(world.ask(ASK))
    assert len(brain.read) == 1 and "revising" not in kinds(said)
    draft = brain.read[0]
    assert "Macrophages are rarer in responders" in draft and "scimap_analyze" not in draft, "the record and the draft, not the work"


def test_a_description_is_not_read_and_the_switch_holds(world, brain):  # noqa: F811
    world.settled(world.ask("What data is here?"))
    assert not brain.read
    # On unless the person turns it off in the assistant's Settings, where the page reads and writes it.
    state = world.client.get(world.base + "/assistant").json
    assert state["settings"]["second_reading"] is True and review.on(world.id)
    assert world.client.patch(world.base + "/assistant", json={"second_reading": False}).json["settings"]["second_reading"] is False
    try:
        world.settled(world.ask(ASK))
        assert not brain.read
    finally:
        world.client.patch(world.base + "/assistant", json={"second_reading": True})
    assert review.on(world.id)
    # Execution mode reads nothing, whatever the switch says.
    world.client.patch(world.base + "/assistant", json={"work": "execution"})
    try:
        assert not review.on(world.id)
    finally:
        world.client.patch(world.base + "/assistant", json={"work": "intelligence"})


def test_a_reading_that_fails_holds_nothing_back(world, brain, monkeypatch):  # noqa: F811
    monkeypatch.setattr(review, "_ask", lambda *a: (_ for _ in ()).throw(RuntimeError("no answer")))
    said = world.settled(world.ask(ASK))
    assert "revising" not in kinds(said) and "error" not in kinds(said)
    assert assistant.profile(world.id).answer_retries == assistant.SENT_BACK


def test_a_test_that_found_nothing_is_not_read_a_second_time(monkeypatch):
    """Three test rounds: a null with its limits stated was read, 4 to 9 more steps ran, and the answer said the same."""
    from plexora.plugins.scimap.server import notebooks, questions, review

    passing, word = {"n": 0}, {"w": "not_shown"}
    monkeypatch.setattr(notebooks, "summary", lambda nb, cell: {"contract": {"passing": passing["n"], "tested": True}})
    monkeypatch.setattr(questions, "ledger", lambda nb: {"questions": [{"hypotheses": [
        {"shown": word["w"], "steps": [{"cell_id": "c1"}]}]}]})
    assert review._found_nothing("nb", "c1")
    passing["n"] = 2
    assert not review._found_nothing("nb", "c1")          # a row passes: there is a finding to read
    passing["n"], word["w"] = 0, "weak"
    assert not review._found_nothing("nb", "c1")          # a word held down is still a word
    word["w"] = "not_shown"
    monkeypatch.setattr(notebooks, "summary", lambda nb, cell: {"contract": {}})
    assert review._found_nothing("nb", "c1")              # the step a test was made from: its hypothesis's word says it
    assert not review._found_nothing("nb", "c2")          # no count and no hypothesis: not known, read it
