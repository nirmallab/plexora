"""Scene assets for "Spatial distance", from the filmed data.

    python make_assets.py <demo dir> <out dir> <a state's data (.h5ad)> <logo.svg>

  data.js   window.DATA = {kinds, colors, side, um, cells: [[kind, x, y, outline...]], focal, tumor, back, study: {...},
            near: {type: [[cell, its nearest cell of that type] ...]} from every CD8 T cell, counts, real, chance,
            shuffles: [[kind of each cell] x 3], links: [nearest tumor cell of each CD8 T cell, per shuffle]}: every cell
            of one patient (CRC_34) with its outline, one CD8 T cell and its nearest tumor cell, and how far the CD8 T
            cells are from the tumor as they are and with the names shuffled
"""
import json, shutil, sys
from pathlib import Path
import h5py, numpy as np, tifffile
from anndata.io import read_elem
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
f = h5py.File(data, "r")
obs = lambda c: np.asarray(read_elem(f["obs"][c]))
NAME, UM = "CRC_34", 0.325
img, kind = obs("imageid").astype(str), obs("celltypes").astype(str)
xy = np.c_[obs("X_centroid"), obs("Y_centroid")].astype(float)
m = img == NAME; P, K = xy[m], kind[m]; kinds = sorted(set(kind)); k = np.array([kinds.index(v) for v in K])
study = {"cells": len(kind), "patients": len(set(obs("patient").astype(str)))}
mask = tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0); mask = np.asarray(mask).reshape(mask.shape[-2:])
cells = []
for i, (x, y) in enumerate(P):
    lab = mask[int(round(min(y, mask.shape[0] - 1))), int(round(min(x, mask.shape[1] - 1)))]
    x0, y0 = max(0, int(x) - 40), max(0, int(y) - 40); win = np.pad(mask[y0:y0 + 80, x0:x0 + 80] == lab, 1)
    line = max(find_contours(win.astype(float), 0.5), key=len) if lab and win.sum() > 20 else None
    ring = approximate_polygon(line, 0.9)[:-1] if line is not None else np.array([[y - y0 + 6 * np.sin(a), x - x0 + 6 * np.cos(a)] for a in np.arange(0, 6.2, 0.8)])
    cells.append([int(k[i]), round(float(x)), round(float(y)), *np.round(np.c_[ring[:, 1] - 1 + x0, ring[:, 0] - 1 + y0]).astype(int).ravel().tolist()])
c8, ep, mac, b = (kinds.index(v) for v in ("CD8 T cell", "Epithelial", "Macrophage", "B cell"))
def nearest(z, a, t):   # each cell of type a, its nearest of type t, and how far
    A, B = np.flatnonzero(z == a), np.flatnonzero(z == t); d, j = cKDTree(P[B]).query(P[A]); return A, B[j], d
A, J, d = nearest(k, c8, ep); real = float(np.median(d)); rng = np.random.default_rng(0)
order = [rng.permutation(k) for _ in range(200)]; chance = [float(np.median(nearest(z, c8, ep)[2])) for z in order]
# the CD8 T cell shown: as far from the tumor as the middle one, inside the picture, and its tumor cell has another CD8 T cell closer
E, JE, dE = nearest(k, ep, c8); back = dict(zip(E.tolist(), zip(JE.tolist(), dE.tolist())))
best = None
for i, j, v in zip(A, J, d):
    q = (P[i] + P[j]) / 2; t, w = back[int(j)]
    if abs(v - real) > 45 or min(q.min(), P.max() - q.max()) < 330 or t == i or not 60 < w < v * 0.8: continue
    s = abs(np.dot(P[i] - P[j], P[t] - P[j])) / v / w
    if best is None or s < best[0]: best = (s, int(i), int(j), float(v), t, w)
_, focal, tumor, far, other, w = best
near = {n: [[int(p), int(q)] for p, q in zip(*nearest(k, c8, t)[:2])] for n, t in (("Macrophage", mac), ("B cell", b))}
med = {n: float(np.median(nearest(k, c8, t)[2])) * UM for n, t in (("Macrophage", mac), ("B cell", b))}
print("focal", P[focal], far * UM, "back", w * UM, "real", real * UM, "chance", np.median(chance) * UM, min(chance) * UM, max(chance) * UM, med, {n: int((K == n).sum()) for n in ("CD8 T cell", "Epithelial", "Macrophage", "B cell")})
colors = json.loads((Path(__file__).resolve().parents[1] / "colors.json").read_text())
links = lambda z: np.c_[nearest(z, c8, ep)[:2]].ravel().tolist()
D = {"kinds": kinds, "colors": [colors[v] for v in kinds], "side": int(np.ptp(P, axis=0).max()) + 20, "um": UM, "cells": cells, "focal": focal, "tumor": tumor, "back": int(other), "far": far, "backfar": w, "study": study,
     "near": near, "med": med, "counts": {n: int((K == n).sum()) for n in ("CD8 T cell", "Epithelial", "Macrophage", "B cell")}, "real": real * UM, "chance": [v * UM for v in chance],
     "shuffles": [z.tolist() for z in order[:3]], "links": [links(k), *(links(z) for z in order[:3])], "first": [v * UM for v in chance[:3]]}
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg"); print((out / "data.js").stat().st_size)
