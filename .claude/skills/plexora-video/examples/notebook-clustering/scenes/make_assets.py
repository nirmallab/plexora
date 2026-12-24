"""Scene assets for "Cell types by clustering", from the filmed data and the knowledge base.

    python make_assets.py <demo dir> <out dir> <state N's data (.h5ad)> <logo.svg> [<video 4's gated data (.h5ad)>]

  data.js     window.DATA = {cells: a sample of the cells (place in the tissue, place on the UMAP, cluster, name, the
              name gating gave), groups, clusters, cluster: cluster 33's own evidence, spill, agree, kb}
  sp_*.png    a crop of Sample_5: a regulatory T cell beside a CD8 T cell, whose CD8 reaches over it
  logo.svg    copied

The cells are state N's (states.sh): the UMAP, the clusters and the names on screen are the notebook's. `kb` is
video 4's picture of the knowledge base (../../notebook-gating/scenes/make_assets.py), made here again. The gated
names are those of video 4's last state; without them the comparison keeps the numbers in agree.json.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import tifffile
import zarr
from anndata.io import read_elem
from PIL import Image
from skimage.measure import find_contours

src, out, data, logo = (Path(a) for a in sys.argv[1:5])
gated = Path(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[5] else None
here = Path(__file__).parent
out.mkdir(parents=True, exist_ok=True)

# ---- the knowledge base, as video 4 draws it ----------------------------------------------------------------
four = here / "../../notebook-gating"
if not (out / "kb" / "data.js").exists():
    subprocess.run([sys.executable, str(four / "scenes" / "make_assets.py"), "-", str(out / "kb"), str(logo), str(four / "gates.json")],
                   check=True, stdout=subprocess.DEVNULL)
kb = json.loads((out / "kb" / "data.js").read_text().split("=", 1)[1].rstrip(";\n"))["kb"]

# ---- the cells -----------------------------------------------------------------------------------------------
f = h5py.File(data, "r")
obs = lambda c: read_elem(f["obs"][c])
name = lambda c: np.asarray(obs(c)).astype(str)
clusters = next(k for k in f["obs"] if k.startswith("leiden_r1p3_") and not k.endswith("_named"))
umap = np.asarray(read_elem(f["obsm"][next(k for k in f["obsm"] if k.startswith("umap"))]))
img, x, y = name("imageid"), np.asarray(obs("X_centroid"), float), np.asarray(obs("Y_centroid"), float)
code, named = name(clusters).astype(int), name(clusters + "_named")
groups = sorted(set(named))
rng = np.random.default_rng(5)
pick = np.sort(rng.choice(len(x), 42000, replace=False))


def unit(p, lo=0.2, hi=99.8):
    """Two columns into 0-1, one scale for both, centred."""
    a, b = np.percentile(p, lo, 0), np.percentile(p, hi, 0)
    s = (b - a).max()
    return (p - (a + b) / 2) / s


tissue = np.zeros((len(x), 2))
order = ["Sample_5", "Sample_4", "Sample_2", "Sample_1", "Sample_3"]
place = {}
for s in order:                                          # each sample in its own tile, all at one scale
    m = img == s
    p = np.c_[x[m], y[m]]
    lo, hi = np.percentile(p, 0.2, 0), np.percentile(p, 99.8, 0)
    place[s] = (hi - lo).tolist()
    tissue[m] = np.clip(p - lo, 0, hi - lo)
print("sizes", place)
u = unit(umap)
gate = None
if gated:
    g = h5py.File(gated, "r")
    ids = lambda h: [f"{a}|{b:.2f}|{c:.2f}" for a, b, c in zip(np.asarray(read_elem(h["obs"]["imageid"])).astype(str), read_elem(h["obs"]["X_centroid"]), read_elem(h["obs"]["Y_centroid"]))]
    by = pd.Series(np.asarray(read_elem(g["obs"]["celltypes"])).astype(str), index=ids(g))
    gate = by.reindex(ids(f)).to_numpy()
    types = sorted(set(named) - {"Unknown", "Immune"})
    both = np.isin(named, types) & np.isin(gate, types)
    agree = {"cells": int(both.sum()), "same": float((named[both] == gate[both]).mean())}
    (here / "agree.json").write_text(json.dumps(agree) + "\n")
agree = json.loads((here / "agree.json").read_text())
gi = lambda v: groups.index(v) if v in groups else -1
cells = {"s": [order.index(v) for v in img[pick]], "t": np.round(tissue[pick]).astype(int).ravel().tolist(),
         "u": np.round(u[pick] * 10000).astype(int).ravel().tolist(), "c": code[pick].tolist(), "n": [gi(v) for v in named[pick]]}
if gate is not None:
    cells["g"] = [gi(v) for v in gate[pick]]
at = {}
for c in sorted(set(code)):                              # a cluster's label stands where it is densest
    p = u[code == c]
    h, ex, ey = np.histogram2d(p[:, 0], p[:, 1], bins=60, range=[[-0.6, 0.6]] * 2)
    i, j = np.unravel_index(h.argmax(), h.shape)
    near = p[(np.abs(p[:, 0] - ex[i]) < 0.05) & (np.abs(p[:, 1] - ey[j]) < 0.05)]
    at[int(c)] = [*np.round(near.mean(0), 4).tolist(), int((code == c).sum())]

# ---- cluster 33: what its cells carry, as tl.nameClusters kept it ------------------------------------------------
rec = read_elem(f["uns"][clusters + "_names"])["clusters"]
rec = json.loads(rec) if isinstance(rec, (str, bytes)) else rec
one = next(r for r in (rec.values() if isinstance(rec, dict) else rec) if str(r["cluster"]) == "33")
m = read_elem(f["uns"][clusters + "_names_markers"])
share = m[m["cluster"].astype(str) == "33"].set_index("marker")["share"].astype(float).to_dict()
cluster = {"id": 33, "n": int(one["nCells"]), "name": one["name"], "share": {k: round(share[k], 3) for k in ("CD3e", "CD4", "FOXP3", "CD8a")},
           "candidates": [[c["name"], round(float(c["confidence"]), 2)] for c in one["candidates"]][:3], "other": round(float(one["other"]), 2)}
print(cluster, agree)

# ---- CD8 on a regulatory T cell, from the CD8 T cell beside it ------------------------------------------------------
T = pd.read_csv(src / "Skin" / "Sample_5.csv")
NAMES = list(T.columns[1:T.columns.get_loc("X_centroid")])
Z = zarr.open(tifffile.imread(src / "Images" / "Sample_5.ome.tif", aszarr=True), mode="r")["0"]
MZ = zarr.open(tifffile.imread(src / "Images" / "Sample_5_mask.ome.tif", aszarr=True), mode="r")
MASK = MZ if hasattr(MZ, "shape") else MZ["0"]
BLUE, RED, GREEN = (70, 120, 235), (255, 55, 55), (46, 232, 107)


def picture(file, cx, cy, half, layers, size=1000, gamma=0.8):
    rgb = np.zeros((2 * half, 2 * half, 3), np.float32)
    for ch, colour, (lo, hi) in layers:
        a = np.asarray(Z[NAMES.index(ch), cy - half:cy + half, cx - half:cx + half]).astype(np.float32)
        rgb += (np.clip((a - lo) / max(1, hi - lo), 0, 1) ** gamma)[..., None] * np.array(colour, np.float32)
    Image.fromarray(np.clip(rgb, 0, 255).astype("uint8")).resize((size, size), Image.LANCZOS).save(out / f"{file}.png")


def outline(cx, cy, half, p):
    w = np.asarray(MASK[cy - half:cy + half, cx - half:cx + half])
    lab = w[int(round(p[1])) - cy + half, int(round(p[0])) - cx + half]
    if not lab:
        return None
    c = max(find_contours(np.pad((w == lab).astype(float), 1), 0.5), key=len) - 1
    return [[round(float(q[1]) / (2 * half), 4), round(float(q[0]) / (2 * half), 4)] for q in c[::2]]


spot = json.loads((here / "spill.json").read_text()) if (here / "spill.json").exists() else None
spill = None
if spot:
    cx, cy, half, tcell, mac = spot
    W = {"n": ("Nucleus", BLUE, (900, 14000)), "t": ("FOXP3", RED, (500, 7600)), "m": ("CD8a", GREEN, (600, 8000))}
    picture("sp_t", cx, cy, half, [W["n"], W["t"]])
    picture("sp_m", cx, cy, half, [W["n"], W["t"], W["m"]])
    spill = {"t": outline(cx, cy, half, tcell), "m": outline(cx, cy, half, mac)}

(out / "data.js").write_text("window.DATA = " + json.dumps({"cells": cells, "order": order, "size": place, "groups": groups, "at": at, "cluster": cluster,
                             "spill": spill, "agree": agree, "kb": kb}, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, (out / "data.js").stat().st_size // 1024, "KB")
