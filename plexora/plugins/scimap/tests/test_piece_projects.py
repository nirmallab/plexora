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
        table = pd.read_csv(info["src"])
        assert table["CellID"].tolist() == cells["CellID"].tolist()          # its own cells, no other piece's
        assert table["CellID"].dtype.kind == "i"                               # 55948, never 55948.0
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
