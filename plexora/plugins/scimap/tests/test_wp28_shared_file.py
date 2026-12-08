"""WP28: the shared working file and new notebooks.

QA-R5-04 (a reuse write names its notebook; Keep both never runs plainly),
QA-R5-15 (a section a call only read keeps its writer), UX-R5-11 ("Use the
same data" opens with Prepare done; a refusal in the setup sheet), UX-R5-09
(one row per notebook, unique names), BEGINNER-R5-14 / POWER-USER-R5-09
(the Output card names the notebook's own file).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from plexora.plugins.scimap.server import commit, lineage, notebooks, sharing, store

pytest.importorskip("scimappro")

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, _wait, client  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_two_phase_commit import API, _cells, _idle, _scramble  # noqa: E402
from plexora.plugins.scimap.tests.test_working_files import _codes, _first, _refused, _second  # noqa: E402


def _set(client, nb, cell, params):
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": cell, "params": params}]}))


# -- QA-R5-04: a reuse write is the notebook's own write --------------------------------


def test_qa_r5_04_after_a_reuse_write_in_A_another_notebooks_run_is_asked(client):
    nb_a, _clus, _comp = _first(client)
    nb_b, _view = _second(client, "same")
    # B writes "shared" first; A takes the name over (asked), then reruns it
    # with k=3 and back with k=4: A's v1 is reused, a write by A.
    clus_b = _add(client, nb_b, "cluster", {"method": "kmeans", "k": 5, "label": "shared"})
    _run(client, nb_b, clus_b)
    clus_a = _add(client, nb_a, "cluster", {"method": "kmeans", "k": 4, "label": "shared"})
    clash = _refused(client.post(f"{API}/{nb_a}/cells/{clus_a}/run", json={}))["detail"]["clash"]
    assert clash["kind"] == "notebook" and clash["source"] == "B"
    _run(client, nb_a, clus_a, on_clash="overwrite")
    _set(client, nb_a, clus_a, {"k": 3})
    _run(client, nb_a, clus_a)
    _set(client, nb_a, clus_a, {"k": 4})
    _, step = _run(client, nb_a, clus_a)
    assert step["run"]["cache"]["kind"] == "reused"
    # The reuse wrote "shared" under A's current run, so the file names A.
    path = store.load(nb_a)["working"]["path"]
    record = (lineage.workspace_sections(sharing.workspace_id(path)) or {})["obs:shared"]
    current = next(c for c in store.load(nb_a)["cells"] if c["id"] == clus_a)["run"]["run_id"]
    assert record["execution_id"] == commit.execution_id(current)
    assert sharing.writer_notebook(record, store.load(nb_b), path) == "Analysis"
    # B's Run, with no answer, is asked first and writes nothing.
    _idle()
    before = _codes(path, "shared")
    body = _refused(client.post(f"{API}/{nb_b}/cells/{clus_b}/run", json={}))
    assert body["detail"]["reason"] == "clash"
    assert body["detail"]["clash"]["kind"] == "notebook" and body["detail"]["clash"]["source"] == "Analysis"
    assert (_codes(path, "shared") == before).all()


def test_qa_r5_04_a_reuse_by_an_older_run_id_is_still_attributed_to_its_notebook():
    """A section a reuse wrote before WP28 names the version's own run, which
    the step now holds as `result_of`: still that notebook's write."""
    mine = {"id": "nb_mine", "cells": [{"id": "c_1", "tool": "cluster",
                                        "run": {"run_id": "run_new", "result_of": "run_old", "version": 3}}]}
    record = {"execution_id": commit.execution_id("run_old")}
    assert sharing.writer_notebook(record, mine) is None
    assert notebooks._writer_step(mine, record)["id"] == "c_1"  # noqa: SLF001
    assert lineage.describe_writer(record, mine) == "Clustering v3"


