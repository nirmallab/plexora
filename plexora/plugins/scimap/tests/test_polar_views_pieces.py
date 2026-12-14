"""Cell polarization's views when the step ran per tissue piece, and its Image overlay's defaults (owner, 2026-12-14).

With pieces the result is keyed by piece (`<image>_s1`, `<image>_s2`), not by the notebook's images: One image
picks among the result's own images, or SCIMAP Pro refuses the image it is handed.
"""

from __future__ import annotations

from plexora.plugins.scimap.server import results, views

WORK = {"path": "work.h5ad", "image_column": "imageid", "images": ["slideA", "slideB"],
        "columns": [{"name": "imageid", "kind": "category"}], "markers": ["CD3", "CD8"]}
PIECES = ["slideA_s1", "slideA_s2", "slideB_s1", "slideB_s2"]
EFF = {"label": "spatialPolarization", "key": "sp.spatialPolarization", "kwargs": {"markers": ["CD3", "CD8"]}}


def _ctx(monkeypatch, images=PIECES):
    monkeypatch.setattr(results, "polarization_axes", lambda path, label: {
        "markers": ["CD3", "CD8"], "towards": ["CD3", "CD8"], "groups": [], "roi": None,
        "top": ("CD3", "CD8"), "images": list(images)})
    return views.context("polarization", EFF, WORK)


def _view(c, view_id):
    return next(v for v in views.CATALOGUE["polarization"] if v.id == view_id)


def test_one_image_picks_among_the_pieces_the_result_holds(monkeypatch):
    c = _ctx(monkeypatch)
    assert views.controls(c)["polar_image"]["choices"] == PIECES
    view = _view(c, "byimage")
    assert "polar_image" in view.controls and view.when(c)
    assert view.kw(c, {})["image"] == "slideA_s1"
    assert view.kw(c, {"polar_image": "slideB_s2"})["image"] == "slideB_s2"
    # A notebook image is not a piece: the first piece, never a name the result refuses.
    assert view.kw(c, {"polar_image": "slideB"})["image"] == "slideA_s1"
    assert "slideB_s2" in view.title(c, {"polar_image": "slideB_s2"})


def test_without_pieces_one_image_reads_the_notebooks_images(monkeypatch):
    c = _ctx(monkeypatch, images=["slideA", "slideB"])
    assert views.controls(c)["polar_image"]["choices"] == ["slideA", "slideB"]
    assert _view(c, "byimage").kw(c, {"polar_image": "slideB"})["image"] == "slideB"


def test_the_chosen_piece_is_a_setting_the_notebook_keeps():
    assert views.clean_opts({"polar_image": "slideA_s2"}) == {"polar_image": "slideA_s2"}


def test_the_image_overlay_opens_on_both_layers_colored_by_strength(monkeypatch):
    c = _ctx(monkeypatch)
    overlay, tissue = _view(c, "overlay"), _view(c, "tissue")
    assert overlay.defaults["polar_layers"] == "both" and overlay.defaults["polar_color"] == "strength"
    assert overlay.defaults["mask"] == "centroids"
    # The tissue map keeps its own: the arrows, colored toward the pair's other side.
    assert tissue.defaults["polar_layers"] == "vectors"


def test_the_pair_chip_opens_the_cells_list_only_when_split_by_cell_type(monkeypatch):
    c = _ctx(monkeypatch)
    assert views.polar_spec(c, {})["groups"] is False
    c.polar_groups = ["T cell", "Tumor"]
    assert views.polar_spec(c, {})["groups"] is True
