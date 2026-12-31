"""The agenda (agenda/): moves in tiers, the run's pick, the stop rules and the first look. Plain data, no model."""

from __future__ import annotations

from plexora.intelligence.agenda import first_look, moves, stop


def _h(hid, text, *, role="main", status="untested", shown="untested", test=None, **more):
    return {"id": hid, "text": text, "role": role, "status": status, "shown": shown, "test": test,
            "objections": [], **more}


def _q(qid, *rows, state="open", answer=None):
    return {"id": qid, "text": f"question {qid}", "state": state, "answer": answer, "hypotheses": list(rows)}


UP = {"tool": "interaction", "row": ["B cell", "T cell"], "expect": "higher", "params": {}}
DOWN = {**UP, "expect": "lower"}


def _kinds(found):
    return [(m["kind"], m["tier"]) for m in found["moves"]]


def test_a_question_with_no_hypotheses_is_framed_first_with_a_technical_rival_asked_for():
    found = moves.compute({"questions": [_q("q1")]})
    assert _kinds(found) == [("frame", 2)]
    move = found["moves"][0]
    assert move["by"] == "model" and "technical" in move["message"] and "Before running anything" in move["message"]


def test_rivals_and_their_predictions_come_before_the_test_runs():
    found = moves.compute({"questions": [_q("q1", _h("h1", "B next to T more", test=UP))]})
    assert _kinds(found) == [("rival", 2), ("test", 2)]
    assert found["moves"][1]["by"] == "code" and found["moves"][1]["do"] == {"test": "h1"}
    # A rival with no test of its own is asked for one, and declared before anything runs.
    found = moves.compute({"questions": [_q("q1", _h("h1", "B next to T more", test=UP),
                                            _h("h2", "Staining makes them look close", role="rival"))]})
    assert _kinds(found) == [("predict", 2), ("test", 2)]


def test_a_test_whose_rivals_expect_opposite_results_runs_first():
    q = _q("q1", _h("h0", "Other", test={**UP, "row": ["X", "Y"]}), _h("h1", "More", test=UP),
           _h("h2", "Less", role="rival", test=DOWN))
    assert moves.discriminating(q) == ["h1", "h2"]
    tests = [m for m in moves.compute({"questions": [q]})["moves"] if m["kind"] == "test"]
    assert [m["hypothesis"] for m in tests] == ["h1", "h2", "h0"]
    assert tests[0]["why"] == "Its rivals expect opposite results on it."


def test_something_wrong_under_a_result_is_fixed_before_anything_else():
    rule = {"tool": "compare", "settings": {"groupBy": "batch"}}
    q = _q("q1", _h("h1", "More", status="supported", shown="weak", test=UP,
                    objections=[{"id": "o1", "text": "Batch matches arm", "state": "open", "rule_out": rule},
                                {"id": "o2", "text": "Only a reading", "state": "open", "limits": "interpretation"}]),
           _h("h2", "Less", role="rival", status="outdated", shown="outdated", test=DOWN))
    found = moves.compute({"questions": [q]})
    fixes = [m for m in found["moves"] if m["tier"] == 1]
    assert [(m["kind"], m["by"]) for m in fixes] == [("check", "code"), ("rerun", "code")]
    assert fixes[0]["do"] == {"tool": "compare", "params": {"groupBy": "batch"}}
    assert fixes[0]["objection"] == "o1" and fixes[0] in found["moves"]


def test_a_find_nobody_declared_first_needs_other_patients_and_one_cohort_needs_a_robustness_check():
    q = _q("q1", _h("h1", "Seen first", status="seen_first", shown="weak", test=UP),
           _h("h2", "One cohort", role="rival", status="supported", shown="one_cohort", test=DOWN))
    found = moves.compute({"questions": [q]})
    assert [m["kind"] for m in found["moves"] if m["tier"] == 3] == ["robust"]
    assert found["limits"] == [{"question": "q1", "hypothesis": "h1",
                                "why": "It was read off these patients: only new patients would confirm it."}]
    found = moves.compute({"questions": [q], "holdout": True})
    assert [m["kind"] for m in found["moves"] if m["tier"] == 3] == ["confirm", "robust"] and not found["limits"]


def test_closed_and_rejected_work_is_never_offered_and_a_settled_question_only_gets_fixes_and_firming_up():
    closed = _q("q1", _h("h1", "x", test=UP), state="closed")
    rejected = _q("q2", _h("h1", "x", shown="rejected", test=UP))
    done = _q("q3", _h("h1", "x", status="against", shown="against", test=UP), _h("h2", "y", role="rival",
                                                                                  status="against", shown="against"))
    found = moves.compute({"questions": [closed, rejected, done]})
    assert found["moves"] == [] and found["cannot"] == []
    assert moves.settled(rejected) and moves.settled(done)


