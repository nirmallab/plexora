"""Two-phase commit on the spatialbridge workspace (proposal A3).

A step keeps the result it replaces (layers and graphs too), marks itself
`writing:<run>` in the bridge for all its calls, and ends the mark after the
last one. A run that fails is put back at once; one whose process died is put
back by reconcile. Reuse, views, figures, exports and Make current check the
content stamps. Each test names the finding it covers.
"""

from __future__ import annotations

import json

import h5py
import numpy as np
import pytest

from plexora.plugins.scimap.server import commit, lineage, notebooks, runner, store, versions

# -- kept versions (no SCIMAP Pro needed) ----------------------------------------------


def _h5ad(path):
    import anndata as ad
    import pandas as pd
    import scipy.sparse as sp

    rng = np.random.default_rng(0)
    n = 40
    adata = ad.AnnData(rng.random((n, 5)).astype("float32"),
                       obs=pd.DataFrame(index=[f"c{i}" for i in range(n)]))
    adata.obs["leiden"] = pd.Categorical(rng.integers(0, 3, n).astype(str))
    adata.layers["log"] = np.log1p(adata.X)
    adata.obsp["connectivities"] = sp.random(n, n, density=0.1, format="csr", random_state=0)
    adata.uns["leiden_params"] = {"resolution": 1.0}
    adata.write_h5ad(path)
    return path


def _stamps(path, keys):
    from spatialbridge import _store

    return _store.stamps(str(path), "", keys)


KEYS = ["obs:leiden", "layers:log", "obsp:connectivities", "uns:leiden_params"]


def test_architecture_05_a_kept_version_keeps_layers_and_graphs_and_puts_back_the_same_stamps(tmp_path):
    path = _h5ad(tmp_path / "w.h5ad")
    before = _stamps(path, KEYS)
    dest = tmp_path / "v1"
    out = versions.save(path, ["obs:leiden", "layer:log", "obsp:connectivities", "uns:leiden_params"],
                        "leiden", dest)
    assert sorted(out["saved"]) == sorted(KEYS) and versions.is_saved(dest)
    assert sorted(versions.sections_of(dest)) == sorted(KEYS)
    # A rerun rewrites them all.
    with h5py.File(path, "r+") as root:
        root["obs/leiden/codes"][:] = 0
        root["layers/log"][:] = 7.0
        root["obsp/connectivities/data"][:] = 0.5
        del root["uns/leiden_params"]
    assert _stamps(path, KEYS) != before
    written = versions.restore(path, dest)
    assert sorted(written) == sorted(KEYS)
    # Byte for byte: the bridge sees exactly the content the version had.
    assert _stamps(path, KEYS) == before
    assert list(versions.labels(path, dest, "leiden")) == list(versions.labels(path, None, "leiden"))


def test_architecture_05_a_result_above_the_keep_limit_is_not_kept_and_says_why(tmp_path, monkeypatch):
    path = _h5ad(tmp_path / "w.h5ad")
    monkeypatch.setenv("PLEXORA_KEEP_LIMIT_GB", "0.0000001")
    dest = tmp_path / "v1"
    out = versions.save(path, ["obs:leiden", "layer:log"], "leiden", dest)
    assert out["refused"] and not versions.is_saved(dest)
    assert "larger than the keep limit" in versions.refused(dest)
    with pytest.raises(versions.Mismatch):
        versions.restore(path, dest)


def test_architecture_05_specs_of_a_run_include_the_layers_and_graphs_the_bridge_saw_it_write():
    run = {"effective": {"key": "pp.normalize", "label": "log"}, "outputs": ["layer:log"],
           "lineage": {"recorded": True, "file": "ws", "writes": [
               {"slot": "layers", "name": "log", "stamp": "a"}, {"slot": "obsp", "name": "connectivities", "stamp": "b"},
               {"slot": "uns", "name": "scimappro", "stamp": "c"}]}}
    specs = versions.specs_of(run)
    assert "obsp:connectivities" in specs and "layer:log" in specs
    assert not any("scimappro" in s for s in specs)  # the ledger is kept on its own


