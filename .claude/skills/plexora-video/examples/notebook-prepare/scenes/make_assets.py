"""Scene assets for "From counts to a map", from the filmed data.

    python make_assets.py <demo dir> <out dir> <logo.svg> <colors.json>     (after states.sh, in state U: the map and
                                                            the components are the notebook's own; ~6 minutes)

  data.js   window.DATA = {
    colors: [color of each cell type], types: [name],
    kind: [type of each dot], far: [1 for the far island], maps: {name: [x, y, ...]}: 60,000 cells picked at random and
        where six runs of tl.umap put them, on the notebook's own components: the filmed one (seed 0, 15 neighbors,
        minimum distance 0.1), 5 and 100 neighbors, a minimum distance of 0 and of 0.5, seed 2. 0 to 1000, y down
    table: {genes, rows, wide}: seven cells picked at random and their counts of seven genes, and of sixty more
    pair: {genes, a, b, total: [a, b]}: two plasma cells of one patient, one read twice as deep
    pattern: {genes, cells: [[type, [log values]]]}: cells of three types and the genes that go together in each
    web: {at: [x, y in the tissue], map: [x, y on the map], kind, near: [[15 cells]], one}: a window of Healthy_B, and
        each cell's 15 nearest neighbors among them in the notebook's components
  }
"""
import json, shutil, sys
from pathlib import Path
import anndata as ad, numpy as np, scimappro as sm

src, out, logo, col = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
a = ad.read_h5ad(src / "Colon" / "scimap_analysis" / "Colon.h5ad"); o = a.obs
colors = json.loads(col.read_text()); colors = colors.get("cell_type", colors)
kind = o["cell_type"].astype(str).to_numpy(dtype=object); image = o["imageid"].astype(str).to_numpy(dtype=object); total = o["total_counts"].to_numpy()
types = sorted(set(kind)); code = np.array([types.index(k) for k in kind]); X = a.X.tocsr(); name = lambda g: a.var_names.get_loc(g)
P = np.asarray(a.obsm["X_pca"]); U = np.asarray(a.obsm["umap_n15_md0p1_s0"]); rng = np.random.default_rng(4)

def run(tag, k, md, seed):
    keep = out / f"{tag}.npy"
    if not keep.exists():
        b = ad.AnnData(np.zeros((len(P), 1), "float32")); b.obs["imageid"] = o["imageid"].values; b.obsm["X_pca"] = P.copy()
        sm.pp.neighbors(b, nNeighbors=k, randomState=0, verbose=False)
        sm.tl.umap(b, layer=None, log=False, nNeighbors=k, minDist=md, randomState=seed, label="u", useGraph=True, verbose=False, progress=False)
        np.save(keep, b.obsm["u"])
    return np.load(keep)

runs = {"s0": U, "n5": run("n5", 5, 0.1, 0), "n100": run("n100", 100, 0.1, 0), "md0": run("md0", 15, 0.0, 0), "md50": run("md50", 15, 0.5, 0), "s2": run("s2", 15, 0.1, 2)}
pick = np.sort(rng.choice(len(P), 60000, False)); far = (U[:, 0] > 8.6) & (U[:, 1] < -8.6)
print("far island", int(far.sum()), "cells;", round(float((image[far] == "Colitis_B").mean()), 3), "from Colitis_B")
def flat(u):
    lo, hi = np.percentile(u, 0.02, axis=0), np.percentile(u, 99.98, axis=0); mid, half = (lo + hi) / 2, (hi - lo).max() / 2
    q = (u[pick] - mid) / half * 490 + 500; q[:, 1] = 1000 - q[:, 1]; return np.round(q).astype(int).ravel().tolist()

genes = ["KRT8", "PIGR", "IGKC", "IGHA1", "COL1A1", "CD74", "MALAT1"]; at = [name(g) for g in genes]
seven = rng.choice(np.flatnonzero(total > 150), 7, False)
table = {"genes": genes, "rows": X[seven][:, at].toarray().astype(int).tolist(), "wide": X[seven][:, np.sort(rng.choice(X.shape[1], 60, False))].toarray().astype(int).tolist()}

