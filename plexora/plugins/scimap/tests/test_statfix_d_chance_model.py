"""Against shuffled labels, cell types that sit in clumps are neighbors less often and farther apart by themselves. A
result under that chance model is told as what was measured and settles no hypothesis; one under another model is
read as before. Everything keys on the model the result records."""
import pytest

from plexora.intelligence.belief import shown
from plexora.plugins.scimap.server import headlines, questions

KINDS = {k: {"cells": 900, "large": True} for k in ("T", "B", "Mac")}
ACROSS = {"n": 10, "unit": "patient", "column": "patient", "min_p": 0.002, "can_reach_alpha": True, "n_tested": 2,
          "test": "signed-rank"}


def _pair(a, b, ratio, p):
    return {"from": a, "to": b, "log_ratio": ratio, "observed": 40.0 * 2 ** ratio, "expected": 40.0, "n_images": 10,
            "above": 10 if ratio > 0 else 0, "absent": 0, "floored": False, "p": p, "p_adjusted": p, "n_replicates": 10}


def _interaction(model=None):
    more = {} if model is None else {"model": model}
    return headlines.interaction([_pair("T", "B", -0.9, 0.002), _pair("T", "Mac", 0.6, 0.004)], n_images=10,
                                 symmetric=True, across=ACROSS, kinds=KINDS, **more)


def test_the_result_says_which_chance_model_it_was_measured_against():
    assert _interaction()["contract"]["chance_model"] == headlines.LABEL_SHUFFLE == "randomLabels"
    assert _interaction("independentPatterns")["contract"]["chance_model"] == "independentPatterns"
    assert headlines.chance_model({"nullModel": "independentPatterns"}) == "independentPatterns"
    assert headlines.chance_model({"nPerms": 100}) == "randomLabels" and headlines.chance_model({}, measured=False) is None


def test_under_shuffled_labels_the_line_says_what_was_measured_and_what_makes_it():
    made = _interaction()
    said = headlines.text(made["headline"])
    assert said == ("T (900 cells) next to Mac (900 cells): 1.5x chance, above it in 10 of 10 images; least: T (900 cells) "
                    "next to B (900 cells), 0.54x. Against shuffled labels: cell types in clumps, or sharing a "
                    "compartment, give this by themselves.")
    assert "differ from chance" not in said
    notes = [n["text"] for n in made["notes"]]
    assert any(n.startswith("Across 10 patients") for n in notes) and notes[-1] == headlines.INTERACTION_NULL


def test_under_another_chance_model_the_pairs_that_pass_are_not_the_finding_either():
    """SCIMAP Pro's other model is experimental (2027-01-01): no pair set against chance inside images leads a line."""
    made = _interaction("independentPatterns")
    said = headlines.text(made["headline"])
    assert said.endswith(headlines.EXPERIMENTAL_SAID) and "differ from chance" not in said and "shuffled labels" not in said
    assert any(n["text"].startswith("Across 10 patients") for n in made["notes"])


def _distance(model=None):
    null = [{"from": "T", "to": "B", "log_ratio": 0.8, "p": 0.002, "p_adjusted": 0.002, "n_images": 10, "above": 10, "below": 0},
            {"from": "T", "to": "Mac", "log_ratio": -0.5, "p": 0.004, "p_adjusted": 0.004, "n_images": 10, "above": 0, "below": 10}]
    more = {} if model is None else {"model": model}
    return headlines.distance(null, unit="µm", null=True, kinds=KINDS, across=ACROSS, n_images=10, **more)


def test_spatial_distance_says_the_same_of_compartments():
    made = _distance()
    said = headlines.text(made["headline"])
    assert said.endswith("Against shuffled labels: cell types in clumps, or sharing a compartment, give this by themselves.")
    assert "differ from chance" not in said and made["contract"]["chance_model"] == "randomLabels"
    assert "tissue compartments produce this too" in headlines.DISTANCE_NULL
    assert [n["text"] for n in made["notes"]][-1] == headlines.DISTANCE_NULL
    other = headlines.text(_distance("independentPatterns")["headline"])
    assert other.endswith(headlines.EXPERIMENTAL_SAID) and "differ from chance" not in other and "shuffled labels" not in other


def _row(effect, model):
    body = {"contract": _interaction(model)["contract"], "pairs": [_pair("T", "B", effect, 0.0004)]}
    return questions.tested_rows("interaction", body)[0]


@pytest.mark.parametrize("effect, sign, kind, word", [(-0.9, -1, "chance_alone", "not_shown"), (0.9, 1, "chance", "weak")])
def test_a_result_against_shuffled_labels_settles_no_hypothesis(effect, sign, kind, word):
    from plexora.intelligence.record import verdicts

    row = _row(effect, None)
    assert row["chance"] == "randomLabels" and row["together"] is (effect > 0)
    held = questions._by_chance_alone(row)  # noqa: SLF001
    assert held[0] == kind and "shuffled labels" in held[1]
    judged = verdicts.settle({"h": {"question": "q", "populations": ["T", "B"], "sign": sign, "row": row}},
                             short=lambda hid, said: questions._by_chance_alone(said["row"]))["h"]  # noqa: SLF001
    assert judged["status"] == "unsettled" and shown.of(judged) == word


def test_a_result_under_another_chance_model_leans_and_settles_nothing():
    """It was "supported" while the other model was thought sound; it is experimental (2027-01-01)."""
    from plexora.intelligence.record import verdicts

    row = _row(-0.9, "independentPatterns")
    assert questions._by_chance_alone(row) == ["chance", headlines.EXPERIMENTAL_SAID]  # noqa: SLF001
    judged = verdicts.settle({"h": {"question": "q", "populations": ["T", "B"], "sign": -1, "row": row}},
                             short=lambda hid, said: questions._by_chance_alone(said["row"]))["h"]  # noqa: SLF001
    assert judged["status"] == "unsettled" and shown.of(judged) == "weak"


def test_a_comparison_of_these_results_between_patient_groups_is_not_held_back():
    row = {"label": "T next to B", "effect": 0.8, "p": 0.001, "n": 20, "of": "responder", "against": "non-responder"}
    assert questions._by_chance_alone(row) is None  # noqa: SLF001
