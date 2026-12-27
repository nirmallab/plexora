"""Scene assets for "Find markers", from the filmed data.

    python make_assets.py <demo dir> <out dir> <logo.svg>      (after states.sh: the clusters are the notebook's own)

  data.js   window.DATA = {side, cells: [[ring, cluster, KRT8 (log layer)]], top: KRT8 at the colors' bright end,
            colors: {cluster: the notebook's color}, show: 4 pairs of cells [in cluster 8, outside it],
            pairs: {KRT8: 100 x 1 | 0.5 | 0, FOS: the same}}: a window of Healthy_B.
            A pair is one cell of the cluster and one from anywhere else, both picked at random over all nine images: 1 when
            the cluster's cell has more, 0.5 for a tie (neither has any), 0 when the other has more. The draw shown is the
            first whose sum is what all the pairs come to (the exact AUROC, 0.93 and 0.54).
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, numpy as np, tifffile
from scipy.ndimage import find_objects
from scipy.stats import rankdata
from skimage.measure import approximate_polygon, find_contours

src, out, logo = (Path(a) for a in sys.argv[1:4]); out.mkdir(parents=True, exist_ok=True)
NAME, X0, Y0, SIDE = "Healthy_B", 8400, 260, 2000
SWATCH = ["#5C41E7", "#669BB5", "#117733", "#999933", "#E77331", "#CC6677", "#AC2E6D", "#AA4499", "#BF8A55", "#D9242A", "#41A393"]
a = ad.read_h5ad(src / "Colon" / "scimap_analysis" / "Colon.h5ad", backed="r"); o = a.obs
clus = o["leiden_r0p6"].astype(str).astype(int).to_numpy(); layer = a.layers["log"][:] if hasattr(a.layers["log"], "shape") else a.layers["log"]
get = lambda g: np.asarray(layer[:, a.var_names.get_loc(g)].todense()).ravel()
kr, fos = get("KRT8"), get("FOS")

def pairs(v, k):
    inn, rest = np.flatnonzero(clus == k), np.flatnonzero(clus != k); r = rankdata(v)
    exact = (r[inn].sum() - len(inn) * (len(inn) + 1) / 2) / (len(inn) * len(rest)); want = round(100 * exact)
    for seed in range(5000):
        rng = np.random.default_rng(seed); x, y = v[rng.choice(inn, 100)], v[rng.choice(rest, 100)]; w = np.where(x > y, 1, np.where(x < y, 0, 0.5))
        if w.sum() == want:
            print("exact", round(float(exact), 3), "seed", seed, "wins", int((w == 1).sum()), "ties", int((w == 0.5).sum())); return w.tolist()
P = {"KRT8": pairs(kr, 8), "FOS": pairs(fos, 6)}

here = np.flatnonzero((o["imageid"] == NAME).to_numpy()); xy = o.iloc[here][["X_centroid", "Y_centroid"]].to_numpy(float)
mask = np.squeeze(tifffile.imread(src / "Images" / f"{NAME}_mask.ome.tif", level=0)); row = {}
for q in np.flatnonzero((xy[:, 0] > X0) & (xy[:, 0] < X0 + SIDE) & (xy[:, 1] > Y0) & (xy[:, 1] < Y0 + SIDE)):
    lab = int(mask[int(round(xy[q, 1])), int(round(xy[q, 0]))])
    if lab:
        row[lab] = here[q]
win = np.pad(mask[Y0:Y0 + SIDE, X0:X0 + SIDE], 1); cells = []; whole = []
for lab, box in enumerate(find_objects(win), 1):
    i = row.get(lab)
    if box is None or i is None:
        continue
    part = np.pad(win[box] == lab, 1)
    ring = approximate_polygon(max(find_contours(part.astype(float), 0.5), key=len), 1.0) + [box[0].start - 2, box[1].start - 2]
    if min(box[0].start, box[1].start) > 20 and max(box[0].stop, box[1].stop) < SIDE - 20 and part.sum() > 500:
        whole.append(len(cells))
    cells.append([np.round(ring[:, ::-1], 1).ravel().tolist(), int(clus[i]), round(float(kr[i]), 2)])
rng = np.random.default_rng(5); inn = [c for c in whole if cells[c][1] == 8]; rest = [c for c in whole if cells[c][1] != 8]
show = [[int(x), int(y)] for x, y in zip(rng.choice(inn, 4, False), rng.choice(rest, 4, False))]
D = {"side": SIDE, "cells": cells, "top": round(float(np.percentile(kr[kr > 0], 90)), 2), "colors": SWATCH, "show": show, "pairs": P}
print(len(cells), "cells; shown", [(cells[x][2], cells[y][1], cells[y][2]) for x, y in show])
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
