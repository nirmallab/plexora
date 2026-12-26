"""Scene assets for "Hotspots", from the filmed data.

    python make_assets.py <out dir> <state H1's data (.h5ad)> <logo.svg>

  data.js   window.DATA = {pair: [{name, xy, t, hot}], focal, radii: [{r, hot}], slide: {xy, a, b, runs, seen, mean}}:
            two tumors with as many CD8 T cells each, spread out in one and gathered in the other; the circle round one cell; the
            same tumor's hot cells at three radii (sp.spatialHotspots run again); and two maps of hotspots, one slid over
            the other: how much they share at each shift, for the picture (the app's own chance is SCIMAP Pro's)
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, numpy as np, scimappro as sm
from scipy.spatial import cKDTree

out, data, logo = (Path(a) for a in sys.argv[1:4]); out.mkdir(parents=True, exist_ok=True)
SPREAD, GATHERED, SLIDE, KIND, OTHER, LABEL, RADII = "CRC_39", "CRC_18", "CRC_26", "CD8 T cell", "Macrophage", "hotspots", (30, 100, 200)
sm.settings.verbose = False
obs = ad.read_h5ad(data, backed="r").obs
def cells(name):
    s = obs[obs.imageid.astype(str) == name]; xy = s[["X_centroid", "Y_centroid"]].to_numpy(float); lo, side = xy.min(0), float(np.ptp(xy, axis=0).max())
    return s, xy, (xy - lo) / side, side
bits = lambda v: "".join("1" if x else "0" for x in v)
flat = lambda xy: np.round(xy, 4).ravel().tolist()
pair = []
for name in (SPREAD, GATHERED):
    s, _, xy, side = cells(name)
    pair.append({"name": name, "xy": flat(xy), "t": bits(s.celltypes.astype(str) == KIND), "hot": bits(s[f"{LABEL}_{KIND}"].astype(str) == "hot"), "side": side})
    print(name, "T cells", pair[-1]["t"].count("1"), "hot", pair[-1]["hot"].count("1"), "of", len(s))
s, raw, xy, side = cells(GATHERED); t = (s.celltypes.astype(str) == KIND).to_numpy(); hot = (s[f"{LABEL}_{KIND}"].astype(str) == "hot").to_numpy()
z = s[f"{LABEL}_{KIND}_z"].to_numpy(float); inside = ((xy > 0.14) & (xy < 0.86)).all(1); me = int(np.where(inside, z, -9).argmax())
near = np.hypot(*(raw - raw[me]).T) <= 100; print("circle", near.sum(), "cells,", (near & t).sum(), "T cells, image", t.mean())
focal = {"x": float(xy[me, 0]), "y": float(xy[me, 1]), "r": 100 / side, "n": int(near.sum()), "t": int((near & t).sum()), "all": float(t.mean())}
one = ad.AnnData(np.zeros((len(s), 1), "float32"), obs=s[["imageid", "celltypes", "X_centroid", "Y_centroid"]].astype({"imageid": str, "celltypes": str})); radii = []
for r in RADII:
    sm.sp.spatialHotspots(one, "celltypes", [KIND], radius=r, label="r"); h = one.obs[f"r_{KIND}"].astype(str) == "hot"; radii.append({"r": r, "hot": bits(h), "n": int(h.sum())}); print("radius", r, int(h.sum()))
# one map of hotspots slid over the other, as far as a third of the picture each way
s, raw, xy, side = cells(SLIDE); a, b = ((s[f"{LABEL}_{k}"].astype(str) == "hot").to_numpy() for k in (KIND, OTHER)); tree = cKDTree(xy); runs = []
def share(shift):
    gap, at = tree.query(xy - shift); on = gap < 12 / side; return float((a & on & b[at]).sum() / max(on.sum(), 1)), float(on.mean())
rng = np.random.default_rng(4)
while len(runs) < 60:
    v = rng.uniform(-0.55, 0.55, 2); got, kept = share(v)
    if np.hypot(*v) * side >= 200 and kept >= 0.3: runs.append([round(float(v[0]), 3), round(float(v[1]), 3), round(got, 4)])
seen = share(np.zeros(2))[0]; print("shared", seen, "slid, mean", np.mean([r[2] for r in runs]), "at least as much", sum(r[2] >= seen for r in runs), "of", len(runs))
slide = {"name": SLIDE, "xy": flat(xy), "a": bits(a), "b": bits(b), "runs": runs, "seen": seen, "mean": float(np.mean([r[2] for r in runs]))}
(out / "data.js").write_text("window.DATA = " + json.dumps({"pair": pair, "focal": focal, "radii": radii, "slide": slide}, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
