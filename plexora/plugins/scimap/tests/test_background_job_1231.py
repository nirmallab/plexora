"""What the live test of 2026-12-31 found in background jobs and budgets: a job passed its budget, started work that
waited for a yes nobody was there to give, was in the way of the person's own message, did not say who stopped it, and
each study had a month of its own."""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.ai import credits as wallet  # noqa: E402
from plexora.plugins.scimap.server import assistant, credits, ideas, jobs, learning, runs, spending, store, study  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_jobs import _away, fresh  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_runs import QUESTION, _over  # noqa: E402
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

LONG = "Investigate what sets responders apart"  # the scripted answer that takes the most steps


@pytest.fixture
def held(fresh, monkeypatch):  # noqa: F811
    """A gateway whose next answers wait until `go` is set; `asked` is set once one waits."""
    asked, go, brain = threading.Event(), threading.Event(), fresh.gateway.brain

    def slow(packet, body):
        if not go.is_set():
            asked.set()
            go.wait(60)
        return brain(packet, body)

    monkeypatch.setattr(fresh.gateway, "brain", slow)
    yield asked, go
    go.set()
    _over(fresh)


def _question(world):  # noqa: F811
    return _asked(world.id, text=QUESTION, said="B cells and CD4 T cells are neighbors more often in responders",
                  tool="interaction", row=["B cell", "CD4 T cell"], expect="higher")[0]


def _settled(chat, cid, seconds=90):
    assert chat.wait(cid, seconds), "the turn did not end"


# -- the budget -----------------------------------------------------------------------------------


@pytest.mark.parametrize("budget", [6, 9, 12, 20])
def test_a_turn_never_costs_more_than_its_budget_a_cold_first_call_included(fresh, budget):
    """Nothing is held by the provider at a conversation's first call: that call alone can pass a small budget."""
    chat = assistant.service(fresh.id)
    sent = chat.ask(LONG, origin=runs.ORIGIN, budget=budget, alone=True)
    _settled(chat, sent["conversation_id"])
    charged = runs._charged(chat, sent["conversation_id"]) / credits.CREDIT_MICRO  # noqa: SLF001
    assert charged <= budget


def test_a_job_keeps_to_its_budget_and_says_it_stopped_there(fresh):
    q = _question(fresh)
    fresh.gateway.markup = 2.0  # a dearer model than the last one: what a call costs is read off the calls made
    runs.start(fresh.id, "Responders", [q], 10, job="open_questions")
    done = _over(fresh)
    assert done["used"] <= 10 and done["ended"] in ("budget", "no_progress", "settled")


def test_a_call_is_counted_at_full_price_once_the_provider_has_let_go_of_the_conversation():
    now = 1_000_000.0
    row = {"run_id": "c", "input_uncached": 0, "cache_read": 0, "cache_write": 20_000, "output_tokens": 0,
           "charged_micro": 100_000, "at": now - 30}
    warm = spending.sending([row], "c", 21_000, now)
    cold = spending.sending([row], "c", 21_000, now + 600)
    assert spending.rate([row]) == pytest.approx(4)
    assert warm == pytest.approx(4 * (.1 * 20_000 + 1.25 * 1_000)) and cold == pytest.approx(4 * 1.25 * 21_000)


def test_the_last_call_a_budget_pays_for_is_told_so_and_cannot_write_past_it():
    from spatialagents.wire import ModelRequest

    request = ModelRequest(capability="standard", messages=[{"role": "user", "content": "Go on"}], max_tokens=16_000, system=[])
    row = {"run_id": "c", "input_uncached": 1_000, "charged_micro": 4_000, "at": time.time()}
    plenty, last = spending.fits(request, 2_000_000, [row], "c", 1_000)
    assert not last and plenty.max_tokens == 16_000 and plenty.messages == request.messages
    short, last = spending.fits(request, 30_000, [row], "c", 1_000)
    assert last and short.max_tokens * 4 * 5 <= 30_000 and spending.LAST in str(short.messages[-1])
    assert spending.fits(request, 1_000, [row], "c", 1_000) == (None, True)


