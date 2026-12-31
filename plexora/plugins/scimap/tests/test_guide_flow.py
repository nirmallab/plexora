"""The guide over the HTTP routes the page uses, on a real notebook with the real SCIMAP Pro: progress kept
beside the document (never in it), state evaluated from the same view the page draws, and the dependents a
rerun outdates. Skipped where SCIMAP Pro is not installed.

A small guide is written into a temporary directory (`guide.GUIDES_DIR`), so this does not depend on the
shipped content."""

from __future__ import annotations

import io
import json
import textwrap
import zipfile

import pytest

from plexora.plugins.scimap.server import guide
from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, client  # noqa: F401

pytest.importorskip("scimappro")

BASE = "/plugins/scimap/api"

PREPARE = """
    id: prepare
    tool: prepare
    title: Prepare the data
    done_when: {cell: {tool: prepare, is: result}}
    steps:
      - id: run
        title: Prepare {n_cells} {units}
        target: {anchor: cell.run}
        text: {why: "Every later step reads the file this makes."}
        complete: {when: {cell: {tool: prepare, is: result}}, on: click}
        bind: {cell: {tool: prepare, pick: latest}}
"""
CLUSTER = """
    id: cluster
    tool: cluster
    title: Clustering
    done_when: {column: {role: clusters}}
    steps:
      - id: add
        title: Add Clustering
        target: {anchor: tool}
        text: {why: "Groups {units} by {feature} expression."}
        complete: {when: {cell: {tool: cluster, is: present}}}
        bind: {cell: {tool: cluster, pick: new}}
      - id: run
        title: Run it
        target: {anchor: cell.run, cell: "@add"}
        text: {look: "{@add.groups} groups in {@add.label}"}
        complete: {when: {cell: {ref: "@add", is: result}}}
"""
GUIDE = """
    id: first
    title: First analysis
    summary: Test guide.
    version: 1
    stages:
      - {id: prepare, title: Prepare, module: prepare}
      - {id: clusters, title: Clusters, module: cluster, requires: [prepare]}
"""


@pytest.fixture
def guides(tmp_path, monkeypatch):
    base = tmp_path / "test-guides"
    (base / "modules").mkdir(parents=True)
    (base / "modules" / "prepare.yaml").write_text(textwrap.dedent(PREPARE), encoding="utf-8")
    (base / "modules" / "cluster.yaml").write_text(textwrap.dedent(CLUSTER), encoding="utf-8")
    (base / "first.yaml").write_text(textwrap.dedent(GUIDE), encoding="utf-8")
    monkeypatch.setattr(guide, "GUIDES_DIR", base)
    assert guide.validate_all() == []
    return base


def _view(client, nb):
    return _ok(client.get(f"{BASE}/notebooks/{nb}"))["view"]


def _put(client, nb, *ops):
    return _ok(client.put(f"{BASE}/notebooks/{nb}/guide", json={"ops": list(ops)}))


