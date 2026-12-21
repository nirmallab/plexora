"""Scene assets for the ROI video, all from the filmed data.

    python make_assets.py <work>/src <out dir> <logo.svg>

Writes into <out>:
  tissue.jpg  Sample_01 (Orion CRC crop C34) at 900 px: Pan-CK red over Hoechst blue,
              the windows the app takes use
  data.js     window.DATA = {size, regions: [{name, color, pts (0-1)}], cells: [[x, y, k]]}:
              the two regions of Sample_01_QuPath.geojson (QuPath's own export) plus one
              gland traced from the cell table, and every cell's position (0-1) with the
              index of the region it falls in (-1: none)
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
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
s = src / "Sample_01"

img = tifffile.imread(s / "Sample_01.ome.tif")            # (19, 2065, 2065)
size = img.shape[-1]


def win(a, lo, hi):
    return np.clip((a.astype(np.float32) - lo) / (hi - lo), 0, 1)


dna, ck = win(img[0], 2000, 14000), win(img[17], 300, 4500)
rgb = np.stack([np.maximum(ck, dna * 0x3A / 255), dna * 0x55 / 255, dna * 0x96 / 255], -1)
Image.fromarray((rgb * 255).astype(np.uint8)).resize((900, 900), Image.LANCZOS).save(out / "tissue.jpg", quality=92)

d = pd.read_csv(s / "Sample_01.csv")
gj = json.loads((s / "Sample_01_QuPath.geojson").read_text())
regions = []
for f in gj["features"]:
    c = f["properties"]["classification"]["color"]
    regions.append({"name": f["properties"]["name"], "color": "#%02x%02x%02x" % tuple(c),
                    "poly": Polygon(f["geometry"]["coordinates"][0])})
# one gland: the Pan-CK-positive cells around (1760, 890), the field the magic-select take films
p = d[np.log1p(d["Pan-CK"]) > 6.6]
blob = unary_union([Point(x, y).buffer(16) for x, y in zip(p.X_centroid, p.Y_centroid)])
gland = min(getattr(blob, "geoms", [blob]), key=lambda g: g.centroid.distance(Point(1760, 890)))
regions.append({"name": "Gland", "color": "#e9c25a", "poly": Polygon(gland.exterior).simplify(4)})

cells = []
for x, y in zip(d.X_centroid, d.Y_centroid):
    k = next((i for i, r in enumerate(regions) if r["poly"].contains(Point(x, y))), -1)
    cells.append([round(x / size, 4), round(y / size, 4), k])
data = {"size": size, "cells": cells,
        "regions": [{"name": r["name"], "color": r["color"],
                     "n": sum(1 for c in cells if c[2] == i),
                     "pts": [[round(x / size, 4), round(y / size, 4)] for x, y in r["poly"].exterior.coords]}
                    for i, r in enumerate(regions)]}
(out / "data.js").write_text("window.DATA = " + json.dumps(data) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, [(r["name"], r["n"]) for r in data["regions"]])
