"""Scene assets for "Batch correction", from the filmed notebook's own states.

    python make_assets.py <work dir> <out dir> <logo.svg> <scimappro folder>      (after states.sh B, T, Z and K)

  data.js   window.DATA =
            map:     [[x, y, sample, type]] of 26,000 cells picked at random, the UMAP of state B (marker values)
            samples: their names; colors: one each
            halves:  {name: the mixing of the left and the right half of that sample, against shuffled halves}
                     (20,000 cells of it, the notebook's own components, the median of two draws)
            half:    [[x, y, 0 left | 1 right]] of one of them
            strength:[{at, mixing, own}] before, and at 0, 2 and 10: the step's own numbers (IgA plasma cells' own kind)
            flip:    {before, after: [[patient, group, mean IGHG1 of the IgG plasma cells]]}, ComBat's layer of state K
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, numpy as np

work, out, logo = (Path(a) for a in sys.argv[1:4]); sys.path.insert(0, sys.argv[4]); out.mkdir(parents=True, exist_ok=True)
import scimappro  # noqa: F401
import scimappro.pp.batchMetrics
from sklearn.neighbors import NearestNeighbors
M = sys.modules["scimappro.pp.batchMetrics"]
snap = lambda n: ad.read_h5ad(work / "snaps" / n / "analysis" / "Colon.h5ad", backed="r")
B = snap("B"); o = B.obs; im = o["imageid"].astype(str).to_numpy(dtype=object); kind = o["cell_type"].astype(str).to_numpy(dtype=object)
names, types = sorted(set(im)), sorted(set(kind)); rng = np.random.default_rng(0)
U = np.asarray(B.obsm["umap_n15_md0p1_s0"]); lo, hi = np.percentile(U, 0.05, 0), np.percentile(U, 99.95, 0); u = (U - lo) / (hi - lo).max()
pick = rng.permutation(B.n_obs)[:26000]
D = {"samples": names, "types": types, "aspect": float((hi - lo)[0] / (hi - lo).max()), "colors": ["#5C41E7", "#669BB5", "#41A393", "#117733", "#999933", "#E77331", "#CC6677", "#AC2E6D", "#AA4499"],
     "map": [[round(float(u[i, 0]), 4), round(float((hi - lo)[1] / (hi - lo).max() - u[i, 1]), 4), names.index(im[i]), types.index(kind[i])] for i in pick]}

# each sample cut in two at its middle: one person, one run, so there is no batch effect between the halves
R, X, code = np.asarray(B.obsm["X_pca"]), o["X_centroid"].to_numpy(float), np.array([types.index(k) for k in kind])
def halves(name, seed):
    g = np.random.default_rng(seed); r = np.flatnonzero(im == name); r = g.choice(r, min(len(r), 20000), replace=False); b = (X[r] > np.median(X[r])).astype(int)
    d, n = NearestNeighbors(n_neighbors=15, n_jobs=4).fit(R[r]).kneighbors(R[r]); d, n = d[:, 1:], n[:, 1:]; sh = b.copy()
    for q in np.unique(code[r]):
        k = np.flatnonzero(code[r] == q); sh[k] = g.permutation(b[k])
    w = M._fitKernels(d, np.log(30.0)); return (M._lisi(n, d, b, 30.0, w).mean() - 1) / (M._lisi(n, d, sh, 30.0, w).mean() - 1)
D["halves"] = {n: round(100 * float(np.median([halves(n, s) for s in (0, 1)])), 1) for n in names}
r = np.flatnonzero(im == "Healthy_B"); r = rng.choice(r, 16000, replace=False); x, y = X[r], o["Y_centroid"].to_numpy(float)[r]; side = max(np.ptp(x), np.ptp(y)); m = np.median(x)
D["half"] = [[round(float((a - x.min()) / side), 4), round(float((b - y.min()) / side), 4), int(a > m)] for a, b in zip(x, y)]; D["halfSize"] = [float(np.ptp(x) / side), float(np.ptp(y) / side)]

# the step's own numbers at each strength
def row(a, key):
    g = a.uns[f"{key}_groups"]; g = g[g["kind"].astype(str) == "label"].set_index("name"); return {"mixing": round(100 * float(a.uns[key].loc["batchMixing", "value"])), "own": round(100 * float(g.loc["IgA plasma cell", "ownLabel"])), "all": round(100 * float(a.uns[key].loc["ownLabel", "value"]))}
def last(a, tail, by="harmony"): return sorted(k for k in a.uns if k.startswith(f"integrate_{by}") and k.endswith(tail))[-1]
D["strength"] = [{"at": "Before", **row(B, last(B, "_before"))}] + [{"at": at, **row(a, last(a, "_after"))} for at, a in (("0", snap("Z")), ("2", B), ("10", snap("T")))]
K = snap("K"); D["combat"] = row(K, last(K, "_after", "combat")); print("combat", D["combat"])

# never compare on corrected values: IGHG1, the gene of IgG, in the IgG plasma cells
j, q = K.var_names.get_loc("IGHG1"), np.flatnonzero(kind == "IgG plasma cell"); D["flip"] = {}
for tag, layer in (("before", "log"), ("after", next(k for k in K.layers if k and "combat" in k and "scaled" not in k))):
    L = K.layers[layer]; v = np.concatenate([np.asarray(c.todense() if hasattr(c, "todense") else c).ravel() for c in (L[i:i + 20000, j:j + 1] for i in range(0, K.n_obs, 20000))])
    D["flip"][tag] = [[n, n.split("_")[0], round(float(v[q][im[q] == n].mean()), 3)] for n in names]
    g = np.array([n.split("_")[0] == "Healthy" for n in im[q]]); print(tag, layer, "cells: healthy", round(float(v[q][g].mean()), 2), "IBD", round(float(v[q][~g].mean()), 2), D["flip"][tag])
print({k: D[k] for k in ("halves", "strength")})
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
