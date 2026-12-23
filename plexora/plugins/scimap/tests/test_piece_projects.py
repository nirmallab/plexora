"""Separate samples gives each piece a viewer project of its own (owner, 2026-12-11).

The viewer keeps one gate per marker for a project, so a piece is gated on its
own only on a project of its own: a copy of its image's project whose table
holds only its cells. The notebook maps the piece there (images.build), files
the projects in a dataset beside its own, and deletes them when the split is
undone.
"""

from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api
from plexora.plugins.scimap.server import images, pieceprojects
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

MARKERS = ["DNA1", "CD3", "CD8a", "PanCK"]


@pytest.fixture
def library(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "library")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return tmp_path


def _parent(tmp_path, n=300):
    rng = np.random.default_rng(0)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n)})
    for m in MARKERS:
        frame[m] = rng.lognormal(6, 0.6, n)
    path = tmp_path / "in" / "img.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    name = api.create_table_project(str(path), name="img")["name"]
    return name, frame


#: Prepare leaves DNA (and AF) out of the working file: the image's project still lists them.
ANALYSED = [m for m in MARKERS if m != "DNA1"]


def _working(tmp_path, frame, cut=120, form="layer"):
    """The working file as Prepare writes it: the analysed markers, X log1p and the intensities kept as the
    `raw` layer (`form="layer"`), or as `adata.raw` in an older file (`form="raw"`)."""
    pieces = np.where(np.arange(len(frame)) < cut, "img_s1", "img_s2")
    obs = pd.DataFrame({"imageid": pieces, "CellID": frame["CellID"].to_numpy().astype(float),  # as Prepare keeps it
                        "X_centroid": frame["X_centroid"].to_numpy(), "Y_centroid": frame["Y_centroid"].to_numpy()},
                       index=[str(i) for i in range(len(frame))])
    raw = ad.AnnData(frame[ANALYSED].to_numpy(), obs=obs, var=pd.DataFrame(index=ANALYSED))
    adata = raw.copy()
    adata.X = np.log1p(adata.X)
    if form == "layer":
        adata.layers["raw"] = raw.X.copy()
        adata.layers["log"] = adata.X.copy()
    else:
        adata.raw = raw
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    return path


