"""Every write is a run, and the runner and the page stay in step (proposal
A6 and A10, WP09). Label cells and Sample details as recorded pseudo-step
runs; Regions as the only writer of region columns; Across radii recorded;
gate thresholds kept with a Cell types run; atomic enqueue; write jobs that
record their own result; cached figures without the runner; Cancel during
Prepare; a clean quit; the notebook revision on every op and Run. Each test
names the finding it covers.
"""

from __future__ import annotations

import os
import threading
import time

import numpy as np
import pytest

from plexora.plugins.scimap.server import (
    commit, errors, figures, gates, lineage, notebooks, pseudo, runner, sharing, store, tools, working)

# -- no SCIMAP Pro needed ------------------------------------------------------------


def _blocker():
    """A runner job that holds the runner until released."""
    release = threading.Event()
    started = threading.Event()

    def work(job):
        started.set()
        release.wait(30)
        return True
    job = runner.submit(runner.Job("test", work, label="blocker"))
    assert started.wait(10)
    return job, release


def test_qa_data_09_cancel_stops_work_inside_interruptible_at_once():
    spins = []

    def work(job):
        with runner.interruptible(job):
            while True:  # a long write that never says a stage
                spins.append(1)
                sum(range(200))
    job = runner.submit(runner.Job("test", work, label="long"))
    deadline = time.time() + 10
    while not spins and time.time() < deadline:
        time.sleep(0.01)
    assert runner.cancel(job.id)
    state = runner.wait(job.id, 10)
    assert state["status"] == "cancelled"
    # The runner goes on with the next job.
    assert runner.wait(runner.submit(runner.Job("test", lambda j: 7)).id, 10)["status"] == "done"


def test_qa_data_09_a_cancel_after_the_stoppable_part_waits_for_the_end():
    steps = []

    def work(job):
        guard = runner.interruptible(job)
        with guard:
            guard.close()
            steps.append("renamed")
            time.sleep(0.3)  # cancel arrives here: not raised mid-way
            steps.append("finished")
        job.check()
    job = runner.submit(runner.Job("test", work))
    while not steps:
        time.sleep(0.01)
    runner.cancel(job.id)
    assert runner.wait(job.id, 10)["status"] == "cancelled"
    assert steps == ["renamed", "finished"]


def test_qa_state_05_quit_stops_the_runner_and_leaves_without_finalising(monkeypatch):
    import atexit

    ran, exits = [], []
    monkeypatch.setattr(atexit, "_run_exitfuncs", lambda: ran.append("atexit"))
    stuck = threading.Event()

    def deaf(job):  # a write that never checks for Cancel
        stuck.wait(30)
    job = runner.submit(runner.Job("test", deaf))
    time.sleep(0.1)
    real_stop = runner.stop
    monkeypatch.setattr(runner, "stop", lambda timeout=None: real_stop(0.3))
    try:
        runner._at_exit(exit_fn=exits.append)  # noqa: SLF001
        assert exits == [0] and ran == ["atexit"]
        assert job.cancel_requested
        with pytest.raises(notebooks.RunError):
            runner.submit(runner.Job("test", lambda j: 1))
    finally:
        stuck.set()
        runner.wait(job.id, 10)
        runner._stopping.clear()  # noqa: SLF001
    # A runner that stops in time ends normally: no hard exit.
    exits.clear()
    runner._at_exit(exit_fn=exits.append)  # noqa: SLF001
    runner._stopping.clear()  # noqa: SLF001
    assert exits == []


def test_qa_state_05_a_lock_held_by_another_program_is_said_so():
    exc = OSError(35, "Unable to synchronously open file (unable to lock file, errno = 35)", "/x/data.h5ad")
    err = errors.translate(exc, log=False)
    assert err.code == "busy" and "Another program has data.h5ad open" in err.message
    assert err.detail["reason"] == "locked_elsewhere"
    # While a step of this Plexora runs, it is that step.
    job, release = _blocker()
    try:
        assert "Another step is writing" in errors.translate(exc, log=False).message
    finally:
        release.set()
        runner.wait(job.id, 10)


