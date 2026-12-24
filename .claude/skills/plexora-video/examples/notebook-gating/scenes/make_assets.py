"""Scene assets for "Cell types by gating", from the filmed data and the knowledge base.

    python make_assets.py <demo dir, or - for the knowledge base alone> <out dir> <logo.svg> <gates.json>

  data.js     window.DATA = {hist: a marker's values and gate, cell: the opening's cell, spill: the cells of the
              conflict scene, kb: the knowledge base as a picture -- every marker, family and state with a place on
              the page (a spring layout, seeded), its links, its counts, the papers and settings shown}
  *.png       crops of CRC_04's and CRC_30's images (full-resolution pixels; the spots were checked by eye)
  logo.svg    copied

The knowledge base is the biocognia_markers package's graph.json, read as it ships: nothing about it is typed here.
"""
import html
import itertools
import json
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import tifffile
import zarr
from biocognia_markers import shipped
from PIL import Image
from skimage.measure import find_contours

src, out, logo, gatefile = (Path(a) for a in sys.argv[1:5])
out.mkdir(parents=True, exist_ok=True)
GATES = json.loads(gatefile.read_text())
CH = ["Hoechst", "AF1", "CD31", "CD45", "CD68", "Argo550", "CD4", "FOXP3", "CD8a", "CD45RO", "CD20", "PD-L1", "CD3e", "CD163",
      "E-cadherin", "PD-1", "Ki67", "Pan-CK", "SMA"]


def use(name):
    """The image, mask and table the crops come from."""
    global T, Z, MASK, IMG
    IMG = name
    T = pd.read_csv(src / "CRC" / f"{name}.csv")
    z = zarr.open(tifffile.imread(src / "Images" / f"{name}.ome.tif", aszarr=True), mode="r")
    m = zarr.open(tifffile.imread(src / "Images" / f"{name}_mask.ome.tif", aszarr=True), mode="r")
    Z, MASK = (q if hasattr(q, "shape") else q["0"] for q in (z, m))


BLUE, RED, GREEN, WHITE = (70, 120, 235), (255, 55, 55), (46, 232, 107), (235, 238, 242)

# ---- crops -------------------------------------------------------------------------------------------------


def window(ch, how):
    if isinstance(how, tuple):
        return how
    if ch == "CD20":                       # hardly any here: its own quantiles would draw the noise
        return 260.0, 1100.0
    a = np.asarray(Z[CH.index(ch)][::6, ::6]).astype(float)
    return float(np.quantile(a, 0.4)), float(np.quantile(a, 0.996))


def picture(name, x, y, half, layers, size=600, aspect=1.0, gamma=0.8):
    w, h = int(half * aspect), int(half)
    with ThreadPoolExecutor(4) as ex:
        planes = list(ex.map(lambda l: np.asarray(Z[CH.index(l[0]), y - h:y + h, x - w:x + w]).astype(np.float32), layers))
    rgb = np.zeros((2 * h, 2 * w, 3), np.float32)
    for (ch, colour, how), a in zip(layers, planes):
        lo, hi = window(ch, how)
        rgb += (np.clip((a - lo) / max(1, hi - lo), 0, 1) ** gamma)[..., None] * np.array(colour, np.float32)
    Image.fromarray(np.clip(rgb, 0, 255).astype("uint8")).resize((int(size * aspect), size), Image.LANCZOS).save(out / f"{name}.png")


def outline(x, y, half, at):
    """The outline of the cell at `at`, in fractions of the crop centred on x, y."""
    m = np.asarray(MASK[y - half:y + half, x - half:x + half])
    lab = m[at[1] - y + half, at[0] - x + half]
    c = max(find_contours(np.pad((m == lab).astype(float), 1), 0.5), key=len) - 1
    return [[round(float(q[1]) / (2 * half), 4), round(float(q[0]) / (2 * half), 4)] for q in c[::2]]


