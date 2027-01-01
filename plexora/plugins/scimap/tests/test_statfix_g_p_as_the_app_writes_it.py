"""A p value written the way the app writes it, "p 0.0035" with no "=", is a statistic like any other: an answer that
gives one over a step that tested nothing is doubted, and a p beside a tested step has to be that test's
(server/answercheck.py). Until 2027-01-01 only "p = 0.19" was read, and a script's "p 0.0035" went through."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import answercheck  # noqa: E402
from plexora.plugins.scimap.tests.test_answer_checks import steps  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401


@pytest.mark.parametrize("text", [
    "Tumor is the largest group, p 0.0035 [step {composition}].",
    "Tumor is the largest group (adjusted p 0.04) [step {composition}].",
    "Tumor is the largest group, with a p-value 0.012 [step {composition}].",
    "Tumor is the largest group (P=.01) [step {composition}].",
])
def test_a_p_without_an_equals_sign_over_an_untested_step_is_doubted(steps, text):  # noqa: F811
    said = steps[0](text)
    assert ("statistic", "contradicted") in [(d["rule"], d["outcome"]) for d in said["doubts"]], said


def test_the_pattern_reads_a_p_and_leaves_names_alone():
    read = lambda text: answercheck._P_SAID.findall(text)  # noqa: E731, SLF001
    assert read("p 0.0035") == ["0.0035"] and read("adjusted p 0.04") == ["0.04"] and read("q = 1.2e-5") == ["1.2e-5"]
    assert read("p53 is at 0.4 in step 3") == [] and read("a group of 0.5") == [] and read("CD4 at 0.25") == []


def test_a_tested_steps_own_p_is_left_alone(steps):  # noqa: F811
    said = steps[0]("Macrophages are 10 points lower in responders, adjusted p 0.02 [step {shares}].")
    assert said["doubts"] == [], said
