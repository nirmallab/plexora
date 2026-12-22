"""Scene assets for the Segment & Quantify video, all from the filmed run.

    python make_assets.py <image folder> <out dir> <logo.svg>

<image folder> holds Sample_01.ome.tif and what the filmed run wrote beside it:
Sample_01_cells.ome.tif (the cell mask) and Sample_01.h5ad (the cell table).

Writes into <out>:
  field.jpg     a 760 px field at the tumour edge (centred on ui.js CLOSE), in the three
                channels the app takes show (Hoechst dim blue, Pan-CK green, CD45 red), at
                their windows, drawn at 2x
  outlines.png  the same field's cell outlines from the run's mask, white, transparent
  data.js       window.DATA = {cells, markers, columns, rows}: the run's cell count and
                marker count, and six real rows of its table for cells in the field
  logo.svg      copied
"""
import json
import shutil
import sys
from pathlib import Path

import anndata as ad
import numpy as np
import tifffile
from PIL import Image

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
CX, CY, W, K = 1640, 1080, 760, 2              # ui.js CLOSE; field size; drawn at K x
x0, y0 = CX - W // 2, CY - W // 2

img = tifffile.imread(src / "Sample_01.ome.tif")            # (19, 2065, 2065)
# (channel, colour, raw window): ui.js's HOECHST, PANCK, CD45
LOOK = [(0, (0x3A, 0x55, 0x96), (2000, 14000)), (17, (0x2E, 0xE8, 0x6B), (600, 7000)),
        (3, (0xFF, 0x2B, 0x2B), (1600, 9000))]
crop = img[:, y0:y0 + W, x0:x0 + W].astype(np.float32)
rgb = np.zeros((W, W, 3), np.float32)
for k, colour, (lo, hi) in LOOK:
    v = np.clip((crop[k] - lo) / (hi - lo), 0, 1)
    rgb += v[..., None] * (np.array(colour, np.float32) / 255)
rgb = np.clip(rgb, 0, 1)
Image.fromarray((rgb * 255).astype(np.uint8)).resize((W * K, W * K), Image.LANCZOS).save(out / "field.jpg", quality=92)

mask = tifffile.imread(src / "Sample_01_cells.ome.tif")
mask = np.squeeze(mask)[y0:y0 + W, x0:x0 + W]
m = np.kron(mask, np.ones((K, K), mask.dtype))              # outlines 1 px at K x: thin
edge = np.zeros(m.shape, bool)
edge[:-1, :] |= m[:-1, :] != m[1:, :]
edge[:, :-1] |= m[:, :-1] != m[:, 1:]
edge &= m > 0
rgba = np.zeros(m.shape + (4,), np.uint8)
rgba[edge] = (255, 255, 255, 235)
Image.fromarray(rgba).save(out / "outlines.png")

a = ad.read_h5ad(src / "Sample_01.h5ad")
names = list(map(str, a.var_names))
X = a.X.toarray() if hasattr(a.X, "toarray") else np.asarray(a.X)
obs = a.obs
xc = next(c for c in obs.columns if c.lower() in ("x_centroid", "x", "centroid_x"))
yc = next(c for c in obs.columns if c.lower() in ("y_centroid", "y", "centroid_y"))
area = next((c for c in obs.columns if c.lower() in ("area", "cell_area")), None)
inside = np.where((obs[xc] > x0 + 60) & (obs[xc] < x0 + W - 60) & (obs[yc] > y0 + 60) & (obs[yc] < y0 + W - 60))[0]
pick = inside[np.linspace(0, len(inside) - 1, 6).astype(int)]
cols = ["Hoechst", "Pan-CK", "CD45", "CD3e"]
# Area is in pixels in the table; shown in µm² through the run's own pixel size, as the
# app's hover card shows it.
px = next((v.get("pixelSize") for v in (a.uns.get("quantification", {}).get("images", {}) or {}).values()
           if isinstance(v, dict) and v.get("pixelSize")), None)
header = ["X", "Y"] + ([("Area µm²" if px else "Area px²")] if area else []) + cols
rows = []
for i in pick:
    cid = obs.index[i]
    r = [str(cid), f"{obs[xc].iloc[i]:.0f}", f"{obs[yc].iloc[i]:.0f}"]
    if area:
        r.append(f"{obs[area].iloc[i] * (float(px) ** 2 if px else 1):.0f}")
    r += [f"{X[i, names.index(c)]:,.1f}" for c in cols]
    rows.append(r)
data = {"cells": int(a.n_obs), "markers": len(names), "columns": header, "rows": rows}
(out / "data.js").write_text("window.DATA = " + json.dumps(data) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, data["cells"], "cells,", data["markers"], "markers; obs:", list(obs.columns)[:12])