# two plasma cells: one patient, one with twice the counts, the likest pair by share of their twelve commonest genes
p = np.flatnonzero((kind == "Plasma cell") & (image == "Healthy_B")); few, many = p[(total[p] > 150) & (total[p] < 220)][:3000], p[(total[p] > 330) & (total[p] < 420)][:3000]
top = np.argsort(-np.asarray(X[p].sum(0)).ravel())[:9]; share = lambda i: X[i][:, top].toarray() / total[i][:, None]
A, B = share(few), share(many); best = (1e9, 0, 0)
for i in range(len(few)):
    r = total[many] / total[few[i]]; d = np.abs(B - A[i]).sum(1) + 5 * np.abs(r - 2); j = int(d.argmin()); best = min(best, (float(d[j]), i, j))
i, j = few[best[1]], many[best[2]]; top = np.argsort(-(X[i] + X[j]).toarray().ravel(), kind="stable")[:9]
pair = {"genes": [str(a.var_names[g]) for g in top], "a": X[i, top].toarray().ravel().astype(int).tolist(), "b": X[j, top].toarray().ravel().astype(int).tolist(), "total": [int(total[i]), int(total[j])]}
print(pair)

sets = {"Epithelial cell": ["KRT8", "EPCAM", "PIGR", "KRT19"], "Plasma cell": ["IGKC", "JCHAIN", "MZB1", "XBP1"], "Fibroblast": ["COL1A1", "COL3A1", "COL1A2", "DCN"]}
sets = {k: [g for g in v if g in a.var_names] for k, v in sets.items()}; pg = [g for v in sets.values() for g in v]; log = a.layers["log"].tocsr(); rows = []
for k in sets:
    for c in rng.choice(np.flatnonzero((kind == k) & (total > 250)), 9, False): rows.append([types.index(k), np.round(log[c][:, [name(g) for g in pg]].toarray().ravel(), 2).tolist()])
pattern = {"genes": pg, "sizes": [len(v) for v in sets.values()], "names": list(sets), "cells": rows}

xy = o[["X_centroid", "Y_centroid"]].to_numpy(float); w = np.flatnonzero((image == "Healthy_B") & (xy[:, 0] > 8400) & (xy[:, 0] < 10400) & (xy[:, 1] > 260) & (xy[:, 1] < 2260) & (total > 120))
w = np.sort(rng.choice(w, min(420, len(w)), False)); d = ((P[w][:, None] - P[w][None]) ** 2).sum(-1); np.fill_diagonal(d, 1e18); near = np.argsort(d, 1)[:, :15]
q = xy[w] - [8400, 260]; m = U[w]; m = (m - m.min(0)) / (m.max(0) - m.min(0)).max() * 1000; m[:, 1] = m[:, 1].max() - m[:, 1]
way = [abs(np.exp(1j * np.arctan2(*(q[n] - q[c]).T)).mean()) for c, n in enumerate(near)]     # 0: its neighbors lie all around it in the tissue
own = [(kind[w[n]] == kind[w[c]]).mean() for c, n in enumerate(near)]; fair = [y if (o_ > 0.85 and np.linalg.norm(q[n] - q[c], axis=1).mean() > 500) else 9 for c, (n, y, o_) in enumerate(zip(near, way, own))]
web = {"at": np.round(q / 2).astype(int).ravel().tolist(), "map": np.round(m).astype(int).ravel().tolist(), "kind": code[w].tolist(), "near": near.tolist(), "one": int(np.argmin(fair))}
D = {"colors": [colors.get(t, "#999999") for t in types], "types": types, "kind": code[pick].tolist(), "far": far[pick].astype(int).tolist(), "maps": {k: flat(v) for k, v in runs.items()}, "table": table, "pair": pair, "pattern": pattern, "web": web}
print(len(w), "cells in the web;", table["rows"][:2], pg)
(out / "data.js").write_text("window.DATA = " + json.dumps(D, separators=(",", ":")) + ";\n"); shutil.copy(logo, out / "logo.svg")