def crops():
    """Every picture the scenes show, and what goes with them."""
    use("CRC_04")
    CELL = (511, 297, 62)                      # a CD4 T cell: over the gates of CD45, CD3 and CD4 and under the rest
    N = ("Hoechst", BLUE, (1500, 12000))
    picture("cell", *CELL, [N, ("CD3e", RED, "tissue")], size=900)
    SHOW = [["CD45", "CD45"], ["CD3e", "CD3"], ["CD4", "CD4"], ["CD8a", "CD8"], ["CD20", "CD20"], ["Pan-CK", "Keratin"]]
    for ch, _ in SHOW:
        picture(f"m_{ch}", *CELL, [(ch, WHITE, "tissue")], size=420)
    row = T.loc[((T.X_centroid - CELL[0]) ** 2 + (T.Y_centroid - CELL[1]) ** 2).idxmin()]
    cell = {"outline": outline(*CELL, (round(row.X_centroid), round(row.Y_centroid))),
            "show": [[ch, name, bool(np.log1p(row[ch]) > GATES[IMG][ch])] for ch, name in SHOW]}
    picture("tissue", 1032, 1032, 575, [("Hoechst", BLUE, (1500, 12000)), ("CD3e", RED, "tissue"), ("Pan-CK", GREEN, "tissue")], size=1080, aspect=1.7778)
    v = np.log1p(T["CD4"].to_numpy())
    n, edges = np.histogram(v, bins=90, range=(5.3, 6.9))
    hist = {"n": n.tolist(), "lo": 5.3, "hi": 6.9, "gate": GATES[IMG]["CD4"], "marker": "CD4"}

    # the conflict scene: a T cell over the keratin gate, and the tumor cell beside it
    use("CRC_30")
    x, y, half, tcell, tumor = json.loads((Path(__file__).parent / "spill.json").read_text())
    picture("sp_both", x, y, half, [("Hoechst", BLUE, (1500, 12000)), ("Pan-CK", GREEN, "tissue"), ("CD3e", RED, "tissue")], size=1000)
    picture("sp_ck", x, y, half, [("Hoechst", BLUE, (1500, 12000)), ("Pan-CK", GREEN, "tissue")], size=1000)
    spill = {"t": outline(x, y, half, tcell), "tum": outline(x, y, half, tumor)}
    row = T.loc[((T.X_centroid - tcell[0]) ** 2 + (T.Y_centroid - tcell[1]) ** 2).idxmin()]
    print("the T cell over its gates:", {m: bool(np.log1p(row[m]) > g) for m, g in GATES[IMG].items()})
    return {"hist": hist, "cell": cell, "spill": spill}


pics = crops() if str(src) != "-" else {}       # "-": the knowledge base alone (video 5 reads it)

# ---- the knowledge base ------------------------------------------------------------------------------------
g = shipped()                                             # as it ships: no local additions
by = lambda rows: dict(rows) if isinstance(rows, dict) else {r["id"]: r for r in rows}
markers, families, states, evidence, contexts = (by(g[k]) for k in ("markers", "families", "states", "evidence", "contexts"))
plain = lambda t: re.sub(r"</?(?:sup|sub|i|b|em)>", "", html.unescape(html.unescape(str(t)))).rstrip(".")
fam = lambda r: r.split(":", 1)[1] if r.startswith("family:") else None
G = nx.Graph()
G.add_nodes_from(families); G.add_nodes_from(markers)
for k, f in families.items():
    if f.get("parent") in families:
        G.add_edge(k, f["parent"], w=3.0, kind=0)
    for m in f.get("anchors") or []:
        if m in markers:
            G.add_edge(k, m, w=2.0, kind=1)
for e in g["edges"]:
    ends = [[fam(q) or q for q in (e[s] if isinstance(e[s], list) else [e[s]])] for s in ("from", "to")]
    for a, b in itertools.product(*ends):
        if a in G and b in G and a != b and not G.has_edge(a, b):
            G.add_edge(a, b, w=0.6, kind=2)
main = max(nx.connected_components(G), key=len)
pos = nx.spring_layout(G.subgraph(main), weight="w", seed=7, iterations=220, k=0.055)
P = np.array(list(pos.values()))
c, r = np.median(P, 0), np.percentile(np.linalg.norm(P - np.median(P, 0), axis=1), 96)
pos = {k: (p - c) / r for k, p in pos.items()}
for k, p in pos.items():                                  # nothing flung far out: the rim is soft
    d = np.linalg.norm(p)
    if d > 1:
        pos[k] = p / d * (1 + 0.12 * np.tanh(d - 1))
