"""A run (server/runs.py): the assistant works an objective by itself, a move at a time, within a budget, and stops
by its own rules. Scripted answers (demo_assistant.py) make the moves; the steps, the record and the budget are real."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import asked, assistant, credits, ideas, questions, record, runs, store, study  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

QUESTION = "Do B cells sit next to CD4 T cells more in responders?"


@pytest.fixture
def fresh(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import agenda

    # The scripted answers pick their line of work by the words of the message; the guide's words would steer them.
    monkeypatch.setattr(agenda, "guide", lambda *a, **k: "")
    was, world.gateway.markup = world.gateway.markup, 1.0  # what calls really cost: a budget is counted against it
    store.put_meta(world.id, runs.KEY, None)
    yield world
    world.gateway.markup = was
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
    first = done["moves"][0]
    # The first move ran the analysis. Moves that change no hypothesis's word stop the run, whatever steps they add.
    assert first["question"] == q and first["steps"] >= 1 and first["ended"] == "done"
    assert done["ended"] == "settled" or (len(done["moves"]) >= runs.STILL
                                          and not any(m["changed"] for m in done["moves"][-runs.STILL:]))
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
    conversations = []
    for words in ("Investigate if macrophages avoid the tumor", "find out if macrophages avoid the tumor"):
        run = _run(fresh, objective="Macrophages", questions=[], new=[words], budget=10)
        assert [q["text"] for q in run["questions"]] == ["Do macrophages avoid the tumor?"]
        while not (runs.state(fresh.id)["conversation"] or runs.state(fresh.id)["state"] != "working"):
            time.sleep(0.02)  # its first move's conversation has begun
        runs.control(fresh.id, "finish")
        conversations.append(_over(fresh)["conversation"])
    chat = assistant.service(fresh.id)
    # The first run answered it; the second may find nothing left to do. The first run's conversation is the one paid.
    cid = conversations[0]
    mark = runs._last_seq(chat, cid)  # noqa: SLF001
    # Plexora closed while a move was under way that had spent 2 credits.
    chat.store.append_event(cid, {"event": "anchor", "turn": 90, "origin": runs.ORIGIN})
    chat.store.append_event(cid, {"event": "usage", "charged_micro": 2 * credits.CREDIT_MICRO})
    held = {**runs._load(fresh.id), "state": "working", "used": 1.0, "budget": 3, "moves": [],  # noqa: SLF001
            "ended": None, "move": "Working on: x", "move_from": mark, "conversation": cid}
    store.put_meta(fresh.id, runs.KEY, held)
    runs.carry_on(fresh.id)
    after = _over(fresh)
    assert after["used"] == 3.0 and after["ended"] == "budget"
    assert [m["ended"] for m in after["moves"]] == ["interrupted"]


def test_the_persons_turn_after_an_unfinished_move_is_not_the_runs(fresh, monkeypatch):
    """Live test, 2026-12-31: a background job's move began in the person's conversation and never got an answer;
    the person's own next question there (20 credits) was booked as the job's, and the job's budget showed spent."""
    chat = assistant.service(fresh.id)
    cid = chat.ask("What data is here?")["conversation_id"]
    while not chat.wait(cid, 1.0):
        pass
    mark = runs._last_seq(chat, cid)  # noqa: SLF001
    chat.store.append_event(cid, {"event": "anchor", "turn": 90, "origin": runs.ORIGIN, "said": "Working on: x"})
    chat.store.append_event(cid, {"event": "anchor", "turn": 91})
    chat.store.append_event(cid, {"event": "usage", "charged_micro": 20 * credits.CREDIT_MICRO})
    q, _ = _asked(fresh.id)
    held = {"id": "run_test", "objective": "o", "questions": [q], "budget": 10, "used": 0.0, "state": "working",
            "started_at": time.time(), "ended_at": None, "ended": None, "conversation": cid, "move": "Working on: x",
            "move_from": mark, "steer": None, "moves": [], "job": "open_questions", "noted": 0, "settled_before": []}
    store.put_meta(fresh.id, runs.KEY, held)
    assert runs.state(fresh.id)["used"] == 0.0
    monkeypatch.setattr(runs, "_go", lambda *_: None)  # Plexora started again: the move is not made again here
    runs.carry_on(fresh.id)
    after = runs._load(fresh.id)  # noqa: SLF001
    assert after["used"] == 0.0 and not [m for m in after["moves"] if m.get("credits")]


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


