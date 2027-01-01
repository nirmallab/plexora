"""What the live test of 2027-01-01 found in what a notebook is charged and in Stop: the pages showed a quarter less than
the gateway charged, a stopped request was carried out by the next message, one answer was written four times, and Ideas
paid to read nothing. One ledger (spending.py), one count of send-backs a turn, and a round of Ideas only for something new."""

from __future__ import annotations

import json
import threading
import time
import types

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents.runner")

from plexora.plugins.scimap.server import answercheck, asked, assistant, credits, ideas, learning, questions, review, spending, story  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_ideas import _found  # noqa: E402

READ_BY_ANOTHER = "Is this read by another scientist?"
PAPER = {"id": "src_1", "title": "Where the cells sit", "year": 2020, "venue": "J", "url": "https://doi.org/x",
         "text": "the two cell types occupy separate zones of the tissue in every donor", "cited_by": 9}


class Mind:
    """The scripted model, which also answers a round of Ideas, counts who asked, and can be made to wait."""

    def __init__(self, inner):
        self.inner, self.asked, self.bodies = inner, [], []
        self.wait_for, self.waiting, self.go = None, threading.Event(), threading.Event()

    def __call__(self, packet, body):
        from spatialagents.testing import Reply

        request = body.get("request") or body
        system = json.dumps(request.get("system"))
        who = ("queries" if "You help a biologist find what is already known" in system
               else "screen" if "You check what is already known" in system
               else "ideas" if "reading a colleague's analysis" in system
               else "reviewer" if demo_assistant.REVIEWER in system else "analyst")
        self.asked.append(who)
        self.bodies.append(request)
        if self.wait_for == who and not self.go.is_set():
            self.waiting.set()
            self.go.wait(60)
        if who == "queries":
            return Reply(json.dumps({"queries": [{"finding": "F1", "query": "macrophage tumor response tissue"}], "tissue": ""}))
        if who == "screen":
            return Reply(json.dumps({"findings": []}))
        if who == "ideas":
            return Reply(json.dumps({"summary": "Macrophages are rarer in responders.", "titles": [], "ideas": []}))
        return self.inner(packet, body)


@pytest.fixture
def mind(world, monkeypatch):  # noqa: F811
    """The world with Ideas switched on, nothing read of the notebook yet, and no network: papers come from a list."""
    from plexora.plugins.scimap.server import store

    inner = world.gateway.brain
    brain = next(c.cell_contents for c in inner.__closure__ if type(c.cell_contents).__name__ == "Brain")
    brain.review, brain.read[:] = {"points": [], "left_out": []}, []
    store.put_meta(world.id, review.KEY, None)
    monkeypatch.setattr(story, "ALPHA", 1.0)
    monkeypatch.setattr(ideas, "searching", lambda: (True, None))
    monkeypatch.setattr(ideas, "can_pay", lambda: True)  # the scripted gateway pays
    monkeypatch.setattr(ideas, "_search", lambda notebook_id, queries: ({"src_1": dict(PAPER)}, ["src_1"], None))
    _idle(world)
    ideas._change(world.id, lambda book: book.update(auto=True, made=None))  # noqa: SLF001
    held = Mind(inner)
    held.brain = brain
    monkeypatch.setattr(world.gateway, "brain", held)
    yield held
    held.go.set()
    _idle(world)
    brain.review = {"points": [], "left_out": []}


def _idle(world, seconds=60):  # noqa: F811
    """No turn and no round of Ideas is under way, and none is about to start."""
    end, quiet = time.monotonic() + seconds, 0
    while time.monotonic() < end and quiet < 6:
        busy = ideas.stage(world.id) or any(t.name.startswith(("scimap-ideas", "scimap-aside")) and t.is_alive()
                                            for t in threading.enumerate())
        quiet = 0 if busy else quiet + 1
        time.sleep(0.05)
    assert quiet >= 6, "Ideas did not come to rest"


def _credits(micro) -> float:
    return micro / credits.CREDIT_MICRO


# -- one ledger ------------------------------------------------------------------------------------


