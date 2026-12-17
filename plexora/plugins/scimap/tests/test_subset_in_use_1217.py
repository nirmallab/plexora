"""A subset used for analysis is the data in use from the moment it is chosen (owner, 2026-12-17: "even after
Use this for analysis the analysis showed all cells; it did not appear in the top bar"), with the real SCIMAP
Pro: the answer to Use names it while it is made, a step not run yet goes with it, and once made it is the
data new steps start on."""
from __future__ import annotations

import pytest

from plexora.plugins.scimap.tests.test_regions_flow import _ok, _run, _wait, client  # noqa: F401

sm = pytest.importorskip("scimappro")
if not hasattr(sm.tl, "subsetTree"):  # pragma: no cover - the installed release is older
    pytest.skip("needs SCIMAP Pro 0.1.35 (tl.subsetTree)", allow_module_level=True)

TREE = [{"id": "hi", "parent": None, "name": "CD3 high", "expr": {"marker": "CD3", "min": 4.0}},
        {"id": "left", "parent": None, "name": "Left", "expr": {"polygon": [[0, 0], [500, 0], [500, 1000], [0, 1000]]}}]


def _patch(client, nb, ops):
    return _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}", json={"ops": ops}))


def test_a_subset_is_in_use_as_soon_as_it_is_chosen(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    waiting = _patch(client, nb, [{"op": "add_cell", "tool": "umap", "params": {}}])["created"][0]
    _patch(client, nb, [{"op": "set_subsets", "nodes": TREE}])

    used = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/use", json={"node": "hi"}))
    target = f"d_{used['cell']}"
    assert used["data_id"] == target
    shown = used["view"]["notebook"]
    assert (shown.get("data_pending") or {}).get("id") == target or shown["data_current"] == target

    view, step = _wait(client, nb, used["cell"])
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    assert view["notebook"]["data_current"] == target and view["notebook"]["data_pending"] is None
    umap = next(c for c in view["notebook"]["cells"] if c["id"] == waiting)
    assert umap["data_id"] == target

    # Another chosen: the step not run yet goes with it again; the first stays made.
    again = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/use", json={"node": "left"}))
    view, _ = _wait(client, nb, again["cell"])
    assert view["notebook"]["data_current"] == again["data_id"]
    assert next(c for c in view["notebook"]["cells"] if c["id"] == waiting)["data_id"] == again["data_id"]