def test_a6_a_cell_types_run_keeps_the_gate_thresholds(monkeypatch):
    from plexora import api
    from plexora.plugins.gating.server import model
    from plexora.plugins.scimap.server import install
    from plexora.plugins.scimap.tests.test_first_analysis_tools import WORK

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": "CD3"}, {"channel": "CD4"}], True, "r"))
    monkeypatch.setattr(api, "project_data", lambda project: project)
    monkeypatch.setattr(model, "active_gates", lambda ds: {"CD3": (0.5, 9.0), "CD4": (1.25, 8.0)} if ds == "a"
                        else {"CD3": (0.75, 9.0)})
    # Stored rows exist, so gates._gates_of reads the ranges.
    monkeypatch.setattr(model, "gate_rows", lambda ds: [{"channel": "stored"}])
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, {**WORK, "images": ["a", "b"]},
                          doc, "c1")
    # Only the markers the rules use, per image, as they were when it ran.
    assert eff["gate_thresholds"] == {"a": {"CD3": [0.5, 9.0]}, "b": {"CD3": [0.75, 9.0]}}


def test_principles_19_across_radii_uses_the_steps_permutations_and_unit():
    eff = {"label": "x", "inputs": {"source": "groups"},
           "kwargs": {"phenotype": "groups", "nPerms": 250, "randomState": 7}}
    call = figures.compute_call("interaction", eff, {"coordinate_unit": "um", "image_column": "imageid"})
    assert call["key"] == "sp.spatialColocalization"
    assert call["kwargs"]["nPerms"] == 250 and call["kwargs"]["randomState"] == 7
    assert call["unit"] == "µm" and "radii in µm" in figures.compute_text(call)


def test_beginner_r4_12_pseudo_steps_have_stable_routable_ids():
    doc = {"cells": []}
    made = pseudo.step(doc, "label_cells", "hand")
    assert store.valid_cell_id(made["id"]) and made["id"] == pseudo.step_id("label_cells", "hand")
    assert pseudo.step(doc, "label_cells", "hand") is made and len(doc["pseudo"]) == 1
    assert not pseudo.drawn_by_hand(doc, "hand")
    made["run"] = {"drawn_by_hand": True}
    assert pseudo.drawn_by_hand(doc, "hand")


# -- with SCIMAP Pro, through the page's routes ---------------------------------------------

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, _wait, client  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_working_files import _cells, _first, _idle, _obs, _refused  # noqa: E402

API = "/plugins/scimap/api/notebooks"


def _bits(mask):
    return np.packbits(mask, bitorder="little").tobytes()


def test_architecture_06_four_runs_at_once_queue_the_step_once(client):
    nb, clus, _comp = _first(client)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    job, release = _blocker()  # so all four requests meet a queued step
    answers = []

    def post():
        answers.append(client.post(f"{API}/{nb}/cells/{clus}/run", json={}).status_code)
    try:
        threads = [threading.Thread(target=post) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        release.set()
    assert sorted(answers) == [200, 400, 400, 400], answers
    _wait(client, nb, clus)
    known = [r["version"] for r in notebooks._versions(nb, clus)]  # noqa: SLF001
    assert len(known) == len(set(known)) == 2


def test_qa_state_06_a_run_from_a_stale_form_is_refused_and_the_stamp_moves(client):
    nb, clus, comp = _first(client)
    _idle()
    seen = _ok(client.get(f"{API}/{nb}"))["view"]["notebook"]["revision"]
    # Tab A changes the clustering; tab B still shows the old form.
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}],
                                          "revision": seen}))
    stamp = _ok(client.get(f"/plugins/scimap/api/stamp?notebook={nb}"))
    assert stamp["revision"] == store.load(nb)["revision"] > seen
    stale = client.post(f"{API}/{nb}/cells/{clus}/run", json={"revision": seen})
    assert stale.status_code == 409 and stale.get_json()["error"] == "stale_revision"
    edit = client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 5}}],
                                             "revision": seen})
    assert edit.status_code == 409
    # A step nobody else touched takes the edit: a run finishing in between
    # never refuses one.
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": comp, "params": {}}],
                                          "revision": seen}))
    # Reloaded, the form shows k = 3 and its Run goes ahead.
    fresh = _ok(client.get(f"{API}/{nb}"))["view"]["notebook"]
    assert next(c for c in fresh["cells"] if c["id"] == clus)["params"]["k"] == 3
    _run(client, nb, clus, revision=fresh["revision"])