# -- the pending record and recovery (bridge, no SCIMAP Pro) ----------------------------


def test_advqa_r4_01_writing_stamp_survives_restart_and_recovery_puts_the_kept_copy_back(tmp_path):
    path = _h5ad(tmp_path / "w.h5ad")
    before = _stamps(path, KEYS)
    dest = tmp_path / "v1"
    versions.save(path, ["obs:leiden", "layer:log", "obsp:connectivities", "uns:leiden_params"], "leiden", dest)
    writing = commit.begin(path, run_id="run_dead", notebook_id="nb", cell_id="c1", job_id="job_gone",
                           sections=KEYS + ["obs:leiden_new"], kept=dest, version=1)
    assert writing is not None
    # Half written: two sections rewritten, one added, then the process died.
    with h5py.File(path, "r+") as root:
        root["obs/leiden/codes"][:] = 0
        root["layers/log"][:] = 7.0
        root["obs"].create_dataset("leiden_new", data=np.zeros(40))
    # A fresh read of the workspace (a restarted app) still finds the record.
    ws = commit.workspace(path, create=False)
    record = commit.records(ws)["run_dead"]
    assert record["writer"] == "writing:run_dead" and record["kept"] == str(dest)
    assert not commit.alive(record)  # this process has no such job
    out = commit.recover(ws, path, record)
    assert out["restored"] == 1 and out["left"] == [] and out["dropped"] == ["obs:leiden_new"]
    assert _stamps(path, KEYS) == before
    assert "run_dead" not in commit.records(ws)
    # The restore went through the bridge: its stamps are current at once.
    sections = ws.read()["sections"]
    assert sections["obs:leiden"]["stamp"] == before["obs:leiden"]


def test_advqa_r4_01_with_nothing_kept_recovery_names_what_it_could_not_put_back(tmp_path):
    path = _h5ad(tmp_path / "w.h5ad")
    writing = commit.begin(path, run_id="run_x", notebook_id="nb", cell_id="c1", sections=["obs:leiden"])
    with h5py.File(path, "r+") as root:
        root["obs/leiden/codes"][:] = 0
    out = writing.rollback()
    assert out["left"] == ["obs:leiden"] and out["restored"] is None


def test_advqa_r4_01_a_dead_pending_record_makes_its_readers_need_fixing(monkeypatch):
    reader = {"id": "c2", "tool": "composition", "params": {}, "stale": None,
              "run": {"status": "done", "run_id": "r2", "effective": {"key": "tl.x", "label": "comp"},
                      "lineage": {"recorded": True, "file": "ws", "data": "main",
                                  "reads": [{"slot": "obs", "name": "groups", "stamp": "s1"}], "writes": []}}}
    document = {"id": "nb", "cells": [reader]}
    monkeypatch.setattr(lineage, "workspace_sections", lambda file: {"obs:groups": {"stamp": "s1"}})
    monkeypatch.setattr(lineage, "workspace_pending", lambda file: {"run_dead": {
        "run_id": "run_dead", "cell": "c1", "sections": ["obs:groups"], "pid": 1, "host": "elsewhere-not-here"}})
    monkeypatch.setattr(commit, "alive", lambda record: False)
    derived = lineage.derive(reader, document, {})
    assert derived["state"] == "needs_fixing" and derived["fix"] == "c1"
    assert "interrupted while it wrote groups" in derived["cause"]


def test_principles_04_figure_and_summary_keys_follow_the_stamps_the_run_wrote():
    run = {"run_id": "r1", "lineage": {"recorded": True, "file": "ws",
                                       "writes": [{"slot": "obs", "name": "ROI", "stamp": "a"}]}}
    first = notebooks._view_key(run, "map", {}, {})
    run["lineage"]["writes"][0]["stamp"] = "b"  # Regions rewrote ROI under the same run
    assert notebooks._view_key(run, "map", {}, {}) != first
    cell = {"tool": "regions", "views": None}
    assert notebooks._set_key(run, cell, {}) != notebooks._set_key(
        {**run, "lineage": {**run["lineage"], "writes": [{"slot": "obs", "name": "ROI", "stamp": "a"}]}}, cell, {})


