"""Scene assets for "Several images per patient", from the filmed data.

    python make_assets.py <demo dir> <out dir> <shares.csv (check/shares.py)> <logo.svg>

  one_*.png, two_*.png   the two images of one patient (CRC_34, CRC_34b): nuclei in blue, CD8 in red, on black, one scale for both
  data.js     window.DATA = {patients: [{id, dmmr, cd8: [% of cells, one per image]}]}
"""
import re, shutil, sys
import json
from pathlib import Path
import imageio.v3 as iio, numpy as np, pandas as pd, tifffile

src, out, shares, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
COL = {"nuclei": [0.30, 0.46, 0.95], "cd8": [1.0, 0.22, 0.26]}
P = {}
for part, name in (("one", "CRC_34"), ("two", "CRC_34b")):
    image = next(p for p in src.rglob(f"{name}.ome.tif")); names = re.findall(r'<Channel[^>]*Name="([^"]+)"', tifffile.TiffFile(image).ome_metadata)
    for k, channel in (("nuclei", names[0]), ("cd8", "CD8a")):
        P[part, k] = tifffile.imread(image, key=names.index(channel)).astype(float)
for k, col in COL.items():
    both = np.concatenate([P[part, k].ravel() for part in ("one", "two")]); lo, hi = np.percentile(both, 45 if k == "nuclei" else 70), np.percentile(both, 99.6)
    for part in ("one", "two"):
        iio.imwrite(out / f"{part}_{k}.png", (np.clip((P[part, k] - lo) / (hi - lo), 0, 1)[..., None] ** 0.8 * np.array(col) * 255).astype("uint8"))
print({k: v.shape for k, v in P.items()})
d = pd.read_csv(shares, index_col=0).sort_index()
rows = [{"id": str(p), "dmmr": bool((g.MMR == "dMMR").all()), "cd8": [round(100 * v, 2) for v in g["CD8 T cell"]]} for p, g in d.groupby("patient", sort=True)]
(out / "data.js").write_text("window.DATA = " + json.dumps({"patients": rows}, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
print(len(rows), "patients,", sum(len(r["cd8"]) for r in rows), "images")
