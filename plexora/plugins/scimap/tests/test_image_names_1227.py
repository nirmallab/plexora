"""Long image names on a plot are drawn as the parts that tell them apart, and a matrix of a few pairs fills its card."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import figures

LONG = [f"A100_{a}_4_20250102_{b}_ImageFullTif_s{k}" for a, b in ((1041, "090000"), (1042, "093000")) for k in (1, 2)]


@pytest.mark.parametrize("names, short", [
    (LONG, ["1041 s1", "1041 s2", "1042 s1", "1042 s2"]),
    ([f"melanoma_cohort_batch_slide_{i}" for i in (1, 2, 3)], ["slide 1", "slide 2", "slide 3"]),
    (["image_01", "image_02"], None),                                   # short already
    (["a_very_long_name_of_one_image", "another long one"], None),       # the parts do not line up
    ([LONG[0]], None),
])
def test_long_names_keep_what_differs(names, short):
    assert figures.image_names(names) == (dict(zip(names, short)) if short else {})


def test_the_plot_keeps_the_whole_name_beside_the_short_one():
    class C:
        images = LONG
        pieces = False

    fig = {"data": [{"type": "bar", "name": LONG[0], "x": ["T cell"], "y": [3]}, {"type": "heatmap", "x": LONG, "y": ["a"]},
                    {"type": "bar", "name": LONG[1], "x": ["T cell"], "y": [3]}],
           "layout": {"xaxis2": {"categoryarray": LONG}}}
    fig["data"][1]["xaxis"] = "x2"
    figures._image_axes(fig, C)  # noqa: SLF001
    assert fig["layout"]["xaxis2"]["tickvals"] == LONG and fig["layout"]["xaxis2"]["ticktext"][0] == "1041 s1"
    assert [t.get("name") for t in fig["data"]] == ["A100_1041_4_20250102_090000_ImageFullTif_s1".split("_")[-1], None, "s2"]
    assert fig["data"][0]["meta"]["smName"] == LONG[0]


@pytest.mark.parametrize("n, square", [(3, False), (12, True)])
def test_a_matrix_of_a_few_types_takes_the_width(n, square):
    names = [f"type {i}" for i in range(n)]
    fig = {"data": [{"type": "heatmap", "x": names, "y": names, "z": [[0.0] * n] * n, "colorbar": {}}],
           "layout": {"height": 500, "yaxis": {"scaleanchor": "x"}, "xaxis": {}}}
    out, _thin = figures.restyle(fig, {"fn": "spatialCooccurrence", "kwargs": {}, "name": "matrix"})
    assert bool((out["layout"].get("meta") or {}).get("smSquare")) is square
    assert ("scaleanchor" in out["layout"]["yaxis"]) is square and out["layout"]["height"] >= 260
