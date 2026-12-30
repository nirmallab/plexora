"""One figure of several plots of the notebook, kept in the Figure Builder: asked for one, the assistant computed every panel
again in a script of its own (2026-12-30)."""

from __future__ import annotations

import io

import pytest

from plexora.plugins.scimap.server import figurebook, handson, registry
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: F401
from plexora.plugins.scimap.tests.test_handson import _composition, _done, hands  # noqa: F401


def test_rows_hold_the_panels_in_order_and_stay_on_the_page():
    for shapes, own in (([1.0], [59]), ([1, 1.45, 1, 1], [153, 81, 59, 59]), ([2.5] * 5, [60] * 5), ([1] * 12, [200] * 12), ([0.4, 6.0], [90, 30])):
        boxes = figurebook.rows_of(shapes, 190, 277, own)
        assert all(x >= 0 and x + w <= 190.01 and y + h <= 277.01 for x, y, w, h in boxes), boxes
        assert [(round(y, 3), x) for x, y, _w, _h in boxes] == sorted((round(y, 3), x) for x, y, _w, _h in boxes), "read left to right, then down"
        for (_x, _y, w, h), shape, high in zip(boxes, shapes, own):
            assert w / (h - figurebook.STRIP) == pytest.approx(shape), "no picture is stretched"
            assert h - figurebook.STRIP <= 1.25 * high + 0.01, "none is enlarged until it is soft"


def test_a_figure_of_two_steps_is_a_file_and_stays_in_the_figure_builder(hands):  # noqa: F811
    from PIL import Image

    from plexora.plugins.figure_builder.server import repository

    first = _composition(hands)
    cell = first["cell_id"] if isinstance(first, dict) else _done(hands("scimap_analyze", tool="composition"))["cell_id"]
    panels = [{"cell_id": cell, "name": "stacked"}, {"cell_id": cell, "name": "counts"}]
    legend = "Figure 1. What each image holds. " * 8 + "\n(A) Shares. (B) Counts."
    said = _done(hands("scimap_save_file", what="figure", panels=panels, filename="Figure 1", text=legend))
    assert said["file"].endswith(".pdf") and handson.file_of(hands.world.id, said["file"]).read_bytes()[:4] == b"%PDF"
    kept = repository.load(said["figure"])
    assert kept["title"] == "Figure 1" and [p["label"]["text"] for p in kept["panels"].values()] == ["A", "B"]
    words = next(iter(kept["annotations"].values()))
    assert " ".join(words["text"].split()) == " ".join(legend.split()) and len(words["rich"]["lines"]) >= 3
    assert repository.get_thumbnail(said["figure"])
    look = hands("scimap_look_at_plot", file=said["figure"])
    picture = look.get("_images") or (look.get("result") or {}).get("_images")
    assert Image.open(io.BytesIO(picture[0])).width > 500
    before = len(repository.list_figures())
    for wrong in ([], [{"cell_id": "c_none", "name": "stacked"}], [{"cell_id": cell, "name": "nothing"}], [{"file": "../x.png"}]):
        assert not hands("scimap_save_file", what="figure", panels=wrong)["ok"], wrong
    assert len(repository.list_figures()) == before, "a figure that could not be made leaves nothing behind"


def test_a_step_that_takes_labels_says_a_type_can_be_split_in_words():
    for tool in ("interaction", "distance", "composition"):
        source = next(f for f in registry.record(tool)["parameters"] if f["name"] == "source")
        assert "Macrophage by CD163" in source["help"], source
    asked = registry.not_considered("Split macrophages by CD163", "No analysis splits a cell type by a marker into a new label column; interaction needs one", ("c-split", 1))
    assert asked and "Macrophage by CD163" in asked
    assert registry.not_considered("Split macrophages by CD163", "again", ("c-split", 1)) is None


def test_a_script_for_large_against_small_nests_is_told_the_step_that_does_it():
    """A script was written for it twice though a compare step takes both places in words (2026-12-30)."""
    asked = registry.not_considered("T cells in large versus small tumor nests", "aggregates gives patches but splits none by size", ("c-size", 1))
    assert asked and "inside large Tumor nest" in asked and "minus" in asked
    assert registry.not_considered("T cells in large versus small tumor nests", "again", ("c-size", 1)) is None, "said once"
    other = registry.not_considered("Fit a curve to the size of each image", None, ("c-curve", 1))
    assert "Tumor nest" not in (other or "")
    by = next(f for f in registry.record("compare")["parameters"] if f["name"] == "by")
    assert "inside large Tumor nest" in str(by)


def test_a_tissue_map_is_drawn_at_the_size_of_its_panel(monkeypatch):
    """Shrunk from a full page, its key could not be read."""
    from plexora.plugins.scimap.server import figures, views

    monkeypatch.setattr(figures, "_map_figsize", lambda work, image=None: (6.0, 4.5))
    spec = {"fn": "spatialScatterPlot", "scatter": {"image": "A"}}
    alone = figures.export_layout(spec, {"path": "x"}).get("figsize")
    panel = figures.export_layout(spec, {"path": "x"}, views.clean_opts({"panel": True})).get("figsize")
    assert alone == (6.0, 4.5) and panel[0] == figures.PANEL_IN and panel[0] / panel[1] == pytest.approx(alone[0] / alone[1], abs=0.02)


def test_a_sample_column_given_as_the_group_is_what_images_are_grouped_by(hands):  # noqa: F811
    """`group`: "arm" was read as the one group called arm: no bar was left, and the figure failed on Python's own words (2026-12-30)."""
    from plexora.plugins.scimap.server import agentsteps, notebooks

    said = _done(hands("scimap_analyze", tool="composition"))
    cell, nb = said["cell_id"], hands.world.id
    column = next(c for c in ("arm", "group", "Response", "condition") if c in str(notebooks.view(nb, guide=False)["working"].get("columns")) or c in str(hands("scimap_read_notebook", table="samples")))
    assert agentsteps.settings_of(nb, cell, "grouped", {"group": column}) == {"groupby": column}
    assert _done(hands("scimap_save_file", what="figure", panels=[{"cell_id": cell, "name": "grouped", "settings": {"group": column}}]))["file"]
    nothing = hands("scimap_save_file", what="figure", panels=[{"cell_id": cell, "name": "grouped", "settings": {"groups": ["No such type"]}}])
    assert nothing["ok"] or "NoneType" not in nothing["error"]["message"], nothing


def test_maps_side_by_side_say_which_image_each_is():
    from matplotlib.figure import Figure

    from plexora.plugins.scimap.server import figures, functionstep

    figure = Figure()
    axis = figure.add_subplot()
    axis.set_title("Cell types")
    spec = {"fn": "spatialScatterPlot", "scatter": {"image": "CRC_35"}}
    assert figures._says_image(figure, spec) and axis.get_title() == "Cell types, CRC_35"
    assert not figures._says_image(figure, spec), "said once"
    assert not figures._says_image(figure, {**spec, "fn": "umap", "scatter": {"image": "B"}})
    assert "`tool` 'python'" in functionstep.refusal("python") and "no function" in functionstep.refusal("nothing.at.all")