pos = {k: p * max(np.linalg.norm(p), 0.02) ** -0.32 for k, p in pos.items()}      # the crowded middle opened up
rng = np.random.default_rng(3)
for k in G:                                               # what no link reaches yet stands round the rim
    if k not in pos:
        a = rng.uniform(0, 2 * np.pi); pos[k] = np.array([np.cos(a), np.sin(a)]) * rng.uniform(1.06, 1.3)
ids = list(families) + list(markers); at = {k: i for i, k in enumerate(ids)}
st = []
for k, s in states.items():
    of = [f for f in s.get("of") or [] if f in at]
    base = pos[of[0]] if of else pos["immune"]
    a = rng.uniform(0, 2 * np.pi)
    st.append([round(float(q), 4) for q in base + np.array([np.cos(a), np.sin(a)]) * rng.uniform(0.02, 0.055)])


def papers(record, keys):
    seen = {}
    for key in keys:
        for ref in (record.get("support") or {}).get(key, []):
            e = evidence.get(ref) or {}
            if str(e.get("ref", "")).startswith(("PMID", "PMCID")) and e.get("title"):
                seen.setdefault(e["ref"], [plain(e["title"]), e.get("year"), e["ref"].replace(":", " ")])
    return list(seen.values())


panel = {"CD45": "m:cd45", "CD3": "m:cd3", "CD4": "m:cd4"}
sys.path.insert(0, str(Path(__file__).parent))
import scimappro as sm  # noqa: E402

channels = [n for n in CH if n not in ("Hoechst", "AF1", "Argo550")]
d = sm.hl.markerGraph.definitions(channels, tissue="colorectal adenocarcinoma", modality="protein")
TREE = ["immune", "t_cell", "cd4_t", "treg", "cd8_t", "b_cell", "macrophage", "epithelial", "endothelial", "smooth_muscle"]
tree = [t for t in TREE if t in families]
print("not found:", set(TREE) - set(tree))
refs = {str(e["ref"]) for e in evidence.values() if str(e.get("ref", "")).startswith("PMID")}
setting = lambda k: [[s["name"], [markers[m]["canonical"] for m in s["markers"] if m in markers][:3]] for s in contexts[k]["structures"]]


def root(k):
    seen = []
    while families[k].get("parent") in families and k not in seen:
        seen.append(k); k = families[k]["parent"]
    return k


kin = [root(k) for k in families]
size = Counter(kin)
print("lineages", size.most_common(14))
kb = {
    "kin": [k if size[k] > 1 else "" for k in kin], "parent": [at.get(f.get("parent"), -1) for f in families.values()],
    "xy": [[round(float(q), 4) for q in pos[k]] for k in ids], "nf": len(families),
    "fam": [f["name"] for f in families.values()], "mk": [markers[m]["canonical"] for m in markers],
    "links": [[at[a], at[b], e["kind"]] for a, b, e in G.edges(data=True)], "states": st,
    "counts": {"markers": len(markers), "families": len(families), "states": len(states), "links": len(g["edges"]),
               "evidence": len(evidence), "papers": len(refs)},
    "id": {k: at[k] for k in ["immune", "t_cell", "cd4_t", "treg", "mast_cell", *tree, "m:cd45", "m:cd3", "m:cd4", "m:foxp3", "m:sox10", "m:cd20"]},
    "tree": [at[t] for t in tree], "panel": sorted({at[m] for m in (d["panel"]["markers"]) if m in at}),
    "mast": [[markers[m]["canonical"], at[m]] for m in families["mast_cell"]["anchors"] if m in markers],
    "papers": {"treg": papers(families["treg"], ["anchor:m:foxp3"]), "b": papers(families["b_cell"], ["anchor:m:cd20"]),
               "epi": papers(families["epithelial"], ["anchor:" + a for a in families["epithelial"]["anchors"]])},
    "npanel": len(channels),
    "skin": setting("skin"), "node": setting("lymph node"), "melanoma": setting("melanoma"),
}
(out / "data.js").write_text("window.DATA = " + json.dumps({**pics, "kb": kb}, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, kb["counts"], "kinds", Counter(e["kind"] for *_, e in G.edges(data=True)), "panel", len(kb["panel"]), "mast", kb["mast"])
print(json.dumps(kb["papers"], indent=0)[:1500]); print(kb["skin"], kb["node"], kb["melanoma"], sep="\n")
