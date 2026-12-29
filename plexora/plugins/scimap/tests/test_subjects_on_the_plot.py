"""What a plot is of -- its cell types, marker, group and image -- is chosen on the plot, and is not in the sidebar as well
(owner, 2026-12-28)."""
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import views

STATIC = Path(__file__).resolve().parents[1] / "static"


def _shown(tool, view_id, images=("a", "b"), **extra):
    c = views.Ctx(tool=tool, label="r", source="ct", image="imageid", images=list(images), markers=["CD3", "CD20"],
                  columns={"ct": {"categories": ["B", "T"]}}, layer="raw", log=None, x="X", y="Y", **extra)
    return next(v for v in views.catalogue(tool, c)["views"] if v["id"] == view_id)


def test_a_distance_chooses_its_types_and_images_on_the_plot(monkeypatch):
    monkeypatch.setattr(views, "_distance_has", lambda name: True)  # whichever SCIMAP Pro is installed
    near = _shown("distance", "nearby")
    assert near["subjects"] == ["pair_from", "pair_to", "images"]
    # Nothing is left for the sidebar but the unit it is read in.
    assert set(near["controls"]) - set(near["on_plot"]) <= {"length_unit"}
    violin = _shown("distance", "distribution")
    assert violin["subjects"] == ["from", "to", "images"] and "scale" in violin["on_plot"]
    assert {"split", "target_cells"} <= set(violin["controls"]) - set(violin["on_plot"])


def test_a_matrix_keeps_its_filters_in_the_sidebar():
    matrix = _shown("distance", "matrix")
    assert matrix["subjects"] == ["images"] and not {"from", "to"} & set(matrix["on_plot"])


@pytest.mark.parametrize("tool", sorted(views.CATALOGUE))
def test_no_view_leaves_what_it_is_of_in_the_sidebar(tool):
    every = views.controls(views.Ctx(tool=tool, label="r", source="ct", image="imageid", images=["a", "b"], markers=["m"],
                                     columns={}, layer=None, log=None, x="X", y="Y"))
    for v in views.CATALOGUE[tool]:
        on_plot, subjects = views.plot_keys(v, list(v.controls), every)
        assert set(subjects) <= set(on_plot) and len(on_plot) == len(set(on_plot))
        left = set(v.controls) - set(on_plot)
        assert not left & set(views.IMAGE_KEYS), v.id
        # One pair, marker or group is a choice of what to look at, wherever the view has it.
        one = {"pair_from", "pair_to", "area_pair", "feature", "markerA", "markerB", "marker_group", "polar_marker",
               "polar_group", "polar_toward", "within", "region", "polar_image"}
        assert not left & one, (v.id, left & one)


def test_the_page_draws_them_and_the_sidebar_does_not():
    page = (STATIC / "scimapViews.js").read_text(encoding="utf-8")
    assert "reg.pickHost.replaceChildren(...subjects(s, p))" in page
    side = (STATIC / "scimapInspector.js").read_text(encoding="utf-8")
    assert side.count("view.on_plot || []") == 2, "the plots' sidebar and the maps'"
    assert 'this.row("Color by"' not in side, "Color by is on the map's own bar"
    # The marker or cells a map reads only when it shows a marker come and go with its switch.
    assert 'const READ_BY = { feature: "tint", within: "tint", markerA: "gene_color" };' in page


def test_a_polarization_result_with_no_tested_pair_says_so(monkeypatch):
    """Too few cells: the plots of pairs say it in words, never SCIMAP Pro's "marker ['DNA'] is not in the result"."""
    import pandas as pd

    from plexora.plugins.scimap.server import figures, results, views

    empty = pd.DataFrame({k: [] for k in ("image", "marker", "toward", "group", "nCells", "effect")})
    monkeypatch.setattr(results, "_uns_frame", lambda path, label: empty)
    monkeypatch.setattr(results, "_uns_dict", lambda path, name: {"markers": ["DNA", "CD8"], "toward": ["DNA", "CD8"]})
    eff = {"key": "sp.spatialPolarization", "label": "pol", "kwargs": {"label": "pol"}, "inputs": {}}
    work = {"exists": True, "path": "/nowhere.h5ad", "images": ["a"], "image_column": "imageid", "n_cells": 64,
            "markers": ["DNA", "CD8"], "columns": [], "layers": [], "obsm": [], "uns": ["pol"]}
    c = views.context("polarization", eff, work)
    assert c.polar_none and views.controls(c)["polar_group"]["labels"] == {"all": "All cells"}
    for view in ("matrix", "profile", "rose"):
        drawn = figures.draw("polarization", eff, "/nowhere.h5ad", work, view)
        assert drawn["unavailable"] == "No pair had enough scored cells to test." and "error" not in drawn, view


def test_a_polarization_picker_says_the_pair_drawn():
    """PD1 chosen while CD8 → PD1 was shown: PD1 toward itself was never tested, so the plot draws PD1 → CD8 and its
    picker says so. A heatmap of every marker reads a cell type any of them was tested in."""
    from plexora.plugins.scimap.server import views

    pairs = {"CD8": {"all": ["PD1"], "T": ["PD1"]}, "PD1": {"all": ["CD8"], "M": ["CD8"]}}
    c = views.Ctx(tool="polarization", label="r", source="ct", image="imageid", images=["a"], markers=["CD8", "PD1"],
                  columns={}, layer=None, log=None, x="X", y="Y")
    c.tested, c.polar_pairs, c.polar_groups = True, pairs, ["T", "M", "B"]
    c.features = c.towards = ["CD8", "PD1"]
    c.top, c.top_toward = "CD8", "PD1"
    rose, matrix = (next(v for v in views.CATALOGUE["polarization"] if v.id == i) for i in ("rose", "matrix"))
    drawn = views.polar_drawn(rose, c, {"polar_marker": "PD1"})
    assert drawn == {"polar_toward": {"value": "CD8", "only": ["CD8"]}, "polar_group": {"value": "all", "only": ["all", "M"]}}
    assert views.polar_drawn(rose, c, {"polar_marker": "PD1", "polar_group": "T"})["polar_group"]["value"] == "all"
    assert views.polar_drawn(matrix, c, {"polar_group": "M"}) == {"polar_group": {"value": "M", "only": ["all", "T", "M"]}}
    assert matrix.kw(c, {"polar_group": "M"})["group"] == "M" and matrix.title(c, {"polar_group": "M"}).endswith(" in M")
    assert matrix.kw(c, {"polar_group": "B"})["group"] is None
    js = (STATIC / "scimapViews.js").read_text(encoding="utf-8")
    assert "subjects(s, p, entry.chosen)" in js and "own && own.only" in js
