"""WP34: the export, the .scimap bundle and the draw queue.

The exported script types cells with the gates a Cell types run stored
(ARCHITECTURE-R5-09, POWER-USER-R2-01); the bundle carries the Label cells
runs and their cells, and import reads results/columns.csv back
(ARCHITECTURE-13, QA-STATE-09); identical draws share one job and a draw no
request waits on is dropped (ARCHITECTURE-R5-07, QA-DATA-09). Each test names
the finding it covers.
"""

from __future__ import annotations

import base64
import io
import json
import threading
import time
import zipfile
import zlib

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import export, gates, notebooks, runner, store, tools
from plexora.plugins.scimap.server.adapter import RunError

# -- the exported script's gates -------------------------------------------------------


def _celltypes_effective(monkeypatch, active, params=None):
    from plexora import api
    from plexora.plugins.gating.server import model
    from plexora.plugins.scimap.server import install
    from plexora.plugins.scimap.tests.test_first_analysis_tools import WORK

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": "CD3"}, {"channel": "CD4"}], True, "r"))
    monkeypatch.setattr(api, "project_data", lambda project: project)
    monkeypatch.setattr(model, "active_gates", lambda ds: dict(active[ds]))
    monkeypatch.setattr(gates, "logged", lambda document: {"a": True, "b": True})  # as _rows_of says above
    # Stored rows exist, so gates._gates_of reads the ranges.
    monkeypatch.setattr(model, "gate_rows", lambda ds: [{"channel": "stored"}])
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    return tools.effective("celltypes", params or {"rules": [{"name": "T", "pos": ["CD3"]}]},
                           {**WORK, "images": ["a", "b"]}, doc, "c1")


def _frame_of(lines):
    [line] = [x for x in lines if x.startswith("adata.uns['gates'] = ")]
    return eval(line.split(" = ", 1)[1], {"pd": pd})  # noqa: S307 -- the script's own literal


def test_architecture_r5_09_export_after_a_gate_change_writes_the_runs_thresholds(monkeypatch):
    active = {"a": {"CD3": (0.5, 9.0), "CD4": (1.25, 8.0)}, "b": {"CD3": (0.75, 9.0)}}
    eff = _celltypes_effective(monkeypatch, active)
    run = {"run_id": "r1", "effective": eff}
    # The gates move after the run; the file's uns['gates'] would now say 2.0.
    active["a"]["CD3"] = (2.0, 9.0)

    def file_gates(_work):
        raise AssertionError("read the working file's gates")
    monkeypatch.setattr(export, "_gates_frame", file_gates)
    lines = export._call_lines({"tool": "celltypes"}, run, {"path": "/nowhere.h5ad"})  # noqa: SLF001
    assert "# The gates this run named its cells with, as Plexora stored them with the run." in lines
    frame = _frame_of(lines)
    assert frame.index.tolist() == ["CD3"] and frame.columns.tolist() == ["a", "b"]
    assert frame.loc["CD3", "a"] == 0.5 and frame.loc["CD3", "b"] == 0.75
    # The gates line comes before the rescale that reads it.
    keys = [i for i, x in enumerate(lines) if x.startswith(("adata.uns['gates']", "sm.pp.rescale"))]
    assert lines[keys[0]].startswith("adata.uns['gates']") and len(keys) == 2


def test_power_user_r2_01_a_cell_types_run_from_before_wp09_reads_the_file_and_says_so(monkeypatch):
    eff = _celltypes_effective(monkeypatch, {"a": {"CD3": (0.5, 9.0)}, "b": {"CD3": (0.75, 9.0)}})
    eff.pop("gate_thresholds")
    monkeypatch.setattr(export, "_gates_frame", lambda work: "pd.DataFrame()")
    lines = export._call_lines({"tool": "celltypes"}, {"run_id": "r0", "effective": eff}, {"path": "/x.h5ad"})  # noqa: SLF001
    note = [x for x in lines if "before Plexora kept its gates with the run" in x]
    assert note and lines[lines.index(note[0]) + 1] == "adata.uns['gates'] = pd.DataFrame()"


