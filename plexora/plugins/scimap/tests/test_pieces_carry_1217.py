"""Gating, regions and subsets done before an image was split into tissue pieces reach the pieces (owner,
2026-12-17: "ensure that tissue pieces are properly propagated to ROI, subset etc, especially if ROI and
gating was done in plexora prior to tissue pieces detection").

Each piece project is a copy of its image's project. Before this:
- a marker never gated on the image kept a row at the image's min and max, which sits inside the piece's
  narrower range, so it read as a gate on every piece;
- every region of the image was on every piece, so the Regions sheet listed each one once per piece;
- a region drawn on a piece went with the piece when the split was undone;
- a subset written on the image (`imageid in [img]`, or a shape drawn on it) kept none of the pieces' cells.
"""

from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api
from plexora.plugins.scimap.server import pieceprojects, regions, subsets
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

MARKERS = ["CD3", "CD8a", "PanCK"]
LEFT, RIGHT, ACROSS, OFF = "left", "right", "across", "off"


@pytest.fixture
def library(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "library")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return tmp_path


def _image(tmp_path, n=400):
    """One image with two pieces of tissue side by side: x < 200 and x > 300."""
    rng = np.random.default_rng(1)
    left = rng.uniform(0, 200, n // 2)
    right = rng.uniform(300, 500, n - n // 2)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": np.concatenate([left, right]),
                          "Y_centroid": rng.uniform(0, 500, n)})
    for m in MARKERS:
        frame[m] = rng.lognormal(6, 0.6, n)
    # The image's highest value on the left piece, its lowest on the right: each piece's own range is narrower.
    frame.loc[0, MARKERS], frame.loc[n - 1, MARKERS] = 1e5, 1.0
    path = tmp_path / "in" / "img.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return api.create_table_project(str(path), name="img")["name"], frame


def _working(tmp_path, frame):
    pieces = np.where(frame["X_centroid"].to_numpy() < 250, "img_s1", "img_s2")
    obs = pd.DataFrame({"imageid": pieces, "CellID": frame["CellID"].to_numpy().astype(float),
                        "X_centroid": frame["X_centroid"].to_numpy(), "Y_centroid": frame["Y_centroid"].to_numpy()},
                       index=[str(i) for i in range(len(frame))])
    raw = ad.AnnData(frame[MARKERS].to_numpy(), obs=obs, var=pd.DataFrame(index=MARKERS))
    adata = raw.copy()
    adata.X = np.log1p(adata.X)
    adata.layers["raw"] = raw.X.copy()
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    return path


def _box(x0, x1, y0=100, y1=200):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _gated_and_drawn_before_the_split(parent, frame):
    """In the viewer, before the pieces were found: CD3 gated, CD8a's row left at its full range (what the
    panel saves for a marker never touched), and four regions drawn."""
    from plexora.plugins.gating.server import model
    from plexora.plugins.roi.server import service

    ds = api.project_data(parent)
    model.set_gate(ds, "CD3", 400.0, 1e9)
    full = next(r for r in model.default_rows(ds) if r["channel"] == "CD8a")
    model.set_gate(ds, "CD8a", full["gate_start"], full["gate_end"])
    assert set(model.active_gates(ds)) == {"CD3"}
    names = {}
    for name, ring in ((LEFT, _box(20, 150)), (RIGHT, _box(320, 480)), (ACROSS, _box(100, 400)),
                       (OFF, _box(560, 600))):   # off the tissue, nearer the right piece
        _b, _a, made = service.create_roi(ds, category="Tumour", points=ring, name=name)
        names[name] = made["id"]
    return names


def _split(library):
    parent, frame = _image(library)
    names = _gated_and_drawn_before_the_split(parent, frame)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_counts": {"img_s1": 200, "img_s2": 200}}
    made = pieceprojects.make(document, work, renamed)
    return parent, names, document, work, renamed, made


def _region_names(project):
    from plexora.plugins.roi.server import service

    return sorted(f["name"] for f in service.inventory(project)["features"])


def test_gates_set_before_the_split_reach_each_piece_and_ungated_markers_stay_ungated(library):
    from plexora.plugins.gating.server import model

    _parent, _names, _doc, _work, _renamed, made = _split(library)
    for project in made.values():
        active = model.active_gates(api.project_data(project))
        assert active["CD3"] == pytest.approx((400.0, 1e9))
        assert "CD8a" not in active       # was read as a gate: the image's range sits inside the piece's


def test_regions_drawn_before_the_split_go_to_the_pieces_they_lie_on_once_each(library):
    parent, _names, _doc, _work, _renamed, made = _split(library)
    assert _region_names(made["img_s1"]) == sorted([LEFT, ACROSS])
    assert _region_names(made["img_s2"]) == sorted([RIGHT, ACROSS, OFF])
    assert _region_names(parent) == sorted([LEFT, RIGHT, ACROSS, OFF])     # the image's own are left as drawn


