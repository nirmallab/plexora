"""The guided analysis end to end, over the routes the page uses, on an
imaging AnnData used in place (the CRC case): every stage is opened, its
step added with the defaults, run, and the next stage must open."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.tests.test_crc_flow import PROJECT, _add, _make, _ok
from plexora.plugins.scimap.tests.test_crc_flow import _wait as _wait_flow


def _wait(client, nb, cell, timeout=180):
    try:
        return _wait_flow(client, nb, cell, timeout=timeout)
    except AssertionError:
        from plexora.plugins.scimap.server import runner, store

        view = _ok(client.get(f"{API}/{nb}"))["view"]
        step = next(c for c in view["notebook"]["cells"] if c["id"] == cell)
        print("HANG", step["tool"], step["state"], (step.get("run") or {}).get("status"),
              "active", runner.active(nb), "doc run", (next(c for c in store.load(nb)["cells"] if c["id"] == cell).get("run") or {}).get("status"))
        for job in list(getattr(runner, "_jobs", {}).values())[-5:] if isinstance(getattr(runner, "_jobs", None), dict) else []:
            print("JOB", getattr(job, "kind", None), getattr(job, "state", None), getattr(job, "error", None))
        raise

pytest.importorskip("scimappro")

API = "/plugins/scimap/api/notebooks"

#: What only the person can give: names for the clusters.
PARAMS = {"name_groups": {"names": {"0": "Group A", "1": "Group B"}}}
#: Names for the neighborhoods (Neighborhood detection's domains), by stage.
STAGE_PARAMS = {"name_neighborhoods": {"names": {"domain_0": "Niche A", "domain_1": "Niche B"}}}


def _view(client, nb):
    return _ok(client.get(f"{API}/{nb}"))["view"]


def _workflow(client, nb, *ops):
    return _ok(client.post(f"{API}/{nb}/workflow", json={"ops": list(ops)}))["view"]


def test_the_guided_route_runs_every_stage_in_order(tmp_path, monkeypatch):
    client = _make(tmp_path, monkeypatch)
    made = _ok(client.post(API, json={"kind": "project", "ref": PROJECT}))
    nb = made["notebook_id"]
    view = _workflow(client, nb, {"op": "choose_mode", "mode": "guided"})
    assert view["workflow"]["mode"] == "guided" and view["workflow"]["current"] == "prepare"
    prepare = view["notebook"]["cells"][0]["id"]
    _ok(client.post(f"{API}/{nb}/cells/{prepare}/run", json={}))
    view, step = _wait(client, nb, prepare)
    assert step["state"] == "done", (step.get("run") or {}).get("error")

    log = []
    for _ in range(20):
        wf = view["workflow"]
        if wf.get("ready") or not wf.get("current"):
            break
        stage = next(s for s in wf["stages"] if s["id"] == wf["current"])
        choose = stage.get("choose") or {}
        if choose and not choose.get("chosen"):
            option = next((o for o in choose["options"] if o.get("tool") == "cluster" or o["id"] == "clustering"),
                          choose["options"][0])
            view = _workflow(client, nb, {"op": "choose", "stage": stage["id"], "option": option["id"]})
            continue
        tool = stage.get("tool")
        assert tool, f"stage {stage['id']} has no tool: {stage}"
        cell = _add(client, nb, tool, PARAMS.get(tool))
        answer = client.post(f"{API}/{nb}/cells/{cell}/run", json={})
        body = answer.get_json()
        assert answer.status_code == 200, (stage["id"], tool, body)
        view, step = _wait(client, nb, cell, timeout=180)
        log.append((stage["id"], tool, step["state"]))
        assert step["state"] == "done", (stage["id"], tool, (step.get("run") or {}).get("error"))
        after = view["workflow"]
        moved = next(s for s in after["stages"] if s["id"] == stage["id"])
        assert moved["status"] in ("done", "outdated"), (stage["id"], moved["status"], log)
        assert after.get("current") != stage["id"], ("the pointer stayed on", stage["id"], log)
    # Every required stage resolved: ready to finish, not finished by itself.
    assert view["workflow"].get("ready") and not view["workflow"].get("complete"), (view["workflow"].get("current"), log)
    # The optional stages the pointer passed by are open and run, each on what its stage opens it on.
    for sid in [s["id"] for s in view["workflow"]["stages"] if s["optional"] and not s.get("cells")]:
        stage = next(s for s in view["workflow"]["stages"] if s["id"] == sid)
        if stage["status"] in ("blocked", "not_applicable") or not stage.get("tool") or stage.get("cells"):
            continue
        params = STAGE_PARAMS.get(sid) or PARAMS.get(stage["tool"]) or {}
        cell = _add(client, nb, stage["tool"], {**(stage.get("prefill") or {}), **params})
        _ok(client.post(f"{API}/{nb}/cells/{cell}/run", json={}))
        view, step = _wait(client, nb, cell, timeout=180)
        log.append((stage["id"], stage["tool"], step["state"]))
        assert step["state"] == "done", (stage["id"], (step.get("run") or {}).get("error"))
        assert next(s for s in view["workflow"]["stages"] if s["id"] == sid)["status"] in ("done", "outdated"), sid
    print(log)
    assert {s for s, _, _ in log} >= {"quality", "identity", "markers", "name_groups", "composition",
                                       "expression", "umap", "name_neighborhoods", "neighborhood_composition"}, log
    view = _workflow(client, nb, {"op": "finish"})
    assert view["workflow"]["complete"] and view["workflow"]["status"] == "completed" and view["workflow"]["final"]
