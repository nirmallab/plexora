"""Scene assets for the Figure Builder video, all from the filmed data.

    python make_assets.py <work>/src <out dir> <logo.svg>

Writes into <out>:
  tissue.jpg  Sample_01 (Orion CRC crop C34) at 1400 px, the three channels the
              app takes show (Hoechst dim blue, Pan-CK green, CD8a red), at
              their windows, added as the viewer adds them
  data.js     window.DATA = {size, types: [{name, color, n}], cells: [[u, v, k]]}:
              every cell's position (0-1) and the index of its phenotype, in the
              order Cell Explorer lists them, coloured as it colours them by default
              (CellExplorerColors.CATEGORICAL, by position in the legend)
  logo.svg    copied
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile
from PIL import Image

# plexora/plugins/cell_explorer/static/cellExplorerColors.js, CATEGORICAL
PALETTE = ["#4477aa", "#ee6677", "#228833", "#ccbb44", "#66ccee", "#aa3377",
           "#ee7733", "#0077bb", "#009988", "#cc3311", "#33bbee", "#ee3377"]

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
s = src / "Sample_01"

img = tifffile.imread(s / "Sample_01.ome.tif")            # (19, 2065, 2065)
size = img.shape[-1]
# (channel, colour, raw window): ui.js's HOECHST, PANCK, CD8
LOOK = [(0, (0x3A, 0x55, 0x96), (2000, 14000)), (17, (0x2E, 0xE8, 0x6B), (600, 7000)),
        (8, (0xFF, 0x2B, 0x2B), (450, 3600))]
rgb = np.zeros(img.shape[1:] + (3,), np.float32)
for k, colour, (lo, hi) in LOOK:
    v = np.clip((img[k].astype(np.float32) - lo) / (hi - lo), 0, 1)
    rgb += v[..., None] * (np.array(colour, np.float32) / 255)
rgb = np.clip(rgb, 0, 1)
Image.fromarray((rgb * 255).astype(np.uint8)).resize((1400, 1400), Image.LANCZOS).save(out / "tissue.jpg", quality=92)

d = pd.read_csv(s / "Sample_01.csv")
names = sorted(d["phenotype"].astype(str).unique())        # the legend's order
index = {n: i for i, n in enumerate(names)}
counts = d["phenotype"].astype(str).value_counts()
data = {
    "size": size,
    "types": [{"name": n, "color": PALETTE[i % len(PALETTE)], "n": int(counts[n])} for i, n in enumerate(names)],
    "cells": [[round(x / size, 4), round(y / size, 4), index[str(p)]]
              for x, y, p in zip(d.X_centroid, d.Y_centroid, d.phenotype)],
}
(out / "data.js").write_text("window.DATA = " + json.dumps(data) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, [(t["name"], t["n"]) for t in data["types"]])
