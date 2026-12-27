"""Scene assets for "What is in your data?", from the filmed data.

    python make_assets.py <the notebook's data (.h5ad)> <out dir> <logo.svg>

  data.js   window.DATA = {side, images: [{name, x, y, t, k}], types: [color]}: every cell of every image, its place in
            the image (0 to 999, one scale for all), its cell type, and its Ki67 (0 to 99, between the 1st and 99th
            percentile of all cells, as the app's own map draws it)
"""
import json
import shutil
import sys
from pathlib import Path

import anndata as ad
import numpy as np

data, out, logo = (Path(a) for a in sys.argv[1:4])
out.mkdir(parents=True, exist_ok=True)
a = ad.read_h5ad(data)
xy = a.obs[["X_centroid", "Y_centroid"]].to_numpy(float)
colors = json.load(open(Path(__file__).resolve().parents[1] / "colors.json"))
types = sorted(a.obs["celltypes"].astype(str).unique())
t = a.obs["celltypes"].astype(str).map({n: i for i, n in enumerate(types)}).to_numpy()
v = np.asarray(a[:, "Ki67"].X.todense() if hasattr(a.X, "todense") else a[:, "Ki67"].X).ravel()
lo, hi = np.nanpercentile(v, [1, 99])
k = np.clip(np.nan_to_num((v - lo) / (hi - lo)), 0, 1) * 99
names = a.obs["imageid"].astype(str).to_numpy()
span = max(np.ptp(xy[names == n], axis=0).max() for n in np.unique(names))
images = []
for n in np.unique(names):
    m = names == n
    p = (xy[m] - xy[m].min(axis=0)) / span
    p += (1 - p.max(axis=0)) / 2                       # each in the middle of its square
    p = np.round(p * 999).astype(int)
    images.append({"name": n, "x": p[:, 0].tolist(), "y": p[:, 1].tolist(), "t": t[m].tolist(), "k": np.round(k[m]).astype(int).tolist()})
D = {"cells": int(a.n_obs), "patients": int(a.obs["patient"].nunique()), "markers": int(a.n_vars), "types": [colors[n] for n in types], "images": images}
print(D["cells"], "cells,", len(images), "images,", D["patients"], "patients,", D["markers"], "markers, span", round(span), "| Ki67", round(lo, 2), round(hi, 2))
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
