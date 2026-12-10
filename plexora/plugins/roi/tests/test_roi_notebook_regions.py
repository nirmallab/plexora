"""Regions written by the analysis notebook: one revision for a whole save,
where each region came from, outlines thin enough to draw over a slide, and an
undo that puts the document back as it was."""

import pytest

from plexora.plugins.roi.server import geojson, schema, service
from plexora.plugins.roi.server.repository import ROIRepository
from tests.agent_fixtures import local_handles, make_synthetic_project


@pytest.fixture
def ds(tmp_path):
    info = make_synthetic_project(tmp_path)
    return local_handles(info["name"])


def square(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def test_a_save_is_one_revision_with_origins(ds):
    _, _, kept = service.create_roi(ds, category="Tumor", points=[[0, 0], [50, 0], [50, 50]])
    _, _, gone = service.create_roi(ds, category="Tumor", points=[[60, 60], [90, 60], [90, 90]])
    before = ROIRepository(ds.name).load()["revision"]
    out = service.save_regions(ds.name, create=[
        {"category": "Margin", "name": "edge", "geometry": square(10, 10, 40, 40), "method": "lasso",
         "origin": {"source": "notebook"}},
        {"category": "Tumor", "name": "bed", "geometry": square(100, 100, 120, 120), "method": "imported",
         "origin": {"source": "qupath", "file": "slide.geojson", "id": "a-1", "junk": "x"}},
    ], change=[{"id": kept["id"], "name": "renamed", "category": "Stroma"}], delete=[gone["id"]])
    assert out["after"] == before + 1 == out["before"] + 1
    state = ROIRepository(ds.name).load()
    features = {f["id"]: f for f in schema.image_entry(state, schema.DEFAULT_IMAGE)["features"]}
    assert gone["id"] not in features
    new = [features[i] for i in out["created"]]
    assert [f["flags"].get("method") for f in new] == ["lasso", "imported"]
    assert new[1]["origin"] == {"source": "qupath", "file": "slide.geojson", "id": "a-1"}
    # An existing category is reused by its label, a new one is made once.
    labels = {c["id"]: c["label"] for c in state["categories"]}
    assert labels[new[1]["category_id"]] == "Tumor" and labels[new[0]["category_id"]] == "Margin"
    assert features[kept["id"]]["name"] == "renamed" and labels[features[kept["id"]]["category_id"]] == "Stroma"


def test_undo_puts_the_document_back(ds):
    _, _, kept = service.create_roi(ds, category="Tumor", points=[[0, 0], [50, 0], [50, 50]], name="a")
    _, _, gone = service.create_roi(ds, category="Tumor", points=[[60, 60], [90, 60], [90, 90]], name="b")
    repo = ROIRepository(ds.name)
    shape = lambda: sorted((f["id"], f["name"], f["category_id"]) for f in
                           schema.image_entry(repo.load(), schema.DEFAULT_IMAGE)["features"])
    was = shape()
    out = service.save_regions(ds.name, create=[{"category": "Tumor", "geometry": square(1, 1, 5, 5)}],
                               change=[{"id": kept["id"], "name": "z"}], delete=[gone["id"]])
    repo.apply(out["after"], out["undo"])
    assert shape() == was


def test_a_locked_region_is_refused_not_skipped(ds):
    _, _, locked = service.create_roi(ds, category="Tumor", points=[[0, 0], [50, 0], [50, 50]])
    service.update_roi(ds, locked["id"], locked=True)
    with pytest.raises(ValueError, match="locked"):
        service.save_regions(ds.name, delete=[locked["id"]])


def test_outlines_are_thinned_for_drawing(ds):
    import math

    ring = [[500 + 200 * math.cos(t / 400 * 2 * math.pi), 500 + 200 * math.sin(t / 400 * 2 * math.pi)]
            for t in range(400)]
    service.create_roi(ds, category="Tumor", points=ring, name="round")
    found = service.outlines(ds.name, budget=50)
    feature = found["features"][0]
    assert feature["name"] == "round" and len(feature["geometry"]["coordinates"][0]) <= 60
    assert feature["bounds"][0] == pytest.approx(300, abs=1)
    assert found["categories"][0]["label"] == "Tumor"


def test_the_export_carries_method_and_origin_and_reads_back(ds):
    service.save_regions(ds.name, create=[{"category": "Tumor", "geometry": square(0, 0, 9, 9),
                                           "method": "lasso", "origin": {"source": "notebook"}}])
    state = ROIRepository(ds.name).load()
    document = geojson.export_document(state, ds.name, "test")
    properties = document["features"][0]["properties"]
    assert properties["method"] == "lasso" and properties["origin"] == {"source": "notebook"}
    op, _ = geojson.import_features(state, document)
    assert op["features"][0]["origin"] == {"source": "notebook"}
    assert op["features"][0]["flags"]["method"] == "lasso"


def test_inventory_says_where_a_region_came_from(ds):
    service.save_regions(ds.name, create=[{"category": "Tumor", "geometry": square(0, 0, 9, 9),
                                           "method": "lasso", "origin": {"source": "notebook"}}])
    feature = service.inventory(ds.name)["features"][0]
    assert feature["origin"] == "notebook" and feature["method"] == "lasso"


def test_locks_and_a_category_colour_are_saved_and_undone(ds):
    """The notebook's ROI sheet: a region locked after its reshape in one save, a category's colour and lock by
    label, a new region made locked; undo puts every one back."""
    _, _, one = service.create_roi(ds, category="Tumor", points=[[0, 0], [50, 0], [50, 50]])
    repo = ROIRepository(ds.name)
    look = lambda: (sorted((f["id"], bool(f.get("locked")), str(f["geometry"])) for f in
                           schema.image_entry(repo.load(), schema.DEFAULT_IMAGE)["features"]),
                    # A category a save made stays after its undo (as before): the ones there before are compared.
                    sorted((c["label"], c.get("color"), bool(c.get("locked"))) for c in repo.load()["categories"]
                           if c["label"] != "Margin"))
    was = look()
    out = service.save_regions(ds.name, create=[{"category": "Margin", "geometry": square(1, 1, 5, 5), "locked": True}],
                               change=[{"id": one["id"], "geometry": square(0, 0, 30, 30), "locked": True}],
                               categories=[{"label": "tumor", "color": "#123456", "locked": True},
                                           {"label": "Absent", "color": "#654321"}])
    state = repo.load()
    features = {f["id"]: f for f in schema.image_entry(state, schema.DEFAULT_IMAGE)["features"]}
    assert features[one["id"]]["locked"] and features[one["id"]]["geometry"]["coordinates"][0][1] == [30, 0]
    assert features[out["created"][0]]["locked"]
    tumor = next(c for c in state["categories"] if c["label"] == "Tumor")
    assert tumor["color"] == "#123456" and tumor["locked"]
    inv = service.inventory(ds.name)
    assert next(c for c in inv["categories"] if c["label"] == "Tumor")["locked"] is True
    repo.apply(out["after"], out["undo"])
    assert look() == was
    # Unlocked and reshaped in one save: the lock comes off first.
    service.update_roi(ds, one["id"], locked=True)
    service.save_regions(ds.name, change=[{"id": one["id"], "geometry": square(0, 0, 20, 20), "locked": False}])
    feature = next(f for f in schema.image_entry(repo.load(), schema.DEFAULT_IMAGE)["features"] if f["id"] == one["id"])
    assert not feature.get("locked") and feature["geometry"]["coordinates"][0][1] == [20, 0]