def test_pins_come_first_and_dismissals_are_gone_while_the_move_stays_the_same():
    q1, q2 = _q("q1"), _q("q2", _h("h1", "x", test=UP))
    found = moves.compute({"questions": [q1, q2]})
    frame, rival, run = found["moves"]
    assert (frame["kind"], rival["kind"], run["kind"]) == ("frame", "rival", "test")
    again = moves.compute({"questions": [q1, q2], "pinned": [run["id"]], "dismissed": [rival["id"]]})
    assert [m["id"] for m in again["moves"]] == [run["id"], frame["id"]] and again["moves"][0]["pinned"]
    assert again["hidden"] == [rival["id"]] and found["hidden"] == []


def test_a_run_skips_moves_waiting_on_the_person_and_moves_that_changed_nothing():
    q1, q2 = _q("q1", _h("h1", "x", test=UP)), _q("q2")
    found = moves.compute({"questions": [q1, q2], "held": ["q1"]})
    assert all(m["waiting"] for m in found["moves"] if m["question"] == "q1")
    assert moves.pick(found["moves"])["question"] == "q2"
    frame = moves.pick(found["moves"])
    assert moves.pick(found["moves"], tried={frame["id"]: {"times": 1, "changed": False}}) is None
    assert moves.pick(found["moves"], tried={frame["id"]: {"times": 1, "changed": True}}) == frame
    assert moves.pick(found["moves"], tried={frame["id"]: {"times": 2, "changed": True}}) is None
    assert moves.pick(found["moves"], questions=["q1"]) is None


def test_next_shows_three_moves_with_their_tier_and_why():
    found = moves.compute({"questions": [_q("q1"), _q("q2"), _q("q3"), _q("q4")]})
    shown = moves.first(found["moves"])
    assert len(shown) == 3 and shown[0]["tier_name"] == "Tell apart" and shown[0]["why"]


def test_the_first_look_runs_before_a_question_and_ends_once_analysis_begins():
    facts = {"labels": True, "tools": ["quality", "composition", "compare"]}
    assert [s["tool"] for s in first_look.recipe(facts, [{"tool": "prepare", "state": "done"}])] == \
        ["quality", "composition"]
    assert [s["tool"] for s in first_look.recipe({"labels": False}, [])] == ["quality"]
    assert first_look.recipe(facts, [{"tool": "quality", "state": "done"}, {"tool": "compare", "state": "done"}]) == []
    found = moves.compute({"facts": facts, "steps": [], "questions": [_q("q1")]})
    assert _kinds(found)[:2] == [("look", 0), ("look", 0)]
    assert moves.pick(found["moves"], questions=["q1"], look=True)["kind"] == "look"
    # A run on a chosen question does not run a quality check unasked: it frames the question.
    assert moves.pick(found["moves"], questions=["q1"])["kind"] == "frame"


def test_stop_rules_in_order():
    open_q = _q("q1", _h("h1", "x", test=UP))
    agenda = moves.compute({"questions": [open_q]})
    common = {"questions": [open_q], "chosen": ["q1"], "agenda": agenda}
    assert stop.check(**common, moves_made=[{"changed": False}], left=1, move_cost=2)["ended"] == "budget"
    assert stop.check(**common, moves_made=[], left=0)["state"] == "spent"
    done = _q("q1", _h("h1", "x", status="supported", shown="supported", test=UP))
    assert stop.check(questions=[done], chosen=["q1"], agenda=moves.compute({"questions": [done]}),
                      moves_made=[])["ended"] == "settled"
    assert stop.check(**common, moves_made=[], held=["q1"])["state"] == "waiting"
    few = _q("q1", _h("h1", "x", status="too_few", shown="untested", test=UP), _h("h2", "y", role="rival",
                                                                                  status="too_few", test=DOWN))
    assert stop.check(questions=[few], chosen=["q1"], agenda=moves.compute({"questions": [few]}),
                      moves_made=[])["ended"] == "cannot"
    assert stop.check(**common, moves_made=[{"changed": False}] * 2)["ended"] == "no_progress"
    assert stop.check(**common, moves_made=[{"changed": True}] * stop.MOST)["ended"] == "no_progress"
    assert stop.check(**common, moves_made=[{"changed": False}, {"changed": True}]) is None
    assert stop.check(**common, moves_made=[{"changed": False}] * 2, steered=True) is None


def test_framing_a_question_counts_as_a_change():
    before = [_q("q1")]
    after = [_q("q1", _h("h1", "x"))]
    declared = [_q("q1", _h("h1", "x", test=UP))]
    assert len({stop.fingerprint(before), stop.fingerprint(after), stop.fingerprint(declared)}) == 3
    assert stop.fingerprint(after) == stop.fingerprint([_q("q1", _h("h1", "x"))])
