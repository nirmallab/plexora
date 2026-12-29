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


def test_a_distance_chooses_its_types_and_images_on_the_plot():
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