def test_architecture_r5_09_the_automatic_route_keeps_every_gate_it_read(monkeypatch):
    from plexora.plugins.scimap.server import phenostep

    monkeypatch.setattr(phenostep, "strict", lambda p: True)
    monkeypatch.setattr(phenostep, "auto", lambda p: True)
    monkeypatch.setattr(phenostep, "plan_kwargs", lambda *a, **k: {"label": "phenotype"})
    # Automatic reads markers with no gate here, so it runs only once GMM gates were chosen for them.
    monkeypatch.setattr(phenostep, "auto_reads", lambda work, p: ["CD3", "CD4", "CD8"])
    with pytest.raises(ValueError, match="Use GMM gates"):
        _celltypes_effective(monkeypatch, {"a": {"CD3": (0.5, 9.0)}, "b": {"CD3": (0.75, 9.0)}}, params={"auto": True})
    eff = _celltypes_effective(monkeypatch, {"a": {"CD3": (0.5, 9.0), "CD4": (1.25, 8.0)}, "b": {"CD3": (0.75, 9.0)}},
                               params={"auto": True, "ungated": "gmm"})
    assert eff["gate_thresholds"] == {"a": {"CD3": [0.5, 9.0], "CD4": [1.25, 8.0]}, "b": {"CD3": [0.75, 9.0]}}
    frame = _frame_of(export._call_lines({"tool": "celltypes"}, {"run_id": "r", "effective": eff}, {}))  # noqa: SLF001
    assert frame.loc["CD4", "a"] == 1.25 and np.isnan(frame.loc["CD4", "b"])


def test_the_scripts_gates_are_on_the_scale_the_rescale_after_them_reads(monkeypatch):
    """A project gated with the log switch off keeps raw intensities; written as they were beside
    pp.rescale(log=True), the script named three cells in four differently from the notebook."""
    eff = _celltypes_effective(monkeypatch, {"a": {"CD3": (0.5, 9.0)}, "b": {"CD3": (0.75, 9.0)}})
    for step in eff["before"]:
        step["kwargs"]["log"] = True
    eff["gate_thresholds"] = {"a": {"CD3": [270.5, 9000.0]}, "b": {"CD3": [5.6, 9.0]}}
    for kept in ({"a": False, "b": True}, None):  # said by the run; and one made before it was kept
        eff["gate_logged"] = kept
        frame = _frame_of(export._call_lines({"tool": "celltypes"}, {"run_id": "r", "effective": eff}, {}))  # noqa: SLF001
        assert frame.loc["CD3", "a"] == pytest.approx(np.log1p(270.5))
        if kept:
            assert frame.loc["CD3", "b"] == 5.6


def test_a_script_never_writes_gates_into_a_running_plexora():
    """The gate step saves into the viewer's store; replayed elsewhere it stopped the script, and here it would
    have overwritten the gates."""
    eff = {"key": "tl.gateSummary", "kwargs": {"layer": "raw"}, "before": [
        {"key": "hl.syncToViewer", "kwargs": {"what": "gates"}},
        {"key": "hl.syncFromViewer", "kwargs": {"what": ["gates"]}}]}
    lines = export._call_lines({"tool": "gate"}, {"run_id": "r", "effective": eff}, {})  # noqa: SLF001
    assert not any("sm.hl" in x for x in lines if not x.startswith("#"))
    assert any(x.startswith("adata.uns['gates'] = ") for x in lines) and lines[-1].startswith("sm.tl.gateSummary(")


def test_a_script_uses_the_rois_in_the_file_when_plexora_is_not_open():
    eff = {"key": "tl.regions", "kwargs": {}, "before": [
        {"key": "hl.syncFromViewer", "kwargs": {"what": ["regions"], "regionsLabel": "ROI", "peer": "inprocess"}}]}
    text = "\n".join(export._call_lines({"tool": "regions"}, {"run_id": "r", "effective": eff}, {}))  # noqa: SLF001
    compile(text, "script", "exec")
    assert "peer" not in text and "if 'ROI' not in adata.obs:\n        raise" in text