def test_architecture_08_a_reader_queues_the_regions_run_first_and_never_writes_regions(client, monkeypatch):
    nb, clus, comp = _first(client)
    _idle()
    regions = "c_0e910a11"
    store.mutate(nb, lambda d: d["cells"].insert(1, {
        "id": regions, "tool": "regions", "params": {}, "folder": "02-regions",
        "run": {"status": "done", "run_id": "run_regions1", "version": 1,
                "effective": {"key": "hl.syncFromViewer", "label": None, "kwargs": {}}}}))
    monkeypatch.setattr(notebooks, "_stale_regions", lambda doc, work, eff, cid: [regions] if cid == comp else [])
    queued = []
    monkeypatch.setattr(runner, "submit", lambda job, front=False: queued.append((job.cell_id, job.label)) or job)
    real = notebooks._effective_now  # noqa: SLF001
    monkeypatch.setattr(notebooks, "_effective_now",
                        lambda doc, cid, tid, *a, **k: real(doc, cid, tid, *a, **k) if cid != regions
                        else {"key": "hl.syncFromViewer", "kwargs": {}, "label": None})
    notebooks.run_cell(nb, comp)
    assert [q[0] for q in queued] == [regions, comp]
    assert "following the viewer" in queued[0][1]
    # The reader's own call carries no Regions calls of its own.
    eff = real(store.load(nb), comp, "composition")
    assert not any(b.get("key") == "hl.syncFromViewer" for b in eff.get("before") or [])
    assert not hasattr(notebooks, "_regions_first")


def test_rc_6_and_beginner_r4_12_a_hand_label_is_a_label_cells_run(client):
    nb, _clus, _comp = _first(client)
    _idle()
    path = store.load(nb)["working"]["path"]
    n = int(notebooks.work_of(store.load(nb))["n_cells"])
    first = np.zeros(n, dtype=bool)
    first[:10] = True
    out = notebooks.label_cells(nb, "hand", "tumour", _bits(first))
    view = _ok(client.get(f"{API}/{nb}"))["view"]
    [step] = view["pseudo"]
    assert step["name"] == "Label cells" and step["version"] == 1 and step["drawn_by_hand"]
    assert view["drawn_by_hand"] == ["hand"]
    # The bridge names the run that wrote the column.
    record = commit.workspace(path).read()["sections"]["obs:hand"]
    assert lineage.describe_writer(record, store.load(nb)) == "Label cells v1"
    second = first.copy()
    second[10:20] = True
    notebooks.label_cells(nb, "hand", "stroma", _bits(second & ~first))
    notebooks.undo_label(nb)
    hist = _ok(client.get(f"{API}/{nb}/cells/{step['id']}/history"))["history"]
    rows = {r["version"]: r for r in hist["versions"]}
    assert sorted(rows) == [1, 2, 3] and rows[2]["parent"] == 1 and rows[3]["parent"] == 2
    assert rows[1]["call"].startswith("sm.tl.labelCells(adata, cells='cells.npz', value='tumour'")
    runs = {r["version"]: r for r in store.runs(nb, step["id"])}
    assert runs[3]["undoes"] and runs[3]["params"]["undo"] is True
    assert all(r["drawn_by_hand"] for r in runs.values())
    kept = np.load(store.notebook_dir(nb) / "pseudo" / "label_cells-hand" / "v1" / "cells.npz")
    assert kept["rows"].tolist() == list(range(10)) and int(kept["n"]) == n
    assert out["run_id"] == runs[1]["run_id"]
    # A record, not a step: it never runs and is never edited.
    with pytest.raises(notebooks.RunError):
        notebooks.run_cell(nb, step["id"])
    assert client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": step["id"],
                                                      "params": {}}]}).status_code == 400


