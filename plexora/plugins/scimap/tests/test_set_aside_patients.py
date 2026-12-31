"""Patients set aside for confirmation: offered for a big enough cohort, off unless chosen, left out of every look,
read only by a test written down first that asks for them alone, and brought back from the sheet."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import agentsteps, holdout, notebooks, results, store  # noqa: E402
from plexora.plugins.scimap.server.runner import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402

CELLS = 30


class Declared:
    ids = ["h_1"]


@pytest.fixture
def notebook(tmp_path):
    return demo_cohort.notebook(tmp_path, patients=24, cells=CELLS)


def patients_of(notebook_id, cell_id):
    document = store.load(notebook_id)
    step = next(c for c in document["cells"] if c["id"] == cell_id)
    path = notebooks.work_of(document, step.get("data_id") or notebooks.MAIN)["path"]
    return sorted({str(v) for v in results.obs_column(path, "patient")})


def composition(notebook_id, **more):
    made = agentsteps.analyze(notebook_id, "composition", {}, **more)
    assert made["status"] == "done", made
    return made["cell_id"]


def test_offered_off_by_groups_of_twelve_and_chosen_on_the_sheet(notebook):
    said = holdout.offer(notebook)
    assert said["can"] and not said["on"] and said["group_by"] == "arm" and said["column"] == "patient"
    assert said["per_group"] == {"non-responder": 12, "responder": 12}
    assert said["held_per_group"] == {"non-responder": 4, "responder": 4}
    assert not any(e.get("holdout") for e in store.load(notebook).get("left_out") or [])
    with pytest.raises(RunError):
        holdout.choose(notebook, True, by={"kind": "agent"})


def test_set_aside_patients_are_out_of_every_look_and_only_a_declared_test_reads_them(notebook):
    after = holdout.choose(notebook, True)
    held = after["patients"]
    assert after["on"] and len(held) == 8
    looked = patients_of(notebook, composition(notebook))
    assert not set(held) & set(looked) and len(looked) == 16
    with pytest.raises(RunError, match="written down first"):
        composition(notebook, only={"patient": held[:2]})
    with pytest.raises(RunError, match="written down first"):
        with holdout.confirming(notebook, {"patient": held}, None):
            pass
    with holdout.confirming(notebook, {"patient": held}, Declared()) as on:
        assert on
        confirmed = composition(notebook, only={"patient": held})
    assert patients_of(notebook, confirmed) == sorted(held)
    # Another standing exclusion does not take the set-aside back.
    agentsteps.leave_out(notebook, {"patient": [looked[0]]}, "folded")
    assert any(e.get("holdout") for e in store.load(notebook)["left_out"])


def test_brought_back_from_the_sheet_with_the_decision_kept(notebook):
    holdout.choose(notebook, True)
    after = holdout.choose(notebook, False, why="Too few events")
    assert not after["on"] and holdout.held(notebook) is None
    assert not any(e.get("holdout") for e in store.load(notebook).get("left_out") or [])
    assert len(patients_of(notebook, composition(notebook))) == 24