# -- the .scimap bundle ----------------------------------------------------------------

from plexora.plugins.scimap.tests.test_scimap_flow import _ok, client  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_working_files import _first, _idle  # noqa: E402

API = "/plugins/scimap/api/notebooks"


def _bits(mask):
    return np.packbits(mask, bitorder="little").tobytes()


def _replayed(notebook_id):
    """`{column: [rows of each replayed Label cells run]}` from the script."""
    document = store.load(notebook_id)
    out = {}
    scope = {}
    exec(export._CELLS_HELPER, scope)  # noqa: S102, SLF001
    for column, step, runs in export._label_runs(document):  # noqa: SLF001
        for line in export._label_lines(document, column, step, runs):  # noqa: SLF001
            if line.startswith("sm.tl.labelCells(adata, cells=_cells("):
                packed, n = line.split("_cells(", 1)[1].split(")", 1)[0].rsplit(", ", 1)
                out.setdefault(column, []).append(np.flatnonzero(scope["_cells"](eval(packed), int(n))).tolist())  # noqa: S307
            assert "its cells were not kept" not in line
    return out


def _labelled(client):
    nb, _clus, _comp = _first(client)
    _idle()
    n = int(notebooks.work_of(store.load(nb))["n_cells"])
    lasso = np.zeros(n, dtype=bool)
    lasso[[3, 5, 8, 13]] = True
    notebooks.label_cells(nb, "hand", "tumour", _bits(lasso))
    return nb, [3, 5, 8, 13]


def test_architecture_13_a_bundle_round_trip_keeps_a_lasso_label(client):
    nb, rows = _labelled(client)
    _name, _kind, payload = export.build(nb, "scimap", "results")
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        names = zf.namelist()
        assert json.loads(zf.read("manifest.json"))["version"] == 2
        history = json.loads(zf.read("labels/runs.json"))
        assert "hand" in pd.read_csv(io.BytesIO(zf.read("results/columns.csv"))).columns
    [member] = [m for m in names if m.endswith(".npz")]
    assert member.startswith("labels/c_") and member.endswith("/v1.npz")
    assert "/" + str(store.notebook_dir(nb)) not in json.dumps(history)
    made = export.import_native(payload)
    # The import holds the run and its cells: the script replays the same lasso.
    assert _replayed(made["id"]) == {"hand": [rows]}
    [step] = [p for p in store.load(made["id"])["pseudo"] if p["tool"] == "label_cells"]
    assert [r["version"] for r in notebooks._versions(made["id"], step["id"])] == [1]  # noqa: SLF001
    # results/columns.csv is read back: kept with the notebook and named on it.
    kept = store.load(made["id"])["imported_columns"]
    assert kept["file"] == "imported/columns.csv" and "hand" in kept["columns"]
    assert (store.notebook_dir(made["id"]) / "imported" / "columns.csv").is_file()


def test_qa_state_09_import_reads_columns_csv_back_for_a_label_the_file_did_not_carry(client):
    nb, rows = _labelled(client)
    _name, _kind, payload = export.build(nb, "scimap", "results")
    # A file from before the bundle carried labels: no cells, no history, version 1.
    old = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(payload)) as src, zipfile.ZipFile(old, "w") as dst:
        for info in src.infolist():
            if info.filename.startswith("labels/"):
                continue
            body = src.read(info)
            if info.filename == "manifest.json":
                body = json.dumps({**json.loads(body), "version": 1}).encode()
            dst.writestr(info.filename, body)
    made = export.import_native(old.getvalue())
    assert _replayed(made["id"]) == {"hand": [rows]}


def test_qa_state_09_a_cells_file_outside_labels_or_not_cells_is_refused(client):
    for name, body in (("data/x.npz", b"x"), ("labels/c_0000000a/v1.npz", b"not a cells file")):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"format": export.FORMAT, "version": 2}))
            zf.writestr("notebook.json", json.dumps({"cells": []}))
            zf.writestr(name, body)
        with pytest.raises(RunError, match="unexpected"):
            export.import_native(buffer.getvalue())


