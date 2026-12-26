"""Scene assets for "Boundaries", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state K1's data (.h5ad)> <logo.svg>

  nuclei.png  a window of one tumor, its nuclei (Hoechst) in blue on black
  data.js     window.DATA = {side, radius, cells: [[ring, type, zone]], focal: {i, x, y, near: [[cell, foreign]]}}:
              the outlines in the picture; type 1 tumor, 2 CD8 T cell, 0 any other; zone 0 inside, 1 inner edge, 2 outer
              edge, 3 outside (sp.boundaryAnalysis); and one tumor cell with the neighbors its place was read from
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, imageio.v3 as iio, numpy as np, tifffile
from scipy.ndimage import find_objects, zoom
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
NAME, X0, Y0, SIDE, RADIUS, LABEL = "CRC_04", 500, 500, 1000, 60, "boundary_Epithelial_r60"
o = ad.read_h5ad(data, backed="r").obs; o = o[o.imageid.astype(str) == NAME]
xy = o[["X_centroid", "Y_centroid"]].to_numpy(float); zone = o[f"{LABEL}_zone"].astype(str).to_numpy(); kind = o["celltypes"].astype(str).to_numpy()
Z = {"inside": 0, "inner edge": 1, "outer edge": 2, "outside": 3}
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
    at[i] = len(cells); cells.append([np.round(ring[:, ::-1], 1).ravel().tolist(), 1 if kind[i] == "Epithelial" else 2 if kind[i] == "CD8 T cell" else 0, Z[zone[i]]])
tree = cKDTree(xy); home = np.isin(zone, ["inside", "inner edge"]); best = None
for i in at:                      # a tumor cell on the inner edge, near the middle, a third of its neighbors outside
    x, y = xy[i] - [X0, Y0]
    if zone[i] != "inner edge" or kind[i] != "Epithelial" or not (250 < x < 750 and 250 < y < 750):
        continue
    near = [j for j in tree.query_ball_point(xy[i], RADIUS) if j != i]; far = sum(not home[j] for j in near)
    if all(j in at for j in near) and 10 <= len(near) <= 16 and 0.28 <= far / len(near) <= 0.4 and (best is None or abs(x - 500) + abs(y - 500) < best[0]):
        best = (abs(x - 500) + abs(y - 500), i, near, far)
_, i, near, far = best
D = {"side": SIDE, "radius": RADIUS, "cells": cells, "focal": {"i": at[i], "x": round(float(xy[i][0] - X0), 1), "y": round(float(xy[i][1] - Y0), 1), "far": far,
     "near": [[at[j], int(not home[j])] for j in near]}}
n = [sum(c[2] == z for c in cells) for z in range(4)]; print(len(cells), "cells in the window; inside, inner, outer, outside", n, "| CD8", sum(c[1] == 2 for c in cells), "| focal", far, "of", len(near))
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
