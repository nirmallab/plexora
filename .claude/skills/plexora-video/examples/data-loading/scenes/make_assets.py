"""Scene 1 assets from the real single sample: image composite, its mask and
real rows of its cell table, all for the same field. Writes into <out>/.

    python make_assets.py <Sample_01 folder> <out dir> <plexora logo.svg>
"""
import json, shutil, sys
from pathlib import Path
import numpy as np, pandas as pd, tifffile
from PIL import Image
from skimage.segmentation import find_boundaries

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
Y, X, S = 1050, 900, 600                     # field in full-res px (exemplar-001)
img = tifffile.imread(next(src.glob("*[!k].ome.tif")))[:, Y:Y + S, X:X + S].astype(np.float32)
mask = tifffile.imread(next(src.glob("*_mask.ome.tif")))[Y:Y + S, X:X + S]
names = [l.split(",")[2] for l in (src / "markers.csv").read_text().splitlines()[1:]]
ix = {n: i for i, n in enumerate(names)}

def norm(a, lo=50, hi=99.6):
    l, h = np.percentile(a, [lo, hi]); return np.clip((a - l) / (h - l + 1e-9), 0, 1)
# house colours: nucleus blue, marker red, reference green, context cyan
mix = [("DNA_6", (0.30, 0.45, 0.95), 1.0), ("ECAD", (0.18, 0.91, 0.42), 0.9),
       ("CD45", (1.0, 0.17, 0.17), 1.0), ("SMA", (0.13, 0.83, 0.93), 0.8)]
rgb = np.zeros((S, S, 3), np.float32)
for n, c, w in mix:
    layer = norm(img[ix[n]])[..., None] * np.array(c) * w
    rgb += layer
    # one layer per channel, for the scene that builds the image channel by
    # channel (stacked with mix-blend-mode: screen)
    Image.fromarray(((1 - np.exp(-1.6 * layer)) * 255).astype(np.uint8)).save(out / f"ch_{n.lower()}.png")
rgb = 1 - np.exp(-1.6 * rgb)                 # soft knee: no hard clipping to white
Image.fromarray((rgb * 255).astype(np.uint8)).save(out / "image.png")

rng = np.random.default_rng(7)
pal = rng.uniform(0.25, 1.0, (int(mask.max()) + 1, 3)); pal[0] = 0
lab = pal[mask]
lab[find_boundaries(mask, mode="inner")] *= 0.35
Image.fromarray((lab * 255).astype(np.uint8)).save(out / "mask.png")
# outlines alone (white on transparent) to lay over the image in the scene
b = find_boundaries(mask, mode="inner")
o = np.zeros((S, S, 4), np.uint8); o[b] = (255, 255, 255, 230)
Image.fromarray(o).save(out / "outlines.png")

t = pd.read_csv(src / f"{src.name}.csv")
inside = t[(t.X_centroid.between(X, X + S)) & (t.Y_centroid.between(Y, Y + S))].head(9)
cols = ["CellID", "X_centroid", "Y_centroid", "CD45", "ECAD", "SMA"]
rows = [[int(r.CellID), round(r.X_centroid), round(r.Y_centroid),
         round(r.CD45), round(r.ECAD), round(r.SMA)] for r in inside.itertuples()]
# the background of the motion-graphics scenes: real cell positions of the
# whole sample (a fixed sample of them), each tagged with its brightest marker
# of the three shown, scaled to 0..1 on the long side
f = t.sample(n=min(2600, len(t)), random_state=7)
mk = f[["ECAD", "CD45", "SMA"]].to_numpy(float)
mk = mk / np.percentile(mk, 95, axis=0)
cls = np.where(mk.max(1) > 0.55, mk.argmax(1) + 1, 0)       # 0 = nucleus only
xy = f[["X_centroid", "Y_centroid"]].to_numpy(float)
xy = (xy - xy.min(0)) / (xy.max(0) - xy.min(0)).max()
field = [[round(a, 4), round(b, 4), int(c)] for (a, b), c in zip(xy, cls)]
tab = {"cols": cols, "rows": rows, "n_cells": int(len(t)), "n_cols": int(t.shape[1]),
       "markers": len(names), "field": [X, Y, S], "cells": field}
# a script, not JSON: the scenes page is opened from file://, where fetch() is refused
(out / "table.js").write_text("window.TABLE = " + json.dumps(tab) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, "cells", len(t), "rows shown", len(rows))
