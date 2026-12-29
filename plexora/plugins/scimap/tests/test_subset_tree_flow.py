"""The subset tree from start to finish, with the real SCIMAP Pro, over the
routes the Subset sheet uses: a tree saved, counted live (markers, any-of and
a drawn shape among the filters), one node put to use and built, a parent's
filter changed and the build said out of date, then the reason gone when the
filter is put back. Skipped where the installed SCIMAP Pro has no
`tl.subsetTree` (0.1.35).
"""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

import plexora
from plexora.server import plugins as plugin_registry

from plexora.plugins.scimap.tests.test_regions_flow import MARKERS, _ok, _run, _wait, client  # noqa: F401,E402

sm = pytest.importorskip("scimappro")
if not hasattr(sm.tl, "subsetTree"):  # pragma: no cover - the installed release is older
    pytest.skip("needs SCIMAP Pro 0.1.35 (tl.subsetTree)", allow_module_level=True)


def unpack(raw: bytes):
    assert raw[:4] == b"PXB1"
    (length,) = struct.unpack("<I", raw[4:8])
    meta = json.loads(raw[8:8 + length])
    start = 8 + length
    arrays = {a["name"]: np.frombuffer(raw, dtype=a["dtype"], count=a["length"], offset=start + a["offset"])
              for a in meta["arrays"]}
    return meta, arrays


TREE = [
    {"id": "hi", "parent": None, "name": "CD3 high", "expr": {"marker": "CD3", "min": 4.0}},
    {"id": "cd8", "parent": "hi", "name": "CD8 too", "expr": {"marker": "CD8", "min": 4.0}},
    {"id": "either", "parent": "hi", "name": "Either",
     "expr": {"any": [{"marker": "PANCK", "min": 4.5}, {"obs": "X_centroid", "max": 300}]}},
    {"id": "left", "parent": None, "name": "Left",
     "expr": {"polygon": [[0, 0], [500, 0], [500, 1000], [0, 1000]]}},
    {"id": "empty", "parent": "left", "name": "Same as left", "expr": None},
]


def chain(tree, key):
    nodes = {n["id"]: n for n in tree}
    parts = []
    while key is not None:
        if nodes[key]["expr"]:
            parts.append(nodes[key]["expr"])
        key = nodes[key]["parent"]
    return {"all": list(reversed(parts))}


def _evaluate(client, nb, nodes, **body):
    answer = client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/evaluate",
                         json={"nodes": nodes, **body})
    assert answer.status_code == 200, answer.get_data(as_text=True)[:400]
    return unpack(answer.get_data())


def _patch(client, nb, ops):
    return _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}", json={"ops": ops}))


def test_a_tree_is_counted_used_and_outdated_by_its_parent(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    view, _ = _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    path = view["working"]["path"]
    assert view["subsets"]["nodes"] == []

    # Counted from the page's tree, before anything is saved.
    meta, arrays = _evaluate(client, nb, TREE, selected="cd8",
                             describe=[{"node": "hi", "marker": "CD8", "bins": 12},
                                       {"node": None, "obs": "imageid"}])
    total = meta["total"]
    for node in TREE:
        expected = sm.tl.subset(path, where=chain(TREE, node["id"]), countOnly=True, streamData=False,
                                verbose=False, progress=False)
        assert meta["nodes"][node["id"]]["kept"] == expected, node["id"]
        assert meta["nodes"][node["id"]]["error"] is None
    assert meta["nodes"]["empty"]["kept"] == meta["nodes"]["left"]["kept"]
    mask = np.unpackbits(arrays["mask"], bitorder="little", count=total).astype(bool)
    assert int(mask.sum()) == meta["nodes"]["cd8"]["kept"]
    # The map opens on the image that holds the most of these cells.
    from plexora.plugins.scimap.server import results

    on = results.obs_column(path, "imageid").astype(str)[mask]
    names, counts = np.unique(on, return_counts=True)
    several = len(set(results.obs_column(path, "imageid").astype(str))) > 1
    assert (counts[list(names).index(meta["fullest"])] == counts.max()) if several else meta["fullest"] is None
    marker, images = meta["describe"]
    assert sum(marker["kept"]) == meta["nodes"]["hi"]["kept"] and len(marker["edges"]) == 13
    assert images["kind"] == "category" and sum(v["kept"] for v in images["values"]) == total

    fields = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/subsets/fields"))["fields"]
    assert set(MARKERS) <= set(fields["markers"]) and fields["base"] == "main"

    # Saved, then put to use: the node gets its Subset step, which builds it.
    _patch(client, nb, [{"op": "set_subsets", "nodes": TREE}])
    used = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/use", json={"node": "cd8"}))
    cell_id = used["cell"]
    view, step = _wait(client, nb, cell_id)
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    node = next(n for n in view["subsets"]["nodes"] if n["id"] == "cd8")
    assert node["status"] == "unsaved" and node["n_cells"] == meta["nodes"]["cd8"]["kept"]
    assert node["words"] == "CD8 ≥ 4"
    assert step["run"]["effective"]["kwargs"]["where"] == chain(TREE, "cd8")
    assert view["notebook"]["data_current"] == f"d_{cell_id}"

    # The parent's filter changes: the build is out of date, with the reason.
    edited = [dict(n) for n in TREE]
    edited[0]["expr"] = {"marker": "CD3", "min": 5.0}
    view = _patch(client, nb, [{"op": "set_subsets", "nodes": edited}])["view"]
    step = next(c for c in view["notebook"]["cells"] if c["id"] == cell_id)
    assert step["state"] == "outdated"
    assert "CD3 high" in step["stale"]["reason"]

    # Put back as it was: current again (derived, never stored).
    view = _patch(client, nb, [{"op": "set_subsets", "nodes": TREE}])["view"]
    step = next(c for c in view["notebook"]["cells"] if c["id"] == cell_id)
    assert step["state"] == "done"

    # The export reads as Python.
    script = client.get(f"/plugins/scimap/api/notebooks/{nb}/export?format=py")
    if script.status_code == 200:
        text = script.get_data(as_text=True)
        assert "sm.tl.subset(" in text and "'marker'" not in text
        assert '"marker": "CD8"' in text


def test_a_subset_step_from_before_the_tree_is_a_node(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    body = _patch(client, nb, [{"op": "add_cell", "tool": "subset",
                                "params": {"where": {"imageid": ["tonsil"]}, "name": "Old one"}}])
    cell = body["created"][0]
    view = body["view"]
    node = next(n for n in view["subsets"]["nodes"] if n.get("cell") == cell)
    assert node["name"] == "Old one" and node["expr"] == {"imageid": ["tonsil"]}
    assert node["status"] == "lazy" and node["words"] == "imageid is tonsil"


def test_a_built_node_with_steps_on_it_cannot_be_dropped(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    _patch(client, nb, [{"op": "set_subsets", "nodes": TREE[:2]}])
    used = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/use", json={"node": "hi"}))
    _wait(client, nb, used["cell"])
    _patch(client, nb, [{"op": "add_cell", "tool": "umap", "params": {}}])
    answer = client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                          json={"ops": [{"op": "set_subsets", "nodes": []}]})
    assert answer.status_code >= 400 and "work on CD3 high" in answer.get_json()["message"]