def test_guide_progress_lives_beside_the_notebook(client, guides):  # noqa: F811
    made = _ok(client.post(f"{BASE}/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    assert "guide" not in made["view"]
    revision = made["view"]["notebook"]["revision"]

    listing = _ok(client.get(f"{BASE}/notebooks/{nb}/guide"))
    assert listing["prefs_hint"] is None and listing["progress"]["active"] is None
    assert [g["id"] for g in listing["catalog"]["guides"]] == ["first"]
    assert listing["catalog"]["tools"]["cluster"] == {"guide": "tool:cluster", "stage": "cluster"}
    assert _ok(client.get(f"{BASE}/stamp?notebook={nb}"))["guide"] == 0

    started = _put(client, nb, {"op": "start", "guide": "first"})
    assert started["progress"]["active"] == "first" and started["progress"]["rev"] == 1
    assert started["state"]["steps"]["prepare/prepare/run"]["met"] is False
    assert _ok(client.get(f"{BASE}/stamp?notebook={nb}"))["guide"] == 1

    # A guide write is not a notebook edit: no revision, no reordering.
    view = _view(client, nb)
    assert view["notebook"]["revision"] == revision
    assert view["guide"]["active"] == "first" and view["guide"]["hidden"] is False
    assert view["guide"]["state"]["guide"] == "first"

    prepare = view["notebook"]["cells"][0]["id"]
    view, _step = _run(client, nb, prepare)
    after = view["notebook"]["revision"]
    state = view["guide"]["state"]
    assert state["steps"]["prepare/prepare/run"]["met"] is True
    assert state["steps"]["prepare/prepare/run"]["basis"]["cell_id"] == prepare
    assert state["stages"]["prepare"]["done"] is True and state["stages"]["clusters"]["available"] is True
    assert state["facts"]["n_cells"] == 3000 and state["facts"]["mode"] in (None, "imaging")

    # A baseline pass marks what is already done; the document is untouched.
    marked = _put(client, nb, {"op": "mark", "guide": "first", "step": "prepare/prepare/run", "s": "done",
                               "by": "baseline", "basis": state["steps"]["prepare/prepare/run"]["basis"]},
                  {"op": "set_current", "guide": "first", "step": "clusters/cluster/add"})
    assert marked["progress"]["guides"]["first"]["current"] == "clusters/cluster/add"
    assert _view(client, nb)["notebook"]["revision"] == after

    resolved = _ok(client.get(f"{BASE}/notebooks/{nb}/guide/first"))
    assert resolved["guide"]["stages"][0]["steps"][0]["title"] == "Prepare 3,000 cells"
    assert resolved["state"]["stages"]["prepare"]["done"] is True
    assert resolved["progress"]["guides"]["first"]["steps"]["prepare/prepare/run"]["by"] == "baseline"
    tool = _ok(client.get(f"{BASE}/notebooks/{nb}/guide/tool:cluster"))
    assert tool["guide"]["id"] == "tool:cluster" and tool["guide"]["stages"][0]["id"] == "cluster"
    assert client.get(f"{BASE}/notebooks/{nb}/guide/nothing").status_code == 404
    assert client.get(f"{BASE}/notebooks/nb_000000000000/guide").status_code == 404
    assert client.put(f"{BASE}/notebooks/{nb}/guide", json={"ops": [{"op": "fly"}]}).status_code == 400
    assert client.put(f"{BASE}/notebooks/{nb}/guide",
                      json={"ops": [{"op": "start", "guide": "nothing"}]}).status_code == 404
    current = _ok(client.get(f"{BASE}/notebooks/{nb}/guide/state"))
    assert current["state"]["guide"] == "first" and current["progress"]["rev"] == 2

    # The progress is one person's interface state: not exported, not duplicated.
    native = client.get(f"{BASE}/notebooks/{nb}/export?format=scimap").data
    with zipfile.ZipFile(io.BytesIO(native)) as zf:
        for name in zf.namelist():
            text = zf.read(name).decode("utf-8", "replace")
            assert "prepare/prepare/run" not in text and '"guide"' not in text, name
    copy = _ok(client.post(f"{BASE}/notebooks/{nb}/duplicate"))["notebook_id"]
    assert "guide" not in _view(client, copy)
    assert _ok(client.get(f"{BASE}/notebooks/{copy}/guide"))["progress"] == guide.normal(None)

    # Exit: the view no longer carries the guide.
    _put(client, nb, {"op": "exit", "guide": "first"})
    assert "guide" not in _view(client, nb)
    assert _ok(client.get(f"{BASE}/notebooks/{nb}/guide/state"))["state"] is None


def test_dependents_name_what_a_rerun_marks_out_of_date(client, guides):  # noqa: F811
    nb = _ok(client.post(f"{BASE}/notebooks", json={"kind": "project", "ref": "tonsil"}))["notebook_id"]
    view = _view(client, nb)
    prepare = view["notebook"]["cells"][0]["id"]
    _run(client, nb, prepare)
    cluster = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    _run(client, nb, cluster)
    markers = _add(client, nb, "markers", {"source": "kmeans_k4"})
    named = _add(client, nb, "name_groups", {"source": "kmeans_k4", "names": {"0": "a"}})
    _run(client, nb, markers)
    view, _ = _run(client, nb, named)
    expression = _add(client, nb, "expression", {"source": "kmeans_k4_named"})
    view, _ = _run(client, nb, expression)
    depends = view["dependents"]
    assert sorted(depends[cluster]["direct"]) == sorted([markers, named])
    assert depends[cluster]["later"] == [expression]
    assert depends[named] == {"direct": [expression], "later": []}
    assert sorted(depends[prepare]["direct"]) == sorted([cluster, markers, named, expression])
    assert markers not in depends

    # Started from the step menu: the cluster step's stage is bound to it.
    started = _put(client, nb, {"op": "start", "guide": "tool:cluster", "cell": cluster})
    assert started["state"]["bindings"]["cluster/cluster/run"] == cluster
    assert started["state"]["live"]["cluster/cluster/add.label"] == "kmeans_k4"
    assert started["state"]["live"]["cluster/cluster/add.groups"] == 4

    # A new version under the same column name (typed, so other settings keep it): its readers go out of date, and
    # what reads the names given to its groups with them.
    _ok(client.patch(f"{BASE}/notebooks/{nb}", json={"ops": [{"op": "set_params", "id": cluster,
                                                                "params": {"seed": 1, "label": "kmeans_k4"}}]}))
    view, _ = _run(client, nb, cluster)
    outdated = {c["id"] for c in view["notebook"]["cells"] if c["state"] == "outdated"}
    assert outdated == {*depends[cluster]["direct"], *depends[cluster]["later"]}
    reasons = {c["id"]: (c.get("stale") or {}).get("reason") for c in view["notebook"]["cells"]}
    assert reasons[markers].startswith("Clustering was rerun")
    state = view["guide"]["state"]
    assert state["cells"][markers] == {"state": "outdated", "tool": "markers"}
    assert json.dumps(state)  # plain JSON all the way down