def test_every_number_shown_is_what_the_gateway_charged(world, mind):  # noqa: F811
    """A turn with a second reading and a round of Ideas: the Usage page, the totals and what the assistant is told of
    its conversation all add up to what the gateway took."""
    began, had, before = time.time(), world.gateway.credits, spending.charged(world.id)
    totals = learning.usage(world.id)["totals"]["credits"]
    cid = world.ask(READ_BY_ANOTHER)
    said = world.settled(cid)
    _idle(world)
    took = had - world.gateway.credits
    assert took > 0 and mind.asked.count("reviewer") == 1 and {"queries", "screen", "ideas"} <= set(mind.asked), mind.asked
    assert spending.charged(world.id) - before == took
    page = world.get("/usage").json
    rows = {r["role"]: r for r in learning.spend(world.id, since=began)["rows"]}
    assert rows["reviewer"]["calls"] == 1 and rows["reviewer"]["credits"] > 0
    assert rows["reader"]["calls"] == 2 and rows["scout"]["calls"] == 1 and rows["scout"]["credits"] > 0
    assert sum(r["credits"] for r in rows.values()) == pytest.approx(_credits(took), abs=0.25)  # each row is rounded
    assert page["usage"]["totals"]["credits"] - totals == pytest.approx(_credits(took), abs=1e-3)
    assert page["usage"]["totals"]["by_role"]["reviewer"]["calls"] >= 1
    told = assistant.service(world.id).spent(cid)
    assert told["this_conversation"] == pytest.approx(_credits(took), abs=0.05) and "not_counted_yet" not in told
    # The turn's own count holds its second reading, and nothing of the round that came after it.
    turn = sum(e["charged_micro"] for e in assistant.service(world.id).store.events(cid) if e["event"] == "usage")
    assert told["this_message"] == pytest.approx(_credits(turn), abs=0.05) and any(e.get("aside") for e in assistant.service(
        world.id).store.events(cid) if e["event"] == "usage")
    recent = world.get("/assistant/credits").json["credits"]["recent"]
    assert recent[0]["credits"] == told["this_conversation"], "the ring's list reads the same ledger"
    book = ideas.load(world.id)["made"]
    assert book["asked"] and book["by"] == "assistant" and len(book["calls"]) == 3
    print(f"\na round of Ideas, fake gateway: {book['credits']} credits; the turn with its reading: {_credits(turn):.1f}")
    assert "stopped" not in kinds(said)


def test_the_assistant_is_told_its_count_lacks_the_call_being_made(world, mind):  # noqa: F811
    world.settled(world.ask("What data is here?"))
    told = demo_assistant.results(mind.bodies[-1])[0]["ai_credits"]
    assert told["not_counted_yet"].startswith("the call being made") and told["this_message"] > 0


def test_a_call_beside_the_conversation_does_not_price_its_next_call(world, mind):  # noqa: F811
    world.settled(world.ask("What data is here?"))
    chat = assistant.service(world.id)
    rows = len(spending.rows_of(chat))
    spending.noted(world.id, 5_000_000, "chat.ideas")
    assert len(spending.rows_of(chat)) == rows and spending.charged(world.id) >= 5_000_000


# -- Stop ------------------------------------------------------------------------------------------


