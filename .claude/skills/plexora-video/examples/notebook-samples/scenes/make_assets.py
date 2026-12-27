"""Scene assets for "What each tumor is made of", from the filmed data.

    python make_assets.py <demo dir> <out dir> <a state's data (.h5ad)> <colors.json> <logo.svg>

  <image>.png  two tumors, their nuclei (Hoechst) in gray-blue on black
  data.js      window.DATA = {pairs: [{name, side, cells: [[x, y, type]], n, tumor, share, mix: [[type, share]]}], colors}
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, imageio.v3 as iio, numpy as np, tifffile
from scipy.ndimage import zoom

src, out, data, colors, logo = (Path(a) for a in sys.argv[1:6]); out.mkdir(parents=True, exist_ok=True)
A = ad.read_h5ad(data, backed="r"); obs = A.obs; colors = json.loads(colors.read_text()); pairs = []
for name in ("CRC_05", "CRC_34b"):
    o = obs[obs.imageid.astype(str) == name]; folder = next(p for p in src.rglob(f"{name}.ome.tif")).parent
    a = tifffile.imread(folder / f"{name}.ome.tif", key=0).astype(float); side = max(a.shape)
    lo, hi = np.percentile(a, 30), np.percentile(a, 99.7); k = 1600 / side
    v = np.clip((zoom(np.pad(a, ((0, side - a.shape[0]), (0, side - a.shape[1]))), k, order=1) - lo) / (hi - lo), 0, 1) ** 0.8
    iio.imwrite(out / f"{name}.png", (v[..., None] * np.array([0.52, 0.60, 0.78]) * 255).astype("uint8"))
    kinds = o.celltypes.astype(str); share = (100 * kinds.value_counts(normalize=True))
    pairs.append({"name": name, "side": side, "n": len(o), "tumor": int((kinds == "Epithelial").sum()), "share": round(float(share["Epithelial"]), 1),
                  "mix": [[t, round(float(v), 2)] for t, v in share.items()],
                  "cells": [[round(float(x), 1), round(float(y), 1), t] for x, y, t in zip(o.X_centroid, o.Y_centroid, kinds)]})
    print(name, a.shape, pairs[-1]["n"], pairs[-1]["tumor"], pairs[-1]["share"])
(out / "data.js").write_text("window.DATA = " + json.dumps({"pairs": pairs, "colors": {t: colors.get(t, "#8a939d") for t in sorted(set(obs.celltypes.astype(str)))}}) + ";")
shutil.copy(logo, out / "logo.svg")
