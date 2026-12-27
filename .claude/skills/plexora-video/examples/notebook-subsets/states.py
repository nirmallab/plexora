"""The notebook as each take finds it, built through the app's own API from state A (the Compare groups video's).

    python states.py <work dir> <state> [<state> ...]      in order; build.sh calls it for the states that are missing

  S1  A + Cell composition on every cell that passed quality
  S2  S1 + T cells, made and in use
  S3  S2 + PD-1 positive under it, made and in use
  S4  S3 + In the tumor under that (tumor.json, the shape take 40-map draws), made and in use
  S5  S4 + T cells in use, Cell composition run on them
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

W, X = Path(sys.argv[1]), Path(__file__).resolve().parent
NB = json.load(open(W / "ids.json"))["crc"]
URL = f"http://127.0.0.1:{os.environ.get('PV_PORT', '8808')}/plugins/scimap/api/notebooks/{NB}"
BEFORE = {"S1": "A", "S2": "S1", "S3": "S2", "S4": "S3", "S5": "S4"}


def call(path="", body=None, method=None):
    r = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"},
                               method=method or ("GET" if body is None else "POST"))
    out = json.load(urllib.request.urlopen(r, timeout=300))
    if out.get("success") is False:
        sys.exit(f"states: {path} {json.dumps(out)[:400]}")
    return out


def ops(*o):
    return call("", {"ops": list(o)}, "PATCH")


def cells():
    return call()["view"]["notebook"]["cells"]


def settled(cell):
    for _ in range(400):
        c = next(c for c in cells() if c["id"] == cell)
        if c["state"] not in ("queued", "running") and not c.get("job_id"):
            if c["state"] != "done":
                sys.exit(f"states: {c['tool']} {c['state']}")
            return
        time.sleep(1)
    sys.exit("states: still running")


def nodes():
    keep = ("id", "parent", "name", "expr", "markers")
    return [{k: n[k] for k in keep if n.get(k) is not None or k == "parent"} for n in call()["view"]["subsets"]["nodes"]]


def subset(id, parent, name, expr):
    ops({"op": "set_subsets", "nodes": nodes() + [{"id": id, "parent": parent, "name": name, "expr": expr}]})
    use(id)


def use(id):
    r = call("/subsets/use", {"node": id})
    if r.get("cell"):
        settled(r["cell"])


def step(tool):
    c = ops({"op": "add_cell", "tool": tool, "params": {}})["created"][0]
    call(f"/cells/{c}/run", {})
    settled(c)


def build(state):
    quality = next(n["id"] for n in nodes() if n["name"] == "Passed quality")
    if state == "S1":
        step("composition")
    elif state == "S2":
        subset("s_tcells", quality, "T cells", {"obs": "celltypes", "in": ["CD8 T cell", "CD4 T cell", "Treg", "T cell"]})
    elif state == "S3":
        subset("s_pd1", "s_tcells", "PD-1 positive", {"marker": "PD-1", "layer": "gated", "min": 0.5})
    elif state == "S4":
        subset("s_tumor", "s_pd1", "In the tumor", json.load(open(X / "tumor.json")))
    elif state == "S5":
        use("s_tcells")
        step("composition")
    ops(*[{"op": "set_collapsed", "id": c["id"], "collapsed": c["tool"] != "composition"} for c in cells()])


for s in sys.argv[2:]:
    subprocess.run(["bash", str(X / "snap.sh"), "load", str(W), BEFORE[s]], check=True, stdout=subprocess.DEVNULL)
    build(s)
    subprocess.run(["bash", str(X / "snap.sh"), "save", str(W), s], check=True, stdout=subprocess.DEVNULL)
    print("state", s, [c["tool"] for c in cells()], [n["name"] for n in nodes()])
