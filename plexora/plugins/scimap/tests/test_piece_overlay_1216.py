"""The owner's note of 2026-12-16: the Image overlay stayed off on a notebook whose images had been separated
into pieces, though every piece's viewer project has the image. The frame looked the piece's own project
(`…_s1`) up among the projects the cells were read from, which name only the image it was cut from, and said
"…_s1 is not one of this notebook's projects". A piece's cells are now found under its source project."""

from __future__ import annotations

import contextlib
import types

import numpy as np

from plexora.plugins.scimap.server import embedding, images, notebooks, tissue


def _fake(monkeypatch, tmp_path, source):
    picture = tmp_path / "parent.ome.tiff"
    picture.write_bytes(b"image")
    ids = np.arange(1, 6)
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    # Five cells of the piece, at x = 10 * id, y = 20 * id; the image's own table has them 100 px further on.
    monkeypatch.setattr(embedding, "positions",
                        lambda work, image: (np.ravel(np.column_stack([10.0 * ids, 20.0 * ids])), None))
    monkeypatch.setattr(embedding, "identity", lambda work, projects, cache: (["parent"], np.zeros(5, int), ids))
    monkeypatch.setattr(images, "source_of", lambda document, work, project: source.get(project))
    image = types.SimpleNamespace(src=str(picture), width=1000, height=800,
                                  real_channels=[{"fullname": "DNA", "name": "DNA"}])
    record = types.SimpleNamespace(image=image, segmentation=types.SimpleNamespace(available=True), resources={})
    session = types.SimpleNamespace(project=lambda name: record, data=lambda name: name)
    monkeypatch.setattr(tissue, "_session", lambda: session)
    monkeypatch.setattr(tissue, "_microns", lambda record: 0.325)
    import plexora.agent.cell_gallery as gallery

    monkeypatch.setattr(gallery, "table_cells", lambda data: (ids, 10.0 * ids + 100, 20.0 * ids + 100, None))


def test_a_pieces_own_project_lines_its_cells_up_through_the_image_it_was_cut_from(monkeypatch, tmp_path):
    _fake(monkeypatch, tmp_path, {"parent_s1": "parent"})
    out = tissue._fit({}, {"path": "w.h5ad"}, "parent_s1", "parent_s1", ["parent"], tmp_path, embedding, notebooks)
    assert "none" not in out, out
    assert out["project"] == "parent_s1" and out["matched"] == 5
    # The page colours the mask's labels by the cells' own project (scimapEmbed.js paintCellsOnImage).
    assert out["cells_project"] == "parent"
    ax, bx, ay, by = out["transform"]
    assert abs(ax - 1) < 1e-9 and abs(bx - 100) < 1e-6 and abs(ay - 1) < 1e-9 and abs(by - 100) < 1e-6


def test_a_project_that_is_neither_the_cells_nor_a_pieces_still_says_so(monkeypatch, tmp_path):
    _fake(monkeypatch, tmp_path, {})
    out = tissue._fit({}, {"path": "w.h5ad"}, "other", "other", ["parent"], tmp_path, embedding, notebooks)
    assert out == {"none": "other is not one of this notebook's projects."}


# -- distances: red near, blue far (owner, 2026-12-16) ------------------------------------------------------


def test_every_distance_reads_red_near_and_blue_far():
    from plexora.plugins.scimap.server import views

    assert views.DISTANCE_CMAP == "plexora_nearness" == views.CMAPS["nearness"]
    tissue_view = next(v for v in views.CATALOGUE["distance"] if v.id == "tissue")
    assert tissue_view.defaults["cmap"] == "nearness"
    views.register_cmaps()
    views.register_cmaps()  # once is enough; again does nothing
    import matplotlib
    from matplotlib.colors import to_hex

    near_far = matplotlib.colormaps["plexora_nearness"]
    assert to_hex(near_far(0.0)) == "#b2182b" and to_hex(near_far(1.0)) == "#2166ac"


def test_a_distance_figures_code_makes_the_map_it_draws_with():
    from plexora.plugins.scimap.server import figures

    text = figures.call_text({"fn": "spatialDistance", "kwargs": {"cmap": "plexora_nearness", "label": "d"}})
    assert "plexora_nearness" not in text.split("\n")[-1]
    assert "near_far = LinearSegmentedColormap.from_list('near_far', ['#b2182b'" in text
    assert text.split("\n")[-1] == "sm.pl.spatialDistance(adata, cmap=near_far, label='d')"


# -- a piece's own image and mask tiles (owner, 2026-12-16: the overlay drew neither picture nor outlines) ----


def test_a_pieces_own_project_may_be_drawn_and_a_stranger_may_not(monkeypatch):
    import pytest

    from plexora.plugins.scimap.server import routes, store
    from plexora.plugins.scimap.server.adapter import RunError

    document = {"context": {"projects": ["parent"]}}
    monkeypatch.setattr(store, "load", lambda notebook_id: document)
    monkeypatch.setattr(notebooks, "work_of", lambda doc, *a: {})
    monkeypatch.setattr(images, "source_of", lambda doc, work, project: {"parent_s1": "parent"}.get(project))
    routes._PIECE_PROJECTS.clear()
    assert routes._tissue_project("nb", "parent") == "parent"
    assert routes._tissue_project("nb", "parent_s1") == "parent_s1"
    with pytest.raises(RunError):
        routes._tissue_project("nb", "elsewhere")


def test_a_tile_reads_its_channels_window_before_it_holds_a_reader():
    import inspect

    source = inspect.getsource(tissue.tile)
    # `window` takes a reader of its own: called while the tile held one, concurrent tiles waited on each other.
    assert source.index("win = window(project, name)") < source.index("with source_image.SHELF.reader(data)")


def test_every_map_colours_the_mask_by_the_cells_own_project():
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "static"
    for name in ("scimapEmbed.js", "scimapRegionSheet.js", "scimapSubsetMap.js"):
        src = (static / name).read_text(encoding="utf-8")
        assert "projects.indexOf(t.frame.project)" not in src and "projects.indexOf(tissue.frame.project)" not in src
        assert "frame.cells_project ||" in src, name