# -- the draw queue --------------------------------------------------------------------


def _blocker():
    release = threading.Event()
    started = threading.Event()

    def work(job):
        started.set()
        release.wait(30)
        return True
    job = runner.submit(runner.Job("test", work, label="long step"))
    assert started.wait(10)
    return job, release


def test_architecture_r5_07_two_identical_draws_behind_a_long_step_make_one_job():
    drawn = []

    def draw(job):
        drawn.append(job.id)
        return {"figure": len(drawn)}
    _job, release = _blocker()
    answers = []

    def ask():
        answers.append(notebooks._on_runner("view", draw, "nb_wp34", "c_1", 20, key="nb_wp34:fig:r1:view"))  # noqa: SLF001
    try:
        threads = [threading.Thread(target=ask) for _ in range(2)]
        for t in threads:
            t.start()
        deadline = time.time() + 5
        shared = []
        while time.time() < deadline and not shared:
            shared = [j for j in list(runner._jobs.values())  # noqa: SLF001
                      if j.key == "nb_wp34:fig:r1:view" and j.waiters == 2]
            time.sleep(0.02)
        assert shared, "both requests wait on one job"
        assert len([j for j in runner.active("nb_wp34") if j["kind"] == "view"]) == 1
    finally:
        release.set()
    for t in threads:
        t.join(20)
    assert len(drawn) == 1 and answers == [{"figure": 1}, {"figure": 1}]


def test_architecture_r5_07_a_draw_no_request_waits_on_is_dropped():
    drawn = []
    _job, release = _blocker()
    try:
        with pytest.raises(RunError) as caught:
            notebooks._on_runner("view", lambda job: drawn.append(1), "nb_wp34b", "c_1", 0.3,  # noqa: SLF001
                                 key="nb_wp34b:fig:r1:view")
        assert caught.value.code == "busy"
        # Nobody is left to show it: it is out of the queue, not drawn later.
        assert not [j for j in runner.active("nb_wp34b") if j["kind"] == "view"]
    finally:
        release.set()
    assert runner.wait(runner.submit(runner.Job("test", lambda j: 1)).id, 10)["status"] == "done"
    assert drawn == []


def test_qa_data_09_a_figure_being_drawn_is_not_a_step_ahead():
    _job, release = _blocker()
    try:
        draw = runner.submit(runner.Job("view", lambda j: 1, notebook_id="nb_wp34c", cell_id="c_2", key="k"),
                             front=True)
        assert [j["kind"] for j in runner.active("nb_wp34c")] == ["view"]
        assert runner.active("nb_wp34c", draws=False) == []
    finally:
        release.set()
    assert runner.wait(draw.id, 10)["status"] == "done"


def test_a_file_that_keeps_one_matrix_is_rescaled_from_it(monkeypatch):
    """An h5ad with intensities in X and no raw could be gated but not named (2026-12-26)."""
    from plexora.plugins.scimap.tests import test_first_analysis_tools as first

    active = {"a": {"CD3": (0.5, 9.0)}, "b": {"CD3": (0.75, 9.0)}}
    for logged in (True, False):
        monkeypatch.setattr(first, "WORK", {**first.WORK, "raw": False, "x_logged": logged, "layers": ["X"]})
        before = _celltypes_effective(monkeypatch, active)["before"]
        sync = next(b for b in before if b["key"] == "hl.syncFromViewer")["kwargs"]
        rescale = next(b for b in before if b["key"] == "pp.rescale")["kwargs"]
        # Read as it is when it is logged already; the gates are brought to the same scale.
        assert sync["layer"] == rescale["layer"] == "X" and sync["log"] == rescale["log"] == (not logged)
    monkeypatch.setattr(first, "WORK", {**first.WORK, "x_centred": True})
    with pytest.raises(ValueError, match="centred"):
        _celltypes_effective(monkeypatch, active)
