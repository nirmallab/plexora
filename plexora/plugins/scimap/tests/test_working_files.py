"""Working files per owner D1 (proposal A4): copies with their own bridge
workspace, the Overwrite / Keep both choice only on a real clash, the import
as version 0, a file-level registry checked before a delete, a restore and a
label undo, Run all reserving the file, sample details for every notebook on
the data, and overlays keyed by cell identity. Each test names the finding it
covers.
"""

from __future__ import annotations

import re
import threading
import time
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from plexora.plugins.scimap.server import gates, notebooks, overlay, runner, sharing, store

# -- no SCIMAP Pro needed ------------------------------------------------------------


def _h5ad(path, order=None):
    import anndata as ad
    import pandas as pd

    n = 6
    rows = list(order if order is not None else range(n))
    adata = ad.AnnData(np.arange(n * 2, dtype="float32").reshape(n, 2)[rows],
                       obs=pd.DataFrame(index=[f"c{i}" for i in rows]))
    adata.obs["imageid"] = pd.Categorical([["a", "a", "a", "b", "b", "b"][i] for i in rows])
    adata.obs["CellID"] = [[1, 2, 3, 1, 2, 3][i] for i in rows]
    adata.write_h5ad(path)
    return path


def test_architect_r4_04_two_copies_on_one_host_have_their_own_workspace_and_revision(tmp_path):
    from spatialbridge import workspace as ws

    src = _h5ad(tmp_path / "a.h5ad")
    first = ws.ensure(str(src))
    sharing.clone(src, tmp_path / "b.h5ad")
    # Without a fresh id the copy is the same workspace as its original.
    assert ws.identity(tmp_path / "b.h5ad")["workspace_id"] == first.id
    new = sharing.fresh_identity(tmp_path / "b.h5ad")
    second = ws.ensure(str(tmp_path / "b.h5ad"))
    assert new and second.id == new != first.id
    before = first.revision
    with h5py.File(tmp_path / "b.h5ad", "r+") as root:
        root["X"][0, 0] = 99.0
    second.observe()
    assert second.revision > 0 and first.revision == before
    assert first.location() == str(src.resolve())


def test_a_copy_made_outside_plexora_is_split_when_first_opened_and_a_link_is_not(tmp_path):
    import shutil

    from plexora.plugins.scimap.server import commit

    src = _h5ad(tmp_path / "a.h5ad")
    first = commit.workspace(str(src))
    link = tmp_path / "link.h5ad"
    try:
        link.symlink_to(src)
    except OSError:  # Windows without Developer Mode: no symlinks for this user
        pytest.skip("symlinks are not allowed here")
    assert sharing.split_copy(link) is None  # the same file by another name
    shutil.copyfile(src, tmp_path / "b.h5ad")
    second = commit.workspace(str(tmp_path / "b.h5ad"))
    assert second.id != first.id == sharing.workspace_id(src)
    assert first.location() == str(src.resolve())
    # A file moved (its recorded place gone) keeps its workspace.
    src.rename(tmp_path / "moved.h5ad")
    assert sharing.split_copy(tmp_path / "moved.h5ad") is None


def test_advqa_r4_07_keep_both_names_carry_seconds_and_never_collide():
    when = time.mktime((2026, 11, 29, 9, 52, 7, 0, 0, -1))
    assert sharing.keep_both_name("leiden_r1", (), when) == "leiden_r1_261129_095207"
    assert sharing.keep_both_name("leiden_r1", {"leiden_r1_261129_095207"}, when) == "leiden_r1_261129_095207_2"


def test_architecture_14_a_selection_is_kept_by_cell_identity_and_follows_reordered_rows(tmp_path):
    path = _h5ad(tmp_path / "w.h5ad")
    dest = overlay.save_selection(tmp_path / "sel.npz", str(path), "imageid", "CellID", [1, 4])
    # The same cells in another order (a file prepared again, another copy).
    other = _h5ad(tmp_path / "o.h5ad", order=[5, 4, 3, 2, 1, 0])
    chosen = overlay.selected_rows({"selection_ids": dest}, str(other), "imageid", "CellID", 6)
    import anndata as ad

    names = ad.read_h5ad(other).obs_names[chosen].tolist()
    assert sorted(names) == ["c1", "c4"]


