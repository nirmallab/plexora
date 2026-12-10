"""Make the Single-cell analysis notebook the docs' screenshots open.

The pages under website/content/docs/(guide)/analysis/ show a notebook on the
public Orion CRC tutorial dataset (Lin et al. 2023; SCIMAP Pro's
`sm.io.fetchExampleData("orion-crc")`). This builds it in a running Plexora,
through the same routes the page uses, so a recapture is one command:

    python tools/docs/analysis_setup.py --bundle <orion-crc folder> \
        --base http://127.0.0.1:8791

`--bundle` is the folder `fetchExampleData("orion-crc", what="all")` fills:
the thirteen `orion-crc_<image>.ome.tif` images, their `_cellMask.ome.tif`
masks, and the `raw` and `gated` checkpoints. It makes the Plexora dataset
`orion-crc` (one project for each of the twelve gated images, `sm.hl.toPlexora`),
writes the gated checkpoint's gates into the projects (`sm.hl.syncToViewer`), then a notebook
"Orion CRC" with Prepare data, Clustering, UMAP, Cell types from gates
(Automatic), Cell composition, Neighborhood detection (run twice, so History
has two versions) and ROIs, every step run, with the bundle's regions.geojson
imported as ROIs and two subsets ("Immune cells" and, under it, "Immune cells
in the tumour bed"). It also makes "Cell types", whose Cell types from gates
step is left unrun for the builder shot, and "First look", never opened, for
the How would you like to work? shot. It prints the notebooks' ids; tools/docs/screenshots.mjs reads them from
PLEXORA_DOCS_NOTEBOOK, PLEXORA_DOCS_BUILDER and PLEXORA_DOCS_FRESH.

Run it against a Plexora whose data root, marker graph and vocabulary are
scratch folders and whose HOME is scratch (CONTRIBUTING_DOCS.md, Screenshots).
Notebooks write their results beside the cell table, in the bundle folder.
Needs SCIMAP Pro 0.1.38 or later importable (the plugin runs it in-process).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

DATASET = "orion-crc"
TITLE = "Orion CRC"
#: The immune cell types the first subset keeps, as Automatic names them on this panel.
IMMUNE = ["Immune", "Macrophage", "CD4 T cell", "CD8 T cell", "Treg", "T cell", "B cell"]
#: The steps after Prepare data, in order, with the settings that differ from the form's defaults.
STEPS = [
    ("cluster", {}),
    ("umap", {}),
    ("celltypes", {"engine": "strict", "route": "auto", "tissue": "colon", "disease": "colorectal cancer"}),
    ("composition", {}),
    ("neighborhoods", {}),
]


def _call(base, method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{base}/plugins/scimap/api{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=600) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as err:
        answer = json.load(err)
        raise SystemExit(f"{method} {path}: {answer.get('message') or answer}") from None


def make_projects(bundle: Path, base: str) -> str:
    """The dataset's id, made with SCIMAP Pro's own calls."""
    import anndata as ad
    import scimappro as sm

    # The twelve images the tutorial gated; C39, its flawed-QC example, has no gates.
    gates = ad.read_h5ad(bundle / f"{DATASET}_checkpoint_gated.h5ad", backed="r").uns["gates"]
    images = sorted(str(i) for i in gates.columns)
    raw = sm.io.init(str(bundle / f"{DATASET}_checkpoint_raw.h5ad"))
    raw = raw[raw.obs["imageid"].astype(str).isin(images)].copy()
    sm.hl.toPlexora(raw, image={i: str(bundle / f"{DATASET}_{i}.ome.tif") for i in images},
                    mask={i: str(bundle / f"{DATASET}_{i}_cellMask.ome.tif") for i in images},
                    dataset=DATASET, peer=base, launch=False, verbose=False,
                    outputDir=str(bundle / f"{DATASET}_docs.h5ad"))
    written = sm.hl.syncToViewer(raw, what="gates", gates=gates, peer=base, verbose=False)
    refused = written[written["status"] != "written"] if "status" in written else written.iloc[0:0]
    if len(refused):
        print(f"{len(refused)} of {len(written)} gates not written:", refused["reason"].iloc[0], file=sys.stderr)
    regions = json.loads((bundle / "regions.geojson").read_text(encoding="utf-8"))
    for image in images:
        _import_regions(base, f"{DATASET}_{image}", regions, image)
    for entry in _call(base, "GET", "/places").get("datasets") or []:
        if entry.get("name") == DATASET:
            return entry["id"]
    raise SystemExit(f"Plexora has no dataset {DATASET!r} after toPlexora")


def _import_regions(base, project, document, image):
    """The tutorial's ROIs of one image into its project, through the ROI tool's import."""
    features = [f for f in document["features"] if f["properties"].get("image_id") == image]
    if not features:
        return
    request = urllib.request.Request(
        f"{base}/plugins/roi/api/state?datasource={urllib.parse.quote(project)}")
    with urllib.request.urlopen(request) as answer:
        state = json.load(answer)
    if state.get("regions"):
        return
    body = {"datasource": project, "base_revision": state.get("revision"),
            "document": {**document, "features": features}}
    request = urllib.request.Request(f"{base}/plugins/roi/api/import", data=json.dumps(body).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as answer:
        made = json.load(answer)
    if not made.get("success"):
        raise SystemExit(f"ROIs of {project}: {made}")


def _run(base, notebook, cell):
    """Run one step and wait for it to end, by the step's own state."""
    queued = _call(base, "POST", f"/notebooks/{notebook}/cells/{cell}/run", {})
    while True:
        time.sleep(3)
        view = _call(base, "GET", f"/notebooks/{notebook}")["view"]
        step = next(c for c in view["notebook"]["cells"] if c["id"] == cell)
        run = step.get("run") or {}
        if run.get("run_id") == queued.get("run_id") and run.get("status") in ("done", "failed", "cancelled"):
            break
    print(f"  {step['tool']}: {run['status']} ({run.get('seconds')} s)")
    if run["status"] != "done":
        raise SystemExit(f"{step['tool']} did not finish: {run.get('error')}")


