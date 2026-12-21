"""Scene assets for the gating + classifier video, all from the filmed data.

    python make_assets.py <work>/src <out dir> <logo.svg>

Writes <out>/data.js (window.DATA) and copies the logo:
  hist   log1p histograms (60 bins, 5.0-9.0) of Pan-CK, CD45, CD3e and CD68 on
         Sample_01 (C34) and Sample_02 (C35), with the bundle's reviewed gate for each
         where the scene draws one (gates.csv is not shipped here: the values are below)
  strip  a patch of Sample_01 cells around a gland edge: position (0-1), log Pan-CK
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
# reviewed gates for C34 / C35 (the Orion tutorial bundle's gates.csv)
GATES = {"Sample_01": {"Pan-CK": 6.11, "CD45": 6.23, "CD3e": 6.09, "CD68": 6.33},
         "Sample_02": {"Pan-CK": 5.91, "CD45": 6.28, "CD3e": 6.16, "CD68": 6.21}}
EDGES = np.linspace(5.0, 9.0, 61)
hist = {}
for s in ("Sample_01", "Sample_02"):
    d = pd.read_csv(src / s / f"{s}.csv")
    for m in ("Pan-CK", "CD45", "CD3e", "CD68"):
        v = np.log1p(d[m].to_numpy())
        h, _ = np.histogram(np.clip(v, 5.0, 8.999), EDGES)
        hist[f"{s}:{m}"] = {"h": h.tolist(), "gate": GATES[s][m]}

d = pd.read_csv(src / "Sample_01" / "Sample_01.csv")
x, y = d["X_centroid"].to_numpy(), d["Y_centroid"].to_numpy()
cx, cy, w, hgt = 1300, 765, 520, 300                  # the gland edge take 20 zooms into
m = (np.abs(x - cx) < w / 2) & (np.abs(y - cy) < hgt / 2)
strip = [[round((x[i] - cx + w / 2) / w, 4), round((y[i] - cy + hgt / 2) / hgt, 4),
          round(float(np.log1p(d["Pan-CK"].iloc[i])), 3), round(float(np.sqrt(d["Area"].iloc[i] / np.pi)), 2)]
         for i in np.where(m)[0]]
(out / "data.js").write_text("window.DATA = " + json.dumps({"hist": hist, "edges": [5.0, 9.0],
                                                           "strip": strip, "stripWH": [w, hgt]}) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, "cells", len(strip))
