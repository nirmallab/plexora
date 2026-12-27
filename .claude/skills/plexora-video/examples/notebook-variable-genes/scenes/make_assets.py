"""Scene assets for "Spatially variable genes", from the filmed data.

    python make_assets.py <demo dir> <out dir> <logo.svg>

  data.js   window.DATA = {side, cells: [[ring, KRT20 copies, PSAP copies, epithelial]], top: {gene: copies at the
            colors' bright end}, mean: {gene: copies a cell, over the whole image}, focal: {i, x, y, near: [i x 6]},
            shuffled: a fixed random order of the cells}: a window of Healthy_B
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, numpy as np, tifffile
from scipy.ndimage import find_objects
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours

src, out, logo = (Path(a) for a in sys.argv[1:4]); out.mkdir(parents=True, exist_ok=True)
NAME, X0, Y0, SIDE = "Healthy_B", 8400, 260, 2000
a = ad.read_h5ad(src / "Colon" / f"{NAME}.h5ad"); xy = a.obs[["X_centroid", "Y_centroid"]].to_numpy(float)
get = lambda g: np.asarray(a[:, g].X.todense() if hasattr(a.X, "todense") else a[:, g].X).ravel()
kr, ps = get("KRT20"), get("PSAP"); epi = a.obs["cell_type"].astype(str).to_numpy() == "Epithelial cell"; ids = a.obs["CellID"].to_numpy(int)
mask = np.squeeze(tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0)); print("mask", mask.shape)
row = {}
for i in np.flatnonzero((xy[:, 0] > X0) & (xy[:, 0] < X0 + SIDE) & (xy[:, 1] > Y0) & (xy[:, 1] < Y0 + SIDE)):
    lab = int(mask[int(round(xy[i, 1])), int(round(xy[i, 0]))])
    if lab:
        row[lab] = i
win = np.pad(mask[Y0:Y0 + SIDE, X0:X0 + SIDE], 1); cells, at = [], {}
for lab, box in enumerate(find_objects(win), 1):
    i = row.get(lab)
    if box is None or i is None:
        continue
    part = np.pad(win[box] == lab, 1)
    ring = approximate_polygon(max(find_contours(part.astype(float), 0.5), key=len), 1.0) + [box[0].start - 2, box[1].start - 2]
    at[i] = len(cells); cells.append([np.round(ring[:, ::-1], 1).ravel().tolist(), int(kr[i]), int(ps[i]), int(epi[i])])
tree = cKDTree(xy); best = None
for i in at:                    # a cell on the surface, its six nearest with about as much KRT20 as it has
    x, y = xy[i] - [X0, Y0]; near = [j for j in tree.query(xy[i], 7)[1] if j != i][:6]
    if not (250 < x < 1750 and 150 < y < 1750) or kr[i] < 5 or any(j not in at for j in near):
        continue
    v = kr[near]; score = abs(v - kr[i]).max() / kr[i]
    if v.min() >= 3 and (best is None or score < best[0]):
        best = (score, i, near)
_, i, near = best
top = lambda v: float(np.percentile(v[v > 0], 90))
rng = np.random.default_rng(3); order = rng.permutation(len(cells)).tolist()
D = {"side": SIDE, "cells": cells, "top": {"KRT20": top(kr), "PSAP": top(ps)}, "mean": {"KRT20": round(float(kr.mean()), 2), "PSAP": round(float(ps.mean()), 2)},
     "focal": {"i": at[i], "x": round(float(xy[i][0] - X0), 1), "y": round(float(xy[i][1] - Y0), 1), "near": [at[j] for j in near]}, "shuffled": order}
print(len(cells), "cells; mean copies", D["mean"], "focal", kr[i], "near", kr[near].tolist(), D["top"])
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
