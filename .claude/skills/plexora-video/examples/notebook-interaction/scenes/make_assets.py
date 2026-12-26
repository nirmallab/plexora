"""Scene assets for "Cell-cell interaction", from the filmed data.

    python make_assets.py <demo dir> <out dir> <a state's data (.h5ad)> <logo.svg>

  data.js   window.DATA = {kinds, colors, side, cells: [[kind, x, y, outline...]], focal, near, study: {...},
            pairs: [{a, b, real, null: [1000 counts], links}], shuffles: [[kind of each cell] x 3]}: every cell of one
            patient (CRC_22) with its outline, one CD8 T cell and who is within 92 px of it, and how many neighbor
            pairs two pairs of types have, as they are and in 1,000 shuffles of the names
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
NAME, R = "CRC_22", 92
img, kind = obs("imageid").astype(str), obs("celltypes").astype(str)
xy = np.c_[obs("X_centroid"), obs("Y_centroid")].astype(float)
near = sum(int((cKDTree(p).query_ball_point(p, R, return_length=True) - 1).sum()) for p in (xy[img == i] for i in np.unique(img)))
study = {"cells": len(kind), "patients": len(set(obs("patient").astype(str))), "around": near / len(kind), "tumor": float((kind == "Epithelial").mean())}
m = img == NAME; P, K = xy[m], kind[m]; kinds = sorted(set(kind)); k = np.array([kinds.index(v) for v in K])
mask = tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0); mask = np.asarray(mask).reshape(mask.shape[-2:])
cells = []
for i, (x, y) in enumerate(P):
    lab = mask[int(round(min(y, mask.shape[0] - 1))), int(round(min(x, mask.shape[1] - 1)))]
    x0, y0 = max(0, int(x) - 40), max(0, int(y) - 40); win = np.pad(mask[y0:y0 + 80, x0:x0 + 80] == lab, 1)
    line = max(find_contours(win.astype(float), 0.5), key=len) if lab and win.sum() > 20 else None
    ring = approximate_polygon(line, 0.9)[:-1] if line is not None else np.array([[y - y0 + 6 * np.sin(a), x - x0 + 6 * np.cos(a)] for a in np.arange(0, 6.2, 0.8)])
    cells.append([int(k[i]), round(float(x)), round(float(y)), *np.round(np.c_[ring[:, 1] - 1 + x0, ring[:, 0] - 1 + y0]).astype(int).ravel().tolist()])
tree = cKDTree(P); E = tree.query_pairs(R, output_type="ndarray"); around = tree.query_ball_point(P, R)
def count(z, a, b): u, v = z[E[:, 0]], z[E[:, 1]]; return int((((u == a) & (v == b)) | ((u == b) & (v == a))).sum())
rng = np.random.default_rng(0); order = [rng.permutation(k) for _ in range(1000)]; pairs = []
for a, b in (("CD4 T cell", "CD8 T cell"), ("CD8 T cell", "Epithelial")):
    i, j = kinds.index(a), kinds.index(b); pairs.append({"a": a, "b": b, "real": count(k, i, j), "null": [count(z, i, j) for z in order]})
    print(a, b, pairs[-1]["real"], np.mean(pairs[-1]["null"]), min(pairs[-1]["null"]), max(pairs[-1]["null"]))
c4, c8, ep = (kinds.index(v) for v in ("CD4 T cell", "CD8 T cell", "Epithelial"))
def score(i):   # a CD8 T cell inside the picture whose circle holds many kinds, about as many cells as most have
    z = k[[j for j in around[i] if j != i]]; inside = min(P[i].min(), 2030 - P[i].max()) > 330
    return (inside and 24 <= len(z) <= 40) * (len(set(z)) + 2 * (c4 in z) + (ep in z) + min((z == c4).sum(), 5) / 5)
focal = max(np.flatnonzero(k == c8), key=score); ring = [int(j) for j in around[focal] if j != focal]
print("focal", focal, P[focal], len(ring), {kinds[v]: int((k[ring] == v).sum()) for v in set(k[ring])}, study)
colors = json.loads((Path(__file__).resolve().parents[1] / "colors.json").read_text())
links = lambda z: E[((z[E[:, 0]] == c4) & (z[E[:, 1]] == c8)) | ((z[E[:, 0]] == c8) & (z[E[:, 1]] == c4))].ravel().tolist()
D = {"kinds": kinds, "colors": [colors[v] for v in kinds], "side": int(np.ptp(P, axis=0).max()) + 20, "cells": cells, "focal": int(focal), "near": ring, "study": study, "pairs": pairs,
     "shuffles": [z.tolist() for z in order[:3]], "links": [links(k), *(links(z) for z in order[:3])]}
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg"); print((out / "data.js").stat().st_size)