def test_a_job_is_not_started_when_one_move_does_not_fit_the_month(fresh):
    _question(fresh)
    _away(fresh)
    need = spending.a_move(spending.rows_of(assistant.service(fresh.id))) / credits.CREDIT_MICRO
    assert need > jobs.JOB_MIN
    jobs.configure(fresh.id, {"limit": int(need)})  # less than a move can cost
    assert jobs.tick() == [] and runs.state(fresh.id) is None


def test_a_run_too_small_for_one_look_and_an_answer_is_refused_before_it_spends(fresh):
    said = fresh.post("/assistant/run", do="start", objective="o", questions=[_question(fresh)], budget=1)
    assert said.status_code >= 400 and "can cost" in said.json["message"]
    assert runs.state(fresh.id) is None


# -- nobody is there -----------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["manual", "plan"])
def test_no_job_starts_where_each_step_waits_for_a_yes(fresh, mode):
    _question(fresh)
    fresh.client.patch(fresh.base + "/assistant", json={"mode": mode})
    _away(fresh)
    assert jobs.tick() == [] and runs.state(fresh.id) is None
    row = next(j for j in jobs.state(fresh.id)["jobs"] if j["key"] == "open_questions")
    assert row["can"] and row["on"] and row["why"] == jobs.ASKS_FIRST
    fresh.client.patch(fresh.base + "/assistant", json={"mode": "cowork"})
    assert [j for j, _ in jobs.tick()] == ["open_questions"]


def test_a_call_that_needs_a_yes_is_turned_away_when_nobody_is_there(fresh):
    fresh.client.patch(fresh.base + "/assistant", json={"mode": "manual"})
    chat = assistant.service(fresh.id)
    sent = chat.ask(LONG, origin=runs.ORIGIN, alone=True)
    cid = sent["conversation_id"]
    _settled(chat, cid)
    said = chat.store.events(cid, 0)
    assert not any(e["event"] == "approval_requested" for e in said)
    assert "nobody is here to give it" in str([c["body"] if "body" in c else c for c in fresh.gateway.calls][-1])


# -- the person ----------------------------------------------------------------------------------


def test_a_message_of_the_persons_ends_the_job_and_is_answered(fresh, held):
    asked, go = held
    _question(fresh)
    _away(fresh)
    assert [j for j, _ in jobs.tick()] == ["open_questions"]
    assert asked.wait(60)
    mine = fresh.ask("What is each sample made of?")
    go.set()
    said = fresh.settled(mine)
    assert "done" in kinds(said)
    done = _over(fresh)
    assert done["ended"] == "gave_way" and done["conversation"] != mine
    assert assistant.service(fresh.id).current() == mine  # the job's conversation never became the page's
    line = jobs._read(jobs._study(fresh.id))["ledger"][-1]  # noqa: SLF001
    assert line["job"] == "open_questions" and "stopped for your message" in line["detail"]


def test_a_run_the_person_starts_takes_the_jobs_place(fresh, held):
    asked, go = held
    q = _question(fresh)
    _away(fresh)
    jobs.tick()
    job = runs.state(fresh.id)["id"]
    assert asked.wait(60)
    threading.Timer(0.5, go.set).start()
    # The job's test has given the question its word by now: the person's run asks one of its own.
    said = fresh.post("/assistant/run", do="start", objective="o", questions=[q], new=["Do macrophages avoid the tumor?"], budget=50)
    assert said.status_code == 200, said.json
    assert said.json["run"]["id"] != job and said.json["run"]["job"] is None
    _over(fresh)


@pytest.mark.parametrize("how", ["run", "conversation"])
def test_a_job_the_person_stops_is_recorded_as_stopped_by_them(fresh, held, how):
    asked, go = held
    _question(fresh)
    _away(fresh)
    jobs.tick()
    assert asked.wait(60)
    while not runs.state(fresh.id)["conversation"]:
        time.sleep(0.02)
    if how == "run":
        fresh.post("/assistant/run", do="finish")
    else:
        fresh.post("/assistant/control", conversation=runs.state(fresh.id)["conversation"], action="stop")
    go.set()
    assert _over(fresh)["ended"] == "by_person"
    line = jobs._read(jobs._study(fresh.id))["ledger"][-1]  # noqa: SLF001
    assert "you stopped it" in line["detail"]


