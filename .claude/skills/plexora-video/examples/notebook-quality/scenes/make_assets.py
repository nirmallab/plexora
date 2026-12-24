"""Scene assets for "Check quality", from the filmed data.

    python make_assets.py <demo dir> <out dir> <logo.svg>

Crops of Sample_5's image (full-resolution pixels; the spots were checked by eye and against the step's own
flags) and two numbers sets worked out from the cell tables:
  data.js     window.DATA = {radius: {share: [[r, share], ...], cells: [[x, y, nearest], ...], box}, ...}
              share(r) = the cells of all five samples with no neighbor within r px (what Isolated counts)
  *.png       the pictures named in CROPS
  logo.svg    copied
"""
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile
import zarr
from PIL import Image
from scipy.spatial import cKDTree

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
tables = {i: pd.read_csv(src / "Skin" / f"Sample_{i}.csv") for i in range(1, 6)}
T = tables[5]
NAMES = list(T.columns[1:T.columns.get_loc("X_centroid")])
Z = zarr.open(tifffile.imread(src / "Images" / "Sample_5.ome.tif", aszarr=True), mode="r")["0"]
MZ = zarr.open(tifffile.imread(src / "Images" / "Sample_5_mask.ome.tif", aszarr=True), mode="r")
MASK = MZ if hasattr(MZ, "shape") else MZ["0"]
BLUE, RED, GREEN, GOLD, WHITE = (70, 120, 235), (255, 55, 55), (46, 232, 107), (255, 190, 70), (235, 238, 242)


def read(ch, x, y, w, h):
    return np.asarray(Z[NAMES.index(ch), y - h:y + h, x - w:x + w]).astype(np.float32)


def window(ch, how):
    """how: (lo, hi) raw, "tissue" (the marker's own spread over the tissue's cells) or "own" (this picture's)."""
    if isinstance(how, tuple):
        return how
    q = T[ch].quantile([0.2, 0.985]).to_numpy()
    return float(q[0]), float(q[1] * 1.4)


def picture(name, x, y, half, layers, outline=0.0, only=None, size=600, aspect=1.0, gamma=0.8):
    """layers: [(channel, colour, window)], added together; outline: opacity of the cells' outlines."""
    w, h = int(half * aspect), int(half)
    with ThreadPoolExecutor(4) as ex:
        planes = list(ex.map(lambda l: read(l[0], x, y, w, h), layers))
    rgb = np.zeros((2 * h, 2 * w, 3), np.float32)
    for (ch, colour, how), a in zip(layers, planes):
        lo, hi = (np.percentile(a, 8), np.percentile(a, 99.7)) if how == "own" else window(ch, how)
        rgb += (np.clip((a - lo) / max(1, hi - lo), 0, 1) ** gamma)[..., None] * np.array(colour, np.float32)
    big = Image.fromarray(np.clip(rgb, 0, 255).astype("uint8")).resize((int(size * aspect), size), Image.LANCZOS)
    if outline:
        m = np.asarray(MASK[y - h:y + h, x - w:x + w])
        m = np.asarray(Image.fromarray(m.astype("int32"), "I").resize(big.size, Image.NEAREST))
        if only is not None:
            m = np.where(m == only, m, 0)
        edge = np.zeros(m.shape, bool)
        for dy, dx in ((0, 1), (1, 0), (1, 1), (0, 2), (2, 0)):
            edge[dy:, dx:] |= m[dy:, dx:] != m[: m.shape[0] - dy, : m.shape[1] - dx]
        a = np.asarray(big).astype(np.float32)
        a[edge] = a[edge] * (1 - outline) + np.array(WHITE) * outline
        big = Image.fromarray(a.astype("uint8"))
    big.save(out / f"{name}.png")


N = lambda how=(700, 6500): ("Nucleus", BLUE, how)
CROPS = [
    # the opening: a good field, an outline round nothing, a fold, tissue there in cycle 1 and gone in cycle 2
    ("good", 43900, 27100, 110, [N((700, 5200))], {"outline": 0.75}),
    ("empty", 40875, 32478, 110, [N((700, 5200))], {"outline": 0.9}),
    ("foldin", 7820, 51720, 230, [N(), ("AF3", GOLD, "own")], {}),
    ("cyc1", 44550, 46650, 420, [("Nucleus", BLUE, (700, 7000))], {"size": 900}),
    ("cyc2", 44550, 46650, 420, [("Nucleus2", BLUE, (500, 5500))], {"size": 900}),
    # the two edges: nucleus and CD3e
    ("edge_bright", 43300, 45000, 620, [N((900, 9000)), ("CD3e", RED, "tissue")], {"size": 800}),
    ("edge_clean", 44250, 27200, 620, [N((900, 9000)), ("CD3e", RED, "tissue")], {"size": 800}),
    # an artifact and a gland, in the empty background channel
    ("lift", 43700, 46900, 420, [N((1500, 14000)), ("AF1", GOLD, (1500, 16000))], {"size": 800}),
    ("gland", 6850, 33760, 260, [N((900, 7000)), ("AF1", GOLD, (300, 6500))], {"size": 800}),
    # the radius scene's field
    ("field", 39270, 17160, 330, [N((500, 6500))], {"size": 860, "aspect": 1.2}),
]
for name, x, y, half, layers, kw in CROPS:
    picture(name, x, y, half, layers, **kw)
PANEL = ["CD45", "CD3e", "Ecad", "CD138", "SOX10", "AF1"]
for ch in PANEL:
    picture(f"t_{ch}", 10584, 18424, 130, [(ch, WHITE, "tissue")], size=420)
    picture(f"f_{ch}", 7820, 51700, 230, [(ch, WHITE, "own")], size=420, gamma=0.7)

near = []
for t in tables.values():
    xy = t[["X_centroid", "Y_centroid"]].to_numpy()
    near.append(cKDTree(xy).query(xy, k=2)[0][:, 1])
allnear = np.concatenate(near)
share = [[r, round(float((allnear > r).mean()), 5)] for r in range(20, 82, 2)]
fx, fy, fh, asp = 39270, 17160, 330, 1.2
m = (abs(T.X_centroid - fx) < fh * asp) & (abs(T.Y_centroid - fy) < fh)
cells = [[round((x - fx + fh * asp) / (2 * fh * asp), 4), round((y - fy + fh) / (2 * fh), 4), round(float(d), 1)]
         for x, y, d in zip(T.X_centroid[m], T.Y_centroid[m], near[4][m.to_numpy()])]
data = {"radius": {"share": share, "cells": cells, "px": 2 * fh * asp, "n": int(len(allnear)), "gap": round(float(np.median(allnear)), 1)},
        "panel": PANEL}
(out / "data.js").write_text("window.DATA = " + json.dumps(data, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
d = np.array([c[2] for c in cells])
print("assets ->", out, len(cells), "cells in the field; no neighbor at 30:", (d > 30).mean().round(3), "at 48:", (d > 48).mean().round(3),
      "| all cells at 30:", (allnear > 30).mean().round(4), "at 48:", (allnear > 48).mean().round(4))
