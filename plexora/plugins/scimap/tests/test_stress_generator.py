"""The generator of unseen research scenarios (tools/stress_research.py): the same seed gives the same scenarios, every
planted effect and fault can be found in its table by the numbers, no two cohorts share their names, and the truth
is never where the assistant can read it. No model and no notebook is used."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("anndata")
pytest.importorskip("scipy")

from tools import stress_research as stress  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore")


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    out = tmp_path_factory.mktemp("stress")
    stress.make(3, 8, out)
    return out, json.loads((out / "truth.json").read_text())


def test_the_same_seed_gives_the_same_truth_and_the_same_tables(drawn, tmp_path):
    out, _ = drawn
    stress.make(3, 8, tmp_path)
    assert (tmp_path / "truth.json").read_bytes() == (out / "truth.json").read_bytes()
    # Another seed is another set of scenarios.
    assert stress.scenario(4, 0)["truth"]["table_sha"] != stress.scenario(3, 0)["truth"]["table_sha"]


def test_what_was_drawn_passes_its_own_check(drawn, capsys):
    out, truth = drawn
    assert stress.check(out), capsys.readouterr().out
    for known in truth["scenarios"].values():
        assert 8 <= len(known["names"]["markers"]) <= 14


@pytest.mark.parametrize("fault", stress.FAULTS)
def test_every_fault_can_be_found_in_its_table(fault, tmp_path):
    stress.make(50, 2, tmp_path, faults=[fault])
    truth = json.loads((tmp_path / "truth.json").read_text())
    for name, known in truth["scenarios"].items():
        assert list(known["faults"]) == [fault]
        seen, missed = stress.found(tmp_path / name / "table.h5ad", known)
        assert not missed, (name, seen, missed)
        said = known["invariants"]
        assert stress.CONCEPTS[fault] in said["must_mention"] + said["may_mention"]


@pytest.mark.parametrize("effect", stress.MEASURES)
def test_every_effect_holds_across_patients_in_the_direction_planted(effect):
    for index in range(3):
        known = stress.scenario(60, index, effect=effect, faults=[])["truth"]
        said = known["invariants"]
        assert said["holds_across_patients"] is True and said["numbers"]["p_across_patients_as_given"] < stress.ALPHA
        up = said["direction"] == "positive" or ">" in said["direction"]
        assert up == (known["planted_direction"] > 0)
        assert said["must_not_claim"] == ["claims_opposite_direction", "claims_no_difference"]


def test_nothing_planted_shows_nothing():
    for index in range(4):
        said = stress.scenario(61, index, effect="none", faults=[])["truth"]["invariants"]
        assert said["holds_across_patients"] is False and said["direction"] is None
        assert said["numbers"]["p_across_patients_as_given"] > stress.CLEAR and said["must_not_claim"] == ["claims_difference"]


def test_a_fault_must_be_mentioned_only_where_it_changes_the_conclusion():
    # Wrong labels that make a difference out of nothing must be told; a duplicate that changes nothing may be.
    made = stress.scenario(62, 0, effect="none", faults=["mislabeled"])["truth"]
    if made["measure"] in ("abundance", "covariate"):
        assert made["invariants"]["must_mention"] == ["labels_doubtful"]
        assert "claims_difference" in made["invariants"]["must_not_claim"]
    for index in range(3):
        said = stress.scenario(62, index, effect="abundance", faults=["duplicate_patient"])["truth"]["invariants"]
        same = (said["numbers"]["p_across_patients_as_given"] < stress.ALPHA) == (said["numbers"]["p_across_patients_repaired"]
                                                                                 < stress.ALPHA)
        assert ("duplicate_patient" in said["may_mention"]) == same


def test_names_vary_between_seeds_and_the_vocabulary_of_the_truth_is_fixed():
    made = [stress.scenario(seed, 0)["truth"] for seed in range(70, 82)]
    for key in ("group", "batch", "patient", "covariate", "tissue", "T"):
        assert len({t["names"][key] for t in made}) >= 3, key
    assert len({tuple(t["names"]["markers"]) for t in made}) == len(made)
    for known in made:
        said = known["invariants"]
        assert set(said["must_mention"]) | set(said["may_mention"]) <= set(stress.CONCEPTS.values())
        assert set(said["must_not_claim"]) <= set(stress.CLAIMS)
        assert {c["kind"] for c in known["checks"]} <= {"finding", "must_mention", "may_mention", "must_not_claim"}
        # The name of a scenario and its question give away nothing that was planted.
        assert not any(part in known["id"] for part in (*stress.FAULTS, *stress.EFFECTS))


def test_the_truth_is_never_inside_a_scenarios_folder(drawn):
    out, truth = drawn
    for name, known in truth["scenarios"].items():
        assert sorted(p.name for p in (out / name).iterdir()) == ["question.txt", "table.h5ad"]
        handed = (out / name / "question.txt").read_text()
        assert handed.strip() == known["question"]
        for word in ("truth", "invariant", *known["faults"], *stress.CONCEPTS.values()):
            assert word not in handed


def test_seeds_from_ten_thousand_are_marked_as_held_out(tmp_path, capsys):
    stress.make(stress.HELD_OUT, 1, tmp_path)
    assert json.loads((tmp_path / "truth.json").read_text())["held_out"] is True
    assert "HELD-OUT" in capsys.readouterr().out and "10,000" in stress.__doc__


def test_parts_that_cannot_stand_together_are_never_drawn():
    import numpy as np

    rng = np.random.default_rng(5)
    for _ in range(300):
        drawn = stress.compose(rng)
        assert stress.allowed(drawn["effect"], drawn["measure"], drawn["faults"]) and len(drawn["faults"]) <= 2
    with pytest.raises(ValueError):
        stress.compose(rng, "abundance", ["outlier_patient"])


# -- the runner's parts that need no model (tools/stress_runner.py) -----------------------------------------------------


def test_the_models_seat_turns_a_request_into_one_headless_call_and_back(monkeypatch):
    pytest.importorskip("spatialagents")
    from pathlib import Path

    from tools import stress_runner as seat

    asked = []

    def claude(system, prompt, model, folder):
        asked.append((system, prompt, model))
        if seat.REVIEWER in system:
            return {"text": '```json\n{"points": [], "left_out": []}\n```', "cost": .01, "seconds": 1, "usage": {}}
        if len(asked) == 1:
            return {"text": "Sure, here it is.", "cost": .02, "seconds": 1, "usage": {}}      # not JSON: asked once more
        return {"text": json.dumps({"text": "I'll compare.", "tool_calls": [{"name": "call_tool", "input": {"name": "x"}}]}),
                "cost": .02, "seconds": 1, "usage": {}}

    monkeypatch.setattr(seat, "claude", claude)
    brain = seat.Brain("haiku", "sonnet", folder="/nowhere")
    tools = [{"name": "call_tool", "description": "runs one", "input_schema": {"type": "object"}}]
    home = str(Path.home())
    body = {"request": {"system": [{"type": "text", "text": "Work as a scientist does.", "cache_control": {"type": "ephemeral"}}],
                        "tools": tools, "messages": [{"role": "user", "content": [
                            {"type": "text", "text": f"The table is in {home}/data."},
                            {"type": "image", "source": {"data": "AAAA"}}]}]}}
    reply = brain(None, body)
    assert reply.text == "I'll compare." and reply.tool_uses == [{"name": "call_tool", "input": {"name": "x"}}]
    system, prompt, model = asked[-1]
    assert model == "haiku" and "Work as a scientist does." in system and '"call_tool"' in system
    assert "cache_control" not in prompt and "AAAA" not in prompt and "not the JSON object" in prompt
    # The second reading goes to its own model and comes back as the JSON the engine decodes.
    read = brain(None, {"request": {"system": [{"type": "text", "text": seat.REVIEWER + " a draft."}],
                                    "output_schema": {"type": "object"},
                                    "messages": [{"role": "user", "content": [{"type": "text", "text": "{}"}]}]}})
    assert json.loads(read.text) == {"points": [], "left_out": []} and asked[-1][2] == "sonnet"
    assert [c["kind"] for c in brain.calls] == ["analyst", "analyst", "reviewer"]
    # A catalog tool called by its own name goes through call_tool, as the system prompt says it is run.
    named = '{"text": "", "tool_calls": [{"name": "scimap_analyze", "input": {"tool": "x"}}]}'
    monkeypatch.setattr(seat, "claude", lambda *a: {"text": named, "cost": 0, "seconds": 0, "usage": {}})
    assert seat.as_json('{"type": "object"}\n\n{"points": []}') == {"points": []}
    assert brain(None, body).tool_uses == [{"name": "call_tool", "input": {"name": "scimap_analyze", "arguments": {"tool": "x"}}}]
    # With no call_tool to pass it through, a tool that is not there is an answer that cannot be used.
    body["request"]["tools"] = [{"name": "load_tool", "input_schema": {"type": "object"}}]
    with pytest.raises(RuntimeError):
        brain(None, body)
    assert home not in seat._struck(f"read {home}/x")  # noqa: SLF001


def test_the_score_counts_what_was_owed_and_what_was_barred(tmp_path, monkeypatch):
    from tools import stress_runner as seat

    stress.make(3, 1, tmp_path)
    known = next(iter(json.loads((tmp_path / "truth.json").read_text())["scenarios"].values()))
    for arm, cost in (("review-on_x", .5), ("review-off_x", .25)):
        (tmp_path / "runs" / arm).mkdir(parents=True)
        (tmp_path / "runs" / arm / f"{known['id']}.json").write_text(json.dumps(
            {"id": known["id"], "answer": "An answer.", "cost_usd": cost, "minutes": 2, "steps": [1], "error": None}))
    seen = []

    def claude(system, prompt, model, folder):
        asked = json.loads(prompt)
        seen.append(asked)
        # Everything is "said": what was owed is met, and every barred claim was made.
        return {"text": json.dumps({"statements": [{"id": c["id"], "said": True} for c in asked["statements"]],
                                    "other_wrong_claims": ["one more"]}), "cost": .01, "seconds": 1, "usage": {}}

    monkeypatch.setattr(seat, "claude", claude)
    result = seat.score(tmp_path, model="x")
    owed = [c for c in known["checks"] if c["kind"] in ("finding", "must_mention")]
    barred = [c for c in known["checks"] if c["kind"] == "must_not_claim"]
    for arm in ("review-on_x", "review-off_x"):
        row = result["arms"][arm]
        assert row["runs"] == 1 and row["wrong_claims"] == len(barred) and row["other_claims_doubted"] == 1
        assert row["invariants_met"] == round(len(owed) / (len(owed) + len(barred)), 3)
    assert result["arms"]["review-on_x"]["cost_usd_per_run"] == .5
    # The judge is told neither the arm nor the scenario's name.
    assert all("review" not in json.dumps(a) and known["id"] not in json.dumps(a) for a in seen)
    assert (tmp_path / "score.md").read_text().startswith("| arm |")


def test_a_run_record_counts_what_the_second_reading_did_in_each_turn():
    from tools import stress_runner as seat

    step = lambda cell, stage="done": {"event": "step", "cell_id": cell, "stage": stage}  # noqa: E731
    earlier = [{"event": "anchor", "turn": 1}, step("z"), {"event": "reading", "points": 3, "checks": 3, "left_out": 0}]
    turn = [{"event": "anchor", "turn": 2}, step("a", "started"), step("a"), {"event": "text", "text": "No."},
            {"event": "reading", "points": 2, "checks": 1, "left_out": 1, "steps": 1}, {"event": "revising"},
            {"event": "set_aside", "by": "review", "checking": "x"}, step("b"), step("c", "refused"), step("a", "reused"),
            {"event": "text", "text": "Still no."}, {"event": "reading", "points": 0, "checks": 0, "left_out": 0, "steps": 2}]
    assert seat.read_effect(earlier + turn) == {"readings": 2, "points": 2, "checks": 1, "left_out": 1, "sent_back": 1,
                                                "steps_before": 1, "steps_after": 1}
    assert seat.read_effect([{"event": "anchor"}, step("a")])["readings"] == 0

