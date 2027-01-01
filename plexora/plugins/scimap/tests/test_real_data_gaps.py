"""What a check on a real cohort of 33 patients found (2027-01-01): the test across patients of pairs set against
shuffled labels had no record of how it was tested, and its p read as evidence; a comparison told to describe said
"a test needs 3 patients per group" of groups with 10 and 23; a p of 0.0504 was printed as 0.05 beside "none passes";
and what a function could not estimate was not said with its result."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import answercheck, headlines, howtested, notebooks, questions, results  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, use_data_root, world  # noqa: E402, F401

# -- pairs against chance inside each image: the test across images is recorded, as a description -----------------------


@pytest.mark.parametrize("tool, joined", [("interaction", " next to "), ("distance", " to the nearest ")])
def test_the_test_across_images_of_pairs_is_recorded_as_a_description(world, tool, joined):  # noqa: F811
    world.clear()
    step, job = demo_cohort.step(world.id, tool)
    assert job["status"] == "done"
    body = notebooks.summary(world.id, step)
    how = body["how_tested"]
    assert how["describes"] is True and how["chance_model"] == headlines.LABEL_SHUFFLE and how["against"] == "Against shuffled labels"
    assert how["test_words"] == "Wilcoxon signed-rank test" and how["n"] == 12 and how["unit_words"] == "image"
    # No p in the record or its line: inside images nearly any pair of real tissue passes it (owner, 2027-01-01).
    assert joined in how["feature"] and how["p"] is None and how["p_adjusted"] is None and how["tests_in_family"] > 1
    assert how["text"].startswith(f"Against shuffled labels in each image. {how['feature']}: ") and " p " not in how["text"]
    assert f" Across 12 images, " in how["text"] and (" pairs are closer than with shuffled labels and " if tool == "distance" else
                                                      " pairs are neighbors more often than with shuffled labels and ") in how["text"]
    assert how["text"].endswith("This describes the images, not attraction or avoidance.")
    assert howtested.for_cells(world.id, [step])[step]["text"] == how["text"], "the line under an answer says the same"
    # Its p is nobody's evidence: no pair is a settled hypothesis.
    rows = questions.tested_rows(tool, body)
    assert (rows or tool == "distance") and all(questions._by_chance_alone(r) for r in rows if r.get("of") == "chance")  # noqa: SLF001


def test_a_number_of_a_pair_against_chance_is_seen_not_tested():
    """The answer check marked a sentence telling a pair's number as tested, since the pair held an adjusted p."""
    pairs = [{"from": "T", "to": "B", "log_ratio": 0.85, "p": 0.002, "p_adjusted": 0.004, "n_images": 33, "above": 31}]
    body = {"headline": {"strong": "T next to B: 1.8x chance", "rest": ", above it in 31 of 33 images."}, "pairs": pairs,
            "contract": {"chance_model": headlines.LABEL_SHUFFLE, "across_images": {"n": 33, "unit": "patient", "tested": True, "test": "wilcoxon"}}}
    step = answercheck._Step.__new__(answercheck._Step)  # noqa: SLF001
    step.body, step.table, step.run, step._from_test, step._numbers = body, {}, {}, None, None
    assert step.from_test().numbers() == [], "nothing of it is a tested number"
    record = howtested.of(body, {}, 3)
    assert record["describes"] and record["unit_words"] == "patient" and record["feature"] == "T next to B"
    assert record["text"] == ("Against shuffled labels in each image. T next to B: 1.8x chance. Across 33 patients, 1 of 1 pairs are "
                              "neighbors more often than with shuffled labels and 0 less often. This describes the images, not "
                              "attraction or avoidance.")
    assert record["p"] is None and record["p_adjusted"] is None
    other = howtested.of({**body, "contract": {**body["contract"], "chance_model": "independentPatterns"}}, {}, 3)
    assert other["text"].endswith("This describes the images: the chance model is experimental.")
    assert howtested.of({**body, "contract": {**body["contract"], "across_images": {"n": 2, "tested": False}}}, {}, 3) is None


# -- told to describe, with enough samples to test ------------------------------------------------------------------