def test_a_job_plexora_closed_on_is_over_and_what_it_spent_is_kept(fresh):
    q = _question(fresh)
    chat = assistant.service(fresh.id)
    cid = fresh.ask("What is each sample made of?")
    _settled(chat, cid)
    mark = runs._last_seq(chat, cid)  # noqa: SLF001
    chat.store.append_event(cid, {"event": "anchor", "turn": 90, "origin": runs.ORIGIN})
    chat.store.append_event(cid, {"event": "usage", "charged_micro": 2 * credits.CREDIT_MICRO})
    store.put_meta(fresh.id, runs.KEY, {
        "id": "run_c", "objective": "o", "questions": [q], "budget": 10, "used": 0.0, "state": "working",
        "started_at": 0, "ended_at": None, "ended": None, "conversation": cid, "move": "Working on: x",
        "move_from": mark, "steer": None, "moves": [], "job": "open_questions", "noted": 0})
    jobs.configure(fresh.id, {"jobs": {"open_questions": False}})
    _away(fresh)
    jobs.tick()
    done = runs.state(fresh.id)
    assert done["state"] == "finished" and done["ended"] == "closed" and done["used"] == 2
    assert jobs.state(fresh.id)["used"] == 2


# -- the month, and the totals -------------------------------------------------------------------


def test_the_monthly_limit_is_one_for_all_studies(fresh):
    _question(fresh)
    other = study.folder("st_000000000000")
    other.mkdir(parents=True, exist_ok=True)
    try:
        # What an earlier version kept: each study its own ledger and limit.
        (other / "jobs.json").write_text('{"limit": 60, "ledger": [{"at": %f, "credits": 58, "job": "open_questions"}]}'
                                         % time.time())
        said = jobs.state(fresh.id)
        assert said["used"] == 58 and said["limit"] == 60
        _away(fresh)
        assert jobs.tick() == [] and runs.state(fresh.id) is None
        jobs.note(fresh.id, "open_questions", "x", credits=1.5)
        assert jobs.state(fresh.id)["used"] == 59.5
        jobs.configure(fresh.id, {"limit": 200})
        assert jobs._purse()["limit"] == 200  # noqa: SLF001
    finally:
        (other / "jobs.json").unlink()
        other.rmdir()


def test_a_runs_turns_are_in_the_totals_once(fresh):
    q = _question(fresh)
    before = learning.usage(fresh.id)["totals"]
    fresh.post("/assistant/run", do="start", objective="o", questions=[q], budget=50)
    done = _over(fresh)
    time.sleep(0.5)  # a turn's own entry is written as it ends
    after = learning.usage(fresh.id)["totals"]
    assert after["moves"] - before["moves"] == len(done["moves"])
    assert after["credits"] - before["credits"] == pytest.approx(done["used"], abs=.05)


# -- words, and the defaults ---------------------------------------------------------------------


def test_a_limit_of_seconds_is_not_called_the_hourly_one():
    assert "hourly" not in wallet.limit_message(5) and "few seconds" in wallet.limit_message(5)
    assert "a minute" in wallet.limit_message(60) and "hourly" not in wallet.limit_message(60)
    assert "hourly" in wallet.limit_message(1800)


def test_a_pause_says_why_on_the_page(fresh):
    fresh.gateway.fail_with.append((402, "insufficient_credits"))
    cid = fresh.ask("What is each sample made of?")
    said = fresh.settled(cid)
    paused = next(e for e in said["events"] if e["event"] == "paused")
    assert paused["why"] == "Out of AI credits"
    credits.forget()


def test_what_is_on_at_first_is_one_constant_each(fresh, monkeypatch):
    monkeypatch.setattr(jobs, "ON_AT_FIRST", False)
    jobs._path(jobs._study(fresh.id)).unlink(missing_ok=True)  # noqa: SLF001
    said = jobs.state(fresh.id)
    assert not said["on"] and not any(j["on"] for j in said["jobs"] if j["can"] and j["key"] != "papers")
    monkeypatch.setattr(ideas, "AUTO_AT_FIRST", False)
    assert ideas._empty()["auto"] is False  # noqa: SLF001