def test_architecture_09_sample_details_reach_every_data_object_and_are_a_run(client):
    nb, _clus, _comp = _first(client)
    _idle()
    path = store.load(nb)["working"]["path"]
    sub = os.path.join(os.path.dirname(path), "subset-copy.h5ad")
    sharing.clone(path, sub)
    sharing.fresh_identity(sub)
    done = {"status": "done", "run_id": "run_x", "effective": {"inputs": {"by": "patient"}}}

    def setup(d):
        d.setdefault("data", []).append({"id": "d_sub0001", "name": "Some cells", "kind": "subset",
                                         "path": sub, "saved": True})
        d["cells"].append({"id": "c_reader01", "tool": "compare", "params": {}, "run": done, "stale": None})
    store.mutate(nb, setup)
    table = {"columns": ["patient"], "rows": {"tonsil": {"patient": "P7"}}}
    _ok(client.put(f"{API}/{nb}/samples", json={"samples": table}))
    assert set(_obs(path, "patient")) == {"P7"} and set(_obs(sub, "patient")) == {"P7"}
    reader = lambda: next(c for c in store.load(nb)["cells"] if c["id"] == "c_reader01")  # noqa: E731
    assert reader()["stale"]["reason"] == "The sample metadata changed."
    store.mutate(nb, lambda d: next(c for c in d["cells"] if c["id"] == "c_reader01").__setitem__("stale", None))
    # Saved again unchanged: nothing goes out of date.
    _ok(client.put(f"{API}/{nb}/samples", json={"samples": table}))
    assert reader()["stale"] is None
    view = _ok(client.get(f"{API}/{nb}"))["view"]
    [step] = view["pseudo"]
    assert step["name"] == "Sample details" and step["version"] == 2
    runs = {r["version"]: r for r in store.runs(nb, step["id"])}
    assert runs[1]["params"]["changed"] == ["patient"] and runs[2]["params"]["changed"] == []
    assert {w["data_id"] for w in runs[1]["written"]} == {"main", "d_sub0001"}
    assert runs[1]["effective"]["key"] == "tl.addMetadata"
    record = commit.workspace(path).read()["sections"]["obs:patient"]
    assert lineage.describe_writer(record, store.load(nb)).startswith("Sample details v")


def test_architecture_r2_03_make_current_records_itself_when_the_request_stops_waiting(client):
    nb, clus, _comp = _first(client)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": clus, "params": {"k": 3}}]}))
    _run(client, nb, clus)
    job, release = _blocker()
    try:
        view = notebooks.make_current(nb, clus, 1, timeout=0.05)  # gives up waiting at once
        assert any(j["kind"] == "restore" for j in view["running"])
    finally:
        release.set()
    _idle()
    assert notebooks._find(store.load(nb), clus)["run"]["version"] == 1  # noqa: SLF001


def test_a10_a_new_set_of_panels_drawn_before_never_waits_for_the_runner(client, monkeypatch):
    nb, _clus, comp = _first(client)
    _idle()
    body = notebooks.figures_for(nb, comp)
    plain = [f for f in body["figures"] if not f.get("error") and not f.get("needs_compute")]
    assert plain
    panels = [{"id": f["name"], "view": f["view"], "opts": f["opts"]} for f in plain[:1]]
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_views", "id": comp, "views": panels}]}))

    def no_runner(*a, **k):
        raise AssertionError("queued on the runner")
    monkeypatch.setattr(runner, "submit", no_runner)
    again = notebooks.figures_for(nb, comp)
    assert [f["view"] for f in again["figures"]] == [panels[0]["view"]]


def test_principles_19_across_radii_records_its_call_with_the_view(client):
    nb, _clus, _comp = _first(client)
    step = _add(client, nb, "interaction", {"source": "groups", "permutations": 50})
    _run(client, nb, step)
    entry = _ok(client.post(f"{API}/{nb}/cells/{step}/draw", json={"view": "radii", "opts": {}}))
    entry = entry.get("figure") or entry.get("view") or entry
    assert entry["compute"]["kwargs"]["nPerms"] == 50
    first, second = entry["call"].split("\n")
    assert first.startswith("sm.sp.spatialColocalization(") and second.startswith("sm.pl.spatialCooccurrence(")


def test_qa_data_09_cancel_during_prepare_stops_it_and_leaves_no_partial_file(client, monkeypatch, tmp_path):
    _idle()
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    nb, prep = made["notebook_id"], made["view"]["notebook"]["cells"][0]["id"]
    partial = tmp_path / "w.part.h5ad"
    started = threading.Event()

    def long_prepare(context, results_dir, *, sample=None, say=None, options=None, settle=None, previous=None, **_rest):
        partial.write_bytes(b"half")
        working._partial.path = partial  # noqa: SLF001
        started.set()
        while True:  # SCIMAP Pro's streamed write: no stage boundary for minutes
            sum(range(500))
    monkeypatch.setattr(working, "prepare", long_prepare)
    _ok(client.post(f"{API}/{nb}/cells/{prep}/run", json={}))
    assert started.wait(30)
    _ok(client.post(f"{API}/{nb}/cells/{prep}/cancel", json={}))
    _view, state = _wait(client, nb, prep, timeout=30)
    assert state == "cancelled" and not partial.exists()