def test_a_comparison_told_to_describe_is_tested_once_every_group_has_enough(world):  # noqa: F811
    world.clear()
    step, job = demo_cohort.step(world.id, "compare", {"source": "phenotype", "by": "arm", "replicate": "patient", "describe": True})
    assert job["status"] == "done"
    body = notebooks.summary(world.id, step)
    said = headlines.text(body["headline"])
    assert "Described, not tested" not in said and "A test needs" not in said, said
    assert not body.get("described") and body["how_tested"]["test_words"] == "Mann–Whitney test"
    assert [g["n"] for g in body["how_tested"]["groups"]] == [6, 6]


def test_with_too_few_in_a_group_it_is_still_described_and_says_so():
    made = headlines.compare_described([], "arm", {"a": 2, "b": 9}, units={"a": 2, "b": 9}, unit="patient")  # noqa: F811
    assert made["headline"]["strong"] == "Described, not tested" and "A test needs 3 patients per group." in made["headline"]["rest"]


# -- a p beside the cut ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("p, said", [(0.0504, "0.0504"), (0.05004, "0.05004"), (0.0496, "0.0496"), (0.05, "0.05"),
                                     (0.051, "0.051"), (0.046, "0.046"), (0.0035, "0.0035"), (0.65, "0.65")])
def test_a_p_is_printed_on_its_own_side_of_the_cut(p, said):
    assert headlines.p_text(p) == said
    assert (float(headlines.p_text(p)) < headlines.ALPHA) == (p < headlines.ALPHA)


def test_the_record_and_its_line_say_the_same_p_as_the_verdict():
    body = {"contract": {"n_tests": 11, "unit": "patient", "n": 33},
            "table": {"columns": [{"key": "feature", "label": "Label"}, {"key": "hr", "label": "Hazard ratio", "num": True},
                                  {"key": "padj", "label": "Adjusted p", "num": True}, {"key": "p", "label": "p", "num": True}],
                      "rows": [["CD8 T cell", 0.61, 0.0504, 0.0046]]}}
    how = howtested.of(body, {"key": "cl.survivalAnalysis"}, 4)
    assert how["p_adjusted"] == 0.0504 and "0.0504 after correcting for 11 tests" in how["text"]


def test_the_tables_of_the_page_print_it_so_too():
    import re
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "static"
    views, cells = ((static / n).read_text(encoding="utf-8") for n in ("scimapViews.js", "scimapCells.js"))
    assert re.search(r"const near = \(v\) =>", views) and "Number(v.toPrecision(d)) !== 0.05" in views
    assert "Math.abs(v - 0.05) < 0.0005 && v !== 0.05" in cells


# -- what a function could not estimate ---------------------------------------------------------------------------------


def test_what_a_function_could_not_estimate_is_one_plain_line_with_the_result():
    warned = ["The hazard ratio of plexora_adjust_Stage I could not be estimated: its one sample has no event. The other "
              "covariates are unaffected.", "Ties were broken by the Efron method."]
    notes = results.not_estimated({"layer": "", "nSamples": 33}, warned)
    assert notes == [{"text": "The hazard ratio of Stage I could not be estimated: its one sample has no event.", "kind": "caveat"}]
    # From its record too, whatever the key is called, and said once.
    held = {"anything": ["Stage: I cannot be estimated (1 sample, 0 events)"], "other": "coxPH", "n": 3}
    assert [n["text"] for n in results.not_estimated(held, ["Stage: I cannot be estimated (1 sample, 0 events)"])] == [
        "Stage: I cannot be estimated (1 sample, 0 events)."]
    assert results.not_estimated({"method": "coxPH"}, ["Ties were broken by the Efron method."]) == []
    # As SCIMAP Pro's cl.survivalAnalysis words it (81c187af): the fit's own numbers are left out of the line.
    theirs = ("covariates: the term for 'plexora_adjust_Stage' = 'I' (1 sample, no event; fitted coef -18.3, se 4e+03) cannot be "
              "estimated. The other terms are fitted as if the samples holding such a value were left out. Another grouping of "
              "'plexora_adjust_Stage' gives other adjusted p-values.")
    assert [n["text"] for n in results.not_estimated({}, [theirs])] == ["The term for 'Stage' = 'I' (1 sample, no event) cannot be estimated."]


# -- a pair against chance inside images is what was seen, on every surface (owner, 2027-01-01) --------------------------