@pytest.mark.parametrize("form", ["layer", "raw"])
def test_each_piece_gets_a_project_of_its_own_with_only_its_cells(library, form):
    parent, frame = _parent(library)
    path = _working(library, frame, form=form)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_counts": {"img_s1": 120, "img_s2": 180}}

    from plexora.plugins.gating.server import model

    model.set_gate(api.project_data(parent), "CD3", 400.0, 1e9)
    made = pieceprojects.make(document, work, renamed)
    assert set(made) == {"img_s1", "img_s2"} and parent not in made.values()
    # Each piece starts from its image's gates.
    assert all(model.active_gates(api.project_data(p)).get("CD3", (None,))[0] == pytest.approx(400.0)
               for p in made.values())
    assert len(pd.read_csv(api.project_info(parent)["src"])) == 300       # the image's own table untouched
    for piece, cells in (("img_s1", frame.iloc[:120]), ("img_s2", frame.iloc[120:])):
        info = api.project_info(made[piece])
        assert info["has_table"] and info["roles"]["cell_id"] == "CellID"
        # Only the markers its table holds: DNA1, left out by Prepare, would break every gate read on it.
        assert sorted(info["markers"]) == sorted(ANALYSED)
        # The piece reads the working file's rows of its image (`as_subset`), or its CSV where that file holds
        # no raw matrix a project can read: either way its cells, as the project reads them.
        table = api.project_data(made[piece]).table.frame().to_pandas()
        table = table.rename(columns={"id": "CellID"}) if "CellID" not in table else table
        assert table["CellID"].tolist() == cells["CellID"].tolist()          # its own cells, no other piece's
        written = pd.read_csv(pieceprojects.piece_csv(made[piece])[0])        # the outline and regions read it
        assert written["CellID"].dtype.kind == "i"                             # 55948, never 55948.0
        assert np.allclose(table["CD3"], cells["CD3"])                         # the raw values, never X's log1p
    held = next(d for d in api.list_datasets() if d["name"] == "Run" + pieceprojects.DATASET_SUFFIX)
    assert set(held["projects"]) == set(made.values())

    # The notebook maps each piece to its project: one image there, gated on its own.
    mapped = images.build(document, {**work, "piece_projects": made})
    assert {e["value"]: e["project"] for e in mapped["entries"]} == made
    assert all(mapped["projects"][p]["status"] == "one" for p in made.values())

    # The notebook's gates are read where its images are: each piece's own project, never the image's project
    # it left (2026-12-11: the Cell types step read the parents and said every marker was ungated).
    from plexora.plugins.scimap.server import gates

    for listed in (["img_s1", "img_s2"], ["img"]):     # the document's copy may still name the image unsplit
        with_pieces = {**document, "working": {**work, "images": listed, "piece_projects": made}}
        status = gates.marker_status(with_pieces)
        assert sorted(status["CD3"]["gated"]) == sorted(made.values()) and status["CD3"]["missing"] == []
        assert parent not in gates.thresholds(with_pieces)
    # A step on a subset that holds one piece (the other had no cell passing quality) asks only that piece's
    # project (2026-12-11: Cell types said CD45 had no gate in the piece the subset left out).
    with_pieces = {**document, "working": {**work, "images": ["img_s1", "img_s2"], "piece_projects": made}}
    status = gates.marker_status(with_pieces, {**work, "images": ["img_s1"], "piece_projects": made})
    assert status["CD3"]["gated"] == [made["img_s1"]] and status["CD3"]["missing"] == []

    # Made once: a second call keeps them.
    assert pieceprojects.make(document, {**work, "piece_projects": made}, renamed) == made

    # Deleted from the library: the piece counts as missing again (Apply remakes it) and sits on its image's
    # project meanwhile, never on a project that is gone.
    from plexora.plugins.scimap.server import pieces

    gone = made["img_s1"]
    api.delete_project(gone)
    assert pieces.projects_missing({**work, "piece_projects": made}) == ["img_s1"]
    after = {e["value"]: e["project"] for e in images.build(document, {**work, "piece_projects": made})["entries"]}
    assert after["img_s1"] == parent and after["img_s2"] == made["img_s2"]
    made = pieceprojects.make(document, {**work, "piece_projects": made}, renamed)
    assert made["img_s1"] in api.list_projects() and pieces.projects_missing({**work, "piece_projects": made}) == []

    # Undone: the projects made here go, and only those.
    assert sorted(pieceprojects.remove(made.values())) == sorted(made.values())
    assert set(api.list_projects()) == {parent}


def test_a_piece_whose_image_has_no_project_stays_on_none(library):
    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "other", "img_s2": "other"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent, "missing"]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid"}
    assert pieceprojects.make(document, work, renamed) == {}
    assert set(api.list_projects()) == {parent}


def test_after_the_split_a_piece_is_named_by_its_own_project_also_for_its_pixel_size(library, monkeypatch):
    """Check quality's "Set pixel size" on a split image said "<piece project> is not part of this notebook's
    data" (owner, 2026-12-11): the pixel size was looked up on the image's project the piece left, so the piece
    was asked about, and the save refused its own project. Once split, every later step names a piece by its
    own project: its pixel size is recorded, asked for and saved there."""
    from plexora.plugins.scimap.server import data, units
    from plexora.plugins.scimap.server.adapter import RunError

    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_counts": {"img_s1": 120, "img_s2": 180}, "pixel_size": {parent: None}}
    document = {"id": "nb_px", "context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    made = pieceprojects.make(document, work, renamed)
    work = {**work, "piece_projects": made, "pixel_size": {parent: None, **pieceprojects.sizes(made.values())}}
    document["working"] = work

    # No size anywhere: the ask names the pieces' own projects, never the image's project they left.
    asked = units.ask_projects(document, work, {"ask": ["img_s1", "img_s2"]})
    assert sorted(p["project"] for p in asked["projects"]) == sorted(made.values())
    # The image's project is not reported as holding no cells: its cells are on its pieces' projects.
    assert images.build(document, work)["projects"][parent]["status"] == "split"

    # Saved on a piece's project: accepted, recorded under its name, read back for its image.
    monkeypatch.setattr(data.store, "load", lambda _id: document)
    monkeypatch.setattr(data.store, "mutate", lambda _id, change: change(document) or document)
    monkeypatch.setattr(data, "view", lambda _id: {})
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks, "work_of", lambda _doc, *a: work)
    data.edit_project("nb_px", made["img_s1"], {"pixel_size": 0.5, "projects": [made["img_s1"]]})
    assert document["working"]["pixel_size"][made["img_s1"]] == pytest.approx(0.5)
    assert api.project_info(made["img_s1"])["pixel_size_effective"] == pytest.approx(0.5)
    assert units._image_sizes(document, document["working"])["img_s1"] == pytest.approx(0.5)  # noqa: SLF001

    # Its columns are its image's (Prepare reads the image's table): refused with the reason.
    with pytest.raises(RunError, match="its columns are its image's"):
        data.edit_project("nb_px", made["img_s2"], {"markers": ["CD3"]})
    # A project that is no part of the notebook is still refused.
    with pytest.raises(RunError, match="not part of this notebook's data"):
        data.edit_project("nb_px", "elsewhere", {"pixel_size": 0.5})


