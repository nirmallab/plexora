"""The Plexora Notebook's usage counts (plugins/scimap/server/usage.py): a step's
run is told once, when it ends; a flow's steps once a visit; what became of a
suggestion when the person leaves or exports; and nothing at all with telemetry
off. Over the routes the page uses, with the real SCIMAP Pro."""

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import plexora

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import store, usage  # noqa: E402
from plexora.plugins.scimap.server.adapter import RunError  # noqa: E402
from plexora.plugins.scimap.tests.test_scimap_flow import (  # noqa: E402, F401 - fixture
    _add, _ok, _run, _wait, client)

ROOT = Path(__file__).resolve().parents[1]
API = "/plugins/scimap/api/notebooks"


@pytest.fixture()
def on(telemetry_enabled, monkeypatch):
    t, _fake = telemetry_enabled
    monkeypatch.setenv("PLEXORA_TELEMETRY", "standard")
    t.start(plexora.app, "terminal", upload=False)
    usage._reset_for_tests()
    yield t
    usage._reset_for_tests()


def rows(t, event):
    t.sync()
    t.sync()
    counters, records = t.queue.snapshot(limit=100000)
    return ([(json.loads(row[3]), row[5]) for row in counters if row[1] == event]
            + [(json.loads(row[-2]), 1) for row in records if row[-3] == event])


def uses(t, feature):
    return sum(n for dims, n in rows(t, "feature.use") if dims["feature"] == feature)


def runs(t, feature="notebook.step.run"):
    return [dims for dims, n in rows(t, "feature.run") for _ in range(n) if dims["feature"] == feature]


def told_of(t, tool, n):
    """The runs of `tool`, once there are `n`: a step reads as done a moment before its run is told."""
    end = time.time() + 10
    while True:
        found = [d for d in runs(t) if d["tool"] == tool]
        if len(found) >= n or time.time() > end:
            return found
        time.sleep(0.05)


def moves(t, flow):
    return sorted((d["from"], d["to"]) for d, _n in rows(t, "feature.flow") if d["flow"] == flow)


def decisions(t, algorithm):
    return [d for d, n in rows(t, "algorithm.decision") for _ in range(n) if d["algorithm"] == algorithm]


def _book(client):
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    return made["notebook_id"], made["view"]["notebook"]["cells"][0]["id"]


def test_a_visit_from_opening_to_export(client, on):
    nb, prepare = _book(client)
    assert uses(on, "notebook.book.create") == 1
    _run(client, nb, prepare)
    cluster = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    assert uses(on, "notebook.step.add") == 1
    _run(client, nb, cluster)
    told = told_of(on, "tl.cluster", 1)
    assert len(told) == 1, runs(on)
    assert (told[0]["outcome"], told[0]["rerun"], told[0]["driver"]) == ("ok", False, "ui")
    assert told[0]["cells"] == "1k", "a band, not 3,000"

    result = _ok(client.get(f"{API}/{nb}/cells/{cluster}/result"))["result"]
    ids = [g["id"] for g in result["groups"]]
    name = _add(client, nb, "name_groups", {"source": "kmeans_k4", "names": {ids[0]: "SECRET lineage"}})
    _run(client, nb, name)
    told_of(on, "tl.rename", 1)
    assert client.get(f"{API}/{nb}/cells/{cluster}/figures/heatmap.png").status_code == 200
    assert [(d["outcome"], d["format"]) for d in runs(on, "notebook.result.export")] == [("ok", "png")]

    # Each move once, in the order it was made; the page gone for good ends the visit.
    client.post(f"{API}/{nb}/usage", json={"event": "left"})
    usage.sweep()
    assert ("export", "completed") not in moves(on, "analysis"), "a page gone for a moment is no end"
    usage.sweep(time.monotonic() + usage.GRACE + 1)
    assert moves(on, "analysis") == sorted([("open", "cluster"), ("cluster", "name"), ("name", "export"),
                                            ("export", "completed")])
    everything = json.dumps([rows(on, e) for e in ("feature.use", "feature.run", "feature.flow",
                                                   "algorithm.decision", "feature.friction")])
    for word in ("SECRET", "tonsil", "kmeans_k4", nb, "CD20"):
        assert word not in everything, word