def test_a_card_of_a_pair_is_titled_as_what_was_seen():
    from plexora.plugins.scimap.server import story

    row = {"names": ["B cell", "CD4 T cell"], "effect": 0.85, "agree": [11, 12], "of": "chance"}
    assert story._pair(row, "image")["title"] == "B cells and CD4 T cells are often next to each other"  # noqa: SLF001
    assert story._pair({**row, "effect": -0.85}, "image")["title"] == "B cells and CD4 T cells are seldom next to each other"  # noqa: SLF001
    assert story._pair({**row, "names": ["Treg", "Treg"]}, "image")["title"] == "Treg cells are often next to each other"  # noqa: SLF001


def test_the_assistants_table_of_pairs_does_not_offer_their_p_as_evidence():
    from plexora.plugins.scimap.server import agentsteps

    pairs = [{"from": "A", "to": "B", "log_ratio": 0.2, "above": 7, "n_images": 12, "p_adjusted": 0.001},
             {"from": "A", "to": "C", "log_ratio": 1.5, "above": 12, "n_images": 12, "p_adjusted": 0.04}]
    made = agentsteps._pair_rows({"pairs": pairs})  # noqa: SLF001
    assert made["columns"][-1] == agentsteps.PAIR_P and "not evidence" in agentsteps.PAIR_P and "adjusted p" not in made["columns"]
    assert [r[0] for r in made["rows"]] == ["A next to C", "A next to B"], "furthest from chance first, never the lowest p"
    near = agentsteps._nearest_rows({"null": [{**q, "observed": 10.0, "expected": 20.0, "below": 9} for q in pairs]})  # noqa: SLF001
    assert near["columns"][-1] == agentsteps.PAIR_P


def test_any_result_against_chance_inside_images_leans_and_shows_no_p():
    """No chance model inside an image gives a sound test across patients: a comparison between groups does."""
    from plexora.plugins.scimap.server import cards

    row = {"label": "PD-1 toward PD-L1", "effect": 0.2, "p": 0.001, "q": 0.004, "n": 12, "of": "chance", "unit": "image", "scale": "score"}
    assert questions._by_chance_alone(row) == ["chance", questions.INSIDE_SAID]  # noqa: SLF001
    how = cards.how_tested(row, "polarization")
    assert how["p"] is None and how["p_adjusted"] is None and how["tested"] is False
    between = {"label": "B cell next to CD4 T cell", "effect": 0.9, "p": 0.01, "q": 0.03, "n": 12, "of": "responder", "against": "non-responder"}
    assert questions._by_chance_alone(between) is None  # noqa: SLF001
    assert cards.how_tested(between, "compare")["p"] == 0.01, "a comparison of pairs between groups keeps its p"


def test_the_note_of_pairs_counts_what_was_seen_without_a_p():
    pairs = [{"from": "A", "to": "B", "log_ratio": 1.0, "p_adjusted": 0.01}, {"from": "A", "to": "C", "log_ratio": -0.4, "p_adjusted": 0.5},
             {"from": "B", "to": "C", "log_ratio": -0.1, "p_adjusted": 0.03}]
    assert headlines.pairs_seen(pairs, "12 images") == "Across 12 images, 1 of 3 pairs are neighbors more often than with shuffled labels and 2 less often."
    assert headlines.pairs_seen(pairs, "9 patients", "independentPatterns", near=True) == (
        "Across 9 patients, 2 of 3 pairs are closer than under the chance model and 1 farther.")


# -- the log-rank test says how its p was counted ------------------------------------------------------------------------


@pytest.mark.parametrize("method, words", [("permutation", "Log-rank test, by permutation"), ("permutation, every split", "Log-rank test, by permutation"),
                                           ("asymptotic", "Log-rank test"), (None, "Log-rank test")])
def test_a_log_rank_test_counted_by_permutation_says_so(method, words):
    groups = [{"group": "no", "n": 10, "events": 7}, {"group": "yes", "n": 23, "events": 9}]
    row = {"pval": 0.0312, **({"pMethod": method} if method else {})}
    made = headlines.survival_groups(row, {"nSamples": 33, "unitOfReplication": "patient"}, groups, column="response", sample_word="image")
    line = headlines.text(made["headline"])
    assert ("(log-rank p 0.031, by permutation)" in line) is bool(method and method.startswith("permutation")), line
    record = howtested.of({**made, "unit": {"unit": "patient", "n": 33}}, {}, 4)
    assert record["test_words"] == words and record["p"] == 0.0312
    assert record["text"] == f"{words} over 33 patients (10 no, 23 yes). Time to the event: p 0.031."