def test_qa_state_13_an_overlay_made_on_another_file_is_dropped(tmp_path):
    path = _h5ad(tmp_path / "w.h5ad")
    sharing.fresh_identity(path)
    record = {"path": str(path), "image_column": "imageid", "cell_column": "CellID", "column": "imageid",
              "kind": "labels", "projects": ["p"], "workspace": "ws-not-this-file"}
    assert overlay._build(SimpleNamespace(name="p"), record, 0) == {}  # noqa: SLF001


def test_a4_gate_revisions_are_one_per_context(monkeypatch):
    seen = []
    monkeypatch.setattr(gates, "_rows_of", lambda project: (seen.append(project) or [], False, f"r-{project}"))
    a = {"id": "a", "context": {"kind": "dataset", "id": "d", "projects": ["p1", "p2"]}}
    b = {"id": "b", "context": {"kind": "dataset", "id": "d", "projects": ["p1", "p2"]}}
    assert gates.revision(a) == gates.revision(b)


def test_beginner_r4_03_run_all_reserves_the_file_so_two_chains_never_interleave(tmp_path, monkeypatch):
    path = str(tmp_path / "shared.h5ad")
    docs = {}
    for nb in ("A", "B"):
        docs[nb] = {"id": nb, "title": f"Notebook {nb}", "working": {"path": path},
                    "cells": [{"id": f"{nb}{i}", "tool": "cluster", "run": None} for i in range(3)]}
    monkeypatch.setattr(store, "load", lambda nb: docs[nb])
    monkeypatch.setattr(notebooks, "_cell_view", lambda cell, *a: {"state": "idle"})
    order, jobs = [], {}

    def fake_run(nb, cell_id, **kw):
        sharing.wait_for_chain(path)
        order.append(cell_id)
        time.sleep(0.03)
        jobs.setdefault(nb, []).append({"id": "job-" + cell_id})
        return {"job_id": "job-" + cell_id}
    monkeypatch.setattr(notebooks, "run_cell", fake_run)
    monkeypatch.setattr(runner, "active", lambda nb=None: jobs.get(nb, []))
    threads = [threading.Thread(target=notebooks.run_all, args=(nb,)) for nb in ("A", "B")]
    threads[0].start()
    time.sleep(0.01)
    threads[1].start()
    for t in threads:
        t.join()
    assert order in (["A0", "A1", "A2", "B0", "B1", "B2"], ["B0", "B1", "B2", "A0", "A1", "A2"])
    # While the second chain's jobs are live, the file is reserved by it.
    last = order[-1][0]
    first = "A" if last == "B" else "B"
    assert sharing.reserved_by(path, first) == f"Notebook {last}"
    jobs[last] = []
    assert sharing.reserved_by(path, first) is None


def test_qa_state_05_a_label_waits_for_a_reader_but_not_for_a_writer(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import embedding, working

    path = str(tmp_path / "w.h5ad")
    monkeypatch.setattr(embedding._write_lock, "WAIT", 0.05)  # noqa: SLF001
    monkeypatch.setattr(embedding._write_lock, "READER_WAIT", 5.0)  # noqa: SLF001

    def hold(kind, seconds, ready):
        with kind(path):
            ready.set()
            time.sleep(seconds)

    # A finished step's summary holds the file: the label waits for it.
    ready = threading.Event()
    reader = threading.Thread(target=hold, args=(working.reading, 0.4, ready))
    reader.start()
    ready.wait()
    t0 = time.time()
    with embedding._write_lock(path):  # noqa: SLF001
        assert time.time() - t0 >= 0.3
    reader.join()
    # A step writing the file: the label says so at once.
    ready = threading.Event()
    writer = threading.Thread(target=hold, args=(working.writing, 0.6, ready))
    writer.start()
    ready.wait()
    t0 = time.time()
    with pytest.raises(embedding.LabelError):
        with embedding._write_lock(path):  # noqa: SLF001
            pass
    assert time.time() - t0 < 0.4
    writer.join()


# -- with SCIMAP Pro, through the page's routes ---------------------------------------------

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, _wait, client  # noqa: E402,F401

API = "/plugins/scimap/api/notebooks"


def _idle(timeout=60):
    deadline = time.time() + timeout
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)


def _cells(client, nb):
    return {c["id"]: c for c in _ok(client.get(f"{API}/{nb}"))["view"]["notebook"]["cells"]}


def _first(client, k=4):
    """Notebook A: prepared, clustered into `groups`, its composition read."""
    _idle()
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    assert not made["view"]["notebook"].get("data_choice")
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    clus = _add(client, nb, "cluster", {"method": "kmeans", "k": k, "label": "groups"})
    _run(client, nb, clus)
    comp = _add(client, nb, "composition", {"source": "groups"})
    _run(client, nb, comp)
    return nb, clus, comp


