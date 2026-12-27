"""Data objects: the prepared data and each subset a Subset step makes, which
steps can be switched onto, Save data keeps, and a reopened notebook finds.

No SCIMAP Pro run here: the plan, the bookkeeping and the export."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import export, notebooks, subsetstep, tools
from plexora.plugins.scimap.server.adapter import RunError

WORK = {"exists": True, "path": "/tmp/work.h5ad", "n_cells": 1000, "images": ["a"], "image_column": "imageid",
        "columns": [{"name": "ROI", "kind": "category", "n": 3}, {"name": "phenotype", "kind": "category", "n": 5},
                    {"name": "area", "kind": "number"}]}


def document(**extra):
    return {"id": "nb_x", "working": {"path": "/tmp/work.h5ad", "file": "work.h5ad"},
            "cells": [{"id": "p", "tool": "prepare", "params": {}}], **extra}


def test_an_older_notebook_has_one_data_object():
    found = notebooks.data_list(document())
    assert [d["id"] for d in found] == ["main"] and found[0]["name"] == "All cells"
    assert notebooks.data_id_of(document(), "p") == "main"


def test_conditions_are_checked_and_said_in_words():
    where = subsetstep.clean_where({"ROI": ["Tumor"], "area": {"min": "10", "max": 50}, "phenotype": {"not": ["Unknown"]}},
                                   WORK)
    assert where == {"ROI": ["Tumor"], "area": {"min": 10.0, "max": 50.0}, "phenotype": {"not": ["Unknown"]}}
    assert subsetstep.describe(where) == ["ROI: Tumor", "area 10 to 50", "phenotype not Unknown"]
    with pytest.raises(ValueError, match="no column"):
        subsetstep.clean_where({"nope": ["x"]}, WORK)


def test_the_subset_step_is_tl_subset_into_the_notebooks_folder(monkeypatch, tmp_path):
    from plexora.plugins.scimap.server import install, store

    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path)
    # Unsaved subsets go to Plexora's cache, never the results folder (owner, 2026-12-05).
    monkeypatch.setattr(store, "cache_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(install, "supports", lambda feature: True)
    made = tools.effective("subset", {"where": {"ROI": ["Tumor"]}, "name": "Tumour cells"}, WORK, document(), "c9")
    assert made["key"] == "tl.subset" and made["derives"] is True
    assert made["kwargs"]["where"] == {"ROI": ["Tumor"]} and made["kwargs"]["label"] == "tumour_cells"
    assert made["kwargs"]["outputDir"] == str(tmp_path / "data" / "tumour_cells-c9.h5ad")
    assert made["inputs"] == {"where:ROI": "ROI"}, "rewriting ROI outdates the subset"
    assert made["data"]["id"] == "d_c9"
    with pytest.raises(ValueError, match="Add a condition"):
        tools.effective("subset", {"where": {}}, WORK, document(), "c9")


def run_subset(doc, path="/tmp/sub.h5ad", status="done"):
    cell = {"id": "s", "tool": "subset", "params": {}}
    doc["cells"].append(cell)
    run = {"status": status, "finished_at": 1.0, "effective": {"data": {
        "id": "d_s", "name": "Tumour", "path": path, "where": {"ROI": ["Tumor"]}, "source": "main"}}}
    return cell, run


def test_a_subset_becomes_data_and_new_steps_start_on_it(monkeypatch):
    monkeypatch.setattr(notebooks.working, "describe", lambda path, **kw: {"exists": True, "n_cells": 400})
    doc = document()
    cell, run = run_subset(doc)
    notebooks._register_subset(doc, cell, run, {})
    assert [d["id"] for d in notebooks.data_list(doc)] == ["main", "d_s"]
    assert doc["data"][0]["n_cells"] == 400 and doc["data"][0]["saved"] is False
    op = {"op": "add_cell", "tool": "cluster"}
    notebooks._apply(doc, op)
    added = next(c for c in doc["cells"] if c["id"] == op["_created"])
    assert added["data_id"] == "d_s"
    # ROIs too: labelled on every cell, the subset would lack the column a later step splits by.
    op = {"op": "add_cell", "tool": "regions"}
    notebooks._apply(doc, op)
    assert next(c for c in doc["cells"] if c["id"] == op["_created"])["data_id"] == "d_s"


def test_switching_data_outdates_the_result_and_never_onto_itself(monkeypatch):
    monkeypatch.setattr(notebooks.working, "describe", lambda path, **kw: {"exists": True, "n_cells": 400})
    doc = document()
    cell, run = run_subset(doc)
    notebooks._register_subset(doc, cell, run, {})
    doc["cells"].append({"id": "k", "tool": "cluster", "params": {}, "run": {"status": "done"}})
    notebooks._apply(doc, {"op": "set_data", "id": "k", "data_id": "d_s"})
    k = doc["cells"][-1]
    assert k["data_id"] == "d_s" and "Tumour" in k["stale"]["reason"]
    with pytest.raises(RunError, match="from itself"):
        notebooks._apply(doc, {"op": "set_data", "id": "s", "data_id": "d_s"})
    with pytest.raises(RunError, match="no longer"):
        notebooks._apply(doc, {"op": "set_data", "id": "k", "data_id": "d_gone"})


def test_a_rebuilt_subset_outdates_the_steps_on_it(monkeypatch):
    monkeypatch.setattr(notebooks.working, "describe", lambda path, **kw: {"exists": True, "n_cells": 400})
    doc = document()
    cell, run = run_subset(doc)
    notebooks._register_subset(doc, cell, run, {})
    doc["cells"].append({"id": "k", "tool": "cluster", "data_id": "d_s", "run": {"status": "done"}})
    notebooks._register_subset(doc, cell, run, {"status": "done"})
    assert "rebuilt" in doc["cells"][-1]["stale"]["reason"]


def test_a_step_whose_data_is_gone_asks_for_it(monkeypatch):
    doc = document()
    doc["cells"].append({"id": "k", "tool": "cluster", "data_id": "d_gone", "params": {}})
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: {"exists": False})
    with pytest.raises(RunError, match="removed from the notebook"):
        notebooks._effective_now(doc, "k", "cluster")


def test_the_export_gives_each_data_object_a_variable(monkeypatch):
    monkeypatch.setattr(notebooks.working, "describe", lambda path, **kw: {"exists": True, "n_cells": 400})
    doc = document()
    cell, run = run_subset(doc)
    notebooks._register_subset(doc, cell, run, {})
    names = export._variables(doc)
    assert names == {"main": "adata", "d_s": "adata_tumour"}
    line = subsetstep.script_line({"kwargs": {"where": {"ROI": ["Tumor"]}, "label": "tumour"}}, "adata", "adata_tumour")
    assert line == 'adata_tumour = sm.tl.subset(adata, where={"ROI": ["Tumor"]}, label=\'tumour\')'


def test_check_quality_leaves_the_flagged_cells_to_its_review():
    doc = document()
    quality = {"id": "q", "tool": "quality",
               "run": {"status": "done", "run_id": "r1", "effective": {"label": "spatialOutlier"}}}
    doc["cells"].append(quality)
    assert notebooks._followups(quality, doc) == []
    assert notebooks.review_status(doc, quality)["state"] == "open"
    doc["cells"].append({"id": "s", "tool": "subset", "params": {"where": {"spatialOutlier": ["keep"]}}})
    assert notebooks._leave_out_step(doc, "spatialOutlier", "q")["id"] == "s", "an older leave-out is found"


def test_missing_files_are_found_nearby_or_listed(monkeypatch, tmp_path):
    from plexora.plugins.scimap.server import store

    nearby = tmp_path / "results"
    nearby.mkdir()
    (nearby / "moved.h5ad").write_bytes(b"x")
    doc = document(results_dir=str(nearby), data=[
        {"id": "d_1", "name": "Moved", "kind": "subset", "path": "/gone/moved.h5ad", "cell_id": "s1"},
        {"id": "d_2", "name": "Lost", "kind": "subset", "path": "/gone/lost.h5ad", "cell_id": "s2", "saved": True},
        {"id": "d_3", "name": "Unsaved", "kind": "subset", "path": "/gone/unsaved.h5ad", "cell_id": "s3"}])
    doc["working"]["path"] = str(tmp_path / "work.h5ad")
    (tmp_path / "work.h5ad").write_bytes(b"x")
    saved = {}
    monkeypatch.setattr(store, "load", lambda notebook_id: doc)
    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path / "nb")
    monkeypatch.setattr(store, "cache_dir", lambda notebook_id: tmp_path / "cache")
    monkeypatch.setattr(store, "mutate", lambda notebook_id, change, *a: (change(doc), saved.update(doc=doc)))
    remade = []
    monkeypatch.setattr(notebooks, "remake_data", lambda notebook_id, obj: remade.append(obj["id"]))
    missing = notebooks.check_data("nb_x")
    # A saved subset's lost file is asked about; an unsaved one is made again from its step.
    assert [m["id"] for m in missing] == ["d_2"] and missing[0]["rebuild"] is True
    assert remade == ["d_3"]
    assert doc["data"][0]["path"] == str(nearby / "moved.h5ad")
