"""Scene assets for the notebook tour, all from the filmed data.

    python make_assets.py <demo dir>/CRC <out dir> <logo.svg>

Writes into <out>:
  tissue_N.jpg  Sample_0N (Orion CRC crops C06, C27, C37) at 600 px: Hoechst in dim blue
  data.js       window.DATA = {types: [{name, color}], images: [[[u, v, k], ...] x3]}: every
                cell's position (0-1) and a rough class from its own markers (the highest of
                Pan-CK, CD45, SMA, CD31 after a per-image z-score; cells with none above 0.5
                are left out). Background picture only: the video's cell types come from the
                notebook's own steps.
  logo.svg      copied
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile
from PIL import Image

TYPES = [("Epithelial", "Pan-CK", "#e8a33d"), ("Immune", "CD45", "#5aa9e6"),
         ("Stromal", "SMA", "#c46bd6"), ("Endothelial", "CD31", "#4fc08d")]

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
images = []
for i in (1, 2, 3):
    s = src / f"Sample_0{i}"
    with tifffile.TiffFile(s / f"Sample_0{i}.ome.tif") as tf:
        dna = tf.series[0].pages[0].asarray().astype(np.float32)
    size = dna.shape[-1]
    lo, hi = np.percentile(dna, [5, 99.5])
    v = np.clip((dna - lo) / (hi - lo), 0, 1) * 0.8
    rgb = np.stack([v * 0x3A / 255, v * 0x55 / 255, v * 0x96 / 255], -1)
    Image.fromarray((rgb * 255).astype(np.uint8)).resize((600, 600), Image.LANCZOS).save(out / f"tissue_{i}.jpg", quality=90)
    d = pd.read_csv(s / f"Sample_0{i}.csv")
    z = np.stack([np.log1p(d[m].to_numpy(float)) for _, m, _ in TYPES], 1)
    z = (z - z.mean(0)) / z.std(0)
    k = z.argmax(1)
    keep = z.max(1) > 0.5
    images.append([[round(x / size, 4), round(y / size, 4), int(c)]
                   for x, y, c, ok in zip(d.X_centroid, d.Y_centroid, k, keep) if ok])
data = {"types": [{"name": n, "color": c} for n, _, c in TYPES], "images": images}
(out / "data.js").write_text("window.DATA = " + json.dumps(data, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, [len(c) for c in images])
