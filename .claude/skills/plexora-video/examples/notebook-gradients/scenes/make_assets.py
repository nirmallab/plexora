"""Scene assets for "Distance gradients", from the filmed data.

    python make_assets.py <demo dir> <out dir> <state G1's data (.h5ad)> <logo.svg>

  pdl1.png, nuc.png  the whole of CRC_16: PD-L1 (green) and the nuclei, each on black
  data.js     window.DATA = {kinds, colors, side, um, cells: [[kind, x, y, distance, PD-L1, outline...]], tumor: [nearest
              tumor cell of each cell], rings: {level: [polyline, ...]}, curve: [[distance, median PD-L1]], rho, patients:
              [trend of each patient, PD-L1 in macrophages], study}: every cell of one image, how far it is from the
              nearest epithelial cell (sp.spatialGradients), the lines of equal distance round them, and its macrophages
"""
import json, re, shutil, sys
from pathlib import Path
import h5py, imageio.v3 as iio, numpy as np, tifffile
from anndata.io import read_elem
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
f = h5py.File(data, "r"); obs = lambda c: np.asarray(read_elem(f["obs"][c]))
NAME, UM, LABEL, FAR, MARKER = "CRC_16", 0.325, "gradients_Epithelial_md300", 300, "PD-L1"
img, kind = obs("imageid").astype(str), obs("celltypes").astype(str)
xy = np.c_[obs("X_centroid"), obs("Y_centroid")].astype(float); far = obs(f"{LABEL}_distance").astype(float)
var = [str(v) for v in np.asarray(read_elem(f["var"])["_index"] if "_index" in read_elem(f["var"]) else read_elem(f["var"]).index)]
m = np.flatnonzero(img == NAME); layer = read_elem(f["layers"]["log"]) if "log" in f["layers"] else read_elem(f["X"])
V = np.asarray(layer[m][:, var.index(MARKER)]).ravel(); P, K, F = xy[m], kind[m], far[m]
kinds = sorted(set(kind)); k = np.array([kinds.index(v) for v in K]); E = kinds.index("Epithelial"); M = kinds.index("Macrophage")
T = np.flatnonzero(k == E); d, j = cKDTree(P[T]).query(P)
ok = (k != E) & np.isfinite(F); assert np.abs(F[ok] - d[ok]).max() < 1e-2, "the step's distance is the one drawn"
mac = (k == M) & (d <= FAR); rho = float(spearmanr(d[mac], V[mac]).statistic)
edges = np.quantile(d[mac], np.linspace(0, 1, 9)); mid = [(a + b) / 2 for a, b in zip(edges, edges[1:])]
curve = [[round(c, 1), round(float(np.median(V[mac][(d[mac] >= a) & (d[mac] <= b)])), 3)] for c, a, b in zip(mid, edges, edges[1:])]
mask = np.squeeze(tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0)); H, Wd = mask.shape; cells = []
for i, (x, y) in enumerate(P):
    lab = mask[int(round(min(y, H - 1))), int(round(min(x, Wd - 1)))]; x0, y0 = max(0, int(x) - 40), max(0, int(y) - 40)
    win = np.pad(mask[y0:y0 + 80, x0:x0 + 80] == lab, 1); ln = max(find_contours(win.astype(float), 0.5), key=len) if lab and win.sum() > 20 else None
    ring = approximate_polygon(ln, 0.9)[:-1] if ln is not None else np.array([[y - y0 + 6 * np.sin(a), x - x0 + 6 * np.cos(a)] for a in np.arange(0, 6.2, 0.8)])
    cells.append([int(k[i]), round(float(x)), round(float(y)), round(float(d[i]), 1), round(float(V[i]), 3), *np.round(np.c_[ring[:, 1] - 1 + x0, ring[:, 0] - 1 + y0]).astype(int).ravel().tolist()])
S, side = 8, int(max(H, Wd)); gy, gx = np.mgrid[0:side + S:S, 0:side + S:S]; field = cKDTree(P[T]).query(np.c_[gx.ravel(), gy.ravel()])[0].reshape(gx.shape)
rings = {str(v): [np.round(approximate_polygon(c, 0.35)[:, ::-1] * S).astype(int).ravel().tolist() for c in find_contours(field, v) if len(c) > 12] for v in range(20, FAR + 1, 20)}
# every patient's own trend, as the test across patients read them
rows, who = read_elem(f["uns"][f"{LABEL}_samples"]), dict(zip(img, obs("patient").astype(str)))
s = rows[f"{MARKER}::Macrophage"].dropna(); one = s.groupby([who[str(i)] for i in s.index]).mean().sort_values()
tif = tifffile.TiffFile(src / "Images" / f"{NAME}.ome.tif"); channels = {n: i for i, n in enumerate(re.findall(r'<Channel [^>]*?Name="([^"]+)"', tif.ome_metadata))}
for name, (n, col, lo, hi) in {"nuc": (channels["Hoechst"], (0.34, 0.48, 0.86), 40, 99.7), "pdl1": (channels[MARKER], (0.25, 0.95, 0.5), 45, 99.8)}.items():
    a = tifffile.imread(src / "Images" / f"{NAME}.ome.tif", key=n, level=0).astype(float); p, q = np.percentile(a, [lo, hi])
    iio.imwrite(out / f"{name}.png", ((np.clip((a - p) / (q - p), 0, 1) ** 0.8)[..., None] * np.array(col) * 255).astype("uint8"))
colors = json.loads((Path(__file__).resolve().parents[1] / "colors.json").read_text())
D = {"kinds": kinds, "colors": [colors[v] for v in kinds], "side": side, "um": UM, "far": FAR, "cells": cells, "tumor": T[j].tolist(), "rings": rings, "curve": curve, "rho": rho,
     "patients": [round(float(v), 3) for v in one], "image": float(s[NAME]), "study": {"cells": len(kind), "patients": len(set(who.values())), "images": len(set(img))}}
print("macrophages", int(mac.sum()), "rho", rho, "stored", float(s[NAME]), "patients", len(one), "fall", int((one < 0).sum()), "median", float(one.median()), curve, H, Wd)
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg"); print((out / "data.js").stat().st_size)
