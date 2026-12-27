"""Scene assets for "Which part do you mean?", from the filmed data.

    python make_assets.py <the notebook's data (.h5ad)> <demo images folder> <out dir> <logo.svg>

  data.js      window.DATA: CRC_27's cells (their place in image pixels, their type, whether they are in the big lumen),
               the share of every image that is Immune, and the lumen's outline (polys.json)
  tissue.jpg   the same image: Pan-CK red, CD45 green, over a little of the nuclei
"""
import json
import shutil
import sys
from pathlib import Path

import anndata as ad
import numpy as np
import tifffile
from matplotlib.path import Path as Ring
from PIL import Image

ODD = "CRC_27"
data, images, out, logo = (Path(a) for a in sys.argv[1:5])
kit = Path(__file__).resolve().parents[1]
out.mkdir(parents=True, exist_ok=True)
a = ad.read_h5ad(data, backed="r")
obs = a.obs[["X_centroid", "Y_centroid", "imageid", "celltypes"]].copy()
colors = json.load(open(kit / "colors.json"))
kind = obs["celltypes"].astype(str)
share = (kind == "Immune").groupby(obs["imageid"].astype(str)).mean().sort_values(ascending=False)
one = obs[obs["imageid"].astype(str) == ODD]
types = sorted(one["celltypes"].astype(str).unique())
xy = one[["X_centroid", "Y_centroid"]].to_numpy(float)
ring = json.load(open(kit / "polys.json"))[ODD]["big"]
D = {"cells": len(one), "size": 2064, "types": [colors[t] for t in types], "gray": types.index("Immune"),
     "x": np.round(xy[:, 0], 1).tolist(), "y": np.round(xy[:, 1], 1).tolist(),
     "t": one["celltypes"].astype(str).map({t: i for i, t in enumerate(types)}).tolist(),
     "in": Ring(ring).contains_points(xy).astype(int).tolist(), "ring": ring,
     "shares": [round(float(v), 4) for v in share], "names": share.index.tolist()}
assert share.index[0] == ODD, share.head()
print(a.n_obs, "cells;", ODD, len(one), "cells; Immune:", share.head(4).round(3).to_dict(), "; in the lumen", sum(D["in"]))
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n")
NAMES = ["Hoechst", "AF1", "CD31", "CD45", "CD68", "Argo550", "CD4", "FOXP3", "CD8a", "CD45RO", "CD20", "PD-L1", "CD3e", "CD163",
         "E-cadherin", "PD-1", "Ki67", "Pan-CK", "SMA"]
im = tifffile.imread(images / f"{ODD}.ome.tif")


def chan(name, hi):
    p = im[NAMES.index(name)].astype(float)
    lo, top = np.percentile(p, [10, hi])
    return np.clip((p - lo) / (top - lo), 0, 1)


ck, cd45, dna = chan("Pan-CK", 99.5), chan("CD45", 99.7), chan("Hoechst", 99.7)
rgb = np.stack([ck + dna * 0.10, cd45 * 0.95 + dna * 0.10, dna * 0.28], -1)
Image.fromarray((np.clip(rgb, 0, 1) * 255).astype("uint8")).save(out / "tissue.jpg", quality=92)
shutil.copy(logo, out / "logo.svg")
