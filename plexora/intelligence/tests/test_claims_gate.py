"""An answer is held to its steps before it is shown, and its writer is told once what to fix."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora.intelligence.claims import gate  # noqa: E402

STEPS = {2: {"name": "Composition"}, 3: {"name": "Neighbors", "few": True},
         4: {"name": "Shares by arm", "tested": True, "between": True, "ratios": [0.49, 2.04, 51.0]},
         "src_1a2b": {"title": "Macrophages in colon", "text": "Macrophages often carry CD163 in human colon tumors."}}
NUMBERS = {2: [27.04, 0.25], 3: [0.87], 4: [0.02, 10.2, 21.0]}
TERMS = {"responders", "stage"}


def said(text, sources=None, numbers=None, **options):
    return gate.before_showing(text, STEPS if sources is None else sources, NUMBERS if numbers is None else numbers,
                               terms=TERMS, **options)


@pytest.mark.parametrize("text", [
    "Macrophages take half the share in responders: 0.49 times that in non-responders [step 4]. This suggests a less "
    "inflamed tumor.",
    "Tumor cells are the largest group, 27% of cells [step 2].",
    "Macrophages are 10 points lower in responders, with an adjusted p of 0.02 [step 4].",
    "Macrophages are 51% lower in responders [step 4].",
    "About 25% of cells are tumor [step 2].",
    "I counted each patient as one sample. Tumor cells avoid each other a little: 0.87 times chance [step 3].",
    "Macrophages \"often carry CD163 in human colon\" [src_1a2b]. In 1,204 tumors they predicted survival [src_1a2b].",
    "CD8 T cells and Ki-67 were not compared. More patients would settle it.",
    "Macrophages are fewer in responders [step 2]. Each group is only 6 patients, too few to be sure.",
    "The difference is not significant [step 3].",
    "I can compare 48 markers. What would you like to know?",
    "",
])
def test_a_sound_answer_is_shown(text):
    assert said(text) == {"ok": True, "doubts": [], "retry_hint": ""}


@pytest.mark.parametrize("text, rule, words", [
    ("Tumor cells are 61.3% of cells [step 2].", "number", "61.3% is not in step 2."),
    ("Neighbors are 3.5 times as common [steps 2 and 3].", "number", "3.5 is not in step 2 and 3."),
    ("Macrophages are lower in responders than in non-responders [step 2].", "comparison", "between samples"),
    ("Tumor cells are significantly the largest group [step 2].", "statistic", "tested nothing"),
    ("Tumor cells are significantly closer [step 3].", "statistic", "too few samples"),
    ("Macrophages drive the difference in response [step 4].", "cause", "your reading"),
    ("Macrophages carry CD163 [src_9f9f].", "source", "No search returned src_9f9f"),
    ("Macrophages \"never carry CD163 in the colon\" [src_1a2b].", "quote", "not in src_1a2b"),
])
def test_what_the_steps_do_not_hold_goes_back_once(text, rule, words):
    found = said(f"It is a colon study. {text}")
    assert not found["ok"] and [d["rule"] for d in found["doubts"]] == [rule], found
    assert words in found["doubts"][0]["why"]
    assert "has not been shown yet" in found["retry_hint"] and words in found["retry_hint"]
    assert "[step" not in found["doubts"][0]["text"] and "src_" not in found["doubts"][0]["text"]


def test_numbers_kept_together_and_numbers_the_writer_was_given():
    assert said("Tumor cells are 27% of cells [step 4].", numbers=[27.0])["ok"]
    assert not said("Tumor cells are 27% of cells [step 4].", numbers=[])["ok"]
    assert not said("The panel has 48 markers. Tumor is 27% [step 2].")["ok"]
    assert said("The panel has 48 markers. Tumor is 27% [step 2].", known=[48])["ok"]


def test_a_long_list_of_doubts_is_told_in_short():
    found = said(" ".join(f"Type {c} is {n}.7% of cells [step 2]." for n, c in enumerate("abcdef", 60)))
    assert len(found["doubts"]) == 6 and "and 2 more like these" in found["retry_hint"]


def test_sentences_keep_their_citations():
    assert gate.split("**A** is up. [step 4]\n\n- B, e.g. in 2.5% of cells [steps 4 and 5]. C is not.\n| a | b |") == [
        "A is up. [step 4]", "B, e.g. in 2.5% of cells [steps 4 and 5].", "C is not."]
    assert gate.steps_in("x [steps 4, 6-8 and 10]") == [4, 6, 7, 8, 10]
