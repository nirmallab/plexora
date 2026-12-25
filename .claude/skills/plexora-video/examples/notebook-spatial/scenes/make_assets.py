"""Scene assets for "Spatial analysis", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state C5's data (.h5ad)> <logo.svg>

  data.js     window.DATA = {
                pair: the two patients of the opening, every cell and its type,
                crop: a corner of CRC_34 at the edge of the tumor: each cell's outline (from the mask), type, centre and
                      nearest tumor cell, and the neighborhood the notebook put it in,
                near: the median distance from a CD4 T cell to tumor, as it is and in 20 shuffles of the names,
                tests: the 121 distance pairs' p values, raw and adjusted (compare_result_pMMR),
                patients: each patient's group and site}
  logo.svg    copied
"""
import json
import shutil
import sys
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import tifffile
from anndata.io import read_elem
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5])
out.mkdir(parents=True, exist_ok=True)
f = h5py.File(data, "r")
obs = lambda c: np.asarray(read_elem(f["obs"][c]))
text = lambda c: obs(c).astype(str)
img, kind, x, y = text("imageid"), text("celltypes"), obs("X_centroid").astype(float), obs("Y_centroid").astype(float)
niche = text(next(k for k in f["obs"] if k.startswith("neighborhoods") and k.endswith("_named")))
kinds, niches = sorted(set(kind)), sorted(set(niche))

pair = []
for name in ("CRC_40", "CRC_23"):
    m = img == name
    pair.append({"xy": np.round(np.c_[x[m] - x[m].min(), y[m] - y[m].min()]).astype(int).ravel().tolist(),
                 "k": [kinds.index(v) for v in kind[m]], "size": float(np.ptp(x[m]))})

# a corner of one image, cell by cell
NAME, (X0, Y0), SIDE = "CRC_34", (880, 620), 620
m = np.flatnonzero(img == NAME)
mask = tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0)
mask = np.asarray(mask).reshape(mask.shape[-2:])
P = np.c_[x[m], y[m]]
tree = cKDTree(P)
tumor = np.flatnonzero(kind[m] == "Epithelial")
near = cKDTree(P[tumor])
win = mask[Y0:Y0 + SIDE, X0:X0 + SIDE]
cells = []
for lab in np.unique(win):
    if not lab:
        continue
    yy, xx = np.nonzero(win == lab)
    d, i = tree.query([X0 + xx.mean(), Y0 + yy.mean()])
    if d > 6 or len(yy) < 25:
        continue
    a, b, c, e = yy.min(), yy.max() + 1, xx.min(), xx.max() + 1
    ring = max(find_contours(np.pad((win[a:b, c:e] == lab).astype(float), 1), 0.5), key=len) - 1
    ring = approximate_polygon(ring, 0.6)
    dt, j = near.query(P[i])
    cells.append({"p": np.round((ring[:, ::-1] + [c, a]) / SIDE, 4).ravel().tolist(), "k": kinds.index(kind[m][i]), "n": niches.index(niche[m][i]),
                  "c": np.round((P[i] - [X0, Y0]) / SIDE, 4).tolist(), "t": np.round((P[tumor[j]] - [X0, Y0]) / SIDE, 4).tolist(), "d": round(float(dt) * 0.325, 1)})

# what chance looks like: CD4 T cells to the nearest tumor cell, the names shuffled over the same places
rng = np.random.default_rng(1)
def median(labels):
    return float(np.median(cKDTree(P[labels == "Epithelial"]).query(P[labels == "CD4 T cell"])[0]) * 0.325)
near = {"real": median(kind[m]), "shuffled": [median(rng.permutation(kind[m])) for _ in range(20)]}

t = read_elem(f["uns"]["compare_result_pMMR"])
tests = [[round(float(a), 4), round(float(b), 4)] for a, b in zip(t["pval"], t["pval_adj"]) if a == a]
p = pd.DataFrame({"image": img, "mmr": text("MMR"), "site": text("site")}).drop_duplicates("image")
patients = p[["mmr", "site"]].to_numpy().tolist()
print(len(cells), "cells;", near, len(tests), "tests, lowest", min(tests), patients)
(out / "data.js").write_text("window.DATA = " + json.dumps({"pair": pair, "kinds": kinds, "niches": niches, "crop": cells, "side_um": SIDE * 0.325, "near": near,
                             "tests": tests, "patients": patients}, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, (out / "data.js").stat().st_size // 1024, "KB")