def test_qa_r5_04_keep_both_on_a_needs_fixing_step_adds_the_sibling(client):
    nb, clus, comp = _first(client)
    path = store.load(nb)["working"]["path"]
    _idle()
    _scramble(path)  # a program outside Plexora rewrote groups: the step Needs fixing
    _ok(client.get(f"{API}/{nb}?check=1"))
    assert _cells(client, nb)[clus]["derived"]["state"] == "needs_fixing"
    before = _codes(path, "groups")
    answer = _ok(client.post(f"{API}/{nb}/cells/{clus}/run", json={"on_clash": "keep_both"}))
    sibling = answer.get("cell_id")
    assert sibling and sibling != clus, answer
    assert answer["kept_both"].startswith("groups_")
    _wait(client, nb, sibling)
    cells = _cells(client, nb)
    assert cells[sibling]["state"] == "done" and cells[sibling]["kept_both"]["name"] == "groups"
    # The step and its column are as they were: no plain run under the name.
    assert (_codes(path, "groups") == before).all()
    assert len([v for v in store.runs(nb, clus)]) == 1


# -- QA-R5-15: a section a call only read keeps its writer --------------------------------


def _graph_cluster(client, nb, label):
    return _add(client, nb, "cluster", {"method": "leiden", "resolution": 0.5, "label": label,
                                        "advanced": {"tl.cluster": "useGraph = True"}})


def test_qa_r5_15_a_notebook_that_only_reads_the_graph_is_not_blamed_for_changing_it(client):
    _idle()
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    nb_a = made["notebook_id"]
    _run(client, nb_a, made["view"]["notebook"]["cells"][0]["id"])
    pca = _add(client, nb_a, "pca", {"components": 4})
    _run(client, nb_a, pca)
    clus_a = _graph_cluster(client, nb_a, "cl_a")
    _, step = _run(client, nb_a, clus_a)
    assert any(t["slot"] == "obsp" for t in step["run"]["lineage"]["reads"])
    path = store.load(nb_a)["working"]["path"]
    wid = sharing.workspace_id(path)
    graph_before = dict((lineage.workspace_sections(wid) or {})["obsp:connectivities"])
    nb_b, _view = _second(client, "same")
    clus_b = _graph_cluster(client, nb_b, "cl_b")
    _run(client, nb_b, clus_b)
    after = lineage.workspace_sections(wid) or {}
    # B read the graph and wrote its own column: only the column is B's.
    assert after["obsp:connectivities"]["stamp"] == graph_before["stamp"]
    assert after["obsp:connectivities"]["execution_id"] == graph_before["execution_id"]
    b_run = next(c for c in store.load(nb_b)["cells"] if c["id"] == clus_b)["run"]["run_id"]
    assert after["obs:cl_b"]["execution_id"] == commit.execution_id(b_run)
    cell = _cells(client, nb_a)[clus_a]
    assert cell["state"] == "done" and cell["derived"]["state"] == "done", cell.get("derived")


# -- UX-R5-11: "Use the same data" adopts the prepared file --------------------------------


def test_ux_r5_11_a_same_data_notebook_opens_with_prepare_done(client):
    nb_a, _clus, _comp = _first(client)
    path = store.load(nb_a)["working"]["path"]
    # Asked on the page, answered "Use the same data".
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    assert made["view"]["notebook"]["data_choice"]["notebooks"] == ["Analysis"]
    nb_b = made["notebook_id"]
    view = _ok(client.post(f"{API}/{nb_b}/data_choice", json={"data": "same"}))["view"]
    prep = next(c for c in view["notebook"]["cells"] if c["tool"] == "prepare")
    assert prep["state"] == "done", prep.get("derived")
    assert prep["run"]["adopted"]["notebook"] == "Analysis"
    assert view["notebook"]["working"]["path"] == path and view["notebook"]["working"]["shared"] is True
    a_prep = store.load(nb_a)["cells"][0]
    assert prep["params"] == (a_prep.get("params") or {})
    assert prep["run"]["run_id"] != a_prep["run"]["run_id"]
    assert [r["run_id"] for r in store.runs(nb_b, prep["id"])] == [prep["run"]["run_id"]]
    # Its steps run on the shared file at once, with no Prepare.
    comp_b = _add(client, nb_b, "composition", {"source": "groups"})
    _run(client, nb_b, comp_b)
    # And a notebook made with the answer given ("same") adopts it too.
    nb_c, view_c = _second(client, "same")
    assert next(c for c in view_c["notebook"]["cells"] if c["tool"] == "prepare")["state"] == "done"
    # A copy is not adopted: its Prepare remakes its own file.
    nb_d, view_d = _second(client, "copy")
    assert next(c for c in view_d["notebook"]["cells"] if c["tool"] == "prepare")["state"] != "done"


