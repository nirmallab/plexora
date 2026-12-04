"""The Regions sheet's server side: single regions left out, the region id
column, coordinates between the cells and the image, and the save's plan.

Unit tests with the ROI store stubbed (as test_region_step.py does); the
labelling and the counting are SCIMAP Pro's (test_hl_rois, test_hl_qupath)."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import install, regionfiles, regions, regionstep, regionwrite
from plexora.plugins.scimap.server.adapter import RunError

DOCUMENT = {"id": "nb_test", "context": {"kind": "dataset", "projects": ["imgA", "imgB"]}, "cells": []}
WORK = {"images": ["imgA", "imgB"], "image_column": "imageid", "coordinates": "px",
        "columns": [{"name": "phenotype", "kind": "category", "n": 4}], "exists": True, "path": "/tmp/w.h5ad"}

STORE = {
    "imgA": {"revision": 3, "categories": [{"id": "tumor", "label": "Tumor", "color": "#f00", "qc": False}],
             "features": [{"id": "a1", "name": "Bed", "category_id": "tumor", "hash": "h1", "origin": "notebook",
                           "method": "lasso"},
                          {"id": "a2", "name": "", "category_id": "tumor", "hash": "h2"}]},
    "imgB": {"revision": 1, "categories": [{"id": "tumor", "label": "Tumor", "color": "#f00", "qc": False}],
             "features": [{"id": "a1", "name": "Bed", "category_id": "tumor", "hash": "h4"}]},
}


@pytest.fixture(autouse=True)
def _store(monkeypatch):
    monkeypatch.setattr(regions, "_inventory_of", lambda project: STORE.get(project, {
        "revision": None, "categories": [], "features": []}))
    monkeypatch.setattr(regions, "_correction_scales", lambda project: {"x": 2.0, "y": 2.0} if project == "imgB" else {})
    monkeypatch.setattr(regions, "digest", lambda document: "digest")


@pytest.fixture
def newer(monkeypatch):
    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(install, "why_not", lambda feature: "")


def calls(made):
    return [*made["before"], {"key": made["key"], "kwargs": made["kwargs"]}]


def test_an_older_step_makes_the_same_call_as_before():
    made = regionstep.plan(DOCUMENT, WORK, {"categories": ["Tumor"]}, "imageid")
    for call in calls(made):
        options = call["kwargs"]["regionOptions"]
        assert "excludeRegions" not in options and "idLabel" not in options
    assert "skip" not in made["regions"]
    assert made["writes_columns"] == ["obs:ROI", "obs:ROI_name"]


def test_left_out_regions_go_to_their_projects_call_only(newer):
    made = regionstep.plan(DOCUMENT, WORK, {"skip": {"imgA": ["a2"]}, "ids": True}, "imageid")
    by_project = {c["kwargs"]["project"]: c["kwargs"]["regionOptions"] for c in calls(made)}
    assert by_project["imgA"]["excludeRegions"] == ["a2"]
    assert "excludeRegions" not in by_project["imgB"]
    # The same id on two images stays two regions.
    assert [r[:2] for r in made["regions"]["features"]] == [["imgA", "a1"], ["imgB", "a1"]]
    assert by_project["imgA"]["idLabel"] == "ROI_id"
    assert made["writes_columns"] == ["obs:ROI", "obs:ROI_name", "obs:ROI_id"]
    assert made["regions"]["skip"] == {"imgA": ["a2"]}


def test_leaving_regions_out_needs_a_newer_scimap_pro(monkeypatch):
    monkeypatch.setattr(install, "supports", lambda feature: False)
    monkeypatch.setattr(install, "why_not", lambda feature: "needs SCIMAP Pro 0.1.35")
    with pytest.raises(ValueError, match="0.1.35"):
        regionstep.plan(DOCUMENT, WORK, {"skip": {"imgA": ["a2"]}}, "imageid")
    # Without a skip, an older SCIMAP Pro runs as before, with no id column.
    made = regionstep.plan(DOCUMENT, WORK, {"ids": True}, "imageid")
    assert "obs:ROI_id" not in made["writes_columns"]


def test_every_region_left_out_is_refused(newer):
    with pytest.raises(ValueError, match="Tick at least one"):
        regionstep.plan(DOCUMENT, WORK, {"skip": {"imgA": ["a1", "a2"], "imgB": ["a1"]}}, "imageid")


def test_a_skip_is_not_a_change_the_viewer_made(newer):
    made = regionstep.plan(DOCUMENT, WORK, {"skip": {"imgA": ["a2"]}}, "imageid")
    cell = {"params": {"skip": {"imgA": ["a2"]}},
            "run": {"status": "done", "effective": {"regions": made["regions"]}}}
    assert regionstep.current(DOCUMENT, WORK, cell) is None


def test_listing_names_each_regions_image_and_origin():
    rows = regions.listing(DOCUMENT, WORK)
    assert [(r["image"], r["id"], r["origin"]) for r in rows] == [
        ("imgA", "a1", "notebook"), ("imgA", "a2", "viewer"), ("imgB", "a1", "viewer")]


def test_outlines_go_to_pixels_and_back():
    frame = regions.frames(DOCUMENT, WORK)["imgB"]
    square = {"type": "Polygon", "coordinates": [[[1, 1], [3, 1], [3, 3], [1, 1]]]}
    pixels = regions.to_pixels(frame, square)
    assert pixels["coordinates"][0][1] == [6.0, 2.0]
    back = regions.from_pixels(frame, pixels)
    assert back["coordinates"][0] == [[1.0, 1.0], [3.0, 1.0], [3.0, 3.0], [1.0, 1.0]]


def test_a_file_at_half_resolution_lands_at_full():
    square = {"type": "Polygon", "coordinates": [[[10, 10], [20, 10], [20, 20], [10, 10]]]}
    placed = regionwrite._file_to_pixels(square, 0.5, (0, 0))
    assert placed["coordinates"][0][0] == [20.0, 20.0]
    shifted = regionwrite._file_to_pixels(square, 1.0, (5, -5))
    assert shifted["coordinates"][0][0] == [5.0, 15.0]
    # The count's transform is the same mapping read the other way.
    frame = {"xy": [[2.0, 0.0, 0.0], [0.0, 2.0, 0.0]]}
    assert regionfiles._combined(frame, 0.5, (3, 4)) == [[1.0, 0.0, 3.0], [0.0, 1.0, 4.0]]


def test_drawn_regions_are_stored_in_pixels_with_their_origin():
    body = {"create": [{"image": "imgB", "name": "Edge", "category": "Margin",
                        "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [5, 0], [5, 5], [0, 0]]]}}],
            "delete": [{"image": "imgA", "id": "a2"}],
            "change": [{"image": "imgA", "id": "a1", "name": "Renamed"}]}
    writes = regionwrite.plan_writes(DOCUMENT, WORK, body)
    created = writes["imgB"]["create"][0]
    assert created["geometry"]["coordinates"][0][1] == [10.0, 0.0]
    assert created["method"] == "lasso" and created["origin"]["source"] == "notebook"
    assert writes["imgA"]["delete"] == ["a2"] and writes["imgA"]["change"] == [{"id": "a1", "name": "Renamed"}]
    with pytest.raises(RunError, match="not an image"):
        regionwrite.plan_writes(DOCUMENT, WORK, {"delete": [{"image": "nope", "id": "x"}]})


def test_a_file_is_matched_to_its_image_by_name():
    names = ["LSP001_core", "LSP002", "LSP002_extra"]
    assert regionfiles.match_image("LSP002-extra annotations.geojson", names) == "LSP002_extra"
    assert regionfiles.match_image("lsp001 core.geojson", names) == "LSP001_core"
    assert regionfiles.match_image("unrelated.geojson", names) is None
    assert regionfiles.match_image("anything.geojson", ["only"]) == "only"


def test_setup_offers_the_regions_and_says_what_scimap_pro_can_do(monkeypatch, newer):
    from plexora.plugins.scimap.server import notebooks

    document = {**DOCUMENT, "cells": [{"id": "r", "tool": "regions", "params": {"skip": {"imgA": ["a2"]}}}]}
    monkeypatch.setattr(notebooks, "_embedding_work", lambda notebook_id, cell_id=None: (document, WORK))
    monkeypatch.setattr(notebooks, "_reading", lambda path: _Null())
    monkeypatch.setattr(regions, "on_image", lambda *a: {})
    setup = regionstep.setup("nb_test", "r")
    assert setup["skip"] == {"imgA": ["a2"]} and setup["step"] == "r"
    assert len(setup["regions"]) == 3 and setup["supports"]["region_pick"] is True


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
