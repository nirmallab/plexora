"""The Regions sheet from start to finish, with the real SCIMAP Pro, over the routes the page uses.

A region drawn over the cells (in the working file's coordinates), a QuPath file at half resolution, one region
left out, the counts shown before saving, and the run: every count the sheet showed is the count the run wrote.
Skipped where the installed SCIMAP Pro has no `hl.rois` (before 0.1.35).
"""

from __future__ import annotations

import io
import json

import pytest

from plexora.plugins.scimap.tests.test_regions_flow import _ok, _run, _values, _wait, client  # noqa: F401

sm = pytest.importorskip("scimappro")
if not hasattr(sm.hl, "rois"):  # pragma: no cover - the installed release is older
    pytest.skip("needs SCIMAP Pro 0.1.35 (hl.rois)", allow_module_level=True)

API = "/plugins/scimap/api/notebooks"


def square(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def qupath_export():
    """Two annotations and one detection, at half resolution."""
    def feature(fid, box, cls, kind="annotation"):
        return {"type": "Feature", "id": fid, "geometry": square(*box),
                "properties": {"objectType": kind, "classification": {"name": cls, "color": [0, 0, 255]}}}
    return [feature("q1", (300, 300, 500, 500), "TLS"),
            feature("q2", (0, 400, 100, 500), "Necrosis"),
            feature("d1", (1, 1, 2, 2), "Cell", kind="detection")]


def test_draw_import_leave_out_count_and_save(client):
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    frame = client.frame
    x, y = frame["X_centroid"], frame["Y_centroid"]

    # The file, dropped: read by SCIMAP Pro, the detection skipped, matched to the one image.
    upload = {"file": (io.BytesIO(json.dumps(qupath_export()).encode()), "tonsil_annotations.geojson")}
    parsed = _ok(client.post(f"{API}/{nb}/regions/import/parse", data=upload,
                             content_type="multipart/form-data"))["file"]
    assert parsed["tool"] == "qupath" and parsed["match"] == "tonsil"
    assert [r["id"] for r in parsed["regions"]] == ["q1", "q2"] and parsed["skipped"] == {"detection": 1}

    # Placed at half resolution: q1 covers 600..1000 in the image's pixels.
    preview = _ok(client.post(f"{API}/{nb}/regions/import/preview",
                              json={"file": parsed["file"], "image": "tonsil", "scale": 0.5}))["preview"]
    inside_q1 = int(((x > 600) & (x < 1000) & (y > 600) & (y < 1000)).sum())
    assert preview["cells"]["q1"] == inside_q1 and not preview["off"]
    wrong = _ok(client.post(f"{API}/{nb}/regions/import/preview",
                            json={"file": parsed["file"], "image": "tonsil", "scale": 0.1}))["preview"]
    assert "q1" in wrong["off"], "at a tenth, q1 would be off the image"

    # One region drawn over the cells, the file's TLS brought in, its Necrosis left behind.
    saved = _ok(client.post(f"{API}/{nb}/regions/save", json={
        "create": [{"image": "tonsil", "name": "Left", "category": "Tumor", "geometry": square(0, 0, 300, 1000)}],
        "files": [{"file": parsed["file"], "image": "tonsil", "scale": 0.5, "ids": ["q1"]}],
        "step": {"skip": {}}, "run": True}))
    created = saved["saved"]["tonsil"]["created"]
    assert len(created) == 2
    view, step = _wait(client, nb, saved["cell"])
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    assert step["tool"] == "regions" and not step.get("staged")
    values = _values(client, nb, "ROI")
    assert values["Tumor"] == int((x < 300).sum())
    assert values["TLS"] == inside_q1
    ids = _values(client, nb, "ROI_id")
    assert set(ids) - {""} == set(created)

    # The stored counts are the run's, and the outlines come back where they were drawn.
    counts = _ok(client.get(f"{API}/{nb}/regions/counts?image=tonsil"))["counts"]
    assert sorted(counts["cells"].values()) == sorted([int((x < 300).sum()), inside_q1])
    outlines = _ok(client.get(f"{API}/{nb}/regions/outlines?image=tonsil"))["outlines"]
    drawn = next(f for f in outlines["features"] if f["name"] == "Left")
    assert drawn["origin"]["source"] == "notebook" and drawn["method"] == "lasso"
    assert drawn["geometry"]["coordinates"][0][2] == [300.0, 1000.0]
    imported = next(f for f in outlines["features"] if f["method"] == "imported")
    assert imported["origin"]["source"] == "qupath" and imported["origin"]["file"] == "tonsil_annotations.geojson"

    # Leave the drawn one out: the step reruns without it.
    left = next(i for i in created if i in {f["id"] for f in outlines["features"] if f["name"] == "Left"})
    saved = _ok(client.post(f"{API}/{nb}/regions/save", json={"step": {"skip": {"tonsil": [left]}}, "run": True}))
    view, step = _wait(client, nb, saved["cell"])
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    assert "Tumor" not in _values(client, nb, "ROI")
    setup = _ok(client.get(f"{API}/{nb}/regions/setup?cell={saved['cell']}"))["setup"]
    assert setup["skip"] == {"tonsil": [left]}

    # The viewer sees them: the ROI plugin's own state holds both, with their origins.
    from plexora.plugins.roi.server import service

    stored = {f["id"]: f for f in service.inventory("tonsil")["features"]}
    assert set(stored) >= set(created)
    assert {stored[i]["origin"] for i in created} == {"notebook", "qupath"}

    # Undo puts the regions back as they were before the last save that wrote any.
    undone = _ok(client.post(f"{API}/{nb}/regions/undo", json={}))
    assert undone["undone"] == ["tonsil"]
    outlines = _ok(client.get(f"{API}/{nb}/regions/outlines?image=tonsil"))["outlines"]
    assert outlines["features"] == []
