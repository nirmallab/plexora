"""An export draws the cells a panel was captured with, at print resolution.

A panel captured on a Cell Explorer phenotype map used to export as the bare
channels with "cell_explorer" listed as not reproduced. The scene records the
colouring (the plugin's state) and how the cells were drawn (core's cell
layers), so the export now draws them itself: the colours come from the plugin
that owns the layer, asked by name (`Plugin.cell_colours_factory`), and the
mask and centroids are core's, read at the export's own resolution and never
through `data_model`.

Checked against a hand-built project whose every cell is known: a grid of
round cells, each with a phenotype, so a pixel's expected colour can be
written down.
"""

import json

import numpy as np
import pytest

from plexora.plugins.figure_builder.server import cells, export, render, repository, schema
from plexora.server.models import data_model
from plexora.server.utils.label_overlay import boundary_mask, resize_labels_nearest
from tests.agent_fixtures import blob_scene, write_image_pyramid, write_mask_pyramid
from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project, use_data_root

SIZE = 256
NAME = "cells_demo"
PHENOTYPE = {"negative": "T cell", "positive": "Tumor", "borderline": "Stroma"}
COLOURS = {"T cell": "#00ff00", "Tumor": "#ff00ff", "Unassigned": "#5b6675"}
MAGENTA = (255, 0, 255)
GREEN = (0, 255, 0)


@pytest.fixture
def made(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path)
    folder = tmp_path / f"_{NAME}_files"
    folder.mkdir()
    image, labels, cell_list = blob_scene(size=SIZE, grid=4, radius=18)
    image_path = write_image_pyramid(folder / "image.ome.tif", image)
    mask_path = write_mask_pyramid(folder / "mask.tif", labels)
    csv_path = folder / "cells.csv"
    rows = ["CellID,X_centroid,Y_centroid,DNA,CD8,phenotype"]
    for cell in cell_list:
        rows.append(f"{cell['id']},{cell['x']:.3f},{cell['y']:.3f},{cell['dna']:.3f},"
                    f"{cell['cd8']:.3f},{PHENOTYPE[cell['group']]}")
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    record = project(NAME, dataset=csv_spec(csv_path, markers=("DNA", "CD8"),
                                            metadata=("phenotype",)),
                     segmentation=str(mask_path),
                     image=image_spec(channels=("DNA", "CD8"), width=SIZE, height=SIZE,
                                      src=str(image_path)),
                     confirmed=ALL_CONFIRMED)
    (tmp_path / "config.json").write_text(json.dumps({NAME: record.to_entry()}),
                                          encoding="utf-8")

    def explode(*_args, **_kwargs):
        raise AssertionError("an export must never load a datasource")

    monkeypatch.setattr(data_model, "load_datasource", explode)
    monkeypatch.setattr(data_model, "ensure_loaded", explode)
    return {"labels": labels, "cells": cell_list, "csv": csv_path}


def _scene(mode="filled", *, hidden=("Stroma",), opacity=1.0, state=None, orientation=None,
           layers=None, display=None):
    viewport = {"x": 0, "y": 0, "w": SIZE, "h": SIZE}
    if orientation:
        viewport["orientation"] = orientation
    state = state or {
        "column": "phenotype", "kind": "categorical",
        "display": {"mode": mode, "opacity": opacity},
        "categorical": {"colors": {}, "hidden": list(hidden), "resolved": {
            label: colour for label, colour in COLOURS.items() if label not in hidden}},
        "continuous": None}
    return {
        "viewport": viewport,
        "channels": [{"key": "DNA", "fullname_at_capture": "DNA", "visible": True,
                      "color": {"r": 0, "g": 0, "b": 255}, "window": [0, 6000]}],
        "core_overlays": {
            "cell_layers": layers if layers is not None else [
                {"name": "cell_explorer", "mode": mode, "opacity": opacity,
                 "visible": True, "z": 0}],
            "layers": [], "cell_display": display},
        "plugins": {"cell_explorer": {"version": "test", "state": state}} if layers is None
        else {},
    }


