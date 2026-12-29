"""Regions and Subset from start to finish, with the real SCIMAP Pro, over the
routes the page uses.

Regions are drawn through the ROI plugin's own route (as the panel saves
them), brought in by Regions from the viewer, followed when one is deleted
(the notebook notes it on the poll and reruns when idle), and used to make a
subset that a step is switched onto. Skipped where the installed SCIMAP Pro
has no regionOptions / tl.subset (0.1.31).
"""

from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project, use_data_root

sm = pytest.importorskip("scimappro")
if not hasattr(sm.tl, "subset"):  # pragma: no cover - the installed release is older
    pytest.skip("needs SCIMAP Pro 0.1.31 (tl.subset, regionOptions)", allow_module_level=True)

MARKERS = ["CD3", "CD8", "PANCK"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    table = tmp_path / "tables" / "cells.csv"
    table.parent.mkdir()
    rng = np.random.default_rng(1)
    n = 2000
    frame = pd.DataFrame(rng.gamma(2.0, 30.0, (n, len(MARKERS))), columns=MARKERS)
    frame.insert(0, "CellID", np.arange(1, n + 1))
    frame["X_centroid"] = rng.uniform(0, 1000, n)
    frame["Y_centroid"] = rng.uniform(0, 1000, n)
    frame.to_csv(table, index=False)
    spec = csv_spec(str(table), markers=MARKERS)
    (tmp_path / "config.json").write_text(json.dumps({
        "tonsil": project("tonsil", dataset=spec, image=image_spec(channels=("DNA", "CD3"), width=1000, height=1000, src="/tmp/tonsil.ome.tif"),
                          confirmed=ALL_CONFIRMED).to_entry(),
    }), encoding="utf-8")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    c = plexora.app.test_client()
    c.frame = frame
    return c


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


def _wait(client, nb, cell, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]
        step = next(c for c in view["notebook"]["cells"] if c["id"] == cell)
        if step["state"] not in ("queued", "running"):
            return view, step
        time.sleep(0.2)
    raise AssertionError("step did not finish")


def _add(client, nb, tool, params=None):
    body = _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                            json={"ops": [{"op": "add_cell", "tool": tool, "params": params or {}}]}))
    return body["created"][0]


def _run(client, nb, cell):
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/cells/{cell}/run", json={}))
    view, step = _wait(client, nb, cell)
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    return view, step


def _roi(client, operations):
    state = client.get("/plugins/roi/api/state?datasource=tonsil").get_json()
    answer = client.post("/plugins/roi/api/operations", data=json.dumps({
        "datasource": "tonsil", "base_revision": state["revision"], "operations": operations}),
        content_type="application/json")
    assert answer.status_code == 200, answer.get_json()


