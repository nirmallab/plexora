"""The strongest row of a screen that nobody asked about is said once, as something seen along the way
(`capabilities._seen_along`)."""

from __future__ import annotations

import re

import types

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import capabilities  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: E402,F401


def _function():
    """`_seen_along`, taken out of the registration it is written inside: it closes over nothing there."""

    def find(code):
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                found = const if const.co_name == "_seen_along" else find(const)
                if found:
                    return found

    for value in vars(capabilities).values():
        if isinstance(value, types.FunctionType) and (code := find(value.__code__)):
            return types.FunctionType(code, vars(capabilities))
    raise AssertionError("no _seen_along")


def _table(*rows):
    return {"table": {"columns": ["Cell type", "p", "adjusted p"], "rows": [list(r) for r in rows], "of": 7}}


def test_an_unasked_row_at_the_threshold_is_said_and_one_above_it_is_not():
    seen, at = _function(), capabilities.SEEN_ALONG_P
    said = seen(_table(["B cell", 0.4, 0.5], ["Macrophage", at, 0.03]), [["B cell"]])
    assert said.startswith("Macrophage: p 0.005 by itself, 0.03 once all 7 rows are counted.")
    assert said.endswith("The strongest row not asked about; no test was written down for it.")
    assert not re.search(r"\b(say|never|must|should)\b", said, re.I), "a fact, with no order in it"
    assert seen(_table(["B cell", 0.4, 0.5], ["Macrophage", at * 1.01, 0.03]), [["B cell"]]) is None


def test_the_row_asked_about_is_not_said_again():
    seen = _function()
    assert seen(_table(["B cell", 0.4, 0.5], ["Macrophage", 0.0001, 0.0007]), [["macrophage"]]) is None
    said = seen(_table(["Macrophage", 0.0001, 0.0007], ["Tumor", 0.001, 0.004], ["B cell", 0.4, 0.5]), [["Macrophage"]])
    assert said.startswith("Tumor:")


def _ask(hands, about, text):  # noqa: F811
    return _done(hands("scimap_analyze", tool="composition", params={}, between={"by": "arm", "replicate": "patient"},
                       skip_quality=True, question=f"{text}?",
                       hypotheses=[{"text": text, "row": [about], "expect": "less", "group": "responder"}]))


def test_an_answer_carries_it_and_only_when_a_row_stands_out(hands, monkeypatch):  # noqa: F811
    said = _ask(hands, "B cell", "B cells are fewer in responders")
    along = said["asked"]["seen_along_the_way"]
    assert "by itself" in along and not along.startswith("B cell:")
    monkeypatch.setattr(capabilities, "SEEN_ALONG_P", 0.0)
    again = _ask(hands, "Tumor", "Tumor cells are fewer in responders")
    assert again["asked"]["hypotheses"] and "seen_along_the_way" not in again["asked"]
