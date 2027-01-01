"""The Research page after the second live AI test (2026-12-31): one question for one test however it is worded, results
first, and an answer given while the study was thought to be something else never on top."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import profile, questions  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant, demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_asked import _kinds, _ledger, scripts  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401


def _declares(a, b, question, seen=None, expect="less"):
    def script(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_analyze", {"tool": "interaction", "question": question, "hypotheses": [
                {"text": f"{question.rstrip('?')}: {a}, {b}", "row": [a, b], "expect": expect}]}))
        if seen is not None:
            seen.update(demo_assistant.results(body)[0])
        return "They do [step 2]."
    return script


def _cites(world, said):  # noqa: F811
    at = [c["tool"] for c in world.cells()].index("interaction") + 1
    return lambda body, state: f"{said} [step {at}]."


def test_the_same_question_in_other_words_is_one_question(world, scripts):  # noqa: F811
    a, b, c = _kinds(world)[:3]
    world.clear()
    scripts(r"togetherness", _declares(a, b, "Do they sit apart?"))
    world.settled(world.ask("Tell me about togetherness"))
    q, = _ledger(world)["questions"]

    # The words name no cell type of the data; the answer says which it took them to be, and cites the same test.
    scripts(r"killers", _cites(world, f"Probably. I took the killers to be {a} and the targets to be {b}"))
    world.settled(world.ask("Do the killers stay away from their targets?"))
    now, = _ledger(world)["questions"]
    assert now["id"] == q["id"] and now["answer"]["text"] == "They do.", "the first answer still holds and stays"

    # The words name the pair themselves.
    scripts(r"established", _cites(world, "Not established, it is a trend"))
    world.settled(world.ask(f"Is it established that {a} sit apart from {b}?"))
    assert [x["id"] for x in _ledger(world)["questions"]] == [q["id"]]

    # Other cell types, read from the same step: not this question, though its answer names the first pair too. With
    # nothing supposed about them it is no research question either (2027-01-01).
    scripts(r"helpers", _cites(world, f"Not clearly. I took the helpers to be {c}. It was stronger for {a} and {b}"))
    world.settled(world.ask("Do the helpers stay away from their targets?"))
    now, = _ledger(world)["questions"]
    assert now["id"] == q["id"] and now["answer"]["text"] == "They do."


def test_the_same_test_declared_for_other_words_is_one_question(world, scripts):  # noqa: F811
    a, b = _kinds(world)[:2]
    world.clear()
    seen = {}
    scripts(r"togetherness", _declares(a, b, "Do they sit apart?"))
    world.settled(world.ask("Tell me about togetherness"))
    scripts(r"distancing", _declares(a, b, "Does one kind keep its distance from the other?", seen))
    world.settled(world.ask("Tell me about distancing"))
    q, = _ledger(world)["questions"]
    h, = q["hypotheses"]
    assert q["text"] == "Do they sit apart?" and h["status"] in ("supported", "against", "unsettled", "too_few")
    assert seen["asked"]["hypotheses"][0]["verdict"] == h["word"], "the assistant is told what the page says of it"


def _asked(world, text, answer, at, step):  # noqa: F811
    made_ = questions.record(world.id, "question", text=text, at=at)["question"]
    questions.answered(world.id, made_, {"text": answer, "steps": [step], "conversation": "cv_x", "turn": 1, "at": at})
    return made_


def test_an_answer_about_what_the_study_was_thought_to_be_is_out_of_date(world):  # noqa: F811
    import time

    step, _ = demo_cohort.step(world.id, "interaction")
    _ledger(world)
    profile.of(world.id)
    profile.correct(world.id, "tissue", "colorectal cancer")
    then = time.time()
    told = _asked(world, "What tissue is this?", "You said it is colorectal cancer, so these are tumor cells.", then, step)
    short = _asked(world, "How should I read these cells?", "As tumor cells, since this is a CRC.", then, step)
    other = _asked(world, "Which type is most common?", "B cells, a third of all.", then, step)
    time.sleep(.01)
    profile.correct(world.id, "tissue", "normal colon")
    after = _asked(world, "What tissue is it now?", "Normal colon. You first said colorectal cancer.", time.time(), step)
    said = _ledger(world)
    q = {x["id"]: x for x in said["questions"]}
    for old in (told, short):
        assert q[old]["status"] == "outdated" and q[old]["badge"]["word"] == "Out of date"
        assert "colorectal cancer" in q[old]["answer"]["past"] and "normal colon" in q[old]["answer"]["past"]
    for fine in (other, after):
        assert q[fine]["status"] == "answered" and not q[fine]["answer"].get("past")
    assert said["order"][:2] == [after, other] and set(said["order"][2:]) == {short, told}

    from plexora.plugins.scimap.server import research

    assert {r["badge"]["word"] for r in research.home(world.id)["open"]} == {"Out of date"}, "the study's home says the same"

    # Put back: the first answer holds again.
    profile.correct(world.id, "tissue", "colorectal cancer")
    q = {x["id"]: x for x in _ledger(world)["questions"]}
    assert q[told]["status"] == "answered" and not q[told]["answer"].get("past")


def test_what_was_settled_leads_however_old_it_is(world, scripts, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import notebooks

    # The order of the ledger is what is tested here, not what a test against shuffled labels can settle.
    monkeypatch.setattr(questions, "_by_chance_alone", lambda row: None)

    step, _ = demo_cohort.step(world.id, "interaction")
    clear = min(notebooks.summary(world.id, step)["pairs"], key=lambda p: 1 if p.get("p") is None else p["p"])
    world.clear()
    scripts(r"togetherness", _declares(clear["from"], clear["to"], "How do they sit?",
                                       expect="more" if clear["log_ratio"] > 0 else "less"))
    world.settled(world.ask("Tell me about togetherness"))
    first, = _ledger(world)["questions"]
    assert first["hypotheses"][0]["status"] == "supported"
    for i in range(8):
        questions.record(world.id, "question", text=f"Is thing {i} so?")
    said = _ledger(world)
    assert said["order"][0] == first["id"] and said["settled"] == 1 and len(said["order"]) == 9


def test_a_kind_named_in_the_persons_words_is_told_from_the_datas_own():
    from plexora.plugins.scimap.server import asked

    assert asked._further("Are cytotoxic T cells nearer to the tumor?", "T cell")  # noqa: SLF001
    assert not asked._further("Are T cells nearer to the tumor?", "T cell")  # noqa: SLF001
    assert not asked._further("Do the T cells rest?", "T cell")  # noqa: SLF001
