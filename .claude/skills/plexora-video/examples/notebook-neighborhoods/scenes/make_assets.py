"""Scene assets for "Neighborhood detection", from the filmed data.

    python make_assets.py <demo dir> <out dir> <a state's data (.h5ad), named> <logo.svg>

  data.js   window.DATA = {kinds, colors, areas, areaColors, side, cells: [[kind, area, x, y, outline...]],
            edge: {i, near}, deep: {i, near}, study, steady: [{um, same, a}]}: every cell of one patient (CRC_01) with its
            outline, its cell type and its named neighborhood; one cell at the tumor's edge and one deep inside, each
            with who is within 92 px of it; and at another radius how many cells keep the same kind of
            neighborhood, and each cell's own
"""
import json, shutil, sys
from pathlib import Path
import h5py, numpy as np, pandas as pd, tifffile
from anndata.io import read_elem
from scipy.spatial import cKDTree
from skimage.measure import approximate_polygon, find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
f = h5py.File(data, "r")
obs = lambda c: np.asarray(read_elem(f["obs"][c]))
NAME, R, RAW, NAMED, PX = "CRC_01", 92, "neighborhoods_r92_n12", "neighborhoods_r92_n12_named", 0.325
img, kind, area = obs("imageid").astype(str), obs("celltypes").astype(str), obs(NAMED).astype(str)
xy = np.c_[obs("X_centroid"), obs("Y_centroid")].astype(float)
study = {"cells": len(kind), "patients": len(set(obs("patient").astype(str)))}
m = img == NAME; P, K, N = xy[m], kind[m], area[m]; kinds, areas = sorted(set(kind)), sorted(set(area))
k, a = np.array([kinds.index(v) for v in K]), np.array([areas.index(v) for v in N])
mask = tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0); mask = np.asarray(mask).reshape(mask.shape[-2:])
cells = []
for i, (x, y) in enumerate(P):
    lab = mask[int(round(min(y, mask.shape[0] - 1))), int(round(min(x, mask.shape[1] - 1)))]
    x0, y0 = max(0, int(x) - 40), max(0, int(y) - 40); win = np.pad(mask[y0:y0 + 80, x0:x0 + 80] == lab, 1)
    line = max(find_contours(win.astype(float), 0.5), key=len) if lab and win.sum() > 20 else None
    ring = approximate_polygon(line, 0.9)[:-1] if line is not None else np.array([[y - y0 + 6 * np.sin(t), x - x0 + 6 * np.cos(t)] for t in np.arange(0, 6.2, 0.8)])
    cells.append([int(k[i]), int(a[i]), round(float(x)), round(float(y)), *np.round(np.c_[ring[:, 1] - 1 + x0, ring[:, 0] - 1 + y0]).astype(int).ravel().tolist()])
around = cKDTree(P).query_ball_point(P, R)
ix = lambda v: kinds.index(v)
def held(i): z = k[[j for j in around[i] if j != i]]; return z, {v: int((z == ix(v)).sum()) for v in kinds}
T = ("CD4 T cell", "CD8 T cell", "Treg", "T cell")
def edge(i):   # a tumor cell at the edge: tumor, macrophages and T cells all round it, about as many as most have
    z, n = held(i); inside = min(P[i].min(), 1690 - P[i][0], 1690 - P[i][1]) > 330; t = sum(n[v] for v in T)
    return -1 if not inside or not 28 <= len(z) <= 46 or not 0.4 <= n["Epithelial"] / len(z) <= 0.68 else min(n["Macrophage"], 6) + min(t, 5) - 0.6 * n["Unknown"] - 0.4 * n["Immune"]
def deep(i):
    z, n = held(i); inside = min(P[i].min(), 1690 - P[i][0], 1690 - P[i][1]) > 330
    return -1 if not inside or not 34 <= len(z) <= 60 else n["Epithelial"] / len(z) - 0.0002 * np.hypot(*(P[i] - P[E]))
tumor = lambda name: [i for i in range(len(P)) if N[i] == name and K[i] == "Epithelial"]
E = max(tumor("Tumor edge"), key=edge); I = max(tumor("Tumor center"), key=deep)
for n, i in (("edge", E), ("deep", I)): print(n, P[i], len(around[i]) - 1, {v: c for v, c in held(i)[1].items() if c})
# the same twelve at another radius: each new neighborhood takes the name it shares most cells with
steady = []
if len(sys.argv) > 5:
    import anndata as ad, scimappro as sm
    named = pd.Series(area)
    for px in (62, 123):
        b = ad.AnnData(obs=pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": pd.Categorical(img), "celltypes": pd.Categorical(kind)}, index=[str(i) for i in range(len(img))]))
        r = sm.sp.spatialDomains(b, method="count", phenotype="celltypes", nDomains=12, randomState=0, label="n", imageId="imageid", graphMethod="radius", radius=float(px), verbose=False)
        lab = pd.Series((r if r is not None else b).obs["n"].astype(str).values); t = pd.crosstab(lab, named)
        got = lab.map(t.idxmax(axis=1)); steady.append({"um": round(px * PX), "same": round(float((got == named).mean()), 3),
            "by": {v: round(float(((got == v) & (named == v)).sum() / max(((got == v) | (named == v)).sum(), 1)), 2) for v in areas}})
        print(steady[-1]); steady[-1]["a"] = [areas.index(v) for v in got.values[m]]
here = Path(__file__).resolve().parents[1]
colors, tint = json.loads((here / "colors.json").read_text()), json.loads((here / "area_colors.json").read_text())
D = {"kinds": kinds, "colors": [colors[v] for v in kinds], "areas": areas, "areaColors": [tint[v] for v in areas], "side": int(np.ptp(P, axis=0).max()) + 20, "cells": cells,
     **{n: {"i": int(i), "near": [int(j) for j in around[i] if j != i]} for n, i in (("edge", E), ("deep", I))}, "study": study, "steady": steady}
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg"); print((out / "data.js").stat().st_size)
