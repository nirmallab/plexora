"""The page's "tested" is for a sentence whose number is a tested row's (answercheck._kind). Until 2027-01-01 any
sentence that cited a step holding a test was marked tested: a count of images, or a remark with no number at all."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import answercheck  # noqa: E402
from plexora.plugins.scimap.tests.test_answer_checks import steps  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401


@pytest.mark.parametrize("text, kind", [
    ("Macrophages take half the share in responders: 0.49 times that in non-responders [step {shares}].", "tested"),
    ("Macrophages are 10 points lower in responders, with an adjusted p of 0.02 [step {shares}].", "tested"),
    ("B cells sit next to CD4 T cells 3.5 times as often in responders [step {pairs}].", "tested"),
    # No number of the test in it: the step is cited, and nothing of what it tested is told.
    ("The groups were compared cell type by cell type [step {shares}].", "observed"),
])
def test_tested_is_said_of_a_tested_rows_number(steps, text, kind):  # noqa: F811
    said = steps[0](text)
    assert [s["kind"] for s in said["sentences"]] == [kind], said


class _Held(answercheck._Step):  # noqa: SLF001
    def __init__(self, table, body=None):
        self.number, self.name, self.id, self.tool, self.script = 3, "Compare groups", "c1", "compare", False
        self.table, self.body, self.run = table, body or {}, {}
        self.between = self.tested = self.shows = True
        self._numbers = self._from_test = None


def test_a_row_no_test_reached_is_not_tested():
    table = {"columns": [{"key": "type", "label": "Cell type"}, {"key": "effect", "label": "Share ratio (log2)"},
                         {"key": "padj", "label": "Adjusted p"}, {"key": "p", "label": "p"},
                         {"key": "mean_a", "label": "Mean % a"}, {"key": "mean_b", "label": "Mean % b"}],
             "rows": [["T", 0.91, 0.0011, 0.0002, 10.64, 19.82], ["Rare", None, None, None, 0.37, 0.12]]}
    step = _Held(table)
    kind = lambda text: answercheck._kind(text, [step], stated=answercheck._stated(text))  # noqa: E731, SLF001
    assert kind("T cells are 19.82% of cells in b against 10.64% in a [step 3].") == "tested"
    assert kind("Rare cells are 0.37% in a [step 3].") == "observed"
    assert kind("The rare cells differ too [step 3].") == "observed"
