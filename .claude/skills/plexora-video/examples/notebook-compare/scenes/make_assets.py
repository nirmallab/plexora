"""Scene assets for "Compare groups", from the filmed data.

    python make_assets.py <demo dir> <out dir> <a state's data (.h5ad)> <logo.svg>

  t_<image>.png  every image's cells as dots, coloured by type, on black (a tile of the opening)
  data.js        window.DATA = {kinds, images: [{id, p, n}], patients: [{id, mmr, group, til, side, share: {type: %}}]}
"""
import json, shutil, sys
from pathlib import Path
import h5py, numpy as np, pandas as pd
from anndata.io import read_elem
from PIL import Image
src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
f = h5py.File(data, "r")
obs = lambda c: np.asarray(read_elem(f["obs"][c]))
o = pd.DataFrame({"img": obs("imageid").astype(str), "k": obs("celltypes").astype(str), "x": obs("X_centroid").astype(float), "y": obs("Y_centroid").astype(float)})
sheet = pd.read_csv(src / "patients.csv", keep_default_na=False).set_index("image")
COL = {"Epithelial": "#5B8FD6", "CD4 T cell": "#F28E2B", "CD8 T cell": "#ff4d55", "Treg": "#D9A400", "Macrophage": "#2FA36B", "Endothelial": "#1FA8C9", "B cell": "#E377C2", "T cell": "#E9A675", "Smooth muscle cell": "#A97B3F"}
N = 420
for name, g in o.groupby("img"):
    size = max(g.x.max(), g.y.max()) + 5; im = np.zeros((N, N, 3), np.uint8)
    for first in (True, False):
        for kind, h in g.groupby("k"):
            if (kind == "CD8 T cell") == first: continue
            c = [int(COL.get(kind, "#5a616c")[i:i + 2], 16) for i in (1, 3, 5)]; r = 2 if kind != "CD8 T cell" else 3
            X, Y = (h.x / size * N).astype(int).to_numpy(), (h.y / size * N).astype(int).to_numpy()
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if dx * dx + dy * dy <= r * r + 0.5: im[np.clip(Y + dy, 0, N - 1), np.clip(X + dx, 0, N - 1)] = c
    Image.fromarray(im).save(out / f"t_{name}.png")
images = [{"id": n, "p": sheet.patient[n], "n": int((o.img == n).sum())} for n in sorted(o.img.unique())]
share = (pd.crosstab(o.img, o.k, normalize="index") * 100).groupby(sheet.patient).mean()
patients = [{"id": p, **{a: sheet[sheet.patient == p].iloc[0][b] for a, b in (("mmr", "MMR"), ("group", "Group"), ("til", "TIL"), ("side", "Side"))}, "share": share.loc[p].round(2).to_dict()} for p in sorted(sheet.patient.unique())]
(out / "data.js").write_text("window.DATA = " + json.dumps({"kinds": sorted(o.k.unique()), "cells": len(o), "images": images, "patients": patients}, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg"); print(len(o), "cells,", len(images), "images,", len(patients), "patients")
