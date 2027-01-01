"""Execution mode: the assistant works out the steps and runs them; it reads, explains and starts nothing (assistant.WORK_MODES)."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents.runner")

from plexora.plugins.scimap.server import assistant, ideas, jobs  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_second_reading import ASK, brain  # noqa: E402, F401


@pytest.fixture
def executing(world, brain):  # noqa: F811
    said = world.client.patch(world.base + "/assistant", json={"work": "execution"})
    assert said.status_code == 200 and said.json["settings"]["work"] == "execution"
    yield world
    world.client.patch(world.base + "/assistant", json={"work": "intelligence"})


def test_intelligence_mode_is_the_default_and_only_the_two_are_taken(world):  # noqa: F811
    assert world.get("/assistant").json["settings"]["work"] == "intelligence" and not assistant.executes(world.id)
    assert world.client.patch(world.base + "/assistant", json={"work": "cheap"}).status_code >= 400
    mode = world.get("/assistant").json["settings"]["mode"]
    world.client.patch(world.base + "/assistant", json={"work": "execution"})
    try:
        assert world.get("/assistant").json["settings"]["mode"] == mode, "how much it asks first is another setting"
    finally:
        world.client.patch(world.base + "/assistant", json={"work": "intelligence"})


def test_a_finished_step_tells_only_that_it_is_there():
    whole = {"ok": True, "result": {"status": "done", "step": 4, "cell_id": "c4", "tool": "compare", "saved_as": "compare_1",
                                    "headline": "Macrophages are rarer", "rows": [[1, 2]], "caution": "Only 3 images",
                                    "comparison": {"status": "done", "step": 5, "p": 0.01}}}
    kept = assistant.made_only(whole)["result"]
    assert kept == {"status": "done", "step": 4, "cell_id": "c4", "tool": "compare", "saved_as": "compare_1",
                    "comparison": {"status": "done", "step": 5}}
    failed = {"ok": True, "result": {"status": "failed", "error": "No such column"}}
    assert assistant.made_only(failed) is failed, "what failed is told whole, so it can be mended"
    refused = {"ok": False, "error": {"message": "No"}}
    assert assistant.made_only(refused) is refused


def test_it_runs_the_steps_and_nothing_reads_the_answer(executing, brain, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(ideas, "after_turn", lambda *a, **k: started.append(a))
    said = executing.settled(executing.ask(ASK))
    assert [c["tool"] for c in executing.cells() if c["tool"] != "prepare"][:2] == ["composition", "compare"]
    assert not brain.read, "no second reading"
    assert "revising" not in kinds(said) and "checks" not in kinds(said), "the answer is not checked"
    assert not started, "no ideas afterwards"
    sent = json.dumps(assistant.service(executing.id).store.load_messages(said["conversation"] if "conversation" in said else said["id"]))
    assert "Execution mode" in sent and "at most 80" not in sent
    assert "headline" not in sent.split("Execution mode", 1)[1], "what a step found is not read back"


def test_nothing_the_assistant_does_by_itself_is_on(executing):
    assert not any(jobs.on(executing.id, job) for job in jobs.AI_JOBS)
    executing.client.patch(executing.base + "/assistant", json={"work": "intelligence"})
    assert jobs.on(executing.id, "pick_up")
