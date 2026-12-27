"""Scene assets for "Cell aggregates", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state P2's data (.h5ad)> <logo.svg>

  nuclei.png  a window of one tumor, its nuclei (Hoechst) in blue on black
  data.js     window.DATA = {side, radius, cells: [[ring, type, patch, type by chance, patch by chance]], focal, share, chance}:
              the outlines in the picture; type 1 lymphocyte, 4 tumor, 0 any other; patch 1 in a lymphocyte patch
              (sp.spatialAggregate, as the step ran it); the same after one shuffle of every type but the tumor; one
              lymphocyte with its neighbors {i, x, y, near: [cell], of: how many are lymphocytes}; and the image's own
              share of lymphocytes in a patch, seen and by chance (the step's result), in percent
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, imageio.v3 as iio, numpy as np, pandas as pd, tifffile
from scipy.ndimage import find_objects, zoom
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours
import scimappro as sm

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
NAME, X0, Y0, SIDE, RADIUS, PURITY, LEAST, ONE = "CRC_37", 640, 840, 1160, 60, 50, 10, "Lymphocyte"
A = ad.read_h5ad(data, backed="r"); o = A.obs[A.obs.imageid.astype(str) == NAME]
column = next(c for c in o.columns if c.startswith("aggregates_") and not c.endswith("_patch"))
names = next(c for c in o.columns if c.startswith("celltypes_named"))
xy = o[["X_centroid", "Y_centroid"]].to_numpy(float); real = o[names].astype(str).to_numpy(); inside = (o[column].astype(str) == ONE).to_numpy()
rng = np.random.default_rng(3); free = np.flatnonzero(real != "Epithelial"); fake = real.copy(); fake[free] = rng.permutation(real[free])
t = ad.AnnData(np.zeros((len(o), 1), "float32"), obs=pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": pd.Categorical([NAME] * len(o)), "ct": pd.Categorical(fake)}, index=o.index))
t = sm.sp.spatialAggregate(t, phenotype="ct", radius=RADIUS, purity=PURITY, minPatch=LEAST, label="a") or t; byChance = (t.obs["a"].astype(str) == ONE).to_numpy()
code = lambda v: np.select([v == ONE, v == "Epithelial"], [1, 4], 0)
kind, kind2 = code(real), code(fake)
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
    at[i] = len(cells); cells.append([np.round(ring[:, ::-1], 1).ravel().tolist(), int(kind[i]), int(inside[i]), int(kind2[i]), int(byChance[i])])
tree = cKDTree(xy); best = None
for i in at:                      # a lymphocyte in a patch, two thirds of its neighbors lymphocytes, away from the window's sides
    x, y = xy[i] - [X0, Y0]
    if not inside[i] or kind[i] != 1 or not (200 < x < SIDE - 200 and 200 < y < SIDE - 200):
        continue
    near = [int(j) for j in tree.query_ball_point(xy[i], RADIUS) if j != i]; n = int(sum(kind[j] == 1 for j in near))
    if all(j in at for j in near) and 8 <= len(near) <= 16 and (best is None or abs(n / len(near) - 0.66) < best[0]):
        best = (abs(n / len(near) - 0.66), i, near, n)
_, i, near, n = best
c = A.uns[f"{column}_chance"]; c = c[(c["image"].astype(str) == NAME) & (c["type"].astype(str) == ONE)].iloc[0]
near.sort(key=lambda j: (kind[j] != 1, np.arctan2(*(xy[j] - xy[i])[::-1])))
D = {"side": SIDE, "radius": RADIUS, "cells": cells, "focal": {"i": at[i], "x": round(float(xy[i][0] - X0), 1), "y": round(float(xy[i][1] - Y0), 1),
     "near": [at[j] for j in near], "of": n}, "share": round(100 * c["share"]), "chance": round(100 * c["expected"])}
print(len(cells), "cells in the window; lymphocytes", sum(q[1] == 1 for q in cells), "in a patch", sum(q[2] for q in cells), "by chance", sum(q[4] for q in cells), "| one shuffle of the image", round(100 * byChance[kind2 == 1].mean()), "| focal", n, "of", len(near), "| image", D["share"], D["chance"])
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
