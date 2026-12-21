"""Scene assets for the Cell Explorer video, all from the filmed data.

    python make_assets.py <work>/src <out dir> <logo.svg>

Writes into <out>:
  tissue.jpg  Sample_01 (Orion CRC crop C34) at 900 px: Hoechst in dim blue, the
              nucleus window the app takes use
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
dna = np.clip((img[0].astype(np.float32) - 2000) / 12000, 0, 1) * 0.8
rgb = np.stack([dna * 0x3A / 255, dna * 0x55 / 255, dna * 0x96 / 255], -1)
Image.fromarray((rgb * 255).astype(np.uint8)).resize((900, 900), Image.LANCZOS).save(out / "tissue.jpg", quality=92)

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