def test_a_stopped_request_is_over_and_the_next_message_says_so(world, mind, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(ideas, "start", lambda *a, **k: started.append(a) or True)
    mind.wait_for = "analyst"
    cid = world.ask("Investigate what separates the arms")
    assert mind.waiting.wait(30)
    world.post("/assistant/control", conversation=cid, action="stop")
    mind.go.set()
    world.settled(cid)
    assert "stopped" in kinds(world.events(cid)) and not [c for c in world.cells() if c["tool"] != "prepare"]
    _idle(world)
    asked.catch_up(world.id)
    assert not questions.load(world.id)["questions"], "a stopped turn that ran nothing asks no question"
    assert not started and "reviewer" not in mind.asked, "nothing paid starts after Stop"
    world.settled(world.ask("What data is here?", conversation=cid))
    first = next(b for b in mind.bodies if "What data is here?" in json.dumps(b["messages"][-1]))
    words = "\n".join(b["text"] for b in first["messages"][-1]["content"] if b.get("type") == "text")
    note = assistant.STOPPED.format(asked=json.dumps("Investigate what separates the arms"))
    assert note in words and "do not carry it out" in note
    assert words.index("Investigate what separates the arms") < words.index(note) < words.index("What data is here?")
    # Told once.
    world.settled(world.ask("What data is here?", conversation=cid))
    assert json.dumps(mind.bodies[-1]["messages"]).count("The person stopped their last request") == 1


def test_stop_during_a_second_reading_keeps_the_answer_and_waits_for_nothing(world, mind, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(ideas, "start", lambda *a, **k: started.append(a) or True)
    mind.brain.review = {"points": [{"about": "Macrophages are rarer", "problem": "They may only have moved",
                                     "would_change": "The share would say nothing.", "steps": [2], "check": None}], "left_out": []}
    mind.wait_for = "reviewer"
    began = time.time()
    cid = world.ask(READ_BY_ANOTHER)
    assert mind.waiting.wait(60)
    pressed = time.monotonic()
    world.post("/assistant/control", conversation=cid, action="stop")
    said = world.settled(cid, seconds=5)  # the reading is still being made: Stop does not wait for it
    assert time.monotonic() - pressed < 3
    said = world.events(cid)  # read once it is over: the turn's last events are written as it ends
    seen = kinds(said)
    assert "revising" not in seen and "set_aside" not in seen
    assert seen.index("done") < seen.index("stopped") < seen.index("turn_finished")
    done = next(e for e in said["events"] if e["event"] == "done")
    assert "Macrophages are rarer in responders" in done["text"]
    mind.go.set()
    _idle(world)
    assert not started, "no Ideas after a stopped turn"
    # The reading was paid for all the same, and the ledger says so.
    assert next(r for r in learning.spend(world.id, since=began)["rows"] if r["role"] == "reviewer")["calls"] == 1


# -- one count of send-backs -----------------------------------------------------------------------


def test_an_answer_is_sent_back_twice_at_most_whatever_sends_it(world, monkeypatch):  # noqa: F811
    turn = types.SimpleNamespace(sent_back=0)
    doubts, read = [{"text": "more", "why": "the step says less", "outcome": "contradicted"}], []
    monkeypatch.setattr(assistant, "_at_work", lambda notebook_id: ("c", turn))
    monkeypatch.setattr(answercheck, "after_answer", lambda *a, **k: {"doubts": list(doubts), "sentences": []})
    monkeypatch.setattr(assistant, "_read_by_another", lambda *a: read.append(a) or "[Before this is final ...]")
    check = assistant._answer_problem(world.id)  # noqa: SLF001
    assert check("x").startswith("[Before this answer is shown") and turn.sent_back == 1 and not read
    doubts.clear()
    assert check("x").startswith("[Before this is final") and turn.sent_back == 2 and len(read) == 1
    assert check("x") is None and len(read) == 1, "past the count nothing is sent back, and no reading is paid for"
    doubts.append({"text": "more", "why": "the step says less", "outcome": "contradicted"})
    assert check("x") is None and turn.sent_back == 2
    assert assistant.profile(world.id).answer_retries == assistant.SENT_BACK == 2


def test_an_answer_is_read_again_only_after_a_new_step_that_tested_something(world, mind):  # noqa: F811
    world.settled(world.ask(READ_BY_ANOTHER))
    cells = [c for c in world.cells()]
    number = {c["tool"]: n for n, c in enumerate(cells, 1)}
    script = next(c for c in cells if c["tool"] == "composition")
    compared = next(c for c in cells if c["tool"] == "compare")
    text = f"It holds [step {number['composition']}]."
    assert review.due(world.id, text, [script["id"]], reach=(number["composition"],))
    assert not review.due(world.id, text, [script["id"]], reach=(number["composition"],), again=True)
    assert review.due(world.id, f"It holds [step {number['compare']}].", [compared["id"]], again=True)


# -- Ideas starts by itself only for something new -------------------------------------------------


def test_a_round_of_ideas_needs_something_new_to_read(world, monkeypatch):  # noqa: F811
    found = [_found("A is rarer in responders", cell="c1")]
    monkeypatch.setattr(story, "highlights", lambda notebook_id, *a, **k: list(found))
    monkeypatch.setattr(ideas, "can_pay", lambda: True)
    monkeypatch.setattr(ideas, "searching", lambda: (True, None))
    _idle(world)

    def last(**made):
        ideas._change(world.id, lambda book: book.update(auto=True, made=made or None))  # noqa: SLF001

    last()
    assert ideas.why_not(world.id) is None
    assert ideas.why_not(world.id, stopped=True) == "the turn was stopped"
    assert ideas.why_not(world.id, steps=0) == "the turn added no step"
    assert ideas.why_not(world.id, by_run=True) == "a run keeps to its budget"
    # The same notebook is never read twice, whether or not the round wrote anything.
    last(key=ideas.key(found), asked=True, paid=False, read=3, searched=True, tested=ideas.tested(found))
    assert ideas.why_not(world.id) == "it read the notebook as it is now"
    # Something changed, and nothing of it was tested.
    found.append(_found("B sits beside C", cell="c2", strength="described"))
    assert ideas.why_not(world.id) == "no new tested result"
    found.append(_found("D is rarer in responders", cell="c3"))
    assert ideas.why_not(world.id) is None
    # The last round read no paper because none could be searched: it is not paid to read nothing again.
    last(key="before", asked=True, paid=True, read=0, searched=False, tested=[])
    assert ideas.why_not(world.id) == "no papers can be read, and the last round read none"
    last(key="before", asked=True, paid=True, read=0, searched=True, tested=[])
    assert ideas.why_not(world.id) is None
    monkeypatch.setattr(ideas, "searching", lambda: (False, "Looking things up is switched off."))
    assert ideas.why_not(world.id) == "no papers can be read, and the last round read none"
    last()
    assert ideas.why_not(world.id) is None, "a first round writes from the findings alone"
    # Only described results: nothing to read yet.
    found[:] = [_found("B sits beside C", cell="c2", strength="described")]
    assert ideas.why_not(world.id) == "no new tested result"
    found[:] = [_found("A is rarer in responders", cell="c1")]
    ideas.act(world.id, "", "auto", False)
    assert ideas.why_not(world.id) == "switched off"
    ideas.act(world.id, "", "auto", True)


def test_no_round_starts_after_a_stopped_turn_a_turn_without_steps_or_a_runs_own(world, monkeypatch):  # noqa: F811
    started, looked = [], []
    monkeypatch.setattr(ideas, "start", lambda *a, **k: started.append(a) or True)
    monkeypatch.setattr(ideas, "why_not", lambda *a, **k: looked.append(a) or None)
    for said in ({"stopped": True}, {"steps": 0}, {"by_run": True}):
        ideas.after_turn(world.id, **said)
    _idle(world)
    assert not started and not looked
    ideas.after_turn(world.id, steps=2, conversation="c")
    _idle(world)
    assert len(started) == 1


def test_a_turn_that_ran_nothing_starts_no_round(world, mind, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(ideas, "start", lambda *a, **k: started.append(a) or True)
    world.settled(world.ask("Compare the groups"))
    _idle(world)
    assert not started and not [c for c in world.cells() if c["tool"] != "prepare"]


def test_a_call_stop_cut_does_not_measure_the_next_one():
    """A cut call's row holds no tokens: the next job's budget was sized on it and its first call did not fit."""
    from plexora.plugins.scimap.server import spending

    cut = {"run_id": "cv_1", "at": 0, "charged_micro": None, "input_uncached": 0, "cache_read": 0, "cache_write": 0, "output_tokens": 0}
    assert spending.size([cut]) == spending.START and spending.size([cut], "cv_1") == spending.START
    whole = {**cut, "cache_write": 9_000, "output_tokens": 300, "charged_micro": 50_000}
    assert spending.size([whole, cut], "cv_1") == 9_000 + 300 + spending.ADDED
    assert spending.a_move([cut]) == spending.a_move([])
