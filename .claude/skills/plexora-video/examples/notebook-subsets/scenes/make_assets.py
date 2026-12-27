"""Scene assets for "Subsets", from the filmed data.

    python make_assets.py <the notebook's data (.h5ad)> <out dir> <logo.svg>

  data.js   window.DATA = {x, y, t, g, e, k, types: [color]}: every cell of CRC_34b, its place in the image (0 to 999), its
            cell type, and how far down the tree it goes (g: 1 T cell, 2 and PD-1 positive, 3 and inside tumor.json's shape);
            e: a tumor (epithelial) cell; k: a T cell positive for Ki67
"""
import json
import shutil
import sys
from pathlib import Path

import anndata as ad
import numpy as np
from matplotlib.path import Path as Shape

IMAGE, T = "CRC_34b", ["CD8 T cell", "CD4 T cell", "Treg", "T cell"]
data, out, logo = (Path(a) for a in sys.argv[1:4])
here = Path(__file__).resolve().parents[1]
out.mkdir(parents=True, exist_ok=True)
a = ad.read_h5ad(data)
a = a[a.obs["imageid"].astype(str) == IMAGE].copy()
xy = a.obs[["X_centroid", "Y_centroid"]].to_numpy(float)
colors = json.load(open(here / "colors.json"))
types = sorted(colors)
names = a.obs["celltypes"].astype(str)
gate = lambda m: np.asarray(a[:, m].layers["gated"].todense() if hasattr(a.layers["gated"], "todense") else a[:, m].layers["gated"]).ravel() >= 0.5
t, pd1 = names.isin(T).to_numpy(), gate("PD-1")
inside = Shape(json.load(open(here / "tumor.json"))["polygon"]).contains_points(xy)
g = np.where(t & pd1 & inside, 3, np.where(t & pd1, 2, t.astype(int)))
p = (xy - xy.min(axis=0)) / np.ptp(xy, axis=0).max()
p += (1 - p.max(axis=0)) / 2                               # in the middle of its square
p = np.round(p * 999).astype(int)
D = {"x": p[:, 0].tolist(), "y": p[:, 1].tolist(), "t": [types.index(n) for n in names], "g": g.tolist(),
     "e": (names == "Epithelial").astype(int).tolist(), "k": (t & gate("Ki67")).astype(int).tolist(), "types": [colors[n] for n in types]}
print(IMAGE, len(p), "cells;", int(t.sum()), "T cells;", int((t & pd1).sum()), "PD-1 positive;", int((g == 3).sum()), "of them in the tumor")
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