def test_a_record_from_before_falls_back_to_the_image_project_size(monkeypatch):
    """A notebook split before piece projects had sizes of their own reads its image's project's size."""
    from plexora.plugins.scimap.server import units

    entry = {"value": "img_s1", "project": "img_s1_p", "source": "img"}
    monkeypatch.setattr(images, "build", lambda *_a: {"entries": [entry]})
    assert units._image_sizes({}, {"pixel_size": {"img": 0.65}}) == {"img_s1": 0.65}  # noqa: SLF001
    # Its own size, once recorded, is the one read.
    assert units._image_sizes({}, {"pixel_size": {"img": 0.65, "img_s1_p": 0.5}}) == {"img_s1": 0.5}  # noqa: SLF001


def test_deleting_the_notebook_deletes_its_piece_projects(library):
    """Deleting a notebook left its pieces' viewer projects behind (`_s1`, `_s1_2`, ...; owner, 2026-12-11)."""
    from plexora.plugins.scimap.server import notebooks, store

    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = notebooks.create("project", parent, data="ask")
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_counts": {"img_s1": 120, "img_s2": 180}}
    made = pieceprojects.make(document, work, renamed)
    assert set(made.values()) <= set(api.list_projects())

    def change(doc):
        doc["working"] = {**work, "piece_projects": made}
    store.mutate(document["id"], change)

    out = notebooks.delete_notebooks([document["id"]])
    assert not set(made.values()) & set(api.list_projects())
    assert parent in api.list_projects()                                   # the image's own project stays
    assert sorted(r["name"] for r in out["library"]["removed"] if r["kind"] == "project") == sorted(made.values())
    assert not [d for d in api.list_datasets() if d["name"].endswith(pieceprojects.DATASET_SUFFIX)]


def test_gates_set_on_a_piece_come_back_when_a_new_notebook_makes_it_again(library):
    """2026-12-16: a notebook deleted and made again on the same data made its pieces again with no gates: the
    gates set on them went with their projects. They are kept on delete and put back on the same piece."""
    from plexora.plugins.gating.server import model
    from plexora.plugins.scimap.server import notebooks, store

    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_counts": {"img_s1": 120, "img_s2": 180}}
    first = notebooks.create("project", parent, data="ask")
    made = pieceprojects.make(first, work, renamed)
    one = made["img_s1"]
    ds = api.project_data(one)
    top = next(r["gate_end"] for r in model.default_rows(ds) if r["channel"] == "CD3")
    model.set_gate(ds, "CD3", 6.5, top)
    store.mutate(first["id"], lambda doc: doc.__setitem__("working", {**work, "piece_projects": made}))
    notebooks.delete_notebooks([first["id"]])
    assert one not in api.list_projects()

    second = notebooks.create("project", parent, data="ask")
    again = pieceprojects.make(second, work, renamed)
    assert again["img_s1"] == one
    assert model.active_gates(api.project_data(one))["CD3"] == pytest.approx((6.5, top))
    assert not pieceprojects._kept_path(one).exists()                    # used once  # noqa: SLF001


