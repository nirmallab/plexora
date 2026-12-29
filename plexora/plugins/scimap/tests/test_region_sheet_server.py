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


def test_left_out_regions_go_to_their_projects_call_only(newer, monkeypatch):
    # One call per project: a SCIMAP Pro that reads one project at a time (all in one: test_regions_every_image).
    monkeypatch.setattr(install, "many_projects", lambda: False)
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


def test_a_project_with_rois_goes_first(monkeypatch):
    """2026-12-27: with no ROI on the first image, Save failed ("The viewer had nothing to bring back for regions"):
    SCIMAP Pro 0.1.47 reads one project a call, and refuses an empty one while the ROI column is not there yet."""
    monkeypatch.setattr(install, "many_projects", lambda: False, raising=False)
    order = lambda: [c["kwargs"]["project"] for c in calls(regionstep.plan(DOCUMENT, WORK, {}, "imageid"))]  # noqa: E731
    assert order() == ["imgA", "imgB"]
    monkeypatch.setitem(STORE, "imgA", {**STORE["imgA"], "features": []})
    assert order() == ["imgB", "imgA"], "imgB makes the column, imgA's cells are labeled after it"


def test_the_sheet_reads_the_data_its_rois_label(monkeypatch, newer):
    """2026-12-27: the sheet read All cells while its step ran on the data in use, so a cell type labeled on the cells
    that passed quality was missing from Color by."""
    from plexora.plugins.scimap.server import notebooks

    objects = {"main": WORK, "good": {**WORK, "path": "/tmp/good.h5ad", "n_cells": 5}, "gone": {"exists": False}}
    monkeypatch.setattr(notebooks, "data_object", lambda document, data_id: objects.get(data_id) and {"id": data_id})
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: objects[data_id or "main"])
    monkeypatch.setattr(notebooks, "_reading", lambda path: _Null())
    monkeypatch.setattr(regions, "on_image", lambda *a: {})
    read = []
    monkeypatch.setattr(regions, "listing", lambda document, work, only=None: read.append(work["path"]) or [])

    def data(current=None, step=None):
        document = {**DOCUMENT, "data_current": current,
                    "cells": [{"id": "r", "tool": "regions", "data_id": step}] if step else []}
        monkeypatch.setattr(notebooks, "_embedding_work", lambda notebook_id: (document, WORK))
        return regionstep.setup("nb_test")["data_id"]

    assert data() == "main" and read[-1] == WORK["path"]
    assert data(current="good") == "good" and read[-1] == "/tmp/good.h5ad"
    # The step there is runs again on its own data, whatever is in use now.
    assert data(current="good", step="main") == "main"
    assert data(current="main", step="good") == "good"
    # Data that was removed, or whose file is not there: all cells.
    assert data(current="gone") == "main" and data(current="never") == "main"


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


# -- the sheet's ledger: only changed projects are sent, and slow reads are kept ------------------------------------

_REAL_INVENTORY = regions._inventory_of


def test_setup_leaves_out_the_projects_the_page_already_has(monkeypatch, newer):
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks, "_embedding_work", lambda notebook_id, cell_id=None: (DOCUMENT, WORK))
    monkeypatch.setattr(notebooks, "_reading", lambda path: _Null())
    monkeypatch.setattr(regions, "on_image", lambda *a: {})
    monkeypatch.setattr(regions, "project_digest", lambda project: {"imgA": "a" * 40, "imgB": "b" * 40}[project])
    full = regionstep.setup("nb_test")
    assert full["revisions"] == {"imgA": "a" * 16, "imgB": "b" * 16} and full["kept"] == []
    assert {r["project"] for r in full["regions"]} == {"imgA", "imgB"}
    # The page holds imgA as it is, and an older imgB: only imgB is sent.
    again = regionstep.setup("nb_test", known={"imgA": "a" * 16, "imgB": "old"})
    assert again["kept"] == ["imgA"]
    assert {r["project"] for r in again["regions"]} == {"imgB"}
    assert again["stamp"] == full["stamp"]


def test_a_projects_inventory_is_read_once_per_digest(monkeypatch):
    from plexora.plugins.roi.server import service

    reads = []
    digest = {"now": "d1"}
    monkeypatch.setattr(service, "digest", lambda project: digest["now"])
    monkeypatch.setattr(service, "inventory", lambda project: reads.append(project) or STORE[project])
    monkeypatch.setattr(regions, "_inventories", {})
    assert _REAL_INVENTORY("imgA") is STORE["imgA"]
    _REAL_INVENTORY("imgA")
    assert reads == ["imgA"]
    digest["now"] = "d2"
    _REAL_INVENTORY("imgA")
    assert reads == ["imgA", "imgA"]
    # A project with nothing stored is read every time ("" would match any later empty read).
    digest["now"] = ""
    _REAL_INVENTORY("imgA")
    _REAL_INVENTORY("imgA")
    assert len(reads) == 4


def test_the_on_image_shares_are_read_once_per_working_file(monkeypatch, tmp_path):
    import numpy as np

    store_mod = pytest.importorskip("scimappro._store")
    from plexora.plugins.roi.server.repository import ROIRepository

    path = tmp_path / "w.h5ad"
    path.write_bytes(b"x")
    work = {**WORK, "path": str(path)}
    opened = []

    class Table:
        def obsValues(self, name):
            return {"X_centroid": np.array([1.0, 2.0, 500.0]), "Y_centroid": np.array([1.0, 2.0, 1.0]),
                    "imageid": np.array(["imgA", "imgA", "imgB"])}[name]

        def hasObs(self, name):
            return True

        def close(self):
            pass

    monkeypatch.setattr(store_mod, "openTable", lambda *a, **k: opened.append(1) or Table())
    monkeypatch.setattr(ROIRepository, "image_size", lambda self: (100, 100))
    monkeypatch.setattr(regions, "_shares", {})
    from plexora.plugins.scimap.server import context

    pictured = {"imgA", "imgB"}
    monkeypatch.setattr(context, "has_image", lambda name: name in pictured)
    made = regions.frames(DOCUMENT, work)
    first = regions.on_image(DOCUMENT, work, made)
    assert first == {"imgA": 1.0, "imgB": 0.0}
    assert regions.on_image(DOCUMENT, work, made) == first and len(opened) == 1
    # A rewritten working file is read again.
    path.write_bytes(b"xy")
    regions.on_image(DOCUMENT, work, made)
    assert len(opened) == 2

    # A cell table with no image has a blank frame its cells need not be on: nothing to refuse its ROIs for.
    pictured.discard("imgB")
    monkeypatch.setattr(regions, "_shares", {})
    assert regions.on_image(DOCUMENT, work, made) == {"imgA": 1.0, "imgB": None}
