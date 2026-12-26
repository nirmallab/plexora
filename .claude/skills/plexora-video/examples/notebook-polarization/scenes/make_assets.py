"""Scene assets for "Cell polarization", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state K0's data (.h5ad)> <logo.svg>

  cell_*.png  one CD8 T cell of CRC_35 and what is round it: nuclei, PD-1 (red) and PD-L1 (green), each on black
  data.js     window.DATA = {side, cells: [{id, ring, carrier}], focal: {x, y, u, v, tx, ty}, arrows: [[angle, strength]]}:
              the outlines in the picture, that cell's own PD-1 vector and the way to its PD-L1 neighbors, and every
              scored cell's PD-1 vector turned so that its PD-L1 neighbors are to the right (sp.spatialPolarization)
"""
import json, shutil, sys
from pathlib import Path
import imageio.v3 as iio, numpy as np, pandas as pd, tifffile
from scipy.ndimage import zoom
from skimage.measure import approximate_polygon, find_contours
from scimappro._store import openTable
from scimappro.sp.spatialPolarization import pairCells

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
NAME, X, Y, LABEL, H, UP = "CRC_35", 216.4, 1032.7, "polar_markers", 62, 12
CH = {"nuc": (0, (0.30, 0.46, 0.86), 50, 99.8), "pd1": (15, (1.0, 0.16, 0.16), 80, None), "pdl1": (11, (0.18, 0.91, 0.42), 80, None)}
table = openTable(str(data), path="", writable=False); params = dict(table.uns(f"{LABEL}_params"))
f = table.uns(LABEL); f = f[(f.marker.astype(str) == "PD-1") & (f.toward.astype(str) == "PD-L1") & (f.group.astype(str) == "all")]
images = sorted(set(f.image.astype(str)))          # the images with enough of these cells to be tested
got = {i: pairCells(table, LABEL, "PD-1", "PD-L1", i, params=params) for i in images}
one = got[NAME]; me = one.iloc[int(((one.x - X) ** 2 + (one.y - Y) ** 2).argmin())]
x0, y0 = int(round(me.x)) - H, int(round(me.y)) - H
img = tifffile.imread(src / "Images" / f"{NAME}.ome.tif", key=[c[0] for c in CH.values()]).astype(float)
for (name, (_, color, low, high)), a in zip(CH.items(), img):
    w = a[y0:y0 + 2 * H, x0:x0 + 2 * H]; lo = np.percentile(a, low); hi = np.percentile(a, high) if high else np.percentile(w, 99.7)
    v = np.clip((zoom(w, UP, order=3) - lo) / (hi - lo), 0, 1); iio.imwrite(out / f"cell_{name}.png", (v[..., None] * np.array(color) * 255).astype("uint8"))
mask = np.squeeze(tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0)); win = np.pad(mask[y0:y0 + 2 * H, x0:x0 + 2 * H], 1)
near = {int(mask[int(r.y), int(r.x)]) for r in one[one.carriesY & ~one.carriesX].itertuples() if np.hypot(r.x - me.x, r.y - me.y) <= 60}
cells, mine = [], int(mask[int(me.y), int(me.x)])
for lab in np.unique(win)[1:]:
    line = max(find_contours((win == lab).astype(float), 0.5), key=len) - 1
    ring = approximate_polygon(line, 0.45); ys, xs = np.nonzero(win == lab)
    cells.append({"id": int(lab), "ring": np.round(ring[:, ::-1], 1).ravel().tolist(), "carrier": int(lab) in near, "c": [round(float(xs.mean()) - 1, 1), round(float(ys.mean()) - 1, 1)]})
all_ = pd.concat([g[g.scored].assign(image=i) for i, g in got.items() if g.scored.any()])
r = {k: float(me[k]) for k in ("u", "v", "tx", "ty", "score")}
D = {"side": 2 * H, "cells": cells, "focal": {"id": mine, "x": round(float(me.x) - x0, 2), "y": round(float(me.y) - y0, 2), **r},
     "arrows": np.round(np.c_[all_.angle, np.hypot(all_.u, all_.v)], 3).tolist(), "mean": float(all_.score.mean()), "images": len(images),
     "toward": float((all_.angle.abs() < np.pi / 4).mean()), "away": float((all_.angle.abs() > 3 * np.pi / 4).mean())}
print(len(all_), "scored cells, mean", D["mean"], "| carriers near", len(near), "| focal", me.group, round(me.score, 2), "| toward", D["toward"], "away", D["away"], len(images))
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