def test_kept_gates_stay_off_another_piece_of_the_same_name(library):
    """A new split can number its pieces differently: gates kept for `img_s1` are not put on another piece."""
    from plexora.plugins.gating.server import model

    parent, frame = _parent(library)
    renamed = {"img_s1": "img", "img_s2": "img"}
    work = {"images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    made = pieceprojects.make(document, {**work, "path": str(_working(library, frame, cut=120))}, renamed)
    ds = api.project_data(made["img_s1"])
    top = next(r["gate_end"] for r in model.default_rows(ds) if r["channel"] == "CD3")
    model.set_gate(ds, "CD3", 6.5, top)
    pieceprojects.remove(list(made.values()))
    # The same names, cut elsewhere: img_s1 now holds 200 cells, not 120.
    again = pieceprojects.make(document, {**work, "path": str(_working(library, frame, cut=200))}, renamed)
    assert "CD3" not in model.active_gates(api.project_data(again["img_s1"]))


def test_the_viewer_opens_on_the_pieces_own_projects(library, monkeypatch):
    """2026-12-15: gating in the viewer after Separate samples opened the image the pieces were cut from, whose
    dataset strip walked the 2 images, not the 4 pieces. The viewer opens on, and walks, the pieces' projects."""
    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "id": "d", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid", "exists": True,
            "image_counts": {"img_s1": 120, "img_s2": 180}}
    # Before the split, or before Prepare: the notebook's own projects.
    assert images.viewer_projects(document, {"exists": False}) == [parent]
    made = pieceprojects.make(document, work, renamed)
    work = {**work, "piece_projects": made}
    assert images.viewer_projects(document, work) == [made["img_s1"], made["img_s2"]]

    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(notebooks.store, "load", lambda _id: {**document, "cells": [], "working": work})
    monkeypatch.setattr(notebooks, "work_of", lambda _doc, _data: work)
    opened = notebooks.show_in_viewer("nb_x", None)["project"]
    assert opened in made.values()
    # The project it opens is in the pieces' dataset, which the viewer's strip walks.
    held = next(d for d in api.list_datasets() if opened in d["projects"])
    assert held["name"] == "Run" + pieceprojects.DATASET_SUFFIX and len(held["projects"]) == 2
    # A piece asked for by name opens there.
    assert notebooks.show_in_viewer("nb_x", None, project=made["img_s2"])["project"] == made["img_s2"]


def test_a_piece_is_read_on_its_images_scale(library):
    """2026-12-15: the image showed its values logged; the piece, a table of raw intensities read as it stood,
    showed 2441 where the image showed 7.8, and the gates copied from the image meant nothing there."""
    from plexora.api import features
    from plexora.plugins.gating.server import model
    from plexora.server.models.project import Project

    parent, frame = _parent(library)
    features.apply(parent, features_log=True, confirm=True)
    model.set_gate(api.project_data(parent), "CD3", 6.0, 20.0)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid"}

    made = pieceprojects.make(document, work, renamed)
    for name in made.values():
        piece = Project.load(name)
        assert piece.log_transformed                                   # raw values, read with log1p as the image
        assert "features" in piece.confirmed                           # the image's choice was a person's
        # The copied gate is on the scale it is read on now: never converted a second time.
        assert model.active_gates(api.project_data(name))["CD3"][0] == pytest.approx(6.0)


def test_a_piece_of_an_image_shown_as_stored_is_read_as_stored(library):
    from plexora.server.models.project import Project

    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid"}
    made = pieceprojects.make(document, work, renamed)
    for name in made.values():
        piece = Project.load(name)
        assert not piece.log_transformed
        assert "features" not in piece.confirmed                       # nobody chose: the viewer asks