def _render(scene, width=SIZE * 2, dpi=300):
    with render.SourceImage(NAME) as source:
        image, detail = render.render_panel(source, scene, width, width, dpi=dpi)
    return np.asarray(image), detail


def _bare(width=SIZE * 2):
    """The same panel with no cells drawn."""
    scene = _scene()
    scene["core_overlays"]["cell_layers"] = []
    scene["plugins"] = {}
    return _render(scene, width)[0]


def _cell(made, phenotype):
    return next(c for c in made["cells"] if PHENOTYPE[c["group"]] == phenotype)


def test_filled_cells_take_their_category_colour(made):
    pixels, detail = _render(_scene("filled"))
    tumor, tcell = _cell(made, "Tumor"), _cell(made, "T cell")
    assert tuple(pixels[int(tumor["y"] * 2), int(tumor["x"] * 2)]) == MAGENTA
    assert tuple(pixels[int(tcell["y"] * 2), int(tcell["x"] * 2)]) == GREEN
    assert detail["overlays_drawn"] == [
        {"name": "cell_explorer", "mode": "filled", "opacity": 1.0}]
    assert "overlays_failed" not in detail


def test_a_hidden_category_is_not_drawn(made):
    pixels, _ = _render(_scene("filled"))
    bare = _bare()
    stroma = _cell(made, "Stroma")
    y, x = int(stroma["y"] * 2), int(stroma["x"] * 2)
    assert tuple(pixels[y, x]) == tuple(bare[y, x])
    # Nor its outline: nothing of a hidden cell differs from the bare panel.
    inside = resize_labels_nearest(made["labels"], SIZE * 2, SIZE * 2) == stroma["id"]
    assert np.array_equal(pixels[inside], bare[inside])


def test_outlines_are_drawn_at_export_resolution(made):
    pixels, _ = _render(_scene("outlines"))
    bare = _bare()
    labels = resize_labels_nearest(made["labels"], SIZE * 2, SIZE * 2)
    tumor = _cell(made, "Tumor")
    edge = boundary_mask(labels, cells.outline_radius(300)) & (labels == tumor["id"])
    interior = (labels == tumor["id"]) & ~edge
    assert edge.any() and interior.any()
    # Every boundary pixel of the cell is its colour; inside, the tissue.
    assert np.all(pixels[edge] == MAGENTA)
    assert np.array_equal(pixels[interior], bare[interior])
    # One export pixel thick at 300 DPI -- the boundary found AT the export's
    # size, not the source's boundary enlarged to two pixels.
    assert cells.outline_radius(300) == 1
    coloured = np.all(pixels == MAGENTA, axis=-1) & (labels == tumor["id"])
    assert np.array_equal(coloured, edge)
    enlarged = resize_labels_nearest(boundary_mask(made["labels"], 1) * made["labels"],
                                     SIZE * 2, SIZE * 2) == tumor["id"]
    assert coloured.sum() < enlarged.sum()


def test_opacity_blends_the_colour_over_the_tissue(made):
    pixels, _ = _render(_scene("filled", opacity=0.5))
    bare = _bare()
    tumor = _cell(made, "Tumor")
    y, x = int(tumor["y"] * 2), int(tumor["x"] * 2)
    expected = np.asarray(bare[y, x], float) * 0.5 + np.asarray(MAGENTA, float) * 0.5
    assert np.allclose(pixels[y, x], expected, atol=1)


def test_centroids_are_dots_in_the_category_colour(made):
    pixels, detail = _render(_scene("centroids"))
    bare = _bare()
    tumor = _cell(made, "Tumor")
    y, x = int(round(tumor["y"] * 2)), int(round(tumor["x"] * 2))
    expected = np.asarray(bare[y, x], float) * (1 - cells.DOT_ALPHA) \
        + np.asarray(MAGENTA, float) * cells.DOT_ALPHA
    assert np.allclose(pixels[y, x], expected, atol=2)
    assert detail["overlays_drawn"][0]["mode"] == "centroids"
    # Away from any centroid the panel is untouched.
    assert tuple(pixels[2, 2]) == tuple(bare[2, 2])