def test_a_rerun_says_so_and_a_deleted_step_is_undone(client, on):
    nb, prepare = _book(client)
    _run(client, nb, prepare)
    cluster = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    _run(client, nb, cluster)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": cluster, "params": {"seed": 3}}]}))
    _run(client, nb, cluster)
    told = told_of(on, "tl.cluster", 2)
    assert sorted(d["rerun"] for d in told) == [False, True]
    assert uses(on, "notebook.step.add") == 1, "a change of settings is no new step"
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "remove_cell", "id": cluster}]}))
    assert uses(on, "notebook.step.delete") == 1


def test_a_run_turned_away_is_one_refusal_and_a_question_is_none(client, on):
    nb, _prepare = _book(client)
    cell = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    refused = client.post(f"{API}/{nb}/cells/{cell}/run", json={})
    assert refused.status_code >= 400, "nothing is prepared"
    assert [d["outcome"] for d in runs(on)] == ["refused"]

    def told(code, **detail):
        before = len(runs(on))
        usage.run_refused(nb, cell, RunError(code, "x", detail or None), initiated_by="viewer", auto=False)
        return len(runs(on)) - before

    assert told("busy") == 0 and told("invalid_input", reason="clash") == 0
    usage.run_refused(nb, cell, RunError("invalid_input", "x"), initiated_by="viewer", auto=True)
    assert len(runs(on)) == 1


def test_a_cancelled_run_is_told_as_cancelled(client, on):
    nb, prepare = _book(client)

    class Job:
        started_at, finished_at, error, status = None, time.time(), None, "cancelled"

    job = Job()
    document = store.load(nb)
    usage.run_of(job, document, document["cells"][0], initiated_by="viewer", auto=False)
    job.ended(job)
    assert [d["outcome"] for d in runs(on)] == ["cancelled"]
    other = Job()
    usage.run_of(other, document, document["cells"][0], initiated_by="viewer", auto=True)
    assert not hasattr(other, "ended"), "a run nobody asked for is not told"


def test_an_agent_moves_no_flow_and_is_told_as_the_agent(client, on):
    nb, _prepare = _book(client)
    usage.finish(nb)
    before = moves(on, "phenotype")
    token = on.driver.set("agent")
    try:
        usage.step(nb, "phenotype", "define")
    finally:
        on.driver.reset(token)
    assert moves(on, "phenotype") == before


def test_phenotyping_is_reviewed_only_after_a_run_and_left_is_abandoned(client, on):
    nb, _prepare = _book(client)
    post = lambda event: client.post(f"{API}/{nb}/usage", json={"event": event})  # noqa: E731
    for event in ("phenotype_open", "phenotype_define", "phenotype_define", "phenotype_check", "phenotype_review"):
        assert post(event).status_code == 204
    assert moves(on, "phenotype") == [("define", "check"), ("open", "define")]
    assert post("phenotype_run").status_code == 204, "a run is told by the run"
    assert moves(on, "phenotype") == [("define", "check"), ("open", "define")]
    usage.step(nb, "phenotype", "run")
    post("phenotype_review")
    post("phenotype_review")
    post("subset_tree")
    usage.finish(nb)
    assert ("run", "review") in moves(on, "phenotype") and ("review", "completed") in moves(on, "phenotype")
    assert moves(on, "subset_tree") == [("open", "abandoned")]


def test_suggested_names_are_judged_when_the_visit_ends_and_once(client, on):
    nb, _prepare = _book(client)
    was = {"0": {"outcome": "accepted", "rank": "1", "confidence": "high", "type": None},
           "1": {"outcome": "replaced", "rank": "other", "confidence": "low", "type": "my own SECRET type"},
           "2": {"outcome": "rejected", "rank": "none", "confidence": "none", "type": None}}
    for _ in range(2):
        with usage._lock:
            usage._visit(nb)["names"]["c9"] = dict(was)
        assert _ == 1 or decisions(on, "notebook.names") == [], "nothing while the person is still naming"
        usage.finish(nb)
        told = decisions(on, "notebook.names")
        assert sorted(d["outcome"] for d in told) == ["accepted", "rejected", "replaced"]
    assert {d["subject"] for d in told} <= {"none", "unrecognised"}
    assert "SECRET" not in json.dumps(told)


