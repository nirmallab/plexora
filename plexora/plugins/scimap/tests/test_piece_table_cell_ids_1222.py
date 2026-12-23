"""A piece's table carries each cell's mask label when its .h5ad is keyed by index (2026-12-22).

Segment & Quantify writes cells as `<image>_<label>` in the index with no cell id column; Prepare joins images
as `<image>_<label>-<image>`. The piece projects Separate samples makes were written with no cell id, so
gating asked for a Cell ID column and offered imageid and markers.
"""
import anndata as ad
import numpy as np
import pandas as pd

from plexora.plugins.scimap.server import pieceprojects as pp


def test_labels_are_read_from_joined_names():
    img = "L712_8176_4_ImageFullTif"
    names = [f"{img}_{n}-{img}" for n in (5, 9, 12)]
    assert pp.labels_from_names(names, img).tolist() == [5, 9, 12]
    # the image's own `_` and `-` are not taken for the label's
    assert pp.labels_from_names(["a_b-1_7-a_b-1"], "a_b-1").tolist() == [7]
    assert pp.labels_from_names(["x_3", "x_4"]).tolist() == [3, 4]


def test_names_without_labels_give_none():
    assert pp.labels_from_names(["foo", "bar"]) is None
    assert pp.labels_from_names(["x_3", "y_3"]) is None   # not one label per cell


def test_the_piece_table_leads_with_cellid(tmp_path):
    img = "img-A"
    n = 6
    obs = pd.DataFrame({
        "X_centroid": np.arange(n, dtype=float), "Y_centroid": np.arange(n, dtype=float),
        "imageid": ["img-A_s1"] * 3 + ["img-A_s2"] * 3,
    }, index=[f"{img}_{k}-{img}" for k in (4, 7, 8, 11, 12, 20)])
    adata = ad.AnnData(np.ones((n, 2), dtype=np.float32), obs=obs,
                       var=pd.DataFrame(index=["CD3", "CD20"]))
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    out = tmp_path / "piece.csv"
    cells, markers = pp.write_table(path, "img-A_s2", "imageid", None, "X_centroid", "Y_centroid",
                                    ["CD3", "CD20"], out, parent=img)
    frame = pd.read_csv(out)
    assert cells == 3 and markers == ["CD3", "CD20"]
    assert list(frame.columns)[0] == "CellID"
    assert frame["CellID"].tolist() == [11, 12, 20]


def test_labels_are_read_when_the_join_key_is_the_project_name():
    """Images joined under their projects' names (`<image>_2` when a second dataset holds the same files): the
    name is `<image>_<label>-<image>_2`, and the label is still the number after the image (2026-12-22)."""
    img = "L712_8176_ImageFullTif"
    names = [f"{img}_{k}-{img}_2" for k in (1, 2, 17)]
    assert pp.labels_from_names(names, img).tolist() == [1, 2, 17]


def test_the_files_own_cellid_column_is_used_when_none_was_named(tmp_path):
    """Prepare named no cell column, but the file keeps one in obs: the piece's table carries it as it is,
    never relabelled from the cells' names (2026-12-22: the names' join key hid the label, so no CellID)."""
    img = "img-A"
    n = 4
    obs = pd.DataFrame({
        "X_centroid": np.arange(n, dtype=float), "Y_centroid": np.arange(n, dtype=float),
        "CellID": [101.0, 102.0, 205.0, 206.0],
        "imageid": ["img-A_s1"] * 2 + ["img-A_s2"] * 2,
    }, index=[f"cell{k}" for k in range(n)])
    adata = ad.AnnData(np.ones((n, 1), dtype=np.float32), obs=obs, var=pd.DataFrame(index=["CD3"]))
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    out = tmp_path / "piece.csv"
    cells, _ = pp.write_table(path, "img-A_s2", "imageid", None, "X_centroid", "Y_centroid", ["CD3"], out,
                              parent=img)
    frame = pd.read_csv(out)
    assert cells == 2 and list(frame.columns)[0] == "CellID"
    assert frame["CellID"].tolist() == [205, 206]