# -- end to end through Flask, with real SCIMAP Pro runs ---------------------------------

pytest.importorskip("scimappro")

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, client  # noqa: E402,F401

API = "/plugins/scimap/api/notebooks"


def _cells(client, nb):
    return {c["id"]: c for c in _ok(client.get(f"{API}/{nb}"))["view"]["notebook"]["cells"]}


def _idle(timeout=60):
    """The runner has finished every job (a step still drawing its figures
    from an earlier test reads that test's files)."""
    import time

    deadline = time.time() + timeout
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)


def _setup(client):
    _idle()
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    clus = _add(client, nb, "cluster", {"method": "kmeans", "k": 4, "label": "groups"})
    _, step = _run(client, nb, clus)
    comp = _add(client, nb, "composition", {"source": "groups"})
    _run(client, nb, comp)
    # The composition's figures are drawn after it is done; a test that
    # writes the file must not race that read (it then fails to open r+).
    _idle()
    return nb, clus, comp, step["run"], store.load(nb)["working"]["path"]


def _scramble(path, column="groups"):
    """Another writer rewrites a column, outside the bridge (once the runner
    has finished drawing the figures it reads the file for)."""
    import time

    deadline = time.time() + 60
    while True:
        try:
            with h5py.File(path, "r+") as root:
                codes = root[f"obs/{column}/codes"]
                codes[:] = (codes[:] + 1) % (int(codes[:].max()) + 1)
            return
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(0.2)


def test_architect_r4_06_and_architecture_03_another_writers_change_is_never_kept_or_reused(client):
    nb, clus, comp, v1, path = _setup(client)
    _scramble(path)
    _ok(client.post(f"{API}/{nb}/checks"))  # Check again records the outside write (ADVQA-R4-02)
    cells = _cells(client, nb)
    assert cells[clus]["derived"]["state"] == "needs_fixing"
    # Never blamed on a notebook (QA-R5-05).
    assert "changed by a program outside Plexora" in cells[clus]["derived"]["cause"]
    assert cells[comp]["state"] == "outdated"

    # Run again with the same settings: the file no longer holds v1, so it is
    # computed, not "reused" (ARCHITECTURE-03).
    _, step = _run(client, nb, clus)
    assert step["run"]["cache"]["kind"] == "computed"
    # v1 was not copied out: what the file held under its name was not its result.
    history = _ok(client.get(f"{API}/{nb}/cells/{clus}/history"))["history"]
    old = next(v for v in history["versions"] if v["version"] == 1)
    assert old["not_restorable"].startswith("Not restorable: groups was changed by a program outside")
    assert not old["restorable"]
    response = client.post(f"{API}/{nb}/cells/{clus}/current", json={"version": 1})
    assert response.status_code == 400 and "Not restorable" in json.dumps(response.get_json())


def test_advqa_r4_03_a_result_not_in_the_file_is_said_and_never_recomputed(client):
    nb, clus, comp, v1, path = _setup(client)
    assert store.get_result(nb, v1["run_id"]) is not None  # cached when the run finished
    _scramble(path)
    commit.observe(path)
    for url in (f"{API}/{nb}/cells/{clus}/result", f"{API}/{nb}/cells/{clus}/figures"):
        response = client.get(url)
        body = response.get_json()
        assert response.status_code == 400, body
        assert "no longer in the file: groups was changed by" in json.dumps(body)
    assert not any(j["cell_id"] == clus for j in runner.active(nb))  # nothing was queued for the step
    report = client.get(f"{API}/{nb}/export?format=html").get_data(as_text=True)
    assert "This result is no longer in the file" in report
    import io
    import zipfile

    bundle = zipfile.ZipFile(io.BytesIO(client.get(f"{API}/{nb}/export?format=scimap&include=results").data))
    gone = json.loads(bundle.read("results/not_in_file.json"))
    assert v1["run_id"] in gone
    if "results/columns.csv" in bundle.namelist():
        assert "groups" not in bundle.read("results/columns.csv").decode().splitlines()[0]


