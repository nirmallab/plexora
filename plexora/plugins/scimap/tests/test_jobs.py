"""Background jobs (server/jobs.py): switches on by default, a monthly limit on the paid ones, nothing done in a notebook
whose page is open, and a ledger that "While you were away" reads once."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import ideas, jobs, lineage, notebooks, questions, record, runner, runs, store, study, tasks  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_runs import QUESTION, _over  # noqa: E402
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)


@pytest.fixture
def fresh(world):  # noqa: F811
    store.put_meta(world.id, runs.KEY, None)
    path = jobs._path(study.ensure(world.id))  # noqa: SLF001
    path.unlink(missing_ok=True)
    jobs._seen.pop(world.id, None)  # noqa: SLF001
    jobs._purse_path().unlink(missing_ok=True)  # noqa: SLF001
    ideas.act(world.id, "", "auto", True)
    was, world.gateway.markup = world.gateway.markup, 1.0  # what calls really cost: a budget is counted against it
    yield world
    world.gateway.markup = was
    _over(world)
    store.put_meta(world.id, runs.KEY, None)
    path.unlink(missing_ok=True)
    jobs._purse_path().unlink(missing_ok=True)  # noqa: SLF001
    jobs._seen.pop(world.id, None)  # noqa: SLF001


def _away(world, seconds=jobs.AWAY_S + 60):  # noqa: F811
    """The person left that long ago, and closed the page."""
    jobs._seen.pop(world.id, None)  # noqa: SLF001
    jobs._open.pop(world.id, None)  # noqa: SLF001
    jobs._change(study.ensure(world.id), lambda k: k.update(last=time.time() - seconds))  # noqa: SLF001


def test_every_job_is_on_at_first_and_the_ones_that_cannot_run_say_why(fresh):
    said = fresh.get("/jobs").json["jobs"]
    assert said["on"] and said["limit"] == jobs.LIMIT and said["used"] == 0 and said["hours"] == "any"
    assert [j["name"] for j in said["jobs"]][0] == "Keep going with the page closed" and len(said["jobs"]) == 9
    assert all(j["on"] for j in said["jobs"] if j["can"])
    assert {j["key"]: j["why"] for j in said["jobs"] if not j["can"]}.keys() == {"files", "rerate", "public"}
    changed = fresh.client.patch(fresh.base + "/jobs", json={"jobs": {"rerun": False, "papers": False}, "limit": 40,
                                                              "hours": "nights"}).json["jobs"]
    assert not next(j for j in changed["jobs"] if j["key"] == "rerun")["on"] and changed["limit"] == 40
    assert not ideas.load(fresh.id)["auto"]  # the papers job is the notebook's own switch
    refused = fresh.client.patch(fresh.base + "/jobs", json={"jobs": {"public": True}})
    assert refused.status_code >= 400 and "cannot be switched" in refused.json["message"]
    assert fresh.client.patch(fresh.base + "/jobs", json={"limit": 0}).status_code >= 400


def test_an_out_of_date_step_is_rerun_only_while_nobody_is_on_the_page(fresh):
    mine, _ = demo_cohort.step(fresh.id, "interaction", {"radius": 25})
    store.mutate(fresh.id, lambda d: lineage.mark(notebooks._find(d, mine), "Prepare data changed"))  # noqa: SLF001
    state = lambda: next(c for c in notebooks.view(fresh.id)["notebook"]["cells"] if c["id"] == mine)["state"]  # noqa: E731
    assert state() == "outdated"
    fresh.post("/here")
    assert jobs.tick() == []  # the person is here: left to them
    _away(fresh)
    assert ("rerun", 1) in jobs.tick()
    while runner.active(fresh.id):
        time.sleep(0.05)
    assert state() == "done"
    away = fresh.post("/here").json["away"]
    assert away["rows"][0]["job"] == "rerun" and away["rows"][0]["by"] == "Rerun what went out of date"
    assert away["rows"][0]["text"].startswith("1 step rerun")
    fresh.post("/away")
    assert fresh.post("/here").json["away"] is None


def test_an_open_question_gets_a_short_run_within_the_month(fresh):
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    jobs.configure(fresh.id, {"limit": 2})
    _away(fresh)
    assert jobs.tick() == []  # under the smallest run left this month
    jobs.configure(fresh.id, {"limit": 100})
    assert ("open_questions", q) in jobs.tick()
    done = _over(fresh)
    assert jobs.JOB_BUDGET <= done["budget"] <= jobs.JOB_MOST and done["moves"] and done["used"] <= done["budget"]
    assert fresh.get("/study").json["objective"] is None  # a job never writes the objective
    kept = jobs.state(fresh.id)
    assert kept["used"] == pytest.approx(sum(m["credits"] for m in done["moves"]), abs=.05)
    assert jobs.tick() == []  # not the same question again today
    cost = runs.move_cost(done["moves"])
    assert jobs._read(jobs._study(fresh.id))["move_cost"] == pytest.approx(cost, abs=.01)  # noqa: SLF001
    said = [r["text"] for r in jobs._read(jobs._study(fresh.id))["ledger"] if "\u201d" in r["text"]]  # noqa: SLF001
    assert said and all(("\u201d still " in t) != ("\u201d is now " in t) for t in said)
    away = fresh.post("/here").json["away"]
    assert {r["job"] for r in away["rows"]} == {"open_questions"} and away["credits"] == pytest.approx(kept["used"], abs=.05)


def test_with_its_switches_off_a_run_stops_when_its_page_closes_and_waits_after_a_task(fresh):
    q, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    jobs.configure(fresh.id, {"jobs": {"keep_going": False, "pick_up": False}})
    jobs._seen.pop(fresh.id, None)  # noqa: SLF001 -- no page has asked for this notebook
    jobs._open.pop(fresh.id, None)  # noqa: SLF001
    fresh.post("/assistant/run", do="start", objective="o", questions=[q], budget=25)
    said = _over(fresh)
    assert said["state"] == "paused" and said["ended"] == "page_closed" and not said["moves"]
    runs.control(fresh.id, "finish")
    made_ = tasks.ask(fresh.id, "info", "Which patients were treated before?", "It could explain it", blocks=[q])
    store.put_meta(fresh.id, runs.KEY, {**runs._load(fresh.id), "state": "waiting", "ended": "tasks"})  # noqa: SLF001
    tasks.answer(fresh.id, made_["task"], "answer", "None")
    assert runs.state(fresh.id)["state"] == "waiting"  # it waits to be told to go on
    fresh.post("/here")  # the page is open, or it would pause again at once
    assert fresh.post("/assistant/run", do="resume").json["run"]["state"] in ("working", "finished")


def test_a_page_behind_other_tabs_is_open_and_left_alone_for_an_hour(fresh, monkeypatch):
    """Looking at another tab for ten minutes is not going away: no paid run starts, and a run does not pause."""
    _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
           tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    _away(fresh, 600)
    before = jobs._read(jobs._study(fresh.id))["last"]  # noqa: SLF001
    assert fresh.post("/here", hidden=True).json["away"] is None
    assert jobs.page_open(fresh.id) and not jobs.here(fresh.id)
    assert jobs._read(jobs._study(fresh.id))["last"] == before  # noqa: SLF001 -- open is not looked at
    kept = jobs._read(jobs._study(fresh.id))  # noqa: SLF001
    assert jobs._left_to_them(fresh.id, kept) and jobs._tick_one(fresh.id) == []  # noqa: SLF001
    assert not jobs._left_to_them(fresh.id, {**kept, "last": time.time() - jobs.HIDDEN_S - 1})  # noqa: SLF001
    jobs._open.pop(fresh.id)  # noqa: SLF001 -- closed: away after AWAY_S, as before
    assert not jobs._left_to_them(fresh.id, kept)  # noqa: SLF001


def test_the_rerun_job_runs_what_went_out_of_date_and_nothing_else(fresh):
    """A step never run, one that failed and one the person stopped wait for the person."""
    stale, _ = demo_cohort.step(fresh.id, "interaction", {"radius": 25})
    others = {}
    for state in ("idle", "failed", "cancelled"):
        notebooks.apply_ops(fresh.id, [{"op": "add_cell", "tool": "composition", "params": {}}])
        others[notebooks.view(fresh.id)["notebook"]["cells"][-1]["id"]] = state

    def ended(document):
        lineage.mark(notebooks._find(document, stale), "The gates changed in Gating since this ran.")  # noqa: SLF001
        for cell_id, state in others.items():
            if state != "idle":
                notebooks._find(document, cell_id)["run"] = {  # noqa: SLF001
                    "run_id": f"r_{state}", "status": state, "error": {"code": "failed", "message": "It stopped."}}

    store.mutate(fresh.id, ended)
    states = lambda: {c["id"]: c["state"] for c in notebooks.view(fresh.id)["notebook"]["cells"]}  # noqa: E731
    assert states()[stale] == "outdated" and {k: v for k, v in states().items() if k in others} == others
    _away(fresh)
    assert jobs._rerun(fresh.id) == [("rerun", 1)]  # noqa: SLF001
    while runner.active(fresh.id):
        time.sleep(0.05)
    assert states()[stale] == "done" and {k: v for k, v in states().items() if k in others} == others
    said = jobs._read(jobs._study(fresh.id))["ledger"][-1]  # noqa: SLF001
    assert said["text"] == "1 step rerun after the gates changed in Gating since this ran"


def test_a_question_a_person_closed_or_whose_hypothesis_they_rejected_gets_no_run(fresh):
    declared = dict(tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")
    closed, _ = _asked(fresh.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                       **declared)
    _, rejected = _asked(fresh.id, text="Do B cells keep to CD4 T cells?", said="B cells keep to CD4 T cells", **declared)
    questions.record(fresh.id, "close", question=closed)
    record.decide(fresh.id, rejected, "reject")
    _away(fresh)
    assert jobs.tick() == [] and runs.state(fresh.id) is None
    questions.record(fresh.id, "reopen", question=closed)
    assert ("open_questions", closed) in jobs.tick()
