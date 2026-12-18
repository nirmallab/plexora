"""Check quality's other checks: Plexora's image QC and the size and
nuclear-stain cut-offs, folded into the one column of reasons
`sp.filterSpatialOutliers` writes (`tl.labelCells(where=)`).

The plan is tested without SCIMAP Pro; the run end to end only where the
installed release has `tl.labelCells(where=)`."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import export, gates, install, notebooks, results, tools

WORK = {"markers": ["CD3", "CD8", "DNA1", "DNA2"], "image_column": "imageid", "images": ["a", "b"],
        "columns": [{"name": "Area", "kind": "number"}, {"name": "Eccentricity", "kind": "number"}],
        "raw": True, "x_logged": False, "exists": True}
DOC = {"cells": [{"id": "q", "tool": "quality", "params": {}}], "context": {"projects": ["a", "b"]}}


@pytest.fixture(autouse=True)
def no_slide_check(monkeypatch):
    """These are the other checks; the slide effect check after them has its own tests (test_slide_effect)."""
    real = install.has_function
    monkeypatch.setattr(install, "has_function", lambda key: False if key == tools.SLIDE_CALL else real(key))


@pytest.fixture
def supported(monkeypatch):
    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: True if f == "quality_checks" else real(f))
    monkeypatch.setattr(gates, "qc_images", lambda document, work, skipped=None: ({"b": "b"}, "rev1"))


@pytest.fixture
def tails(monkeypatch):
    """A SCIMAP Pro whose pp.filterCells has no per-image bounds (`sampleBy`):
    the pooled percentile tails, as before WP17 (test_quality_per_image.py has
    the per-image MAD checks)."""
    real = install.has_param
    monkeypatch.setattr(install, "has_param",
                        lambda key, name: False if (key, name) == ("pp.filterCells", "sampleBy") else real(key, name))


def test_the_checks_run_before_and_fold_into_the_reasons_after(supported, tails):
    eff = tools.effective("quality", {"strict": "strict"}, WORK, DOC, "q")
    label = eff["label"]
    assert eff["key"] == "sp.filterSpatialOutliers"
    # Crowded is measured on a column of its own after the spatial metrics (the QC review counts every flag).
    assert [b["key"] for b in eff["before"]] == ["hl.syncFromViewer", "pp.filterCells", "pp.filterCells",
                                                 "sp.spatialQcMetrics", "sp.filterSpatialOutliers"]
    crowded = eff["before"][-1]
    assert crowded["kwargs"]["minNeighbors"] is None and crowded["kwargs"]["label"] == f"{label}_crowded"
    assert crowded["kwargs"]["nDeviations"] == 3.0 and crowded["kwargs"]["dropEdge"] is False
    sync, size, dna = eff["before"][:3]
    # Plexora's QC, for the one image that has it, from this server's own store.
    assert sync["kwargs"]["what"] == ["qc"] and sync["kwargs"]["subset"] == ["b"]
    assert sync["kwargs"]["qcLabel"] == f"{label}_image" and sync["kwargs"]["peer"] == "inprocess"
    # Strict flags 2% at each end of the area and the faintest 2% of the first DNA channel.
    assert size["kwargs"]["ranges"] == {"Area": {"minPercentile": 2.0, "maxPercentile": 98.0}}
    assert dna["kwargs"]["markers"] == {"DNA1": {"minPercentile": 2.0}}
    folds = [a["kwargs"] for a in eff["after"]]
    assert all(a["key"] == "tl.labelCells" and a["writes"] == [f"obs:{label}"] for a in eff["after"])
    # Image QC over any position reason, on the images QC came back for only;
    # size and stain only where nothing else named a reason.
    assert folds[0]["where"] == {f"{label}_image": False, "imageid": ["b"]}
    assert folds[1]["where"] == {f"{label}_size": "fail", label: "keep"}
    assert folds[2]["where"] == {f"{label}_dna": "fail", label: "keep"}
    assert [f["value"] for f in folds] == ["image QC", "size", "faint nucleus"]
    assert all(f["label"] == label and f["overwrite"] for f in folds)
    chips = tools.chips("quality", eff, WORK)
    assert "Image QC of 1 image" in chips and "Extreme 2% of size and DNA1" in chips


def test_a_chosen_stain_and_switched_off_checks(supported, tails):
    eff = tools.effective("quality", {"nuclear": "DNA2", "image_qc": False}, WORK, DOC, "q")
    assert [b["key"] for b in eff["before"]] == ["pp.filterCells", "pp.filterCells", "sp.spatialQcMetrics",
                                                 "sp.filterSpatialOutliers"]
    assert eff["before"][1]["kwargs"]["markers"] == {"DNA2": {"minPercentile": 1.0}}
    eff = tools.effective("quality", {"cells": False, "image_qc": False}, WORK, DOC, "q")
    assert [b["key"] for b in eff["before"]] == ["sp.spatialQcMetrics", "sp.filterSpatialOutliers"] \
        and "after" not in eff


def test_no_area_no_stain_and_counts_data_have_nothing_to_cut(supported, tails):
    bare = {**WORK, "markers": ["CD3", "CD8"], "columns": []}
    eff = tools.effective("quality", {"image_qc": False}, bare, DOC, "q")
    assert [b["key"] for b in eff["before"]] == ["sp.spatialQcMetrics", "sp.filterSpatialOutliers"]
    assert {k: v for k, v in eff["checks"].items() if k not in ("position", "pieces_skipped")} == \
        {"size": None, "dna": None, "tail": 1.0}
    # No cell positions: no tissue pieces either, said in the headline's plain words (pieces.py).
    assert "no cell positions" in eff["checks"]["pieces_skipped"]
    # Counts data has no stain to read.
    assert tools.nuclear_marker(None, {**WORK, "data_mode": "st-cell"}) is None
    assert tools.nuclear_choices({**WORK, "data_mode": "st-spot"}) == []
    # PR-6.2 (WP18a): only channels named like a nuclear stain are offered.
    assert tools.nuclear_choices(WORK) == ["DNA1", "DNA2"]
    assert tools.area_column({"columns": [{"name": "cell_area", "kind": "number"}]}) == "cell_area"


def test_an_older_scimap_pro_runs_the_spatial_check_alone_and_says_why(monkeypatch):
    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: False if f == "quality_checks" else real(f))
    eff = tools.effective("quality", {}, WORK, DOC, "q")
    assert [b["key"] for b in eff["before"]] == ["sp.spatialQcMetrics", "sp.filterSpatialOutliers"] \
        and "after" not in eff
    assert "newer SCIMAP Pro" in results._quality_checks_note(eff)


def test_a_check_column_is_a_flag_not_a_cell_label():
    work = {**WORK, "columns": [{"name": n, "kind": "category"} for n in
                                ("spatialOutlier", "spatialOutlier_image", "spatialOutlier_size",
                                 "spatialOutlier_qc_isEdge", "phenotype")]}
    doc = {"cells": [{"id": "q", "tool": "quality", "run": {"status": "done",
                                                           "effective": {"label": "spatialOutlier"}}}]}
    roles = tools.column_roles(doc, work)
    assert roles["phenotype"] == "labels"
    assert {roles[n] for n in ("spatialOutlier", "spatialOutlier_image", "spatialOutlier_size",
                               "spatialOutlier_qc_isEdge")} == {"flags"}


def test_a_changed_image_qc_makes_a_rerun_a_new_run(supported, monkeypatch):
    monkeypatch.setattr(notebooks, "_prepare_run", lambda document: {"run_id": "p"})
    first = notebooks._identity(DOC, tools.effective("quality", {}, WORK, DOC, "q"))
    monkeypatch.setattr(gates, "qc_images", lambda document, work, skipped=None: ({"b": "b"}, "rev2"))
    assert notebooks._identity(DOC, tools.effective("quality", {}, WORK, DOC, "q")) != first


def test_qc_images_reads_the_active_result_of_each_images_project(monkeypatch):
    from plexora.plugins.qc.server import results as qc_results

    stored = {"a": {"active_result_id": None}, "b": {"active_result_id": "r1", "results": {"r1": {"x": 1}}}}
    monkeypatch.setattr(qc_results, "load", lambda project: stored[project])
    found, revision = gates.qc_images(DOC, WORK)
    assert found == {"b": "b"} and revision
    stored["b"]["results"]["r1"]["x"] = 2
    assert gates.qc_images(DOC, WORK)[1] != revision
    stored["b"]["active_result_id"] = None
    assert gates.qc_images(DOC, WORK) == ({}, None)


def test_the_export_reads_qc_from_a_running_plexora_and_writes_the_folds(supported):
    eff = tools.effective("quality", {}, WORK, DOC, "q")
    text = "\n".join(export._call_lines({"tool": "quality"}, {"effective": eff}, WORK))
    assert "sm.hl.syncFromViewer(adata, what=['qc']" in text and "peer" not in text
    assert text.index("sm.sp.filterSpatialOutliers") < text.index("sm.tl.labelCells")


def test_the_summary_names_the_checks_and_says_size_is_by_definition():
    eff = {"checks": {"image": ["b"], "size": "Area", "dna": "DNA1", "tail": 1.0}}
    note = results._quality_checks_note(eff)
    assert "image QC for 1 image" in note and "extreme 1% of size and DNA1 stain" in note
    assert "by definition" in note
    none = results._quality_checks_note({"checks": {"image": [], "size": None, "dna": None, "tail": 1.0}})
    assert "no image QC in Plexora yet" in none and "no area column or nuclear stain" in none
    assert results._reason_word("faint nucleus") == "Faint nucleus"
    assert results._reason_word("image QC") == "Image QC"


# -- end to end, on a release with tl.labelCells(where=) ----------------------


@pytest.mark.skipif(not (pytest.importorskip("scimappro") and
                         "where" in __import__("inspect").signature(
                             __import__("scimappro").tl.labelCells).parameters),
                    reason="the installed SCIMAP Pro has no tl.labelCells(where=)")
def test_the_folds_land_in_the_reasons_column(tmp_path, tails):
    import anndata
    import scimappro as sm

    rng = np.random.default_rng(1)
    n = 400
    obs = pd.DataFrame({"imageid": pd.Categorical(["a"] * 200 + ["b"] * 200),
                        "X_centroid": rng.uniform(0, 600, n), "Y_centroid": rng.uniform(0, 600, n),
                        "Area": rng.gamma(9.0, 20.0, n)}, index=[str(i) for i in range(n)])
    viewer = np.ones(n, dtype=bool)
    viewer[[210, 211, 5]] = False          # 5 is in image a, which QC did not come back for
    obs[tools.setting_name("quality", {}) + "_image"] = viewer  # quality_r30_image
    X = rng.gamma(2.0, 30.0, (n, 3)).astype("float32")
    adata = anndata.AnnData(X, obs=obs, var=pd.DataFrame(index=["CD3", "DNA1", "DNA2"]))
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    work = {**WORK, "markers": ["CD3", "DNA1", "DNA2"], "images": ["a", "b"]}
    real = install.supports
    try:
        install.supports = lambda f: True if f == "quality_checks" else real(f)
        gates_qc = gates.qc_images
        gates.qc_images = lambda document, w, skipped=None: ({"b": "b"}, "rev")
        eff = tools.effective("quality", {}, work, DOC, "q")
    finally:
        install.supports = real
        gates.qc_images = gates_qc
    data = sm.io.init(str(path), streamData=False) if hasattr(sm.io, "init") else anndata.read_h5ad(path)
    for step in eff["before"]:
        if step["key"] == "hl.syncFromViewer":
            continue                       # the column is in the file already
        data = getattr(getattr(sm, step["key"].split(".")[0]), step["key"].split(".")[1])(
            data, **step["kwargs"], verbose=False) or data
    data = sm.sp.filterSpatialOutliers(data, **eff["kwargs"], verbose=False) or data
    for step in eff["after"]:
        data = sm.tl.labelCells(data, **step["kwargs"], verbose=False) or data
    reasons = data.obs[eff["label"]].astype(str)
    assert reasons.iloc[210] == "image QC" and reasons.iloc[211] == "image QC"
    assert reasons.iloc[5] != "image QC"
    assert (reasons == "size").sum() > 0 and (reasons == "faint nucleus").sum() > 0
    # Every cell has one reason or keep.
    assert set(reasons) <= {"keep", "isolated", "crowded", "overlapping", "edge", "image QC", "size",
                            "faint nucleus"}
    json.dumps(eff)                        # what is stored with the run


def test_each_planned_call_names_the_check_it_serves(supported, tails):
    """The cell's checklist follows the run: each call Check quality plans names its review check, and the plan's
    checks are listed in the review's order."""
    eff = tools.effective("quality", {"strict": "strict"}, WORK, DOC, "q")
    assert [b.get("check") for b in eff["before"]] == ["image_qc", "size", "dna", "position", "position"]
    assert eff["check"] == "position"
    assert all("check" not in a for a in eff["after"])
    assert [c["key"] for c in tools.quality_steps(eff)] == ["image_qc", "size", "dna", "position"]
    assert tools.quality_run_order(eff) == ["image_qc", "size", "dna", "position"]
    assert all(c["title"] and c["text"] for c in tools.quality_steps(eff))
    eff = tools.effective("quality", {"cells": False, "image_qc": False}, WORK, DOC, "q")
    assert [c["key"] for c in tools.quality_steps(eff)] == ["position"]


