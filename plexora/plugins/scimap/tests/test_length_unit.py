"""Distances in µm or pixels: every plot that shows a length has the setting where the size of a pixel is known, opens in
µm, and says the same thing in pixels."""
from __future__ import annotations

import copy

import numpy as np
import pytest

from plexora.plugins.scimap.server import figures, views
from plexora.plugins.scimap.tests.test_distance_log import node

WORK = {"image_column": "imageid", "images": ["a", "b"], "markers": ["m1"], "coordinates": "px"}
PIXEL = {"pixel_size": {"a": 0.5, "b": 0.5}}


def _ctx(work, tool="distance", **kw):
    c = views.context(tool, {"label": "d", "inputs": {"source": "ct"}, "kwargs": {"phenotype": "ct"}}, work)
    for name, value in kw.items():
        setattr(c, name, value)
    return c


def test_microns_where_the_pixel_size_is_known_else_pixels():
    known = _ctx({**WORK, **PIXEL})
    assert (known.length_unit, known.length_scale) == ("µm", 0.5)
    pixels = views.shown_in(known, {"length_unit": "px"})
    assert (pixels.length_unit, pixels.length_scale) == ("px", 1.0) and known.length_unit == "µm"
    plain = _ctx(WORK)
    assert (plain.length_unit, plain.length_scale) == ("px", 1.0)
    mixed = _ctx({**WORK, "pixel_size": {"a": 0.5, "b": 0.3}})
    assert mixed.length_unit == "px"  # one number cannot say both
    stored = _ctx({**WORK, "coordinate_unit": "um"})
    assert (stored.length_unit, stored.length_scale) == ("µm", 1.0)


def test_the_setting_is_offered_only_where_it_changes_something():
    tissue = {"distance": "tissue", "interaction": "tissue"}
    for tool, view in tissue.items():
        def offered(work):
            return next(v for v in views.catalogue(tool, _ctx(work, tool))["views"] if v["id"] == view)
        got = offered({**WORK, **PIXEL})
        assert "length_unit" in got["controls"] and got["defaults"]["length_unit"] == "um"
        assert "length_unit" not in offered(WORK)["controls"]
        assert "length_unit" not in offered({**WORK, "coordinate_unit": "um"})["controls"]
    ids = {t: {v.id for v in views.CATALOGUE.get(views.FAMILY.get(t, t), ())} for t, _ in views.LENGTH_VIEWS}
    missing = [(t, v) for t, v in views.LENGTH_VIEWS if v not in ids[t]]
    assert not missing, missing


def test_what_is_typed_keeps_its_unit():
    """Within is set in µm: read in pixels, the plot asks for the same distance, not for 10 px."""
    c = _ctx({**WORK, **PIXEL})
    micron, pixel = (views.within_of(views.shown_in(c, {"length_unit": u}), {"reach": 10}) for u in ("um", "px"))
    assert (micron["reach"], micron["micron"], micron["unit"]) == (10, 0.5, "µm")
    assert (pixel["reach"], pixel["micron"], pixel["unit"]) == (20, None, "px")


FIG = {"data": [{"type": "scatter", "x": [10.0, None, 30.0], "y": ["A", "B", "C"], "error_x": {"array": [2.0, 1.0, 4.0]},
                 "customdata": [["12.0", "[8, 1,016]", 0.01] for _ in range(3)],
                 "hovertemplate": "Effect: %{customdata[0]}<br>95% CI: %{customdata[1]}<br>FDR: %{customdata[2]}"}],
       "layout": {"xaxis": {"range": [0, 40]}, "shapes": [{"xref": "x", "x0": 10, "x1": 10, "yref": "paper", "y0": 0, "y1": 1}]}}


def test_an_axis_is_read_in_the_other_unit():
    fig = copy.deepcopy(FIG)
    figures._scale_axis(fig["data"], fig["layout"], {"axis": "x", "scale": 0.5})
    trace, layout = fig["data"][0], fig["layout"]
    assert trace["x"] == [5.0, None, 15.0] and trace["error_x"]["array"] == [1.0, 0.5, 2.0] and trace["y"] == ["A", "B", "C"]
    assert trace["customdata"][0] == ["6", "[4, 508]", 0.01]  # the difference and its interval, never the p
    assert layout["xaxis"]["range"] == [0, 20] and layout["shapes"][0]["x0"] == 5 and layout["shapes"][0]["y1"] == 1


def test_a_logged_axis_is_shifted():
    layout = {"yaxis": {"type": "log", "range": [0, 2]}}
    data = [{"type": "violin", "y": [1.0, 100.0], "x0": "A"}]
    figures._scale_axis(data, layout, {"axis": "y", "scale": 0.1})
    assert np.allclose(layout["yaxis"]["range"], [-1, 1]) and np.allclose(data[0]["y"], [0.1, 10])


def test_a_heatmaps_color_is_read_in_the_other_unit():
    data = [{"type": "heatmap", "z": [[4.0, None]], "zmin": -4, "zmax": 4, "colorbar": {"len": 1}, "x": ["a", "b"]}]
    figures._scale_axis(data, {}, {"axis": "z", "scale": 0.25})
    assert data[0]["z"] == [[1.0, None]] and (data[0]["zmin"], data[0]["zmax"]) == (-1, 1)


def test_the_file_is_ticked_in_the_unit_read():
    from matplotlib.figure import Figure

    figure = Figure()
    ax = figure.subplots()
    ax.plot([0, 100], [0, 1])
    figures._scale_axis_download(figure, {"length_axis": {"axis": "x", "scale": 0.325}})
    figure.canvas.draw()
    ticks = [t.get_text() for t in ax.get_xticklabels()]
    assert ticks and all(float(t) == pytest.approx(at * 0.325) for t, at in zip(ticks, ax.get_xticks()))
    assert all(len(t) <= 4 for t in ticks)


def test_what_across_radii_computed_is_not_read_by_another_view():
    """It is a table of its own: Share of tissue, opened after it, said its result was missing."""
    figures._computed.clear()
    work = {**WORK, **PIXEL}
    figures._computed[figures._held_key("r1", work)] = made = object()
    assert figures.held("r1", work) is made and figures.held("r1", WORK) is None
    figures._computed.clear()


def test_the_map_says_its_lengths_in_either_unit():
    got = node("""
        const view = (over) => Object.assign({ coordMeta: { unit: "px", microns_per_unit: 0.5 }, pair: null, polar: null,
            scatter: {}, state: {}, hasPair: () => false, lengths: P.lengths, colorScale: P.colorScale }, over);
        const both = (v) => [v.lengths().unit, v.lengths().scale, v.colorScale()];
        const color = { color: "d_distance", color_length: true }, state = { column: "d_distance" };
        console.log(JSON.stringify([
            both(view({})), both(view({ scatter: { in_px: true } })), both(view({ coordMeta: { unit: "px" } })),
            both(view({ coordMeta: { unit: "µm", microns_per_unit: 1 } })),
            both(view({ scatter: color, state })), both(view({ scatter: { ...color, in_px: true }, state }))]));
    """)
    assert got == [["µm", 0.5, 1], ["px", 1, 1], ["px", 1, 1], ["µm", 1, 1], ["µm", 0.5, 0.5], ["px", 1, 1]]