def test_the_names_a_run_used_against_the_names_suggested(monkeypatch):
    from plexora.plugins.scimap.server import notebooks

    records = [{"cluster": "0", "tier": "high", "name": "B cells", "candidates": [{"name": "B cells"}]},
               {"cluster": "1", "tier": "low", "name": "T cells",
                "candidates": [{"name": "T cells"}, {"name": "NK cells"}]},
               {"cluster": "2", "tier": "likely", "name": "Tumor", "candidates": [{"name": "Tumor"}]},
               {"cluster": "3", "tier": "high", "name": "Stroma", "candidates": [{"name": "Stroma"}]}]
    monkeypatch.setattr(notebooks, "data_id_of", lambda document, cell: "main")
    monkeypatch.setattr(notebooks, "_cluster_names", lambda *a: {"main": {"km": records}})
    effective = {"inputs": {"source": "km"}, "kwargs": {"rename": {"B cells": ["0"], "NK cells": ["1"], "Mine": ["2"]}}}
    out = usage.names_used({"id": "n"}, {}, effective)
    assert {k: (v["outcome"], v["rank"]) for k, v in out.items()} == {
        "0": ("accepted", "1"), "1": ("replaced", "2"), "2": ("replaced", "other"), "3": ("rejected", "none")}
    monkeypatch.setattr(notebooks, "_cluster_names", lambda *a: {})
    assert usage.names_used({"id": "n"}, {}, effective) is None


@pytest.mark.parametrize("fraction,band", [(0, "none"), (0.005, "<1"), (0.03, "1-5"), (0.1, "5-20"),
                                           (0.5, "20-50"), (0.9, ">50")])
def test_the_share_of_labels_changed_is_a_band(fraction, band):
    assert usage.band_pct(fraction) == band


def test_a_guide_is_started_finished_and_left_once_each(client, on):
    nb, _prepare = _book(client)
    catalog = _ok(client.get(f"{API}/{nb}/guide"))["catalog"]
    guide = catalog["guides"][0]["id"] if catalog["guides"] else next(iter(catalog["tools"].values()))["guide"]

    def save(*ops):
        _ok(client.put(f"{API}/{nb}/guide", json={"ops": [{"guide": guide, **op} for op in ops]}))

    counts = lambda: [uses(on, f"notebook.guide.{at}") for at in ("start", "finish", "leave")]  # noqa: E731
    save({"op": "start"})
    save({"op": "hide", "hidden": True})
    assert counts() == [1, 0, 0]
    save({"op": "exit"})
    assert counts() == [1, 0, 1]
    save({"op": "restart"}, {"op": "start"})
    save({"op": "exit", "finished": True})
    assert counts() == [2, 1, 1], "a restart saved with its start is one start"
    assert guide not in json.dumps(rows(on, "feature.use"))


def test_the_quality_review_is_followed_from_opening_to_applying(on):
    nb = "nb_review"
    usage.step(nb, "qc_review", "open")
    usage.findings_read(nb)
    usage.ops_done(nb, [{"op": "set_review"}])
    usage.findings_read(nb)
    usage.step(nb, "qc_review", "apply")
    usage.ended(nb, "qc_review")
    assert moves(on, "qc_review") == sorted([("open", "findings"), ("findings", "decide"), ("decide", "apply"),
                                             ("apply", "completed")])


def test_everything_works_with_telemetry_off(client):
    nb, prepare = _book(client)
    _run(client, nb, prepare)
    cluster = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    _run(client, nb, cluster)
    assert client.get(f"{API}/{nb}/cells/{cluster}/figures/heatmap.png").status_code == 200
    assert client.post(f"{API}/{nb}/usage", json={"event": "left"}).status_code == 204
    assert usage._visits == {}


def test_the_page_counts_each_gesture_once():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    probe = ROOT / "tests" / "js" / "telemetry_features_app_probe.mjs"
    done = subprocess.run([node, str(probe)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("ok  ") == 11, done.stdout