def test_a_turned_panel_draws_its_cells_where_the_turn_put_them(made):
    orientation = {"degrees": 90, "flip_h": False, "flip_v": False,
                   "frame_w": SIZE, "frame_h": SIZE}
    pixels, detail = _render(_scene("filled", orientation=orientation))
    tumor = _cell(made, "Tumor")
    # Clockwise by 90 in image axes: (x, y) lands at (S - y, x).
    x, y = (SIZE - tumor["y"]) * 2, tumor["x"] * 2
    assert tuple(pixels[int(y), int(x)]) == MAGENTA
    assert detail["overlays_drawn"]


def test_continuous_colouring_follows_the_recorded_ramp(made):
    from plexora.server.utils import colormaps

    state = {"column": "CD8", "kind": "continuous", "display": {"mode": "filled"},
             "categorical": None,
             "continuous": {"palette": "viridis", "custom": {}, "range": {"mode": "auto"},
                            "hidden": False, "domain": [0, 5000]}}
    pixels, _ = _render(_scene("filled", state=state))
    cell = made["cells"][0]
    index = int(np.clip(np.round(cell["cd8"] * 255 / 5000), 0, 255))
    expected = colormaps.ramp("viridis")[index]
    assert np.allclose(pixels[int(cell["y"] * 2), int(cell["x"] * 2)], expected, atol=1)


def test_core_white_outlines_are_drawn_when_no_tool_coloured_the_cells(made):
    scene = _scene(layers=[], display={"mode": "outlines", "opacity": 1.0, "filtered": False})
    pixels, detail = _render(scene)
    bare = _bare()
    labels = resize_labels_nearest(made["labels"], SIZE * 2, SIZE * 2)
    edge = boundary_mask(labels, 1)
    alpha = 220 / 255
    expected = bare[edge].astype(float) * (1 - alpha) + 255 * alpha
    assert np.allclose(pixels[edge], expected, atol=1)
    assert detail["overlays_drawn"][0]["name"] == cells.CORE_DISPLAY
    with render.SourceImage(NAME) as source:
        assert render.panel_report(source, scene, 40, 300)["missing_overlays"] == []


def test_a_filtered_core_display_is_reported_not_drawn_whole(made):
    scene = _scene(layers=[], display={"mode": "outlines", "opacity": 1.0, "filtered": True})
    pixels, detail = _render(scene)
    assert np.array_equal(pixels, _bare())
    with render.SourceImage(NAME) as source:
        report = render.panel_report(source, scene, 40, 300)
    assert report["missing_overlays"] == [cells.CORE_DISPLAY]


def test_a_drawn_overlay_is_no_longer_reported_missing(made):
    with render.SourceImage(NAME) as source:
        report = render.panel_report(source, _scene("filled"), 40, 300)
    assert report["missing_overlays"] == []
    assert report["cell_overlays"] == ["cell_explorer"]


def test_without_cell_explorer_the_overlay_is_still_reported(made, monkeypatch):
    """A build without the plugin exports the channels and says the colouring
    is not in the file, as it always did."""
    monkeypatch.setenv("PLEXORA_PLUGINS", "figure_builder")
    pixels, detail = _render(_scene("filled"))
    assert np.array_equal(pixels, _bare())
    assert not detail.get("overlays_drawn")
    with render.SourceImage(NAME) as source:
        report = render.panel_report(source, _scene("filled"), 40, 300)
    assert report["missing_overlays"] == ["cell_explorer"]


def _figure(scene):
    figure_id = repository.create("Cells")
    repository.apply(figure_id, 0, [
        {"op": "add_source", "source": {
            "source_id": "src_1", "kind": "plexora_project", "datasource": NAME,
            "display_name": "Cells", "image": {"width": SIZE, "height": SIZE},
            "pixel_size": {"value": 0.5, "unit": "µm"},
            "channels": [{"key": "DNA", "fullname_at_capture": "DNA"}]}},
        {"op": "add_panel", "panel": {
            "panel_id": "pnl_1", "source_id": "src_1",
            "scene": {**scene, "source_id": "src_1"},
            "placement": {"page_id": "pg_1", "x_mm": 10, "y_mm": 10,
                          "w_mm": 40, "h_mm": 40, "z": 0}}},
    ])
    return repository.load(figure_id)