# -- what a run leaves alone, and when it stops ------------------------------------------------------------


def _q(*shown, state="open", role="main"):
    return {"id": "q", "state": state, "hypotheses": [{"role": role, "shown": s} for s in shown]}


@pytest.mark.parametrize("question, settled", [
    (_q(), False), (_q("untested"), False), (_q("supported"), True), (_q("supported", "untested"), False),
    (_q("untested", state="closed"), True), (_q(state="closed"), True),
    (_q("rejected"), True), (_q("rejected", "rejected"), True),
    (_q("rejected", "untested"), False), (_q("rejected", "against"), True)])
def test_what_a_person_closed_or_rejected_is_settled(question, settled):
    assert runs._settled(question) is settled  # noqa: SLF001


def test_an_explanation_does_not_keep_open_a_question_whose_main_hypothesis_was_rejected():
    q = {"state": "open", "hypotheses": [{"role": "main", "shown": "rejected"},
                                         {"role": "alternative", "shown": "untested"}]}
    assert runs._settled(q)  # noqa: SLF001


def _working_on(world, q):  # noqa: F811
    """A run already under way on `q`, with room for many moves."""
    store.put_meta(world.id, runs.KEY, {"id": "run_s", "objective": "o", "questions": [q], "budget": 50, "used": 0.0,
                                         "state": "working", "started_at": 0, "ended_at": None, "ended": None,
                                         "conversation": None, "move": None, "steer": None, "moves": []})
    runs._go(world.id, "run_s")  # noqa: SLF001
    return _over(world)


def test_a_run_does_not_pick_a_question_a_person_closed(fresh):
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    questions.record(fresh.id, "close", question=q)
    assert q not in [r["id"] for r in runs.offer(fresh.id)["questions"]]
    done = _working_on(fresh, q)
    assert done["ended"] == "settled" and not done["moves"]
    questions.record(fresh.id, "reopen", question=q)
    assert q in [r["id"] for r in runs.offer(fresh.id)["questions"]]


@pytest.mark.skipif(not study.available(), reason="rejecting is kept in the study's record")
def test_a_run_does_not_pick_a_question_whose_hypothesis_a_person_rejected(fresh):
    q, h = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    record.decide(fresh.id, h, "reject")
    assert q not in [r["id"] for r in runs.offer(fresh.id)["questions"]]
    done = _working_on(fresh, q)
    assert done["ended"] == "settled" and not done["moves"]


def test_two_moves_that_changed_no_word_stop_a_run_even_when_they_added_steps():
    from plexora.intelligence.agenda import moves as agenda_moves
    from plexora.intelligence.agenda import stop

    q = {"id": "q1", "text": "x", "state": "open", "hypotheses": [
        {"id": "h1", "text": "x", "role": "main", "status": "untested", "shown": "untested", "objections": [],
         "test": {"tool": "interaction", "row": ["a", "b"], "expect": "higher"}}]}

    def stops(*said, steered=False):
        made = [{"changed": c, "steps": n} for c, n in said]
        return stop.check(questions=[q], chosen=["q1"], agenda=agenda_moves.compute({"questions": [q]}),
                          moves_made=made, steered=steered, still=runs.STILL, most=runs.MOST_MOVES)

    assert stops((False, 3), (False, 2))["ended"] == "no_progress"
    assert stops((True, 1), (False, 0), (False, 4))["ended"] == "no_progress"
    assert stops((False, 0)) is None
    assert stops((False, 2), (True, 0)) is None
    assert stops((True, 2), (False, 0)) is None
    assert stops((False, 3), (False, 2), steered=True) is None