def _second(client, data):
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "title": "B", "data": data}))
    return made["notebook_id"], made["view"]


def _refused(response):
    body = response.get_json()
    assert response.status_code >= 400 and not body["success"], body
    return body


def _obs(path, column):
    import anndata as ad

    return ad.read_h5ad(path).obs[column].astype(str).to_numpy()


def _codes(path, column):
    with h5py.File(path, "r") as root:
        return root[f"obs/{column}/codes"][:].copy()


def test_d1_the_page_asks_copy_or_same_only_when_another_notebook_uses_the_file(client):
    nb_a, _clus, _comp = _first(client)
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "title": "B"}))
    choice = made["view"]["notebook"]["data_choice"]
    assert choice["notebooks"] == ["Analysis"] and choice["size"] > 0
    nb_b = made["notebook_id"]
    # A notebook still asking uses nothing yet: a third one names only A.
    third = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "title": "C"}))
    assert third["view"]["notebook"]["data_choice"]["notebooks"] == ["Analysis"]
    view = _ok(client.post(f"{API}/{nb_b}/data_choice", json={"data": "same"}))["view"]
    assert "data_choice" not in view["notebook"]
    assert view["notebook"]["working"]["shared"] is True
    assert view["notebook"]["working"]["path"] == store.load(nb_a)["working"]["path"]


