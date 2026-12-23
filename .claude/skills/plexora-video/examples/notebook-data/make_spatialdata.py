"""A small table-only SpatialData store from the public 10x Xenium human ovarian run.

    python make_spatialdata.py <Xenium outs folder> <out .zarr>

Cells in one window of the section (x 3500-5500, y 2300-3500 µm, ~20k cells), the 480
gene-expression features (control probes and codewords left out), raw counts in X.
obs: cell_id, transcript_counts, cell_area, nucleus_area, x_centroid, y_centroid (µm);
obsm['spatial'] the same centroids. One table, "table", with no images or shapes.
"""
import sys
from pathlib import Path

import anndata as ad
import h5py
import numpy as np
import pandas as pd
import scipy.sparse as sp
import spatialdata as sd
from spatialdata.models import TableModel

src, out = Path(sys.argv[1]), Path(sys.argv[2])
with h5py.File(src / "cell_feature_matrix.h5") as f:
    m = f["matrix"]
    shape = tuple(m["shape"][:])
    X = sp.csc_matrix((m["data"][:], m["indices"][:], m["indptr"][:]), shape=shape).T.tocsr()
    bc = [b.decode() for b in m["barcodes"][:]]
    names = [b.decode() for b in m["features/name"][:]]
    kind = [b.decode() for b in m["features/feature_type"][:]]
cells = pd.read_parquet(src / "cells.parquet").set_index("cell_id").loc[bc]
keep = ((cells.x_centroid.between(3500, 5500)) & (cells.y_centroid.between(2300, 3500))).to_numpy()
genes = np.array([k == "Gene Expression" for k in kind])
obs = cells.loc[keep, ["transcript_counts", "cell_area", "nucleus_area", "x_centroid", "y_centroid"]].copy()
obs.index.name = None
obs.insert(0, "cell_id", obs.index.astype(str))
obs["region"] = pd.Categorical(["cell_circles"] * len(obs))
a = ad.AnnData(X=X[keep][:, genes].astype(np.float32), obs=obs,
               var=pd.DataFrame(index=pd.Index(np.array(names)[genes], dtype=str)))
a.obsm["spatial"] = obs[["x_centroid", "y_centroid"]].to_numpy()
a = TableModel.parse(a, region="cell_circles", region_key="region", instance_key="cell_id")
sd.SpatialData(tables={"table": a}).write(out, overwrite=True)
print(out, a.shape)
