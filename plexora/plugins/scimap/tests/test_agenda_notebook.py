"""The notebook's agenda (server/agenda.py): "Next" from the ledger, pins and dismissals, code moves that need no model,
and a run that chooses its moves from the agenda."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agenda, questions, runs, store  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_runs import _over, _run, fresh  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402


def test_next_offers_a_rival_before_the_declared_test_and_works_without_credits(world):  # noqa: F811
    q, h = _asked(world.id)
    said = world.get("/agenda")
    assert said.status_code == 200, said.json
    shown = said.json["agenda"]
    # Nothing has been analysed in this notebook yet: the first look comes first, then the question.
    assert [m["kind"] for m in shown["next"]][:1] == ["look"]
    assert all(m["why"] and m["tier_name"] for m in shown["next"])
    asked = [m for m in shown["moves"] if m["question"] == q]
    assert [(m["kind"], m["by"]) for m in asked] == [("rival", "model"), ("test", "code")]
    assert asked[1]["hypothesis"] == h


def test_a_pin_comes_first_and_a_dismissal_is_kept_until_restored(world):  # noqa: F811
    q, _ = _asked(world.id)
    first = [m for m in world.get("/agenda").json["agenda"]["moves"] if m["question"] == q]
    rival, test = first[0]["id"], first[1]["id"]
    pinned = world.post("/agenda", do="pin", move=test).json["agenda"]
    assert pinned["next"][0]["id"] == test and pinned["next"][0]["pinned"]
    gone = world.post("/agenda", do="dismiss", move=rival).json["agenda"]
    assert rival not in [m["id"] for m in gone["moves"]]
    back = world.post("/agenda", do="restore", move=rival).json["agenda"]
    assert rival in [m["id"] for m in back["moves"]]
    assert world.post("/agenda", do="explode", move=rival).status_code == 400


def test_a_code_move_runs_the_declared_test_as_a_step_with_no_model(world):  # noqa: F811
    _, h = _asked(world.id)
    test = next(m for m in world.get("/agenda").json["agenda"]["moves"] if m["kind"] == "test")
    did = world.post("/agenda/act", move=test["id"])
    assert did.status_code == 200, did.json
    assert did.json["did"]["error"] is None
    row = next(r for q in questions.ledger(world.id)["questions"] for r in q["hypotheses"] if r["id"] == h)
    assert row["status"] not in ("untested", "gone") and row["steps"]
    # Once tested it is no longer offered for testing.
    assert test["id"] not in [m["id"] for m in world.get("/agenda").json["agenda"]["moves"]]
    # A move only the assistant can make is refused here.
    rival = next((m for m in world.get("/agenda").json["agenda"]["moves"] if m["by"] == "model"), None)
    if rival:
        assert world.post("/agenda/act", move=rival["id"]).status_code == 400


def test_a_run_tests_a_declared_hypothesis_by_code_at_no_cost(fresh):  # noqa: F811
    q, h = _asked(fresh.id)
    # A rival is there already, expecting the other way on the same test: the test is what tells them apart.
    questions.record(fresh.id, "hypothesis", question=q, text="Macrophages are as common in responders", role="rival",
                     test={"tool": "composition", "params": {}, "between": {"by": "response", "replicate": "patient"},
                           "row": ["Macrophage"], "expect": "higher", "group": "responder"})
    found = agenda.compute(fresh.id, full=False)
    test = next(m for m in found["moves"] if m["kind"] == "test")
    assert test["by"] == "code"
    picked = runs._next({"questions": [q], "moves": [], "objective": "o"}, runs._questions(fresh.id), found=found)  # noqa: SLF001
    assert picked[3]["kind"] in ("test", "predict") and picked[1]["id"] == q
    store.put_meta(fresh.id, runs.KEY, {"id": "run_c", "objective": "o", "questions": [q], "budget": 10, "used": 0.0,
                                         "state": "working", "started_at": 0, "ended_at": None, "ended": None,
                                         "conversation": None, "move": None, "steer": None, "moves": []})
    runs._go(fresh.id, "run_c")  # noqa: SLF001
    done = _over(fresh)
    code = [m for m in done["moves"] if m.get("by") == "code"]
    assert code and all(m["credits"] == 0 for m in code)
    assert code[0]["move"] and code[0]["steps"] >= 1 and code[0]["changed"]


def test_a_question_with_no_hypotheses_is_framed_and_framing_counts_as_progress(fresh):  # noqa: F811
    q = questions.record(fresh.id, "question", text="Do macrophages avoid the tumor?")["question"]
    found = agenda.compute(fresh.id, full=False)
    assert [m["kind"] for m in found["moves"] if m["question"] == q] == ["frame"]
    started = _run(fresh, objective="Macrophages", questions=[q], budget=10)
    assert started["state"] in ("working", "finished", "waiting")
    done = _over(fresh)
    assert done["moves"] and done["moves"][0]["kind"] == "frame" and done["moves"][0]["by"] == "model"


def test_a_model_move_is_told_the_guide_for_its_kind_and_a_step_is_told_nothing(world):  # noqa: F811
    q, h = _asked(world.id)
    frame = {"kind": "frame", "title": "Frame the question"}
    told = agenda.guide(world.id, frame, "Are macrophages rarer in responders?")
    assert told == "" or told.startswith(("From the guide", "What this data cannot show"))
    assert len(told) <= agenda.GUIDE_CHARS + 800
    assert agenda.guide(world.id, {"kind": "test", "title": "Test"}) == ""


def test_a_dismissed_move_is_counted_as_hidden_and_a_model_move_says_what_to_do(world):  # noqa: F811
    q, _ = _asked(world.id)
    first = [m for m in world.get("/agenda").json["agenda"]["moves"] if m["question"] == q]
    rival = next(m for m in first if m["by"] == "model")
    assert rival["message"] and rival["tier_name"] == "Tell apart"
    gone = world.post("/agenda", do="dismiss", move=rival["id"]).json["agenda"]
    assert gone["hidden"] == [rival["id"]]
    assert all("message" in m for m in gone["next"])
    assert world.post("/agenda", do="restore", move=rival["id"]).json["agenda"]["hidden"] == []
