"""How a step was tested is one record written by code (server/howtested.py): the test in words, the unit, the groups,
the pairing, the adjustment, the p and how many tests it was corrected for. It is shown on the step and kept under an
answer that cites the step, in both modes of the assistant. Until 2027-01-01 a table said "mannwhitney" and an answer
said nothing of the test."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import assistant, howtested, notebooks  # noqa: E402
from plexora.plugins.scimap.tests.test_answer_checks import steps  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

TABLE = {"columns": [{"key": "type", "label": "Cell type"}, {"key": "effect", "label": "Share ratio (log2)", "num": True},
                     {"key": "lo", "label": "95% low"}, {"key": "hi", "label": "95% high"}, {"key": "padj", "label": "Adjusted p"},
                     {"key": "p", "label": "p"}, {"key": "test", "label": "Test"}],
         "rows": [["CD8 T cell", 0.91, 0.62, 1.22, 0.0011, 0.0002, "Mann–Whitney test"]]}
BODY = {"table": TABLE, "unit": {"unit": "patient", "n": 16, "describes": False},
        "contract": {"groups": ["non-responder", "responder"], "per_group": [8, 8], "n_tests": 7}}


def test_the_record_and_its_sentence():
    record = howtested.of(BODY, {"key": "tl.compareGroups", "kwargs": {}}, step=3)
    assert {k: record[k] for k in ("step", "feature", "test_name", "test_words", "unit_words", "n", "paired_by", "adjusted_for",
                                   "p", "p_adjusted", "tests_in_family", "effect", "effect_words", "interval")} == {
        "step": 3, "feature": "CD8 T cell", "test_name": "mannwhitney", "test_words": "Mann–Whitney test", "unit_words": "patient",
        "n": 16, "paired_by": None, "adjusted_for": [], "p": 0.0002, "p_adjusted": 0.0011, "tests_in_family": 7, "effect": 0.91,
        "effect_words": "Share ratio (log2)", "interval": [0.62, 1.22]}
    assert record["groups"] == [{"name": "non-responder", "n": 8}, {"name": "responder", "n": 8}]
    assert record["text"] == ("Mann–Whitney test over 16 patients (8 non-responder, 8 responder). CD8 T cell: p 0.0002; "
                              "0.0011 after correcting for 7 tests.")


def test_pairing_and_adjustment_are_said():
    paired = howtested.of({**BODY, "unit": {"unit": "patient", "n": 9}, "contract": {"groups": ["after", "before"], "per_group": [9, 9], "n_tests": 7},
                           "table": {**TABLE, "rows": [["CD8 T cell", -0.61, -1.01, -0.35, 0.0273, 0.0039, "Wilcoxon signed-rank test"]]}},
                          {"kwargs": {"pairBy": "patient"}})
    assert paired["test_name"] == "wilcoxon" and paired["paired_by"] == "patient"
    assert paired["text"] == ("Wilcoxon signed-rank test over 9 patients (9 after, 9 before), each patient compared with "
                              "itself. CD8 T cell: p 0.0039; 0.027 after correcting for 7 tests.")
    cox = howtested.of({"table": {"columns": [{"key": "label", "label": "Label"}, {"key": "hr", "label": "Hazard ratio (per SD)", "num": True},
                                              {"key": "adj", "label": "Adjusted p"}, {"key": "pv", "label": "p"}],
                                  "rows": [["CD8 T cell", 0.43, 0.026, 0.0037]]}, "unit": {"unit": "patient", "n": 30}},
                       {"key": "cl.survivalAnalysis", "kwargs": {"covariates": ["plexora_adjust_age"]}})
    assert (cox["test_words"], cox["adjusted_for"], cox["effect_words"]) == ("Cox regression", ["age"], "Hazard ratio (per SD)")
    assert cox["text"] == "Cox regression over 30 patients, adjusted for age. CD8 T cell: p 0.0037; 0.026 after correction."


@pytest.mark.parametrize("body", [
    {**BODY, "contract": {"tested": False}}, {**BODY, "contract": {"p_read": False}}, {**BODY, "unit": {"describes": True}},
    {**BODY, "table": {**TABLE, "rows": [["CD8 T cell", 0.91, None, None, None, None, "insufficient"]]}}, {"headline": "x"}])
def test_a_step_that_tested_nothing_has_no_record(body):
    assert howtested.of(body, {}) is None


def test_a_test_is_named_in_words():
    assert howtested.test_words("mannwhitney") == "Mann–Whitney test" and howtested.test_words("newTest") == "newTest"


def test_it_is_on_the_step_and_under_an_answer_in_both_modes(steps, made):  # noqa: F811
    _check, at = steps
    world = made[0]
    cells = world.cells()
    tested, described = cells[at["shares"] - 1]["id"], cells[at["composition"] - 1]["id"]
    record = notebooks.summary(world.id, tested)["how_tested"]
    assert record["step"] == at["shares"] and record["test_words"] and record["text"].endswith(".")
    assert "how_tested" not in notebooks.summary(world.id, described)
    assert notebooks.summary(world.id, tested)["table"]["rows"][0][-1] == record["test_words"], "the table says it in words too"
    assert list(howtested.for_cells(world.id, [described, tested, "c_gone"])) == [tested]

    chat = assistant.service(world.id)
    kept = []

    class Turn:
        steps = [described, tested]

    for mode, text, expect in (("intelligence", f"Macrophages are fewer in responders [step {at['shares']}].", [tested]),
                               ("intelligence", "Nothing was compared.", None),
                               ("execution", f"Done: steps {at['composition']} and {at['shares']}.", [tested])):
        chat.configure({"work": mode})
        kept.clear()
        old = chat.store.append_event
        chat.store.append_event = lambda cid, event: kept.append(event)
        chat._turns["c"] = Turn()  # noqa: SLF001
        try:
            chat._tested("c", text)  # noqa: SLF001
        finally:
            chat.store.append_event = old
            chat._turns.pop("c", None)  # noqa: SLF001
        found = [e for e in kept if e["event"] == "tested"]
        assert ([list(e["steps"]) for e in found] == [expect]) if expect else not found, (mode, kept)
    chat.configure({"work": "intelligence"})
