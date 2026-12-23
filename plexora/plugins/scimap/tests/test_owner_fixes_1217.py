"""The owner's list of 2026-12-17, each fix held in place:

- SCIMAP Pro's licence: a page opened unlicensed is the page (its Add license card), never a 402 body; the
  licence can be read again and removed from Settings.
- Sample groups typed before Prepare reach the prepared data, and a column taken out of the sheet is
  taken out of the file.
- DNA left out on Preprocess is not offered among the markers.
- Gating chosen in the guided analysis with gates already set goes on to Cell types.
- A subset used for analysis is the data in use at once, made or not; steps not run yet go with it.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import licence, notebooks, runner, samples, workflow

STATIC = Path(__file__).resolve().parents[1] / "static"


def _node(script, *files):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *[str(STATIC / f) for f in files]], capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


# -- licence -----------------------------------------------------------------------------------------


@pytest.mark.scimappro_gate
def test_warming_unlicensed_queues_nothing_and_raises_nothing(monkeypatch):
    """The notebook page warms SCIMAP Pro as it opens: unlicensed, that raised license_required and the
    page came back as a JSON 402 instead of its Add license card."""
    monkeypatch.setattr(runner, "_warm_queued", [False])
    submitted = []
    monkeypatch.setattr(runner, "submit", lambda job: submitted.append(job))
    assert licence.gate_open() is False
    runner.warm()
    assert submitted == [] and runner._warm_queued[0] is False


@pytest.mark.scimappro_gate
def test_settings_checks_and_removes_the_licence(monkeypatch):
    licence.forget()
    try:
        from biocognia.testing import Issuer

        lic = licence._licensing()
        if lic is None:
            pytest.skip("SCIMAP Pro is not installed in this environment")
        issuer = Issuer(monkeypatch, lic.product)
        issuer.install(lic)
        assert licence.check()["licensed"] is True
        assert licence.remove()["licensed"] is False
        assert licence.state()["licensed"] is False
    finally:
        licence.forget()


# -- sample metadata ---------------------------------------------------------------------------------


def test_rows_typed_under_a_project_name_move_to_its_image():
    table = {"columns": ["group"], "rows": {"sample1 2": {"group": "ctrl"}, "sample2": {"group": "treated"}}}
    moved = samples.rekey(table, {"sample1 2": "sample1"})
    assert moved["rows"] == {"sample1": {"group": "ctrl"}, "sample2": {"group": "treated"}}
    # An image with values of its own keeps them.
    kept = samples.rekey({"columns": ["group"], "rows": {"a": {"group": "x"}, "b": {"group": "y"}}}, {"a": "b"})
    assert kept["rows"] == {"a": {"group": "x"}, "b": {"group": "y"}}


def test_image_aliases_name_only_the_projects_whose_image_differs(monkeypatch):
    from plexora.plugins.scimap.server import context, working

    monkeypatch.setattr(context, "table_of", lambda name: {"name": name, "has_table": name != "no table"})
    monkeypatch.setattr(working, "image_names", lambda infos: {i["name"]: i["name"].split(" ")[0] for i in infos})
    assert samples.image_aliases(["sample1 2", "sample2", "no table"]) == {"sample1": "sample1"} or \
        samples.image_aliases(["sample1 2", "sample2", "no table"]) == {"sample1 2": "sample1"}


def test_a_column_taken_out_of_the_sheet_is_taken_out_of_the_file(monkeypatch):
    dropped = []
    monkeypatch.setattr(samples, "_drop_columns", lambda path, columns: dropped.append((path, list(columns))))
    samples.write_into("C:/data/x.h5ad", {"columns": [], "rows": {}}, previous=["group", "imageid"])
    assert dropped == [("C:/data/x.h5ad", ["group"])]


# -- markers -----------------------------------------------------------------------------------------

_MARKERS = r"""
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapKit: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const counts = window.ScimapSetup.Setup.prototype.markerCounts;
const data = { markers: { common: ["DNA1", "CD3", "DNA2", "CD8"], channels: ["DNA1", "DNA2"] } };
const of = (params) => counts.call({ data, prepare: { params } });
const left = of({}), kept = of({ drop_dna: false });
process.stdout.write(JSON.stringify({ offered: left.offered, picked: left.picked, kept: kept.offered }));
"""


def test_dna_left_out_is_not_offered_among_the_markers():
    got = _node(_MARKERS, "scimapSetup.js")
    assert got == {"offered": ["CD3", "CD8"], "picked": ["CD3", "CD8"], "kept": ["DNA1", "CD3", "DNA2", "CD8"]}


# -- guided gating -----------------------------------------------------------------------------------


@pytest.mark.parametrize("option", ["viewer", "gating"])
def test_gating_chosen_with_gates_set_is_done(monkeypatch, option):
    from plexora.plugins.scimap.server import gates

    monkeypatch.setattr(gates, "any_set", lambda document: True)
    document = {"workflow": {"mode": "guided", "guide": "g", "status": "active"}}
    workflow.apply(document, {"op": "choose", "stage": "gate", "option": option}, bits={"images_missing": []})
    assert document["workflow"]["choices"] == {"gate": option}
    assert "gate" in document["workflow"]["done"]


def test_gating_chosen_without_gates_is_not_done(monkeypatch):
    from plexora.plugins.scimap.server import gates

    monkeypatch.setattr(gates, "any_set", lambda document: False)
    document = {"workflow": {"mode": "guided", "guide": "g", "status": "active"}}
    workflow.apply(document, {"op": "choose", "stage": "gate", "option": "gating"}, bits={"images_missing": []})
    assert "gate" not in (document["workflow"].get("done") or [])


# -- subsets in use ----------------------------------------------------------------------------------


def _doc(**extra):
    return {"cells": [{"id": "c1", "tool": "subset", "params": {"name": "Tumour"}, "run": None},
                      {"id": "c2", "tool": "subset", "params": {"name": "Stroma"}, "run": None},
                      {"id": "u1", "tool": "umap", "params": {}, "run": None}],
            "data": [{"id": "main", "name": "All cells"}], "data_current": "main", **extra}


def _made(document, cell_id):
    cell = next(c for c in document["cells"] if c["id"] == cell_id)
    run = {"status": "done", "effective": {"data": {"id": f"d_{cell_id}", "name": cell["params"]["name"], "path": None}}}
    cell["run"] = run
    notebooks._register_subset(document, cell, run, {})


def test_a_subset_chosen_before_it_is_made_is_shown_in_use():
    document = _doc(data_pending="d_c1")
    assert notebooks.pending_data(document) == {"id": "d_c1", "name": "Tumour", "cell_id": "c1"}
    _made(document, "c1")
    assert document["data_current"] == "d_c1" and "data_pending" not in document
    assert notebooks.pending_data(document) is None


def test_the_last_subset_chosen_wins_whichever_is_made_first():
    document = _doc(data_pending="d_c2")
    _made(document, "c1")          # chosen earlier, made after the person chose another
    assert document["data_current"] == "main" and document["data_pending"] == "d_c2"
    _made(document, "c2")
    assert document["data_current"] == "d_c2" and "data_pending" not in document


def test_a_failed_build_is_no_longer_shown_in_use():
    document = _doc(data_pending="d_c1")
    document["cells"][0]["run"] = {"status": "failed"}
    assert notebooks.pending_data(document) is None


def test_a_step_added_while_the_subset_is_made_waits_for_it():
    document = _doc(data_pending="d_c1")
    new = {"id": "n1", "tool": "umap", "params": {}, "run": None}
    notebooks._wait_for_pending(document, new, {"op": "add_cell"})
    assert document["cells"][0]["switch_after"] == ["n1"]
    # A step the page put on named data does not.
    other = {"id": "n2", "tool": "umap", "params": {}, "run": None}
    notebooks._wait_for_pending(document, other, {"op": "add_cell", "data_id": "main"})
    assert document["cells"][0]["switch_after"] == ["n1"]


def test_only_steps_not_run_follow_the_data_in_use():
    assert notebooks._follows_data({"id": "u", "tool": "umap", "run": None}, {"main"})
    assert not notebooks._follows_data({"id": "u", "tool": "umap", "run": {"status": "done"}}, {"main"})
    assert not notebooks._follows_data({"id": "u", "tool": "umap", "run": None, "job_id": "j"}, {"main"})
    assert not notebooks._follows_data({"id": "p", "tool": "prepare", "run": None}, {"main"})
    assert not notebooks._follows_data({"id": "u", "tool": "umap", "run": None, "data_id": "d_x"}, {"main"})


_TOPBAR = r"""
global.window = { ScimapDom: {}, ScimapApi: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const W = window.ScimapWorkspace.Workspace.prototype;
const pending = { id: "d_c1", name: "Tumour", cell_id: "c1" };
const subset = { id: "c1", tool: "subset", run: { status: "running" }, data_id: "main" };
const umap = { id: "u1", tool: "umap", data_id: "main" };
const ws = (selected) => ({ view: { data: [{ id: "main", name: "All cells", kind: "main" }], notebook: { data_pending: pending, data_current: "main",
    cells: [subset, umap] } }, selectedId: selected, dataCurrent: "d_c1", dataById: W.dataById, selectedStepForData: W.selectedStepForData,
    madeByStep: W.madeByStep });
const name = (x) => { const e = W.dataEntry.call(x); return e && [e.name, Boolean(e.building)]; };
process.stdout.write(JSON.stringify({ none: name(ws(null)), subsetStep: name(ws("c1")), other: name(ws("u1")) }));
"""


def test_the_top_bar_names_the_subset_in_use_while_it_is_made():
    got = _node(_TOPBAR, "scimapWorkspace.js")
    assert got == {"none": ["Tumour", True], "subsetStep": ["Tumour", True], "other": ["All cells", False]}
