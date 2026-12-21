"""Assets of the viewer tour's scenes, from the real image the tour follows.

    python make_assets.py <Sample_01 folder> <out dir> <plexora logo.svg>

Writes <out>/table.js (a script: the scenes page is opened from file://, where
fetch() is refused) with the background's cells -- a fixed sample of Sample_01's
real cell positions, scaled to 0..1, each tagged nucleus only (0), Pan-CK (1,
tumour, green) or CD45 (2, immune, red) by its brighter marker -- and copies the logo.
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
t = pd.read_csv(src / f"{src.name}.csv")
f = t.sample(n=min(3200, len(t)), random_state=7)
mk = np.log1p(f[["Pan-CK", "CD45"]].to_numpy(float))
mk = (mk - np.percentile(mk, 50, axis=0)) / (np.percentile(mk, 97, axis=0) - np.percentile(mk, 50, axis=0))
cls = np.where(mk.max(1) > 0.45, mk.argmax(1) + 1, 0)
xy = f[["X_centroid", "Y_centroid"]].to_numpy(float)
xy = (xy - xy.min(0)) / (xy.max(0) - xy.min(0)).max()
cells = [[round(a, 4), round(b, 4), int(c)] for (a, b), c in zip(xy, cls)]
(out / "table.js").write_text("window.TABLE = " + json.dumps({"cells": cells}) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, "cells", len(cells), "tumour", int((cls == 1).sum()), "immune", int((cls == 2).sum()))