def _square(fid, x0, y0, x1, y1, category, name=""):
    return {"op": "roi.create", "feature": {
        "id": fid, "category_id": category, "name": name,
        "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}}


def _values(client, nb, column):
    summary = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/column?name={column}"))["summary"]
    return {g["id"]: g["count"] for g in summary["groups"]}


def test_regions_follow_the_viewer_and_make_a_subset(client):
    _roi(client, [
        {"op": "category.create", "category": {"id": "tumor", "label": "Tumor", "color": "#ff0000"}},
        {"op": "category.create", "category": {"id": "stroma", "label": "Stroma", "color": "#00aa00"}},
        _square("roi_t1", 0, 0, 500, 1000, "tumor"),
        _square("roi_s1", 400, 0, 1000, 1000, "stroma", name="Right"),
    ])
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])

    setup = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/regions/setup"))["setup"]
    assert {c["label"] for c in setup["categories"]} == {"Tumor", "Stroma"}
    assert setup["images"][0]["regions"] == 2 and not setup["images"][0]["problem"]

    regions = _add(client, nb, "regions", {"categories": ["Tumor", "Stroma"]})
    view, step = _run(client, nb, regions)
    values = _values(client, nb, "ROI")
    x = client.frame["X_centroid"]
    assert values["Tumor"] == int((x < 400).sum())
    assert values["Stroma"] == int((x > 500).sum())
    assert values["Stroma_Tumor"] == int(((x > 400) & (x < 500)).sum()), "the overlap carries both names"
    names = _values(client, nb, "ROI_name")
    assert "Tumor 1" in names and "Right" in names, "an unnamed region is called by its category"
    assert view["roles"]["ROI"] == "regions"

    # A step that reads the regions, then the regions change in the viewer.
    composition = _add(client, nb, "composition", {"source": "ROI"})
    _run(client, nb, composition)
    _roi(client, [{"op": "roi.delete", "id": "roi_s1"}])
    stamp = _ok(client.get(f"/plugins/scimap/api/stamp?notebook={nb}"))
    assert stamp["regions_pending"][regions]["text"] == "1 deleted"
    time.sleep(3.2)
    _ok(client.get(f"/plugins/scimap/api/stamp?notebook={nb}"))  # held still: reruns now
    view, step = _wait(client, nb, regions)
    assert step["state"] == "done" and not step.get("pending")
    assert step["versions"] == 1, "following the viewer replaces the version"
    assert set(_values(client, nb, "ROI")) == {"Tumor", "Outside"}
    reader = next(c for c in view["notebook"]["cells"] if c["id"] == composition)
    assert reader["state"] == "outdated" and reader["stale"]["reason"] == "The ROIs changed in the viewer."

    # A subset of the tumour, and a step switched onto it.
    count = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subset/count", json={"where": {"ROI": ["Tumor"]}}))
    assert count["count"] == int((x < 500).sum()) and count["of"] == 2000
    subset = _add(client, nb, "subset", {"where": {"ROI": ["Tumor"]}, "name": "Tumour"})
    view, step = _run(client, nb, subset)
    data = {d["id"]: d for d in view["data"]}
    assert data[f"d_{subset}"]["n_cells"] == count["count"] and data[f"d_{subset}"]["saved"] is False
    later = _add(client, nb, "composition", {"source": "ROI"})
    view = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]
    assert next(c for c in view["notebook"]["cells"] if c["id"] == later)["data_id"] == f"d_{subset}"

    # Saved among the user's files, then moved: found or asked for on open.
    folder = view["notebook"]["results_dir"]
    import os

    def save(data_id, path, **more):
        return client.post(f"/plugins/scimap/api/notebooks/{nb}/objects/save",
                           json={"items": [{"data_id": data_id, "path": path, **more}]})

    # Never over a file the notebook works on; over another only when the person says so; a name alone goes in the
    # results folder; a place that cannot be written is said in words.
    working_file = next(d for d in view["data"] if d["id"] == "main")["path"]
    refused = save(f"d_{subset}", working_file, overwrite=True).get_json()
    assert "which this notebook works on" in refused["message"]
    with open(os.path.join(folder, "copy.h5ad"), "w", encoding="utf-8") as f:
        f.write("somebody's own")
    refused = save("main", "copy").get_json()
    assert refused["detail"]["reason"] == "exists" and refused["message"] == "copy.h5ad is already in that folder."
    _ok(save("main", "copy", overwrite=True))
    assert os.path.getsize(os.path.join(folder, "copy.h5ad")) > 1000
    assert "could not be written" in save("main", "/dev/null/x.h5ad").get_json()["message"]

    _files_are_read(client, nb)

    saved = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/objects/save",
                            json={"items": [{"data_id": f"d_{subset}", "path": folder + "/tumour.h5ad"}]}))["view"]
    entry = next(d for d in saved["data"] if d["id"] == f"d_{subset}")
    assert entry["saved"] and entry["path"].endswith("tumour.h5ad") and entry["exists"]
    import os
    os.rename(entry["path"], entry["path"] + ".moved")
    missing = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/objects/check"))["missing"]
    assert [m["id"] for m in missing] == [f"d_{subset}"] and missing[0]["rebuild"]
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/objects/locate",
                    json={"data_id": f"d_{subset}", "path": entry["path"] + ".moved"}))
    assert _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/objects/check"))["missing"] == []

    # The script names each data object.
    script = client.get(f"/plugins/scimap/api/notebooks/{nb}/export?format=py").get_data(as_text=True)
    assert "adata_tumour = sm.tl.subset(adata, where={\"ROI\": [\"Tumor\"]}" in script
    assert "sm.hl.syncFromViewer(adata" in script


def _files_are_read(client, nb):
    """ROI files as QuPath and OMERO write them, read over the route the sheet drops them on."""
    import io

    base = f"/plugins/scimap/api/notebooks/{nb}/regions/import"

    def parse(name, text):
        return client.post(f"{base}/parse", data={"file": (io.BytesIO(text.encode()), name)},
                           content_type="multipart/form-data")

    # OMERO names the image as it knows it: the cells are counted on the image chosen all the same, and a region with
    # no class is a category of its own name ("OMERO" had held every one).
    table = ("image_id,image_name,Id,Name,type,all_points\n"
             "501,tonsil.ome.tif,1,Edge,Polygon,\"0,0 500,0 500,1000 0,1000\"\n"
             "501,tonsil.ome.tif,2,Follicle,Rectangle,\"600,100 900,100 900,400 600,400\"\n"
             "501,tonsil.ome.tif,3,A note,Label,\"10,10\"\n")
    file = _ok(parse("rois.csv", table))["file"]
    assert [(r["name"], r["category"]) for r in file["regions"]] == [("Edge", "Edge"), ("Follicle", "Follicle")]
    assert file["match"] == "tonsil" and file["parts"] == []
    seen = _ok(client.post(f"{base}/preview", json={"file": file["file"], "image": "tonsil", "scale": 1, "offset": [0, 0]}))
    x, y = client.frame["X_centroid"], client.frame["Y_centroid"]
    cells = seen["preview"]["cells"]
    assert cells[file["regions"][0]["id"]] == int((x < 500).sum())
    assert cells[file["regions"][1]["id"]] == int(((x > 600) & (x < 900) & (y > 100) & (y < 400)).sum())

    # A file over two images is two parts, each with its own regions.
    file = _ok(parse("all.csv", table.replace("501,tonsil.ome.tif,2", "502,other.ome.tif,2")))["file"]
    assert [(p["image"], p["match"], len(p["ids"])) for p in file["parts"]] == [("tonsil.ome.tif", "tonsil", 1),
                                                                                ("other.ome.tif", None if len(file["images"]) > 1 else "tonsil", 1)]

    # A file that is no ROI file says so, in words, and is not kept.
    for name, text, said in (("cells.csv", "CellID,CD3\n1,2\n", "holds no ROI outlines"),
                             ("cut.geojson", "{ not", "is not a GeoJSON file"),
                             ("none.geojson", '{"type": "FeatureCollection", "features": []}', "holds no ROIs")):
        answer = parse(name, text)
        assert answer.status_code == 400 and said in answer.get_json()["message"], answer.get_json()
        assert "namingColumn" not in answer.get_json()["message"]
