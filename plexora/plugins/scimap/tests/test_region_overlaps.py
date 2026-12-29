"""Two categories that share cells in one column: found over the sheet's unsaved work, trimmed, moved to a column of
their own, and refused by a checked save. With the real SCIMAP Pro, over the routes the page uses."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.tests.test_region_sheet_flow import API, square
from plexora.plugins.scimap.tests.test_regions_flow import _ok, _run, _values, _wait, client  # noqa: F401

sm = pytest.importorskip("scimappro")


@pytest.fixture
def nb(client):  # noqa: F811
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    _run(client, made["notebook_id"], made["view"]["notebook"]["cells"][0]["id"])
    return made["notebook_id"]


def roi(key, category, *box, name=None):
    return {"key": key, "image": "tonsil", "name": name or f"{category} 1", "category": category, "geometry": square(*box)}


def overlaps(client, nb, **body):  # noqa: F811
    return _ok(client.post(f"{API}/{nb}/regions/overlaps", json=body))["overlaps"]


def test_shared_cells_are_found_before_anything_is_saved(client, nb):  # noqa: F811
    x = client.frame["X_centroid"]
    y = client.frame["Y_centroid"]
    drawn = [roi("t", "Tumor", 0, 0, 600, 1000), roi("s", "TLS", 500, 0, 700, 1000)]
    shared = int(((x > 500) & (x < 600) & (y > 0) & (y < 1000)).sum())
    assert shared
    (pair,) = overlaps(client, nb, create=drawn)
    assert (pair["a"], pair["b"], pair["column"], pair["cells"]) == ("TLS", "Tumor", "ROI", shared)
    assert pair["images"] == [{"image": "tonsil", "cells": shared, "rois": [["s", "t", shared]]}]
    # One category may overlap itself, and two columns never clash.
    assert overlaps(client, nb, create=[drawn[0], {**drawn[1], "category": "Tumor"}]) == []
    assert overlaps(client, nb, create=drawn, step={"columns": {"TLS": "ROI_TLS"}}) == []
    assert overlaps(client, nb, create=drawn, images=["another"]) == []


def test_a_trim_leaves_no_shared_cell_and_says_when_nothing_is_left(client, nb):  # noqa: F811
    drawn = [roi("t", "Tumor", 0, 0, 600, 1000), roi("s", "TLS", 500, 0, 700, 1000)]
    cut = _ok(client.post(f"{API}/{nb}/regions/trim", json={"create": drawn, "image": "tonsil", "key": "s"}))["geometry"]
    xs = [p[0] for p in cut["coordinates"][0]]
    assert 600 < min(xs) < 602 and max(xs) == 700
    assert overlaps(client, nb, create=[drawn[0], {**drawn[1], "geometry": cut}]) == []
    inside = [drawn[0], roi("s", "TLS", 100, 100, 300, 300)]
    refused = client.post(f"{API}/{nb}/regions/trim", json={"create": inside, "image": "tonsil", "key": "s"})
    assert refused.status_code >= 400 and "leaves nothing" in refused.get_json()["message"]


def test_a_checked_save_waits_then_writes_each_category_to_its_column(client, nb):  # noqa: F811
    x = client.frame["X_centroid"]
    drawn = [roi("t", "Tumor", 0, 0, 600, 1000), roi("s", "TLS", 500, 0, 700, 1000)]
    held = _ok(client.post(f"{API}/{nb}/regions/save", json={"create": drawn, "check": True}))
    assert held["overlaps"] and held["saved"] == {} and held["cell"] is None
    assert _ok(client.get(f"{API}/{nb}/regions/outlines?image=tonsil"))["outlines"]["features"] == []

    # A column the data has already is refused before anything is written.
    taken = client.post(f"{API}/{nb}/regions/save", json={"create": drawn, "step": {"columns": {"TLS": "X_centroid"}}})
    assert taken.status_code >= 400 and "X_centroid" in taken.get_json()["message"]
    assert _ok(client.get(f"{API}/{nb}/regions/outlines?image=tonsil"))["outlines"]["features"] == []

    saved = _ok(client.post(f"{API}/{nb}/regions/save", json={
        "create": drawn, "check": True, "step": {"columns": {"TLS": "ROI/TLS"}}}))
    _, step = _wait(client, nb, saved["cell"])
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    assert _values(client, nb, "ROI")["Tumor"] == int((x < 600).sum())
    assert _values(client, nb, "ROI_TLS")["TLS"] == int(((x > 500) & (x < 700)).sum())
    assert "TLS" not in _values(client, nb, "ROI")
    assert _values(client, nb, "ROI_TLS_name")["TLS 1"]
    out = _ok(client.get(f"{API}/{nb}/regions/outcome?cell={saved['cell']}"))["outcome"]
    assert [c["name"] for c in out["columns"]] == ["ROI", "ROI_TLS"]
    assert {n["label"] for n in out["names"]} == {"Tumor 1", "TLS 1"}
    setup = _ok(client.get(f"{API}/{nb}/regions/setup?cell={saved['cell']}"))["setup"]
    assert setup["columns"] == {"TLS": "ROI_TLS"} and setup["label"] == "ROI"
    assert "ROI_TLS" not in setup["taken"] and "X_centroid" in setup["taken"]

    # Back in one column, the stored outlines overlap again; the column it had stays the step's to use once more.
    assert overlaps(client, nb, step={"columns": {}})[0]["cells"]
    assert overlaps(client, nb) == []
    stored = _ok(client.get(f"{API}/{nb}/regions/outlines?image=tonsil"))["outlines"]["features"]
    tls = next(f["id"] for f in stored if f["name"] == "TLS 1")
    saved = _ok(client.post(f"{API}/{nb}/regions/save", json={
        "delete": [{"image": "tonsil", "id": tls}], "check": True, "step": {"columns": {}}}))
    _, step = _wait(client, nb, saved["cell"])
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    setup = _ok(client.get(f"{API}/{nb}/regions/setup?cell={saved['cell']}"))["setup"]
    assert setup["columns"] == {} and "ROI_TLS" not in setup["taken"]

    # Undo brings the ROI and its column back.
    _ok(client.post(f"{API}/{nb}/regions/undo", json={}))
    setup = _ok(client.get(f"{API}/{nb}/regions/setup?cell={saved['cell']}"))["setup"]
    assert setup["columns"] == {"TLS": "ROI_TLS"} and len(setup["regions"]) == 2