def test_the_scene_keeps_what_the_export_draws_from(made):
    scene = _scene(layers=[], display={"mode": "filled", "opacity": 0.4, "filtered": False})
    scene["core_overlays"]["cells_muted"] = True
    stored = schema.normalize_scene(scene)["core_overlays"]
    assert stored["cell_display"] == {"mode": "filled", "opacity": 0.4, "filtered": False}
    assert stored["cells_muted"] is True
    # A scene captured before these existed reads back as it was written.
    assert "cell_display" not in schema.normalize_scene(
        {"viewport": {"x": 0, "y": 0, "w": 1, "h": 1}})["core_overlays"]


def test_an_unreadable_table_is_reported_and_the_panel_still_exports(made, tmp_path):
    document = _figure(_scene("filled"))
    panel = document["panels"]["pnl_1"]
    made["csv"].unlink()
    reader = cells.CellReader()
    try:
        image, report = export._render_unflipped(document, panel, {}, 150, reader)
    finally:
        reader.close()
    assert image.size[0] > 0
    assert report["missing_overlays"] == ["cell_explorer"]
    assert report["overlays_failed"] == ["cell_explorer"]
    assert any(note.startswith("cell_explorer: ") for note in report["overlay_notes"])
    warnings = export._warnings([(panel, report)])
    assert any(w["kind"] == "overlays_not_rendered" for w in warnings)


def test_a_png_export_carries_the_colouring_and_says_so(made, tmp_path):
    document = _figure(_scene("filled"))
    result = export.export(document, tmp_path / "out", {"format": "png", "dpi": 150})
    assert not any(w["kind"] == "overlays_not_rendered" for w in result["warnings"])
    from PIL import Image

    page = np.asarray(Image.open(result["download"]).convert("RGB"))
    assert (np.all(page == MAGENTA, axis=-1)).sum() > 100
    from plexora.plugins.figure_builder.server import provenance

    text = "\n".join(provenance.lines(document, [(document["panels"]["pnl_1"], {
        "overlays_drawn": [{"name": "cell_explorer", "mode": "filled", "opacity": 1.0}],
        "missing_overlays": [], "missing_channels": []})], {"format": "pdf", "dpi": 150}))
    assert "cells   cell_explorer drawn as filled" in text
    assert "NOT REPRODUCED" not in text


def test_an_old_scene_without_resolved_colours_draws_what_it_recorded(made):
    """Captured before the bridge recorded `resolved`: only the colours the
    user chose are known. Those are drawn; the rest are left undrawn and said."""
    state = {"column": "phenotype", "kind": "categorical", "display": {"mode": "filled"},
             "categorical": {"colors": {"Tumor": "#ff00ff"}, "hidden": []},
             "continuous": None}
    pixels, detail = _render(_scene("filled", state=state))
    tumor, tcell = _cell(made, "Tumor"), _cell(made, "T cell")
    assert tuple(pixels[int(tumor["y"] * 2), int(tumor["x"] * 2)]) == MAGENTA
    bare = _bare()
    y, x = int(tcell["y"] * 2), int(tcell["x"] * 2)
    assert tuple(pixels[y, x]) == tuple(bare[y, x])
    assert any("no recorded colour" in note for note in detail["overlay_notes"])


def test_a_dense_and_a_sparse_lookup_agree():
    labels = np.array([[0, 1, 2], [9_000_001, 2, 0]], dtype=np.uint32)
    ids = np.array([1, 2], dtype=np.uint32)
    rgba = np.array([[1, 2, 3, 255], [4, 5, 6, 255]], dtype=np.uint8)
    dense = cells.lookup(labels, ids, rgba)
    sparse = cells.lookup(labels, np.append(ids, 9_000_002).astype(np.uint32),
                          np.vstack([rgba, [[7, 8, 9, 255]]]).astype(np.uint8))
    assert np.array_equal(dense, sparse)
    assert dense[0, 0, 3] == 0 and dense[1, 0, 3] == 0
    assert tuple(dense[0, 2]) == (4, 5, 6, 255)
