"""A run (server/runs.py): the assistant works an objective by itself, a move at a time, within a budget, and stops
by its own rules. Scripted answers (demo_assistant.py) make the moves; the steps, the record and the budget are real."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import asked, assistant, credits, ideas, runs, store  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

QUESTION = "Do B cells sit next to CD4 T cells more in responders?"


@pytest.fixture
def fresh(world):  # noqa: F811
    store.put_meta(world.id, runs.KEY, None)
    yield world
    run = runs._load(world.id)  # noqa: SLF001
    if run and run["state"] in ("working", "waiting"):
        runs.control(world.id, "finish")
    _over(world)
    store.put_meta(world.id, runs.KEY, None)


def _over(world, seconds=90):  # noqa: F811
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        said = runs.state(world.id)
        # Stopped, or resting until the person answers a task: its thread has ended either way.
        if not said or (said["state"] != "working" and not said["alive"]):
            return said
        time.sleep(0.1)
    raise AssertionError("the run did not stop")


def _run(world, **body):  # noqa: F811
    said = world.post("/assistant/run", do="start", **body)
    assert said.status_code == 200, said.json
    return said.json["run"]


def test_a_run_makes_moves_until_nothing_more_comes_of_them_and_keeps_each_in_its_ledger(fresh):
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    offered = fresh.get("/assistant/run?offer=1").json["offer"]
    assert [r["id"] for r in offered["questions"] if r["on"]] == [q] and offered["budgets"] == [10, 25, 50]
    started = _run(fresh, objective="What sets responders apart", questions=[q], budget=25)
    assert started["state"] in ("working", "finished") and started["budget"] == 25
    done = _over(fresh)
    assert done["state"] == "finished" and done["ended"] in ("no_progress", "settled")
    first, *rest = done["moves"]
    # The first move ran the analysis; going on the same way made nothing new, and the run said so and stopped.
    assert first["question"] == q and first["steps"] >= 1 and first["ended"] == "done"
    assert done["ended"] == "settled" or (len(rest) == runs.STILL and not any(m["changed"] or m["steps"] for m in rest))
    assert done["used"] == pytest.approx(sum(m["credits"] for m in done["moves"]), abs=.05)
    assert all(m["credits"] >= 0 and m["seconds"] >= 0 for m in done["moves"])
    # Its words are in the open conversation, marked as the run's.
    events = fresh.events(done["conversation"])["events"]
    assert [e.get("origin") for e in events if e["event"] == "anchor"][0] == runs.ORIGIN
    # Its instructions are not shown as if the person had written them.
    assert [e.get("said") for e in events if e["event"] == "anchor"][0] == f"Working on: {QUESTION}"
    # What the run told the assistant is not a question of the person's; the answer is the question's it worked on.
    asked, = fresh.get("/questions").json["ledger"]["questions"]
    assert asked["text"] == QUESTION and asked["answer"]
    # The objective it was given is the study's.
    assert fresh.get("/study").json["objective"]["text"] == "What sets responders apart"


def test_it_stops_at_the_budget_and_goes_on_when_given_more(fresh):
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    store.put_meta(fresh.id, runs.KEY, {"id": "run_x", "objective": "o", "questions": [q], "budget": 5, "used": 5.0,
                                         "state": "working", "started_at": 0, "ended_at": None, "ended": None,
                                         "conversation": None, "move": None, "steer": None, "moves": []})
    runs._go(fresh.id, "run_x")  # noqa: SLF001
    spent = _over(fresh)
    assert spent["state"] == "spent" and spent["ended"] == "budget" and spent["open"] == 1 and not spent["moves"]
    more = fresh.post("/assistant/run", do="add", credits=10).json["run"]
    assert more["budget"] == 15
    assert _over(fresh)["moves"]


def test_a_move_that_would_likely_overrun_the_budget_is_not_started(fresh):
    assert runs.move_cost([{"credits": 4}, {"credits": 11}]) == 7.5     # two moves: the middle, not the dearer one
    assert runs.move_cost([]) == 0 and runs.move_cost([{"credits": 0}, {"credits": 6}, {"credits": 2}, {"credits": 4}]) == 4
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    past = {"at": "", "kind": "question", "question": q, "text": "Working on: x", "credits": 4.0, "seconds": 1,
            "steps": 1, "changed": False, "ended": "done"}
    store.put_meta(fresh.id, runs.KEY, {"id": "run_z", "objective": "o", "questions": [q], "budget": 10, "used": 7.0,
                                         "state": "working", "started_at": 0, "ended_at": None, "ended": None,
                                         "conversation": None, "move": None, "steer": None, "moves": [past]})
    runs._go(fresh.id, "run_z")  # noqa: SLF001
    spent = _over(fresh)
    assert spent["state"] == "spent" and spent["ended"] == "budget" and len(spent["moves"]) == 1


def test_a_steer_is_the_next_move_and_can_be_taken_back_before_it_starts(fresh):
    q, _ = _asked(fresh.id)
    run = {"questions": [q], "moves": [], "objective": "o", "steer": {"text": "The same without patient P05"}}
    asked = runs._questions(fresh.id)  # noqa: SLF001
    assert runs._next(run, asked)[0] == "steer"  # noqa: SLF001
    assert runs._next({**run, "steer": None}, asked)[1]["id"] == q  # noqa: SLF001
    store.put_meta(fresh.id, runs.KEY, {**run, "id": "run_y", "budget": 10, "used": 0, "state": "paused",
                                         "started_at": 0, "conversation": None, "move": None})
    said = fresh.post("/assistant/run", do="undo").json["run"]
    assert said["steer"] is None and said["state"] == "paused"
    said = fresh.post("/assistant/run", do="steer", text="Count the macrophages").json["run"]
    assert said["steer"]["text"] == "Count the macrophages"


def test_an_opportunity_that_needs_other_data_is_offered_but_cannot_be_chosen(fresh):
    q, _ = _asked(fresh.id)
    written = [{"id": ideas.idea_id(t), "text": t, "question": f"Is {t.lower()}?", "kind": "prediction", "why": "w",
                "basis": [], "sources": [], "tool": None, "by": "assistant", "needs": n}
               for t, n in (("PD-L1 is higher at the border", "PD-L1 was not measured"), ("Tregs gather", None))]
    real = ideas.state

    def with_written(notebook_id, *a, **k):
        out = real(notebook_id, *a, **k)
        return {**out, "ideas": [{**w, "kind_word": "Prediction", "basis": [], "known": [], "test": None,
                                  "tested": None, "step": None, "shows": None} for w in written]}

    ideas.state = with_written
    try:
        offered = {r["text"]: r for r in runs.offer(fresh.id)["questions"]}
        assert not offered["Is pd-l1 is higher at the border?"]["can"]
        assert offered["Is pd-l1 is higher at the border?"]["why"] == "PD-L1 was not measured"
        assert offered["Is tregs gather?"]["can"]
        refused = fresh.post("/assistant/run", do="start", objective="o", budget=10,
                             questions=[ideas.idea_id("PD-L1 is higher at the border")])
        assert refused.status_code == 400 and "Choose at least one" in refused.json["message"]
    finally:
        ideas.state = real
    assert q in [r["id"] for r in runs.offer(fresh.id)["questions"]]


@pytest.mark.parametrize("body, says", [({"objective": "", "budget": 10}, "Write what the run is for"),
                                        ({"objective": "o", "budget": 0}, "between 1 and 2,000"),
                                        ({"objective": "o", "budget": "x"}, "whole number")])
def test_a_run_that_cannot_start_says_why(fresh, body, says):
    q, _ = _asked(fresh.id)
    refused = fresh.post("/assistant/run", do="start", questions=[q], **body)
    assert refused.status_code == 400 and says in refused.json["message"]
    assert fresh.get("/assistant/run").json["run"] is None


def test_a_question_typed_twice_is_one_question_and_an_interrupted_move_stays_paid(fresh):
    for words in ("Investigate if macrophages avoid the tumor", "find out if macrophages avoid the tumor"):
        run = _run(fresh, objective="Macrophages", questions=[], new=[words], budget=10)
        assert [q["text"] for q in run["questions"]] == ["Do macrophages avoid the tumor?"]
        runs.control(fresh.id, "finish")
        _over(fresh)
    done = runs.state(fresh.id)
    chat = assistant.service(fresh.id)
    spent = runs._charged(chat, done["conversation"])  # noqa: SLF001
    # Plexora closed while a move was under way that had spent 2 credits.
    held = {**runs._load(fresh.id), "state": "working", "used": 1.0, "budget": 3, "moves": [],  # noqa: SLF001
            "ended": None, "move": "Working on: x", "move_from": spent - 2 * credits.CREDIT_MICRO}
    store.put_meta(fresh.id, runs.KEY, held)
    runs.carry_on(fresh.id)
    after = _over(fresh)
    assert after["used"] == 3.0 and after["ended"] == "budget"
    assert [m["ended"] for m in after["moves"]] == ["interrupted"]


def test_what_a_stopped_answer_was_saying_is_no_answer():
    said = asked.turns([{"event": "anchor", "turn": 1}, {"event": "user_message", "text": "Q?"},
                        {"event": "text", "text": "Next, I look."}, {"event": "stopped"}, {"event": "turn_finished", "seq": 9}])
    assert said[0]["answer"] == "" and "stopped" not in said[0]


def test_a_run_is_charged_for_its_own_moves_only(fresh):
    """It works in the conversation that is open: what the person's own questions cost there is not the run's."""
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    chat = assistant.service(fresh.id)
    cid = chat.ask("What data is here?")["conversation_id"]
    while not chat.wait(cid, 1.0):
        pass
    before = runs._charged(chat, cid)  # noqa: SLF001
    assert before > 0
    _run(fresh, objective="What sets responders apart", questions=[q], budget=25)
    done = _over(fresh)
    assert done["conversation"] == cid
    own = (runs._charged(chat, cid) - before) / credits.CREDIT_MICRO  # noqa: SLF001
    assert done["used"] == pytest.approx(own, abs=.05) and done["used"] == pytest.approx(sum(m["credits"] for m in done["moves"]), abs=.05)
