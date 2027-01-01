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
    assert joined in how["feature"] and how["p"] is not None and how["tests_in_family"] > 1
    assert how["text"].startswith("Against shuffled labels in each image, then a Wilcoxon signed-rank test over 12 images. ")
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
    assert "over 33 patients" in record["text"] and "p 0.002; 0.004 after correction" in record["text"]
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
