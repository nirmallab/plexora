"""Scene assets for "Compare two regions", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state R3's data (.h5ad)> <logo.svg> <rois.json>

  nuclei.png, panck.png, sma.png   one whole tissue core: nuclei in blue, Pan-CK in orange, SMA in green, on black
  c_nuclei.png, c_panck.png, c_cd8.png   a small window of its tumor around one CD8 T cell
  data.js     window.DATA = {side, rois: [[kind, ring]], counts: {Tumor: {type: n}, Stroma: ...}, median: {...},
              cell: {side, rings: [[ring, type]], i}}: the outlines of the ROIs step, and the cells around that CD8 T cell
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, imageio.v3 as iio, numpy as np, tifffile
from scipy.ndimage import find_objects, zoom
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo, rois = (Path(a) for a in sys.argv[1:6]); out.mkdir(parents=True, exist_ok=True)
NAME, HALF = "CRC_04", 70
a = ad.read_h5ad(data); o = a.obs; here = (o.imageid.astype(str) == NAME).to_numpy()
folder = next(p for p in src.rglob(f"{NAME}.ome.tif")).parent; image = folder / f"{NAME}.ome.tif"
import re
names = re.findall(r'<Channel[^>]*Name="([^"]+)"', tifffile.TiffFile(image).ome_metadata); print(names)
plane = lambda n: tifffile.imread(image, key=names.index(n)).astype(float)
COL = {"nuclei": [0.30, 0.46, 0.95], "panck": [1.0, 0.56, 0.16], "sma": [0.25, 0.85, 0.45], "cd8": [1.0, 0.22, 0.26]}
P = {"nuclei": plane(names[0]), "panck": plane("Pan-CK"), "sma": plane("SMA"), "cd8": plane("CD8a")}
def draw(v, lo, hi, col, gamma=0.8):
    return (np.clip((v - lo) / (hi - lo), 0, 1)[..., None] ** gamma * np.array(col) * 255).astype("uint8")
LIM = {k: (np.percentile(v, 45), np.percentile(v, 99.6)) for k, v in P.items()}
for k in ("nuclei", "panck", "sma"):
    iio.imwrite(out / f"{k}.png", draw(P[k], *LIM[k], COL[k]))
side = P["nuclei"].shape[0]
regions = [[c["category"], np.round(c["geometry"]["coordinates"][0], 1).ravel().tolist()] for c in json.loads(rois.read_text())["create"] if c["image"] == NAME]

# one CD8 T cell of the tumor: nearly all its neighbors are tumor cells, its CD8 strong, its Pan-CK about the usual for CD8 T cells there
kind, roi = o["celltypes"].astype(str).to_numpy(), o["ROI"].astype(str).to_numpy()
xy = o[["X_centroid", "Y_centroid"]].to_numpy(float)
log = a.layers["log"]; log = log.toarray() if hasattr(log, "toarray") else np.asarray(log)
ck, cd8 = log[:, a.var_names.get_loc("Pan-CK")], log[:, a.var_names.get_loc("CD8a")]
mine = np.flatnonzero(here); T8 = [i for i in mine if kind[i] == "CD8 T cell" and roi[i] == "Tumor"]
best = []
for i in T8:
    d = np.hypot(*(xy[mine] - xy[i]).T); near = mine[(d > 0) & (d < 45)]
    if len(near) >= 6 and (xy[i] > HALF + 4).all() and (xy[i] < side - HALF - 4).all():
        best.append((np.mean(kind[near] == "Epithelial"), cd8[i], i))
best = sorted((b for b in best if b[0] >= 0.85), key=lambda b: -b[1]); want = np.median(ck[T8])
i = min(best[:12], key=lambda b: abs(ck[b[2]] - want))[2]
if len(sys.argv) > 6: i = best[int(sys.argv[6])][2]
print("cell", i, xy[i], "Pan-CK", ck[i], "tumor CD8 median", want, "stroma CD8 median", np.median(ck[[j for j in mine if kind[j] == "CD8 T cell" and roi[j] == "Stroma"]]), "candidates", len(best))
x0, y0 = (np.round(xy[i]).astype(int) - HALF)
for k in ("nuclei", "panck", "cd8"):
    w = zoom(P[k][y0:y0 + 2 * HALF, x0:x0 + 2 * HALF], 8, order=1)
    iio.imwrite(out / f"c_{k}.png", draw(w, *LIM[k], COL[k]))
mask = np.squeeze(tifffile.imread(folder / f"{NAME}_mask.ome.tif", level=0))
win = np.pad(mask[y0:y0 + 2 * HALF, x0:x0 + 2 * HALF], 1); rings, at = [], None
row = {int(mask[min(int(round(y)), side - 1), min(int(round(x)), side - 1)]): j for j, (x, y) in zip(mine, xy[mine])}; row.pop(0, None)
for lab, box in enumerate(find_objects(win), 1):
    j = row.get(lab)
    if box is None or j is None: continue
    part = np.pad(win[box] == lab, 1); c = approximate_polygon(max(find_contours(part.astype(float), 0.5), key=len), 0.4) + [box[0].start - 2, box[1].start - 2]
    if j == i: at = len(rings)
    rings.append([np.round(c[:, ::-1], 1).ravel().tolist(), kind[j]])
D = {"side": side, "rois": regions, "cell": {"side": 2 * HALF, "rings": rings, "i": at}}
print(len(regions), "outlines;", len(rings), "cells around it;", {k: sum(r[1] == k for r in rings) for k in {r[1] for r in rings}})
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
