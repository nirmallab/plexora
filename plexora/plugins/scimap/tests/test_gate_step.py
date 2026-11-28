"""Gate cells: the save is Scimap Pro's calls, and only unsaved changes live
in the step.

Unit tests over the plan (what Save calls, with what), the drafts a save
clears, and the values the step refuses to save from. The calls themselves
run against the viewer in test_scimap_flow's notebooks when the installed
Scimap Pro has hl.syncToViewer.
"""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import adapter, gatestep, notebooks

WORK = {"markers": ["CD3", "CD8A", "CD20"], "layers": ["raw", "X"], "images": ["imgA", "imgB"],
        "image_column": "imageid", "x_logged": True}
DOCUMENT = {"context": {"kind": "dataset", "projects": ["imgA", "imgB"]}}


@pytest.fixture(autouse=True)
def _images(monkeypatch):
    monkeypatch.setattr(gatestep, "_images", lambda document, work: [
        {"name": "imgA", "project": "imgA"}, {"name": "imgB", "project": "imgB"}])


def test_save_writes_the_drafts_then_reads_them_back_then_counts():
    p = {"layer": "raw", "log": True, "marker": "CD3", "markerB": "CD8A",
         "drafts": {"CD3": {"imgA": {"value": 6.4, "base": 6.1}, "imgB": {"value": 6.4, "base": None}},
                    "CD8A": {"imgA": {"value": 5.1, "base": 5.35}}},
         "revisions": {"imgA": "r1", "imgB": "r2", "elsewhere": "x"}}
    made = gatestep.plan(DOCUMENT, WORK, p, "imageid")

    keys = [step["key"] for step in made["before"]]
    assert keys == ["hl.syncToViewer", "hl.syncFromViewer"] * 2, "per project: write, then read back"
    write = made["before"][0]
    assert write["receipts"] is True
    kw = write["kwargs"]
    assert kw["layer"] == "raw" and kw["log"] is True and kw["peer"] == "inprocess"
    assert kw["project"] == "imgA" and kw["subset"] == ["imgA"]
    assert kw["expectedRevision"] == {"imgA": "r1", "imgB": "r2"}
    table = adapter.as_frame(kw["gates"])
    assert list(table.index) == ["CD3", "CD8A"] and list(table.columns) == ["imgA", "imgB"]
    assert table.loc["CD3", "imgB"] == 6.4 and table.loc["CD8A", "imgA"] == 5.1
    assert table.isna().loc["CD8A", "imgB"], "a marker not moved on an image is left alone there"

    # Save and view leaves for the viewer after the last write, not the summary.
    assert [bool(step.get("viewer_done")) for step in made["before"]] == [False, False, True, False]

    back = made["before"][1]["kwargs"]
    assert back["layer"] == "raw" and back["log"] is True and back["what"] == ["gates"]

    assert made["key"] == "tl.gateSummary"
    assert "gates" not in made["kwargs"], "uns['gates'], as hl.syncFromViewer just left it"
    assert made["kwargs"]["pairs"] == [["CD3", "CD8A"]] and made["kwargs"]["strict"] is True
    assert made["kwargs"]["markers"] == ["CD3", "CD8A"]


def test_save_can_write_only_the_marker_being_gated():
    p = {"layer": "raw", "log": True, "marker": "CD3", "markerB": "CD8A", "only": ["CD3"],
         "drafts": {"CD3": {"imgA": {"value": 6.4}}, "CD8A": {"imgA": {"value": 5.1}}}}
    made = gatestep.plan(DOCUMENT, WORK, p, "imageid")
    table = adapter.as_frame(made["before"][0]["kwargs"]["gates"])
    assert list(table.index) == ["CD3"] and made["kwargs"]["markers"] == ["CD3"]
    with pytest.raises(ValueError, match="nothing to save"):
        gatestep.plan(DOCUMENT, WORK, {**p, "only": ["CD20"]}, "imageid")


def test_X_is_passed_as_the_matrix_itself():
    made = gatestep.plan(DOCUMENT, WORK, {"layer": "X", "log": False,
                                          "drafts": {"CD3": {"imgA": {"value": 2.0}}}}, "imageid")
    assert made["before"][0]["kwargs"]["layer"] is None
    assert "layer" in made["kwargs"] and made["kwargs"]["layer"] is None


def test_nothing_to_save_and_unsavable_values_are_refused():
    with pytest.raises(ValueError, match="nothing to save"):
        gatestep.plan(DOCUMENT, WORK, {"drafts": {}}, "imageid")
    with pytest.raises(ValueError, match="nothing to save"):
        gatestep.plan(DOCUMENT, WORK, {"drafts": {"NOPE": {"imgA": {"value": 1}}}}, "imageid")
    work = {**WORK, "layers": ["raw", "X", "gated"]}
    with pytest.raises(ValueError, match="cannot be turned back"):
        gatestep.plan(DOCUMENT, work, {"layer": "gated", "drafts": {"CD3": {"imgA": {"value": 0.5}}}}, "imageid")


def test_a_save_clears_only_the_gates_the_viewer_took():
    cell = {"tool": "gate", "params": {"marker": "CD3", "drafts": {
        "CD3": {"imgA": {"value": 6.4}, "imgB": {"value": 6.4}},
        "FOXP3": {"imgA": {"value": 3.0}}}}}
    run = {"receipts": [
        {"marker": "CD3", "image": "imgA", "status": "written"},
        {"marker": "CD3", "image": "imgB", "status": "unchanged"},
        {"marker": "FOXP3", "image": "imgA", "status": "locked", "reason": "locked in the viewer"}]}
    notebooks._drop_saved_drafts(cell, run)
    assert cell["params"]["drafts"] == {"FOXP3": {"imgA": {"value": 3.0}}}
    assert cell["params"]["marker"] == "CD3"


def test_defaults_are_the_viewers_values():
    assert gatestep.defaults(WORK) == ("raw", True)
    assert gatestep.defaults({"layers": ["X"], "x_logged": True}) == ("X", False)
    assert gatestep.defaults({"layers": ["X"], "x_logged": False}) == ("X", True)
    assert gatestep.scale_label("raw", True) == "log(raw + 1)"


def test_a_returned_table_is_kept_as_rows():
    import numpy as np
    import pandas as pd

    rows = adapter._returned_table(pd.DataFrame({"marker": ["CD3"], "thresholdViewer": [np.nan], "n": [np.int64(3)]}))
    assert rows == [{"marker": "CD3", "thresholdViewer": None, "n": 3}]
    assert adapter._returned_table(None) is None
