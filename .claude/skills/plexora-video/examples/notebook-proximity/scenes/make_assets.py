"""Scene assets for "Proximity score", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state P1's data (.h5ad)> <logo.svg>

  nuclei.png  a window of one tumor, its nuclei (Hoechst) in blue on black
  data.js     window.DATA = {side, radius, cells: [[ring, type, zone]], focal: {i, x, y, near: [cell], first: [cell, cell, cell]}}:
              the outlines in the picture; type 1 CD8 T cell, 2 macrophage, 3 Treg, 4 tumor, 0 any other; zone 1 when all
              three are around it (sp.spatialProximityScore); and one cell in the zone with the neighbors that put it there
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, imageio.v3 as iio, numpy as np, tifffile
from scipy.ndimage import find_objects, zoom
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
NAME, X0, Y0, SIDE, RADIUS = "CRC_04", 1030, 60, 1000, 60
KIND = {"CD8 T cell": 1, "Macrophage": 2, "Treg": 3, "Epithelial": 4}
o = ad.read_h5ad(data, backed="r").obs; o = o[o.imageid.astype(str) == NAME]
column = next(c for c in o.columns if c.startswith("proximity_") and c.endswith("_zone"))
xy = o[["X_centroid", "Y_centroid"]].to_numpy(float); zone = (o[column].astype(str) != "outside").to_numpy()
kind = o["celltypes"].astype(str).map(lambda k: KIND.get(k, 0)).to_numpy()
folder = next(p for p in src.rglob(f"{NAME}.ome.tif")).parent
a = tifffile.imread(folder / f"{NAME}.ome.tif", key=0).astype(float); print("image", a.shape)
lo, hi = np.percentile(a, 40), np.percentile(a, 99.8); w = a[Y0:Y0 + SIDE, X0:X0 + SIDE]
v = np.clip((zoom(w, 2, order=1) - lo) / (hi - lo), 0, 1) ** 0.8
iio.imwrite(out / "nuclei.png", (v[..., None] * np.array([0.34, 0.50, 0.92]) * 255).astype("uint8"))
mask = np.squeeze(tifffile.imread(folder / f"{NAME}_mask.ome.tif", level=0))
row = {int(mask[min(int(round(y)), mask.shape[0] - 1), min(int(round(x)), mask.shape[1] - 1)]): i for i, (x, y) in enumerate(xy)}; row.pop(0, None)
win = np.pad(mask[Y0:Y0 + SIDE, X0:X0 + SIDE], 1); cells, at = [], {}
for lab, box in enumerate(find_objects(win), 1):
    i = row.get(lab)
    if box is None or i is None:
        continue
    y, x = (max(0, b.start - 1) for b in box); part = np.pad(win[box] == lab, 1)
    ring = approximate_polygon(max(find_contours(part.astype(float), 0.5), key=len), 0.6) + [box[0].start - 2, box[1].start - 2]
    at[i] = len(cells); cells.append([np.round(ring[:, ::-1], 1).ravel().tolist(), int(kind[i]), int(zone[i])])
tree = cKDTree(xy); best = None
for i in at:                      # a cell of another type, in the zone, a few of each around it, away from the window's sides
    x, y = xy[i] - [X0, Y0]
    if not zone[i] or kind[i] != 0 or not (250 < x < 850 and 200 < y < 800):
        continue
    near = [j for j in tree.query_ball_point(xy[i], RADIUS) if j != i]; n = [sum(kind[j] == k for j in near) for k in (1, 2, 3)]
    if all(j in at for j in near) and 11 <= len(near) <= 17 and all(1 <= m <= 3 for m in n) and (best is None or sum(n) < best[0]):
        best = (sum(n), i, near, n)
_, i, near, n = best
D = {"side": SIDE, "radius": RADIUS, "cells": cells, "focal": {"i": at[i], "x": round(float(xy[i][0] - X0), 1), "y": round(float(xy[i][1] - Y0), 1),
     "near": [[at[j], int(kind[j])] for j in near]}}
print(len(cells), "cells in the window;", sum(c[2] for c in cells), "in the zone; CD8, macrophage, Treg, tumor", [sum(c[1] == k for c in cells) for k in (1, 2, 3, 4)], "| focal", n, "of", len(near))
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
