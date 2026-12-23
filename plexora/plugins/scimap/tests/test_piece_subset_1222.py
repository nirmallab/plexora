"""A piece project is the working file's rows of its image value (owner, 2026-12-22).

Prepare writes one `.h5ad` whose image column names the pieces. A piece's viewer project read a CSV written
for it, which held one matrix: Thresholding on a piece offered no layer and lost its image's choice, and the
gates copied from the image (log units) sat on raw values. Now the piece project reads the working file
itself, subset to `image column == piece`, on its image's matrix when the file has it.
"""

from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd

from plexora.plugins.scimap.server import pieceprojects as pp


def _work(tmp_path, *, cell=True):
    obs = pd.DataFrame({"X_centroid": [1.0, 2.0, 3.0], "Y_centroid": [1.0, 2.0, 3.0],
                        "imageid": pd.Categorical(["a_s1", "a_s1", "a_s2"])}, index=["c1", "c2", "c3"])
    if cell:
        obs["CellID"] = [5, 6, 9]
    adata = ad.AnnData(np.log1p(np.ones((3, 2), dtype=np.float32)), obs=obs, var=pd.DataFrame(index=["CD3", "CD8"]))
    adata.layers["log"] = adata.X.copy()
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    return {"path": str(path), "image_column": "imageid", "cell_column": None,
            "x_column": "X_centroid", "y_column": "Y_centroid"}


class _Image:
    feature_source = "layer:log"
    confirmed = ("features",)


def _patch(monkeypatch):
    from plexora import datasets
    from plexora.api import features
    from plexora.server.models import project

    said = {}
    monkeypatch.setattr(datasets, "configure_project", lambda name, **answers: said.update(name=name, answers=answers))
    monkeypatch.setattr(features, "apply", lambda name, **kw: said.update(features=kw))
    monkeypatch.setattr(project.Project, "find", classmethod(lambda cls, name, *a, **k: _Image()))
    return said


def test_the_piece_reads_its_rows_of_the_working_file(tmp_path, monkeypatch):
    work = _work(tmp_path)
    said = _patch(monkeypatch)
    assert pp.as_subset("a_s1_2", work, "a_s1", "a", ["CD3", "CD8"]) is True
    answers = said["answers"]
    assert answers["data"] == work["path"]
    assert answers["subset"] == {"column": "imageid", "value": "a_s1"}
    assert answers["cell_id"] == "CellID" and answers["single_image"] is True
    assert answers["coordinates"] == {"source": "obs", "x_column": "X_centroid", "y_column": "Y_centroid"}
    # The image's own matrix, which the working file keeps as a layer.
    assert said["features"] == {"features_layer": "layer:log", "confirm": True}


def test_no_cell_id_column_keeps_the_csv(tmp_path, monkeypatch):
    work = _work(tmp_path, cell=False)
    said = _patch(monkeypatch)
    assert pp.as_subset("a_s1_2", work, "a_s1", "a", ["CD3"]) is False
    assert "answers" not in said