def test_architect_r4_04_and_advqa_r4_06_a_copy_is_made_at_once_with_its_own_workspace(client):
    nb_a, clus, _comp = _first(client)
    path_a = store.load(nb_a)["working"]["path"]
    nb_b, view = _second(client, "copy")
    work_b = view["notebook"]["working"]
    assert work_b["path"] != path_a and work_b["copied_from"]["notebooks"] == ["Analysis"]
    # A's results come along, and the copy is a workspace of its own.
    assert np.array_equal(_codes(work_b["path"], "groups"), _codes(path_a, "groups"))
    assert sharing.workspace_id(work_b["path"]) != sharing.workspace_id(path_a)
    before = _codes(work_b["path"], "groups")
    # A runs its clustering again: B's copy does not change.
    _ok(client.patch(f"{API}/{nb_a}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _run(client, nb_a, clus)
    assert not np.array_equal(_codes(path_a, "groups"), before)
    assert np.array_equal(_codes(work_b["path"], "groups"), before)
    # B's own Prepare remakes B's file, never A's, and asks nothing.
    prep_b = view["notebook"]["cells"][0]["id"]
    _run(client, nb_b, prep_b)
    assert store.load(nb_b)["working"]["path"] == work_b["path"]
    assert "groups" in {c for c in h5py.File(path_a, "r")["obs"].keys()}


def test_advqa_r4_06_a_notebooks_own_copy_keeps_its_states_done(client):
    nb_a, clus, comp = _first(client)
    old = store.load(nb_a)["working"]["path"]
    view = _ok(client.post(f"{API}/{nb_a}/own_copy"))["view"]
    cells = {c["id"]: c for c in view["notebook"]["cells"]}
    assert view["notebook"]["working"]["path"] != old
    for cid in (clus, comp):
        assert cells[cid]["state"] == "done" and cells[cid]["derived"]["state"] == "done", cells[cid].get("derived")
    lin = store.load(nb_a)["cells"][2]["run"]["lineage"]
    assert lin["file"] == sharing.workspace_id(view["notebook"]["working"]["path"])


def test_advqa_r4_07_a_rerun_of_a_steps_own_output_never_asks(client):
    nb, clus, comp = _first(client)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _run(client, nb, clus)  # no clash: its own column


def test_advqa_r4_07_and_beginner_r4_01_a_real_clash_asks_and_keep_both_is_a_sibling_step(client):
    nb, clus, comp = _first(client)
    other = _add(client, nb, "cluster", {"method": "kmeans", "k": 3, "label": "groups"})
    _idle()
    body = _refused(client.post(f"{API}/{nb}/cells/{other}/run", json={}))
    clash = body["detail"]["clash"]
    assert body["detail"]["reason"] == "clash" and clash["kind"] == "step" and clash["name"] == "groups"
    assert re.fullmatch(r"groups_\d{6}_\d{6}", clash["keep_both"])
    before = _codes(store.load(nb)["working"]["path"], "groups")
    answer = _ok(client.post(f"{API}/{nb}/cells/{other}/run",
                             json={"on_clash": "keep_both", "keep_as": clash["keep_both"]}))
    sibling = answer["cell_id"]
    # The name the radio showed is the name written.
    assert sibling != other and answer["kept_both"] == clash["keep_both"]
    _wait(client, nb, sibling)
    cells = _cells(client, nb)
    order = [c["id"] for c in _ok(client.get(f"{API}/{nb}"))["view"]["notebook"]["cells"]]
    assert order.index(sibling) == order.index(other) + 1
    assert cells[sibling]["state"] == "done" and cells[sibling]["kept_both"]["name"] == "groups"
    assert cells[sibling]["kept_both"]["readers"] == [comp]
    # The original column and its reader are as they were.
    assert np.array_equal(_codes(store.load(nb)["working"]["path"], "groups"), before)
    assert cells[comp]["state"] == "done"


def test_beginner_r4_02_overwrite_of_an_imported_column_keeps_it_as_version_0(client):
    nb, _clus, _comp = _first(client)
    _ok(client.put(f"{API}/{nb}/samples",
                   json={"samples": {"columns": ["patient"], "rows": {"tonsil": {"patient": "P1"}}}}))
    path = store.load(nb)["working"]["path"]
    step = _add(client, nb, "cluster", {"method": "kmeans", "k": 3, "label": "patient"})
    _idle()
    clash = _refused(client.post(f"{API}/{nb}/cells/{step}/run", json={}))["detail"]["clash"]
    assert clash["kind"] == "imported" and clash["from"] == "from the imported file"
    _run(client, nb, step, on_clash="overwrite")
    assert set(_obs(path, "patient")) != {"P1"}
    kept = store.load(nb)["cells"][-1]["imported"]
    assert kept["name"] == "patient"
    _idle()
    _ok(client.post(f"{API}/{nb}/cells/{step}/imported"))
    assert set(_obs(path, "patient")) == {"P1"}


def test_advqa_r4_05_delete_step_in_A_keeps_the_column_B_reads(client):
    nb_a, clus, comp = _first(client)
    nb_b, _view = _second(client, "same")
    comp_b = _add(client, nb_b, "composition", {"source": "groups"})
    _run(client, nb_b, comp_b)
    _ok(client.patch(f"{API}/{nb_a}", json={"ops": [{"op": "remove_cell", "id": comp}]}))
    _ok(client.patch(f"{API}/{nb_a}", json={"ops": [{"op": "remove_cell", "id": clus, "drop_column": True}]}))
    _idle()
    with h5py.File(store.load(nb_a)["working"]["path"], "r") as root:
        assert "groups" in root["obs"]
    assert _cells(client, nb_b)[comp_b]["state"] == "done"


def test_qa_state_05_a_finished_steps_summary_reads_under_the_file_lock(client, monkeypatch):
    from plexora.plugins.scimap.server import working

    nb, clus, _comp = _first(client)
    path = store.load(nb)["working"]["path"]
    held = []
    real = notebooks.summary

    def summary(notebook_id, cell_id, *a, **kw):
        if threading.current_thread() is runner._thread[0]:  # noqa: SLF001
            held.append(working._file_lock(path)._is_owned())  # noqa: SLF001
        return real(notebook_id, cell_id, *a, **kw)
    monkeypatch.setattr(notebooks, "summary", summary)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _run(client, nb, clus)
    _idle()
    # The cell showed done before this read: a label typed then waits for it.
    assert held and all(held), held


def test_advqa_r4_05_label_undo_in_A_does_not_revert_B_labels(client):
    nb_a, _clus, _comp = _first(client)
    nb_b, _view = _second(client, "same")
    path = store.load(nb_a)["working"]["path"]
    n = int(notebooks.work_of(store.load(nb_a))["n_cells"])
    first = np.zeros(n, dtype=bool)
    first[:10] = True
    notebooks.label_cells(nb_a, "hand", "tumour", np.packbits(first, bitorder="little").tobytes())
    # B writes the same column after A's label (it names A as the clash).
    step = _add(client, nb_b, "cluster", {"method": "kmeans", "k": 2, "label": "hand"})
    _idle()
    clash = _refused(client.post(f"{API}/{nb_b}/cells/{step}/run", json={}))["detail"]["clash"]
    assert clash["kind"] == "notebook" and clash["source"] == "Analysis"
    _run(client, nb_b, step, on_clash="overwrite")
    theirs = _obs(path, "hand")
    _idle()
    with pytest.raises(notebooks.RunError) as refused:
        notebooks.undo_label(nb_a)
    assert refused.value.detail == {"reason": "changed_since", "by": "B"}
    assert np.array_equal(_obs(path, "hand"), theirs)


def test_advqa_r4_05_make_current_in_A_asks_when_B_wrote_since(client):
    nb_a, clus, comp = _first(client)
    _ok(client.patch(f"{API}/{nb_a}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _run(client, nb_a, clus)
    nb_b, _view = _second(client, "same")
    clus_b = _add(client, nb_b, "cluster", {"method": "kmeans", "k": 5, "label": "groups"})
    clash = _refused(client.post(f"{API}/{nb_b}/cells/{clus_b}/run", json={}))["detail"]["clash"]
    assert clash["kind"] == "notebook" and clash["source"] == "Analysis"
    _run(client, nb_b, clus_b, on_clash="overwrite")
    # A's reader names B as the cause; the action is its own copy.
    derived = _cells(client, nb_a)[comp]["derived"]
    assert derived.get("elsewhere") == "B", derived
    body = _refused(client.post(f"{API}/{nb_a}/cells/{clus}/current", json={"version": 1}))
    assert body["detail"]["reason"] == "shared" and body["detail"]["notebooks"] == ["B"]
    _ok(client.post(f"{API}/{nb_a}/cells/{clus}/current", json={"version": 1, "confirm": True}))


def test_a4_prepare_again_on_a_shared_file_asks_first(client):
    _first(client)
    nb_b, view = _second(client, "same")
    prep = view["notebook"]["cells"][0]["id"]
    body = _refused(client.post(f"{API}/{nb_b}/cells/{prep}/run", json={}))
    assert body["detail"]["reason"] == "shared" and body["detail"]["notebooks"] == ["Analysis"]
    _run(client, nb_b, prep, confirm=True)


def test_architect_r4_07_sample_details_reach_every_notebook_on_the_data(client):
    nb_a, _clus, _comp = _first(client)
    nb_b, view = _second(client, "copy")
    path_b = view["notebook"]["working"]["path"]
    # A step in B that read the sample column (as Compare does).
    done = {"status": "done", "run_id": "run_x", "effective": {"inputs": {"by": "patient"}}}
    store.mutate(nb_b, lambda d: d["cells"].append({"id": "c_reader", "tool": "compare", "params": {},
                                                    "run": done, "stale": None}))
    _ok(client.put(f"{API}/{nb_a}/samples",
                   json={"samples": {"columns": ["patient"], "rows": {"tonsil": {"patient": "P7"}}}}))
    assert set(_obs(path_b, "patient")) == {"P7"}
    reader = next(c for c in store.load(nb_b)["cells"] if c["id"] == "c_reader")
    assert reader["stale"]["reason"] == "Sample details changed in “Analysis”."


def test_a_copy_made_outside_plexora_never_hides_the_originals_umap(client, tmp_path):
    """A working file copied outside Plexora (Finder, `cp -r` of a results
    folder) carries the original's bridge workspace id. When something opened
    the copy through the bridge after the original's UMAP ran, the bridge
    recorded the copy as the workspace's file, and the original notebook read
    the copy's state: its UMAP "no longer in the file" though it was."""
    import shutil

    from plexora.plugins.scimap.server import commit, lineage

    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    path = store.load(nb)["working"]["path"]
    copy = tmp_path / "elsewhere" / "copy.h5ad"
    copy.parent.mkdir()
    shutil.copyfile(path, copy)  # before the UMAP: the copy has none
    umap = _add(client, nb, "umap", {"seed": 0})
    _run(client, nb, umap)
    key = store.load(nb)["cells"][-1]["run"]["effective"]["label"]
    assert key in h5py.File(path, "r")["obsm"]
    # Another program (another Plexora, an agent) opens the copy through the bridge.
    commit.workspace(str(copy))
    commit.observe(str(copy))
    _idle()
    run = store.load(nb)["cells"][-1]["run"]
    assert key in h5py.File(path, "r")["obsm"]
    # What views, figures and exports read: the notebook's own file, not the copy.
    assert lineage.not_in_file(run, store.load(nb)) is None
    step = _cells(client, nb)[umap]
    assert step["state"] == "done" and step["derived"]["state"] == "done", step.get("derived")
    # The two files are two workspaces from now on.
    assert sharing.workspace_id(copy) != sharing.workspace_id(path)
