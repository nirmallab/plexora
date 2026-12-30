"""Spatial distance with many cell types: SCIMAP Pro stores `uns[label_samples]` wider
than its `WIDE_COLUMNS` (256) as one matrix (a dict), not a DataFrame. With 17 cell
types the table has 289 pair columns, and the summary must read it, as it read
the Orion tutorial's 19 types (it raised `'dict' object has no attribute 'drop'`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import results

KINDS = [f"K{i}" for i in range(17)]


@pytest.fixture(scope="module")
def wide(tmp_path_factory):
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(5)
    frames = []
    for image in ("a", "b"):
        kind = np.array(KINDS * 30, dtype=object)
        xy = rng.uniform(0, 3000, (len(kind), 2))
        frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": image,
                                    "ct": kind}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["ct"] = obs["ct"].astype("category")
    obs["imageid"] = obs["imageid"].astype("category")
    path = tmp_path_factory.mktemp("wide") / "wide.h5ad"
    ad.AnnData(X=np.zeros((len(obs), 1), dtype="float32"), obs=obs,
               var=pd.DataFrame(index=["m1"])).write_h5ad(path)
    adapter.execute(str(path), "sp.spatialDistance",
                    {"phenotype": "ct", "summary": "median", "imageId": "imageid", "label": "spatialDistance"},
                    label="spatialDistance")
    return str(path)


def test_the_samples_table_is_stored_as_a_matrix(wide):
    with results._open(wide) as f:
        assert not str(f["uns"]["spatialDistance_samples"].attrs.get("encoding-type")).startswith("dataframe")
    assert results._uns_frame(wide, "spatialDistance_samples").shape[1] > 256    # read as the table it is


def test_distance_reads_the_matrix_form(wide):
    work = {"image_column": "imageid", "pixel_size": {}}
    out = results.distance(wide, "spatialDistance", "ct", work)
    assert out["categories"] == KINDS
    assert out["images"] == ["a", "b"]
    matrix = out["matrices"]["a"]
    assert len(matrix) == 17 and all(len(row) == 17 for row in matrix)
    assert all(v is not None and v >= 0 for row in matrix for v in row)


def test_samples_frame_reads_both_forms(wide, tmp_path):
    import anndata as ad

    frame = results._samples_frame(wide, "spatialDistance")
    assert len(frame.columns) >= 17 * 17 and list(map(str, frame.index)) == ["a", "b"]
    narrow = ad.AnnData(X=np.zeros((1, 1), dtype="float32"))
    narrow.uns["x_samples"] = pd.DataFrame({"A::B": [1.0]}, index=pd.Index(["a"], name="imageid"))
    path = tmp_path / "narrow.h5ad"
    narrow.write_h5ad(path)
    assert list(results._samples_frame(str(path), "x").columns) == ["A::B"]
    with pytest.raises(KeyError):
        results._samples_frame(str(path), "missing")