def test_piece_projects_made_before_the_fix_are_tidied_once(library):
    """A notebook split before 2026-12-17: its pieces hold every region and the copied rows. Opened again
    (make with the projects known), they are put right."""
    from plexora.plugins.gating.server import model
    from plexora.plugins.roi.server import service
    from plexora.plugins.roi.server.repository import ROIRepository

    parent, _names, document, work, renamed, made = _split(library)
    image = api.project_data(parent)
    full = next(r for r in model.gate_rows(image) if r["channel"] == "CD8a")
    for project in made.values():   # as an older Plexora left them
        ds = api.project_data(project)
        rows = [dict(r, gate_start=full["gate_start"], gate_end=full["gate_end"]) if r["channel"] == "CD8a"
                else r for r in model.gate_rows(ds)]
        model.put_rows(ds, rows)      # the copied row as it was stored, unclamped
        ROIRepository(project).replace(ROIRepository(project).load()["revision"], ROIRepository(parent).load())
        assert "CD8a" in model.active_gates(ds) and len(service.inventory(project)["features"]) == 4
    pieceprojects._TIDIED.clear()  # noqa: SLF001 -- a new process
    assert pieceprojects.make(document, {**work, "piece_projects": made}, renamed) == made
    assert _region_names(made["img_s1"]) == sorted([LEFT, ACROSS])
    assert _region_names(made["img_s2"]) == sorted([RIGHT, ACROSS, OFF])
    assert all("CD8a" not in model.active_gates(api.project_data(p)) for p in made.values())


def test_a_region_drawn_on_a_piece_is_never_taken_off_it(library):
    from plexora.plugins.roi.server import service

    parent, _names, document, work, renamed, made = _split(library)
    # Drawn on piece 1 after the split, off its cells and nearer piece 2.
    service.create_roi(api.project_data(made["img_s1"]), category="Tumour", points=_box(560, 600, 300, 400),
                       name="mine")
    pieceprojects._TIDIED.clear()  # noqa: SLF001
    pieceprojects.make(document, {**work, "piece_projects": made}, renamed)
    assert "mine" in _region_names(made["img_s1"])


def test_regions_drawn_on_a_piece_go_back_to_its_image_when_the_split_is_undone(library):
    from plexora.plugins.roi.server import service

    parent, names, _doc, _work, _renamed, made = _split(library)
    one = api.project_data(made["img_s1"])
    service.create_roi(one, category="Stroma", points=_box(30, 60, 300, 350), name="new on s1")
    service.update_roi(one, names[LEFT], geometry={"type": "Polygon", "coordinates": [_box(10, 160) + [[10, 100]]]})
    carried = pieceprojects.carry_regions(made["img_s1"], parent)
    assert len(carried) == 2
    assert "new on s1" in _region_names(parent)
    left = next(f for f in service.inventory(parent)["features"] if f["id"] == names[LEFT])
    assert left["hash"] == next(f for f in service.inventory(made["img_s1"])["features"]
                                if f["id"] == names[LEFT])["hash"]
    # Carried once: again, nothing new.
    assert pieceprojects.carry_regions(made["img_s1"], parent) == []


def test_the_notebook_sees_a_region_drawn_on_a_piece(library):
    from plexora.plugins.roi.server import service

    parent, _names, document, work, _renamed, made = _split(library)
    with_pieces = {**document, "working": {**work, "piece_projects": made}}
    before = regions.digest(with_pieces)
    service.create_roi(api.project_data(made["img_s2"]), category="Tumour", points=_box(320, 340), name="x")
    assert regions.digest(with_pieces) != before


def test_a_subset_written_on_the_image_keeps_its_pieces_cells(library):
    from plexora.plugins.scimap.server import subsetstep

    parent, frame = _image(library)
    path = _working(library, frame)
    work = {"path": str(path), "image_column": "imageid", "image_pieces": {"img_s1": "img", "img_s2": "img"},
            "x_column": "X_centroid", "y_column": "Y_centroid", "n_cells": len(frame), "exists": True,
            "columns": [{"name": "imageid", "kind": "category"}, {"name": "X_centroid", "kind": "number"},
                        {"name": "Y_centroid", "kind": "number"}]}
    document = {"cells": [], "working": work}
    left = int((frame["X_centroid"] < 150).sum())

    # By image: every piece of it.
    assert subsetstep.count(document, work, {"imageid": ["img"]}) == len(frame)
    by_rule = {"obs": "imageid", "in": ["img"]}
    assert subsetstep.count(document, work, by_rule) == len(frame)
    # A shape drawn on the image: on whichever piece its cells are now.
    shape = {"polygon": [[0, 0], [150, 0], [150, 500], [0, 500]], "image": "img"}
    assert subsetstep.count(document, work, shape) == left
    assert subsetstep.count(document, work, {"all": [by_rule, shape]}) == left
    # Left out by image: none of its pieces either.
    assert subsetstep.count(document, work, {"obs": "imageid", "not": ["img"]}) == 0


def test_across_pieces_reads_both_forms_and_leaves_the_rest():
    work = {"image_column": "imageid", "image_pieces": {"a_s1": "a", "a_s2": "a"}}
    assert subsets.across_pieces({"imageid": "a"}, work) == {"imageid": ["a", "a_s1", "a_s2"]}
    assert subsets.across_pieces({"imageid": ["b"]}, work) == {"imageid": ["b"]}
    assert subsets.across_pieces({"obs": "imageid", "in": ["a", "b"]}, work) == \
        {"obs": "imageid", "in": ["a", "a_s1", "a_s2", "b"]}
    marker = {"marker": "CD3", "min": 1.0}
    assert subsets.across_pieces(marker, work) == marker
    shape = {"polygon": [[0, 0], [1, 0], [1, 1]], "image": "a"}
    assert subsets.across_pieces({"not": shape}, work) == \
        {"not": {"any": [{**shape, "image": "a_s1"}, {**shape, "image": "a_s2"}]}}
    # The record on the notebook when the step's own record has none.
    assert subsets.across_pieces({"imageid": "a"}, {"image_column": "imageid"},
                                 {"working": {"image_pieces": work["image_pieces"]}})["imageid"][1:] == ["a_s1", "a_s2"]
    assert subsets.across_pieces({"imageid": "a"}, {}) == {"imageid": "a"}
