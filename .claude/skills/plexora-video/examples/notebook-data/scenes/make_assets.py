"""Scene assets for "Load your data into the notebook", from the filmed data.

    python make_assets.py <demo dir> <out dir> <logo.svg>

Writes into <out>:
  data.js   window.DATA = {types: [{name, color}], images: [[[u, v, k], ...] x3], header: [...]}: every
            cell of the three CRC tables (CRC/Sample_0N.csv, Orion crops C06, C27, C37) at its position
            (0-1) and a rough class from its own markers (the highest of Pan-CK, CD45, SMA, CD31 after a
            per-image z-score; cells with none above 0.5 are left out), and the tables' header. A
            background picture only: no cell type in the video comes from here.
  logo.svg  copied
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

TYPES = [("Epithelial", "Pan-CK", "#e8a33d"), ("Immune", "CD45", "#5aa9e6"),
         ("Stromal", "SMA", "#c46bd6"), ("Endothelial", "CD31", "#4fc08d")]

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
images, header = [], []
for i in (1, 2, 3):
    d = pd.read_csv(src / "CRC" / f"Sample_0{i}.csv")
    header = list(d.columns)
    size = max(d.X_centroid.max(), d.Y_centroid.max())
    z = np.stack([np.log1p(d[m].to_numpy(float)) for _, m, _ in TYPES], 1)
    z = (z - z.mean(0)) / z.std(0)
    k = z.argmax(1)
    keep = z.max(1) > 0.5
    images.append([[round(x / size, 4), round(y / size, 4), int(c)]
                   for x, y, c, ok in zip(d.X_centroid, d.Y_centroid, k, keep) if ok])
data = {"types": [{"name": n, "color": c} for n, _, c in TYPES], "images": images, "header": header}
(out / "data.js").write_text("window.DATA = " + json.dumps(data, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, [len(c) for c in images])
