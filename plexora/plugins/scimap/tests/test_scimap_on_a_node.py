"""A notebook on a project whose cell table a data node holds.

A real node process serves the table. Prepare fetches it once into the
notebook's results folder (`fetch.py`, through the node's `scimap.source`
stream), works on that copy as on any local table, and does not fetch it again
while the node's file is unchanged. The subset tree then counts on it like any
other notebook. Skipped without SCIMAP Pro.
"""

from __future__ import annotations

import json
import struct
import time

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests.helpers import ALL_CONFIRMED, csv_spec, project
from tests.node_harness import node_process, register  # noqa: F401 - fixture

sm = pytest.importorskip("scimappro")

MARKERS = ["CD3", "CD8", "PANCK"]
N = 1500


def _table(directory):
    rng = np.random.default_rng(3)
    frame = pd.DataFrame(rng.gamma(2.0, 30.0, (N, len(MARKERS))), columns=MARKERS)
    frame.insert(0, "CellID", np.arange(1, N + 1))
    frame["X_centroid"] = rng.uniform(0, 1000, N)
    frame["Y_centroid"] = rng.uniform(0, 1000, N)
    path = directory / "cells.csv"
    frame.to_csv(path, index=False)
    return path, frame


def _image(directory):
    import tifffile

    path = directory / "image.ome.tif"
    tifffile.imwrite(path, np.zeros((2, 256, 256), dtype=np.uint8))
    return path


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


def _run(client, nb, cell, timeout=300):
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/cells/{cell}/run", json={}))
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]
        step = next(c for c in view["notebook"]["cells"] if c["id"] == cell)
        if step["state"] not in ("queued", "running"):
            assert step["state"] == "done", (step.get("run") or {}).get("error")
            return view
        time.sleep(0.2)
    raise AssertionError("step did not finish")


@pytest.fixture
def remote(tmp_path, node_process):
    from plexora.nodes import attach_table

    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    served = tmp_path / "node"
    served.mkdir()
    path, frame = _table(served)
    node = node_process(f"table:cells={path}")
    register("testnode", node)
    spec = csv_spec(str(path), markers=MARKERS)
    project("remote", dataset=spec, confirmed=ALL_CONFIRMED, src=str(_image(tmp_path))).save()
    attach_table("remote", node="testnode", resource_id="cells")
    return frame


def test_a_node_table_is_fetched_once_and_worked_on_here(remote, tmp_path):
    from plexora.plugins.scimap.server import context, fetch

    assert context.table_of("remote")["on_node"] and context.table_of("remote")["fetch"]
    client = plexora.app.test_client()
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "remote"}))
    nb = made["notebook_id"]
    prepare = made["view"]["notebook"]["cells"][0]["id"]
    view = _run(client, nb, prepare)
    assert view["working"]["n_cells"] == N
    copy = fetch.copy_of("remote")
    assert copy and copy["node"] == "testnode" and copy["path"].endswith("cells.csv")
    assert pd.read_csv(copy["path"]).shape[0] == N
    assert context.table_of("remote")["fetched"]["path"] == copy["path"]

    # Prepare again: the node's file is unchanged, so nothing is fetched.
    _run(client, nb, prepare)
    assert fetch.copy_of("remote")["fetched_at"] == copy["fetched_at"]

    # The subset tree counts on it as on any table.
    tree = [{"id": "cd8", "parent": None, "name": "CD8 high", "expr": {"marker": "CD8", "min": 0}}]
    answer = client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/evaluate", json={"nodes": tree})
    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    raw = answer.get_data()
    (length,) = struct.unpack("<I", raw[4:8])
    meta = json.loads(raw[8:8 + length])
    assert meta["total"] == N and meta["nodes"]["cd8"]["kept"] == N


def test_a_node_without_the_operation_is_named(monkeypatch, remote):
    from plexora import api

    from plexora.plugins.scimap.server import fetch
    from plexora.plugins.scimap.server.adapter import RunError

    class Handle:
        class table:  # noqa: N801 -- the shape api.project_data returns
            @staticmethod
            def run(operation, payload):
                raise RuntimeError("no table operation named 'scimap.source_info' is registered")

    monkeypatch.setattr(api, "project_data", lambda name: Handle)
    with pytest.raises(RunError, match="Update Plexora on the data node testnode"):
        fetch.current("remote")