def test_repair_moves_a_pieces_own_gates_with_its_scale(library):
    from plexora.api import features
    from plexora.plugins.gating.server import model
    from plexora.server.models.project import Project

    parent, frame = _parent(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid"}
    made = pieceprojects.make(document, work, renamed)
    # As made before: the image then logged on read, the piece's gate set on its raw values.
    features.apply(parent, features_log=True, confirm=True)
    piece = made["img_s1"]
    model.set_gate(api.project_data(piece), "CD3", 400.0, 1e9)

    assert pieceprojects.repair({piece: parent}) == {piece: True}
    assert Project.load(piece).log_transformed and "features" in Project.load(piece).confirmed
    assert model.active_gates(api.project_data(piece))["CD3"][0] == pytest.approx(np.log1p(400.0), rel=1e-4)
    assert pieceprojects.repair({piece: parent}) == {}                 # confirmed now: left alone


def test_each_piece_project_records_the_box_of_its_cells_for_the_viewer_to_open_on(library):
    """Every piece project shows its whole image, so it records where its own cells are (owner, 2026-12-20:
    the viewer opened on every piece of the slide). Four numbers in its record, which /config carries."""
    parent, frame = _parent(library)
    # Two pieces apart on the image: s1 on the left, s2 on the right.
    frame.loc[:119, "X_centroid"] = np.linspace(10, 200, 120)
    frame.loc[120:, "X_centroid"] = np.linspace(300, 490, 180)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    document = {"context": {"kind": "dataset", "name": "Run", "projects": [parent]}}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_counts": {"img_s1": 120, "img_s2": 180}}
    made = pieceprojects.make(document, work, renamed)
    for piece, cells in (("img_s1", frame.iloc[:120]), ("img_s2", frame.iloc[120:])):
        box = pieceprojects.recorded_box(made[piece])
        assert box is not None and len(box) == 4
        assert box[0] == pytest.approx(cells["X_centroid"].min(), abs=1.0)
        assert box[2] == pytest.approx(cells["X_centroid"].max(), abs=1.0)
        assert box[1] == pytest.approx(cells["Y_centroid"].min(), abs=2.0)
        assert box[3] == pytest.approx(cells["Y_centroid"].max(), abs=2.0)
        assert plexora.get_config()[made[piece]][pieceprojects.BOX] == box     # what the viewer reads
    assert pieceprojects.recorded_box(parent) is None                  # the image's own project: whole

    # A piece made before boxes were recorded gets one when its notebook is next opened; one it has is kept.
    pieceprojects._set_box(made["img_s1"], None)
    pieceprojects._set_box(made["img_s2"], [1.0, 2.0, 3.0, 4.0])
    table = {p: pieceprojects.piece_csv(n)[0] for p, n in made.items()}
    done = pieceprojects.frame_pieces({parent: [(made[p], table[p]) for p in made]}, work,
                                      "X_centroid", "Y_centroid", only_missing=True)
    assert set(done) == {made["img_s1"]}
    assert pieceprojects.recorded_box(made["img_s1"])
    assert pieceprojects.recorded_box(made["img_s2"]) == [1.0, 2.0, 3.0, 4.0]

    # The same off the request, as opening the notebook runs it.
    import time

    pieceprojects._set_box(made["img_s1"], None)
    pieceprojects._frame_later(document, {**work, "piece_projects": made})
    for _ in range(100):
        if pieceprojects.recorded_box(made["img_s1"]):
            break
        time.sleep(0.05)
    assert pieceprojects.recorded_box(made["img_s1"])

    # Every notebook's pieces at once, as the server's first request runs it: no notebook opened first.
    from plexora.plugins.scimap.server import store

    pieceprojects._set_box(made["img_s1"], None)
    store.create({**document, "title": "Split", "working": {**work, "piece_projects": made}})
    assert set(pieceprojects.frame_every_notebook()) == {made["img_s1"]}
    assert pieceprojects.recorded_box(made["img_s1"])
    assert pieceprojects.frame_every_notebook() == {}                           # nothing left to do


def test_a_box_is_none_for_a_table_it_cannot_read(tmp_path):
    bad = tmp_path / "t.csv"
    bad.write_text("X_centroid,Y_centroid\n")
    assert pieceprojects._box(bad, "X_centroid", "Y_centroid", (1.0, 1.0)) is None
    assert pieceprojects._box(tmp_path / "missing.csv", "X_centroid", "Y_centroid", (1.0, 1.0)) is None
    one = tmp_path / "one.csv"
    one.write_text("X_centroid,Y_centroid\n5,5\n")
    assert pieceprojects._box(one, "X_centroid", "Y_centroid", (1.0, 1.0)) is None          # no extent
    two = tmp_path / "two.csv"
    two.write_text("X_centroid,Y_centroid\n5,10\n15,30\n")
    assert pieceprojects._box(two, "X_centroid", "Y_centroid", (2.0, 0.5)) == pytest.approx([10, 5, 30, 15], abs=0.2)