def test_advqa_r4_01_a_run_that_fails_after_writing_puts_the_kept_result_back(client, monkeypatch):
    nb, clus, comp, v1, path = _setup(client)
    wrote = {t["name"]: t["stamp"] for t in v1["lineage"]["writes"]}
    real = notebooks._calls

    def dies_after_writing(*args, **kwargs):
        real(*args, **kwargs)
        raise notebooks.RunError("internal_error", "died after writing")

    monkeypatch.setattr(notebooks, "_calls", dies_after_writing)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _ok(client.post(f"{API}/{nb}/cells/{clus}/run", json={}))
    from plexora.plugins.scimap.tests.test_scimap_flow import _wait

    view, state = _wait(client, nb, clus)
    assert state == "failed"
    # v1 is back in the file, byte for byte; nothing reads as changed.
    assert _stamps(path, ["obs:groups"])["obs:groups"] == wrote["groups"]
    cells = _cells(client, nb)
    assert cells[comp]["state"] == "done"
    assert not commit.records(commit.workspace(path, create=False))


def test_qa_state_03_a_run_killed_mid_write_is_put_back_at_startup_and_reads_interrupted(client):
    nb, clus, comp, v1, path = _setup(client)
    wrote = {t["name"]: t["stamp"] for t in v1["lineage"]["writes"]}
    document = store.load(nb)
    cell = next(c for c in document["cells"] if c["id"] == clus)
    # What the runner does before the calls of a v2 ...
    kept = notebooks._keep_current(nb, cell, path)
    assert kept is not None and versions.is_saved(kept)
    commit.begin(path, run_id="run_dead", notebook_id=nb, cell_id=clus, job_id="job_gone",
                 sections=notebooks._declared(cell, {"key": "tl.cluster", "label": "groups"}),
                 kept=kept, version=1, restores=v1["run_id"])
    store.put_run(nb, {"run_id": "run_dead", "cell_id": clus, "status": "running", "version": 2,
                       "started_at": 1.0})
    cell["job_id"] = "job_gone"
    store.save(document)
    # ... then a half-written column and the process gone.
    _scramble(path)
    # The record survives in the bridge: a reader of groups needs fixing.
    reader = next(c for c in store.load(nb)["cells"] if c["id"] == comp)
    derived = lineage.derive(reader, store.load(nb), {})
    assert derived["state"] == "needs_fixing" and derived["fix"] == clus

    notebooks._SWEPT = False
    _ok(client.get(API))  # the first list after a start reconciles every notebook
    assert _stamps(path, ["obs:groups"])["obs:groups"] == wrote["groups"]
    cells = _cells(client, nb)
    assert cells[clus]["state"] == "done" and cells[comp]["state"] == "done"
    assert "The earlier result (v1) was put back." in cells[clus]["interrupted"]["message"]
    dead = next(r for r in store.runs(nb, clus) if r["run_id"] == "run_dead")
    assert dead["status"] == "failed" and dead["error"]["code"] == "interrupted"
    assert not commit.records(commit.workspace(path, create=False))
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "dismiss_interrupted", "id": clus}]}))
    assert "interrupted" not in _cells(client, nb)[clus]


def test_architect_r4_01_make_current_and_reuse_commit_through_the_bridge(client):
    nb, clus, comp, v1, path = _setup(client)
    wrote = {t["name"]: t["stamp"] for t in v1["lineage"]["writes"]}
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _run(client, nb, clus)
    ws = commit.workspace(path, create=False)
    assert ws.read()["sections"]["obs:groups"]["stamp"] != wrote["groups"]
    _ok(client.post(f"{API}/{nb}/cells/{clus}/current", json={"version": 1}))
    record = ws.read()["sections"]["obs:groups"]
    # The bridge saw the restore: v1's own stamp, written in v1's name.
    assert record["stamp"] == wrote["groups"] and record["execution_id"] == f"ex_scimap_{v1['run_id']}"
    assert lineage.describe_writer(record, store.load(nb)) == "Clustering v1"
    assert _cells(client, nb)[clus]["derived"]["state"] == "done"