def make_notebook(base: str, dataset_id: str) -> str:
    made = _call(base, "POST", "/notebooks", {"kind": "dataset", "ref": dataset_id, "title": TITLE, "data": "copy"})
    notebook = made["notebook_id"]
    _call(base, "POST", f"/notebooks/{notebook}/workflow", {"ops": [{"op": "choose_mode", "mode": "custom"}]})
    prepare = made["view"]["notebook"]["cells"][0]["id"]
    _run(base, notebook, prepare)
    answer = _call(base, "PATCH", f"/notebooks/{notebook}",
                   {"ops": [{"op": "add_cell", "tool": tool, "params": params} for tool, params in STEPS]})
    cells = dict(zip([tool for tool, _ in STEPS], answer["created"]))
    for cell in answer["created"]:
        _run(base, notebook, cell)
    # A second version of Neighborhood detection, for History: no step reads it, so nothing goes out of date.
    _call(base, "PATCH", f"/notebooks/{notebook}",
          {"ops": [{"op": "set_params", "id": cells["neighborhoods"], "params": {"radius": 50}}]})
    _run(base, notebook, cells["neighborhoods"])
    # The ROIs step labels the cells by the tutorial's ROIs.
    rois = _call(base, "PATCH", f"/notebooks/{notebook}", {"ops": [{"op": "add_cell", "tool": "regions"}]})
    _run(base, notebook, rois["created"][0])
    # Two subsets, one under the other.
    _call(base, "PATCH", f"/notebooks/{notebook}", {"ops": [{"op": "set_subsets", "nodes": [
        {"id": "s_immune", "parent": None, "name": "Immune cells", "expr": {"celltypes": {"in": IMMUNE}}},
        {"id": "s_bed", "parent": "s_immune", "name": "Immune cells in the tumour bed",
         "expr": {"ROI_name": {"in": ["Tumour bed"]}}},
    ]}]})
    return notebook


def make_builder(base: str, dataset_id: str) -> str:
    """A notebook whose Cell types from gates step has not run: its body is the Cell Type Builder,
    which `?open=celltypes` opens on arrival."""
    made = _call(base, "POST", "/notebooks", {"kind": "dataset", "ref": dataset_id, "title": "Cell types",
                                              "data": "copy"})
    notebook = made["notebook_id"]
    _call(base, "POST", f"/notebooks/{notebook}/workflow", {"ops": [{"op": "choose_mode", "mode": "custom"}]})
    _run(base, notebook, made["view"]["notebook"]["cells"][0]["id"])
    _call(base, "PATCH", f"/notebooks/{notebook}", {"ops": [{"op": "add_cell", "tool": "celltypes", "params": {
        "engine": "strict", "tissue": "colon", "disease": "colorectal cancer"}}]})
    return notebook


def make_fresh(base: str, dataset_id: str) -> str:
    """A notebook nobody has opened: the page asks Guided or Custom."""
    made = _call(base, "POST", "/notebooks", {"kind": "dataset", "ref": dataset_id, "title": "First look",
                                              "data": "copy"})
    return made["notebook_id"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--base", default="http://127.0.0.1:8791")
    parser.add_argument("--dataset", help="an existing Plexora dataset id; skips making the projects")
    args = parser.parse_args(argv)
    dataset_id = args.dataset or make_projects(args.bundle, args.base)
    notebook = make_notebook(args.base, dataset_id)
    builder = make_builder(args.base, dataset_id)
    fresh = make_fresh(args.base, dataset_id)
    print(json.dumps({"dataset": dataset_id, "notebook": notebook, "builder": builder, "fresh": fresh}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