def test_a_finding_belongs_to_one_check_and_an_unknown_one_is_its_own_step():
    from plexora.plugins.scimap.server import qcfindings

    assert qcfindings.check_of("small") == qcfindings.check_of("large") == "size"
    assert qcfindings.check_of("image_qc:blur") == "image_qc"
    assert qcfindings.check_of("someday") is None
    steps = qcfindings.checks([{"id": "isolated"}, {"id": "small"}, {"id": "someday", "title": "Someday"},
                               {"id": "large"}])
    assert [(s["key"], s["findings"]) for s in steps] == [("size", ["small", "large"]), ("position", ["isolated"]),
                                                          ("someday", ["someday"])]


def test_the_progress_snapshot_says_which_check_runs():
    from plexora.plugins.scimap.server import runner

    job = runner.Job("run", lambda: None)
    assert job.quality_check is None
    job.quality_check = "dna"
    assert runner.progress_of(job, [])["check"] == "dna"


def test_the_idle_step_lists_its_checks_from_the_plan_and_refuses_another_step(supported, tails, monkeypatch):
    from plexora.plugins.scimap.server import store
    from plexora.plugins.scimap.server.adapter import RunError

    doc = {**DOC, "id": "nb_p", "cells": [*DOC["cells"], {"id": "c", "tool": "cluster", "params": {}}]}
    monkeypatch.setattr(store, "load", lambda notebook_id: doc)
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell_id: {**WORK, "mtime": 1.0})
    notebooks._QUALITY_PLANS.clear()
    plan = notebooks.quality_plan("nb_p", "q")
    assert [c["key"] for c in plan["checks"]] == ["image_qc", "size", "dna", "position"]
    assert plan["order"] == ["image_qc", "size", "dna", "position"] and plan["slide"] is False
    assert notebooks.quality_plan("nb_p", "q") is plan, "kept per settings and working file"
    with pytest.raises(RunError):
        notebooks.quality_plan("nb_p", "c")
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell_id: {**WORK, "exists": False})
    assert notebooks.quality_plan("nb_p", "q") == {"checks": [], "order": [], "slide": False}