def test_ux_r5_11_a_refusal_while_the_setup_sheet_runs_returns_it_to_review():
    """The sheet's Run hands any refusal back (scimapWorkspace.setupRefused), and
    the sheet leaves its running stage for Review with the refusal shown there."""

    static = Path(__file__).resolve().parents[1] / "static"
    work = (static / "scimapWorkspace.js").read_text(encoding="utf-8")
    setup = (static / "scimapSetup.js").read_text(encoding="utf-8")
    run = work[work.index("        async run(cellId, body) {"):work.index("        async runAll(")]
    # Both refusal paths (the step's own failure box, and any other) reach the sheet.
    assert run.count("this.setupRefused(cellId, err)") == 2
    assert "this.setupView.refused(err)" in work
    refused = setup[setup.index("        refused(err) {"):]
    refused = refused[:refused.index("        }\n")]
    assert "this.running = false" in refused and 'this.state.step = "review"' in refused
    review = setup[setup.index("        stepReview(node) {"):]
    review = review[:review.index("            const rows = d.rows || [];")]
    assert "this.state.refused" in review and "ScimapCells.failure(" in review


# -- UX-R5-09: one row per notebook, a unique name per data --------------------------------


def test_ux_r5_09_the_index_lists_a_notebook_once_and_new_names_are_unique(client, tmp_path):
    import shutil

    nb_a, _clus, _comp = _first(client)
    # The same notebook reachable under a second key (a stale index entry or
    # a copied folder) is still one row.
    other = "nb_" + "0" * 12
    shutil.copytree(store.notebook_dir(nb_a), store.root() / other)
    try:
        rows = [r["id"] for r in store.list_all()]
        assert rows.count(nb_a) == 1
        listed = _ok(client.get(API))["notebooks"]
        assert [r["id"] for r in listed].count(nb_a) == 1
    finally:
        shutil.rmtree(store.root() / other, ignore_errors=True)
    # A second notebook on the same data gets a name of its own.
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    assert made["view"]["notebook"]["title"] != "Analysis"
    assert made["view"]["notebook"]["data_choice"]["notebooks"] == ["Analysis"]


# -- BEGINNER-R5-14 / POWER-USER-R5-09: the Output card names the notebook's own file --------


def test_beginner_r5_14_and_power_user_r5_09_prepares_plan_names_the_notebooks_own_file(client):
    nb_a, _clus, _comp = _first(client)
    nb_b, view = _second(client, "copy")
    own = view["notebook"]["working"]["path"]
    plan = _ok(client.get(f"{API}/{nb_b}/plan"))["plan"]
    assert plan["path"] == own and plan["file"] == Path(own).name  # the platform's separator
    assert _ok(client.get(f"{API}/{nb_a}/plan"))["plan"]["path"] == store.load(nb_a)["working"]["path"]
    # D13: the card says results go into the person's own file only when they do.

    setup = (Path(__file__).resolve().parents[1] / "static" / "scimapSetup.js").read_text(encoding="utf-8")
    assert 'plan.mode === "in_place"' in setup and "Results are written into this file" in setup
