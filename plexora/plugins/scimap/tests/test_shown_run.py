"""WP21: reuse and the shown result.

A reuse needs the same call on the same inputs (every recorded read token's
content stamp), Run on an Out-of-date step always computes, a failed or
cancelled attempt never drops the last good result or its staleness, and a
revert clears what it outdated. Each test names the finding it covers.
"""

from __future__ import annotations

import time

import pytest

from plexora.plugins.scimap.server import lineage, notebooks, store

pytest.importorskip("scimappro")

from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, _wait, client  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_two_phase_commit import (  # noqa: E402
    API, _cells, _idle, _scramble, _setup)


def _history(client, nb, cell):
    return _ok(client.get(f"{API}/{nb}/cells/{cell}/history"))["history"]["versions"]


def _set(client, nb, cell, params):
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": cell, "params": params}]}))


# -- the reuse key (pure) ------------------------------------------------------------


def _tok(slot, name, stamp, producer=None, result_of=None):
    out = {"slot": slot, "name": name, "stamp": stamp}
    if producer:
        out.update(producer=producer, result_of=result_of)
    return out


def test_qa_r5_01_the_reuse_key_hashes_every_read_token_not_only_the_input_columns():
    kept = {"status": "done", "run_id": "r1", "identity": "same",
            "lineage": {"recorded": True, "file": "ws", "data": "main",
                        "reads": [_tok("obsp", "connectivities", "g1"), _tok("layers", "log", "L1"),
                                  _tok("obs", "groups", None, "c_k", "r_k1")]}}
    producer = {"id": "c_k", "tool": "cluster", "run": {"status": "done", "run_id": "r_k1"}}
    document = {"cells": [producer]}
    now = {"obsp:connectivities": {"stamp": "g1"}, "layers:log": {"stamp": "L1"}}
    record = {"run_id": "r2", "identity": "same"}
    assert lineage.same_identity([kept], record, document, lambda _f: now) == [kept]
    # The graph PCA & neighbors rebuilt: same call, other input.
    now["obsp:connectivities"] = {"stamp": "g2"}
    assert lineage.same_identity([kept], record, document, lambda _f: now) == []
    now["obsp:connectivities"] = {"stamp": "g1"}
    # A token without a stamp counts by its producer's result.
    producer["run"] = {"status": "done", "run_id": "r_k2"}
    assert lineage.same_identity([kept], record, document, lambda _f: now) == []
    # A run that recorded no reads cannot say: never reused.
    assert lineage.same_identity([{**kept, "lineage": dict(lineage.LEGACY)}], record, document,
                                 lambda _f: now) == []


# -- reuse never hides an outdated step ------------------------------------------------


def test_qa_r5_01_and_architecture_r5_01_pca_rerun_then_clustering_run_recomputes_and_is_done(client):
    _idle()
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    pca = _add(client, nb, "pca", {"components": 4})  # six markers: at most five components
    _run(client, nb, pca)
    clus = _add(client, nb, "cluster", {"method": "leiden", "resolution": 0.5, "label": "cl"})
    _, step = _run(client, nb, clus)
    assert any(t["slot"] == "obsp" for t in step["run"]["lineage"]["reads"]), step["run"]["lineage"]["reads"]

    _set(client, nb, pca, {"components": 2, "neighbors": 8})
    _run(client, nb, pca)
    assert _cells(client, nb)[clus]["state"] == "outdated"
    # Run with the same settings: computed on the new graph, and Done.
    _, step = _run(client, nb, clus)
    assert step["run"]["cache"]["kind"] == "computed"
    assert step["state"] == "done" and step["derived"]["state"] == "done"
    assert _history(client, nb, clus)[-1]["how"].startswith("Computed")

    # A settings round trip on the new graph reuses, and says why.
    _set(client, nb, clus, {"resolution": 1.0})
    _run(client, nb, clus)
    _set(client, nb, clus, {"resolution": 0.5})
    _, step = _run(client, nb, clus)
    assert step["run"]["cache"] == {"kind": "reused", "from": 2}
    assert _history(client, nb, clus)[-1]["how"] == "Reused v2 (same inputs)"
    # v1 (same call, old graph) is never the one put back.
    assert step["state"] == "done"


def test_qa_r5_01_an_outside_edit_of_the_input_column_makes_find_markers_recompute(client):
    nb, clus, comp, v1, path = _setup(client)
    markers = _add(client, nb, "markers", {"source": "groups"})
    _run(client, nb, markers)
    _idle()
    _scramble(path)
    # No Check again: the run itself sees the write that bypassed the bridge.
    _, step = _run(client, nb, markers)
    assert step["run"]["cache"]["kind"] == "computed"
    assert step["state"] == "done"
    assert not _history(client, nb, markers)[-1]["how"].startswith("Reused")


# -- the result on show ------------------------------------------------------------------