def test_a_prepare_stopped_before_its_rename_leaves_the_data_and_every_step_as_they_were(client, monkeypatch):
    """Prepare writes a copy beside the working file and renames it at the end. What it writes into the copy (the
    tissue pieces, sample details) is the copy's own: the copy carried the working file's bridge identity, so
    those writes were recorded against the working file, and a Prepare stopped before the rename left every later
    step reading "imageid was changed outside Plexora" (2026-12-11). Reconcile removes the half-made copy."""
    from pathlib import Path

    from plexora.plugins.scimap.server import working

    nb, clus, comp, v1, path = _setup(client)
    before = lineage.workspace_sections(v1["lineage"]["file"])
    prep = next(c for c in store.load(nb)["cells"] if c["tool"] == "prepare")
    part = Path(path).with_name(Path(path).stem + ".part.h5ad")

    real, stop = working.os.replace, {"on": True}

    def stopped(src, dst):
        if stop["on"] and str(src).endswith(".part.h5ad"):
            raise OSError("stopped before the rename")
        return real(src, dst)

    # A real Prepare, through the runner, that never gets to rename its copy.
    monkeypatch.setattr(working.os, "replace", stopped)
    client.post(f"{API}/{nb}/cells/{prep['id']}/run", json={})
    _idle(300)
    stop["on"] = False
    assert lineage.workspace_sections(v1["lineage"]["file"]) == before
    cells = _cells(client, nb)
    assert cells[clus]["state"] == "done" and cells[comp]["state"] == "done"

    # The process dies before the rename: reconcile removes the half-made copy and says the data is unchanged.
    part.write_bytes(b"half")
    document = store.load(nb)
    target = next(c for c in document["cells"] if c["id"] == prep["id"])
    store.put_run(nb, {"run_id": "run_prep_dead", "cell_id": prep["id"], "status": "running", "version": 3,
                       "started_at": 1.0})
    target["job_id"] = "job_gone"
    store.save(document)
    notebooks._SWEPT = False
    _ok(client.get(API))  # the first list after a start reconciles every notebook
    assert not part.exists()
    cells = _cells(client, nb)
    assert cells[clus]["state"] == "done" and cells[comp]["state"] == "done"
    assert "The data is as it was before" in cells[prep["id"]]["interrupted"]["message"]
    dead = next(r for r in store.runs(nb, prep["id"]) if r["run_id"] == "run_prep_dead")
    assert dead["status"] == "failed" and dead["error"]["code"] == "interrupted"


def test_a_run_stopped_half_way_puts_back_another_steps_record_it_rewrote(client, tmp_path):  # noqa: F811
    """Cell types rescales into Gate's `uns:gates` on its way. A first Cell types run (nothing of its own to keep)
    killed after that write left the Gate step out of date, with nothing to put back and its Done greyed out
    (2026-12-11): the sections a run rewrites in passing are kept before it starts, and put back if it stops."""
    path = _h5ad(tmp_path / "w.h5ad")
    with h5py.File(path, "r+") as root:
        root["uns"].create_dataset("gates_note", data=np.arange(5.0))
    before = _stamps(path, ["uns:gates_note"])["uns:gates_note"]
    sections = ["uns:gates_note", "obs:celltypes"]
    shared = commit.keep_shared(path, sections, None, tmp_path / "before" / "run_x")
    assert shared and versions.sections_of(shared) == ["uns:gates_note"]
    writing = commit.begin(path, run_id="run_x", notebook_id="nb", cell_id="c", sections=sections, shared=shared)
    assert writing is not None
    with h5py.File(path, "r+") as root:
        root["uns/gates_note"][:] = 9.0
    out = commit.recover(writing.ws, path, writing.record)
    assert out["left"] == [] and "uns:gates_note" not in out["dropped"]
    assert _stamps(path, ["uns:gates_note"])["uns:gates_note"] == before
    # Nothing of the copy is left behind.
    assert not (tmp_path / "before" / "run_x").exists()
    # A run that finishes leaves no copy either.
    shared = commit.keep_shared(path, sections, None, tmp_path / "before" / "run_y")
    commit.begin(path, run_id="run_y", notebook_id="nb", cell_id="c", sections=sections, shared=shared).commit()
    assert not (tmp_path / "before" / "run_y").exists()
