"""The steps as prose that cites them reads them: Out of date with its cause, and current again when put back."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import agentsteps, lineage, notebooks, store, summaries  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402


def test_an_answer_on_a_real_step_is_marked_and_unmarked(tmp_path):
    nb = demo_cohort.notebook(tmp_path, patients=4, cells=30)
    cell = agentsteps.analyze(nb, "composition", {})["cell_id"]
    answer = [{"event": "cites", "steps": {"1": cell}}]
    states = {c["id"]: c for c in notebooks.step_states(nb)}
    assert states[cell]["state"] == "done"
    assert "look_again" not in summaries.answers_look_again(nb, answer)[0]

    def outdated(doc):
        lineage.mark(next(c for c in doc["cells"] if c["id"] == cell), "Gates changed.")

    store.mutate(nb, outdated)
    said = summaries.answers_look_again(nb, answer)[0]["look_again"]
    number = [c["id"] for c in store.load(nb)["cells"]].index(cell) + 1
    assert said == f"Step {number} is out of date: Gates changed."

    def back(doc):
        next(c for c in doc["cells"] if c["id"] == cell).pop("stale", None)

    store.mutate(nb, back)
    assert "look_again" not in summaries.answers_look_again(nb, answer)[0]