def test_architecture_r5_02_two_failed_reruns_in_a_row_keep_the_good_result_on_show(client, monkeypatch):
    nb, clus, comp, v1, path = _setup(client)
    _set(client, nb, clus, {"k": 3})
    _run(client, nb, clus)  # v2, the good result

    def fails(*_args, **_kwargs):
        raise notebooks.RunError("internal_error", "nonsense method")

    monkeypatch.setattr(notebooks, "_calls", fails)
    _set(client, nb, clus, {"k": 5})
    for _ in range(2):
        _ok(client.post(f"{API}/{nb}/cells/{clus}/run", json={}))
        _, state = _wait(client, nb, clus)
        assert state == "failed"
    cell = next(c for c in store.load(nb)["cells"] if c["id"] == clus)
    assert cell["run"]["status"] == "failed"
    assert cell["run"]["previous"]["version"] == 2 and "previous" not in cell["run"]["previous"]
    shown = _cells(client, nb)[clus]
    assert shown["version"] == 2 and shown["showing"] == "Showing v2 (v4 failed)"
    assert shown["derived"]["state"] == "done"
    assert shown["chips"] and not any("5" == c.split()[-1] for c in shown["chips"])
    result = _ok(client.get(f"{API}/{nb}/cells/{clus}/result"))["result"]
    assert result


def test_architecture_r5_02_a_reader_still_names_a_producer_whose_last_attempt_failed():
    clus_run = {"status": "done", "run_id": "r_k2", "finished_at": 1_700_000_000.0,
                "effective": {"key": "tl.cluster", "label": "groups"},
                "lineage": {"recorded": True, "file": "ws", "data": "main", "reads": [],
                            "writes": [_tok("obs", "groups", "g2")]}}
    clus = {"id": "c_k", "tool": "cluster", "params": {}, "stale": None,
            "run": {"status": "failed", "run_id": "r_k3", "error": {"message": "x"}, "previous": clus_run}}
    comp_run = {"status": "done", "run_id": "r_c", "effective": {"key": None, "label": "groups"},
                "lineage": {"recorded": True, "file": "ws", "data": "main", "writes": [],
                            "reads": [_tok("obs", "groups", "g1", "c_k", "r_k1")]}}
    comp = {"id": "c_c", "tool": "composition", "params": {}, "stale": None, "run": comp_run}
    document = {"cells": [clus, comp]}
    assert lineage.producer(document, "groups")[0] is clus
    derived = lineage.derive(comp, document, {}, lambda _f: {"obs:groups": {"stamp": "g2"}})
    assert derived["state"] == "outdated" and derived["cause"].startswith("Clustering was rerun at ")


def test_qa_r5_07_a_cancelled_attempt_leaves_the_step_outdated_with_the_shown_settings(client):
    nb, clus, comp, v1, path = _setup(client)
    _set(client, nb, clus, {"k": 3})
    _run(client, nb, clus)
    before = _cells(client, nb)[comp]
    assert before["state"] == "outdated"
    shown_chips = before["chips"]
    # An attempt at Composition with other settings, cancelled before it wrote.
    doc = store.load(nb)
    target = next(c for c in doc["cells"] if c["id"] == comp)
    attempt = {"run_id": "run_cancelled", "cell_id": comp, "tool": "composition", "status": "cancelled",
               "version": 2, "started_at": time.time(), "finished_at": time.time(),
               "effective": {**target["run"]["effective"], "kwargs": {"normalize": False}}}
    notebooks._finish(nb, comp, attempt)
    after = _cells(client, nb)[comp]
    assert after["state"] == "outdated"
    assert after["stale"]["reason"] == before["stale"]["reason"]
    assert after["showing"] == "Showing v1 (v2 was cancelled)"
    assert after["version"] == 1 and after["chips"] == shown_chips


def test_architecture_r5_04_make_current_back_to_the_read_version_clears_the_reader(client):
    nb, clus, comp, v1, path = _setup(client)
    _set(client, nb, clus, {"k": 3})
    _run(client, nb, clus)
    assert _cells(client, nb)[comp]["state"] == "outdated"
    _ok(client.post(f"{API}/{nb}/cells/{clus}/current", json={"version": 1}))
    shown = _cells(client, nb)[comp]
    assert shown["state"] == "done", shown.get("stale")
    assert next(c for c in store.load(nb)["cells"] if c["id"] == comp)["stale"] is None


def test_architecture_r5_04_a_reuse_back_to_the_read_version_clears_the_reader(client):
    nb, clus, comp, v1, path = _setup(client)
    _set(client, nb, clus, {"k": 3})
    _run(client, nb, clus)
    _set(client, nb, clus, {"k": 4})
    _, step = _run(client, nb, clus)
    assert step["run"]["cache"] == {"kind": "reused", "from": 1}
    assert _cells(client, nb)[comp]["state"] == "done"
