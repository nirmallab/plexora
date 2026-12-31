"""What the person said to leave out stays out of every later step, until they bring it back."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import agentsteps, notebooks, results, store  # noqa: E402
from plexora.plugins.scimap.server.runner import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: E402,F401

GONE = {"patient": ["P02"]}
CELLS = 100


@pytest.fixture
def notebook(tmp_path):
    return demo_cohort.notebook(tmp_path, patients=4, cells=CELLS)


def cells_of(notebook_id, cell_id):
    """The working table the step ran on."""
    document = store.load(notebook_id)
    step = next(c for c in document["cells"] if c["id"] == cell_id)
    path = notebooks.work_of(document, step.get("data_id") or notebooks.MAIN)["path"]
    return path


def patients_of(notebook_id, cell_id):
    held = results.obs_column(cells_of(notebook_id, cell_id), "patient")
    return sorted({str(v) for v in held}), len(held)


def composition(notebook_id, **more):
    made = agentsteps.analyze(notebook_id, "composition", {}, **more)
    assert made["status"] == "done", made
    return made["cell_id"]


def test_leaving_a_patient_out_starts_new_steps_without_their_cells(notebook):
    before = composition(notebook)
    out = agentsteps.leave_out(notebook, GONE, "section folded")
    assert out["left_out"] == [{"column": "patient", "values": ["P02"], "why": "section folded"}]
    later = composition(notebook)
    assert later != before
    assert patients_of(notebook, later) == (["P01", "P03", "P04"], 3 * CELLS)
    assert agentsteps.outline(notebook)["data"]["left_out_from_now_on"] == ["patient: P02 (section folded)"]


def test_a_step_on_other_cells_never_brings_them_back(notebook):
    agentsteps.leave_out(notebook, GONE, "section folded")
    step = composition(notebook, only={"imageid": {"not": ["demo image_01"]}})
    assert patients_of(notebook, step) == (["P03", "P04"], 2 * CELLS)
    step = composition(notebook, only={"phenotype": ["Tumor", "Stroma"]})
    assert "P02" not in patients_of(notebook, step)[0]
    step = composition(notebook, only={"patient": {"not": ["P01"]}})
    assert patients_of(notebook, step) == (["P03", "P04"], 2 * CELLS)


def test_asking_for_the_left_out_patient_alone_is_refused_with_how_to_bring_them_back(notebook):
    agentsteps.leave_out(notebook, GONE, "section folded")
    with pytest.raises(RunError) as refused:
        composition(notebook, only={"patient": ["P02"]})
    said = refused.value.message
    assert "section folded" in said and '"from_now_on": true' in said


def test_asking_for_a_left_out_and_a_kept_patient_keeps_the_kept_one(notebook):
    agentsteps.leave_out(notebook, GONE, "section folded")
    step = composition(notebook, only={"patient": ["P02", "P03"]})
    assert patients_of(notebook, step) == (["P03"], CELLS)


@pytest.mark.parametrize("rule", [["P02", "P03"], {"not": ["P01"]}, {"in": ["P02", "P03"]}])
def test_no_way_of_writing_a_rule_takes_back_what_was_left_out(rule):
    document = {"left_out": [{"column": "patient", "values": ["P02"], "why": "section folded"}]}
    kept = agentsteps._kept_out(document, {"patient": rule}, {"patient"})["patient"]  # noqa: SLF001
    if isinstance(kept, dict):
        assert "P02" in kept.get("not", ()), kept
    else:
        assert "P02" not in kept, kept


def test_values_asked_for_with_in_never_bring_them_back(notebook):
    agentsteps.leave_out(notebook, GONE)
    step = composition(notebook, only={"patient": {"in": ["P02", "P03"]}})
    assert patients_of(notebook, step) == (["P03"], CELLS)


def test_bringing_them_back_puts_new_steps_on_all_cells(notebook):
    agentsteps.leave_out(notebook, GONE)
    out = agentsteps.leave_out(notebook, {"patient": []})
    assert out == {"left_out": [], "new_steps_on": "all cells"}
    assert patients_of(notebook, composition(notebook)) == (["P01", "P02", "P03", "P04"], 4 * CELLS)
    assert "left_out_from_now_on" not in agentsteps.outline(notebook)["data"]


def test_two_columns_left_out_are_both_left_out(notebook):
    agentsteps.leave_out(notebook, GONE)
    agentsteps.leave_out(notebook, {"imageid": ["demo image_03"]})
    assert patients_of(notebook, composition(notebook)) == (["P01", "P04"], 2 * CELLS)


def test_a_value_the_data_lacks_is_refused_and_nothing_is_kept(notebook):
    with pytest.raises(RunError):
        agentsteps.leave_out(notebook, {"patient": ["P99"]})
    assert agentsteps.left_out(store.load(notebook)) == []


@pytest.mark.parametrize("tool", ["composition", "distance"])
def test_a_call_that_leaves_out_and_analyzes_keeps_later_steps_without_them(hands, tool):  # noqa: F811
    notebook = hands.world.id
    try:
        said = _done(hands("scimap_analyze", tool=tool, params={}, skip_quality=True,
                                 only={c: {"not": v, "from_now_on": "section folded"} for c, v in GONE.items()}))
        assert "P02" not in patients_of(notebook, said["cell_id"])[0]
        later = _done(hands("scimap_analyze", tool="expression", params={}, skip_quality=True))
        assert "P02" not in patients_of(notebook, later["cell_id"])[0]
    finally:
        agentsteps.leave_out(notebook, {"patient": []})
