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


def test_a_question_with_no_hypotheses_is_framed_first():
    found = moves.compute({"questions": [_q("q1")]})
    assert _kinds(found) == [("frame", 2)]
    move = found["moves"][0]
    assert move["by"] == "model" and "No hypothesis is recorded" in move["message"] and "question q1" in move["message"]


def test_a_move_tells_the_model_what_the_record_shows_and_orders_no_method():
    """A message is a fact about the record. The method, how many and what could be wrong are the model's."""
    rows = [_q("q1"), _q("q2", _h("h1", "Only one", test=UP)), _q("q3", _h("h2", "No test"), _h("h3", "R", role="rival", test=UP)),
            _q("q4", _h("h4", "Seen first", status="seen_first", shown="weak", test=UP),
               _h("h5", "One cohort", role="rival", status="supported", shown="one_cohort", test=DOWN)),
            _q("q5", _h("h6", "More", status="supported", shown="weak", test=UP,
                        objections=[{"id": "o1", "text": "Batch matches arm", "state": "open"}]),
               _h("h7", "Less", role="rival", test=DOWN))]
    found = moves.compute({"questions": rows, "holdout": True, "gaps": [{"key": "k", "text": "What marker X marks"}]})
    said = {m["kind"]: m["message"] for m in found["moves"] if m["by"] == "model"}
    assert set(said) == {"frame", "rival", "predict", "confirm", "robust", "check", "lookup"}
    for text in said.values():
        low = text.lower()
        for word in ("staining", "segmentation", "gating", "batch or", "tissue edge", "radius", "leave each", "run nothing",
                     "do not run", "at most", "up to", "record one", "before running", "find the analysis", "technical"):
            assert word not in low, (word, text)
    assert said["rival"] == 'No rival explanation is recorded for "Only one".'
    assert "holds in one cohort" in said["robust"] and "without any one patient" in said["robust"]
    assert "Batch matches arm" in said["check"] and "nothing has tested it" in said["check"]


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


def test_a_run_goes_on_while_the_assistant_says_what_is_next_and_code_ends_it_only_for_what_is_no_judgment():
    common = {"questions": [_q("q1", _h("h1", "x", test=UP))], "chosen": ["q1"]}
    on, over = {"steps": 2, "next": "Look at each image", "ended": "done"}, {"steps": 2, "next": None, "ended": "done"}
    assert stop.check(**common, stretches=[]) is None and stop.check(**common, stretches=[on]) is None
    assert stop.check(**common, stretches=[on], left=1, cost=2)["ended"] == "budget"
    assert stop.check(**common, stretches=[], left=0)["state"] == "spent"
    assert stop.check(**common, stretches=[over])["ended"] == "as_far"
    assert stop.check(**common, stretches=[over], held=["q1"])["state"] == "waiting"
    assert stop.check(**common, stretches=[], held=["q1"])["state"] == "waiting"
    # New steps are progress, whatever word they leave: an investigation is more than its verdicts.
    empty = {"steps": 0, "changed": False, "next": "Go on", "ended": "done"}
    assert stop.check(**common, stretches=[on, on]) is None
    assert stop.check(**common, stretches=[empty, empty])["ended"] == "no_progress"
    assert stop.check(**common, stretches=[empty, {**empty, "changed": True}]) is None
    assert stop.check(**common, stretches=[on] * stop.MOST)["ended"] == "no_progress"
    assert stop.check(**common, stretches=[empty, empty], steered=True) is None
    done = {"questions": [_q("q1", _h("h1", "x", status="supported", shown="supported", test=UP))], "chosen": ["q1"]}
    assert stop.check(**done, stretches=[])["ended"] == "settled" and stop.check(**done, stretches=[over])["ended"] == "settled"
    assert stop.check(**done, stretches=[on]) is None, "it may still test what it has found"
    assert stop.check(**done, stretches=[], unread=True) is None, "a result code made is not an answer until it is read"


def test_framing_a_question_counts_as_a_change():
    before = [_q("q1")]
    after = [_q("q1", _h("h1", "x"))]
    declared = [_q("q1", _h("h1", "x", test=UP))]
    assert len({stop.fingerprint(before), stop.fingerprint(after), stop.fingerprint(declared)}) == 3
    assert stop.fingerprint(after) == stop.fingerprint([_q("q1", _h("h1", "x"))])
