"""A small cohort with known answers, for tests and for looking at the page.

Twelve patients in two arms, one image each. In "responder" images B cells sit
with CD4 T cells; in "non-responder" images they are scattered, and there are
more macrophages. So neighborhood, distance and composition steps have
something true to find, and something true not to find (Treg cells are placed
at random in both arms).
"""

from __future__ import annotations

from pathlib import Path

MARKERS = ("CD3", "CD4", "CD8", "FOXP3", "CD20", "CD68", "PanCK", "SMA")
TYPES = {"CD4 T cell": ("CD3", "CD4"), "CD8 T cell": ("CD3", "CD8"), "Treg": ("CD3", "CD4", "FOXP3"),
         "B cell": ("CD20",), "Macrophage": ("CD68",), "Tumor": ("PanCK",), "Stroma": ("SMA",)}


def write(path, patients=12, cells=500, seed=7, each=1) -> Path:
    """An .h5ad with `phenotype`, `patient`, `arm`, positions in µm and marker values. `patients`: how many images;
    `each`: images a patient, one after the other, so with 2 every patient has an image in each arm."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(seed)
    names = list(TYPES)
    obs, values = [], []
    for p in range(patients):
        responder = p % 2 == 0
        share = np.array([.16, .12, .05, .12, .08 if responder else .2, .3, .17])
        kinds = rng.choice(names, size=cells, p=share / share.sum())
        xy = rng.uniform(0, 1000, size=(cells, 2))
        helpers = np.flatnonzero(kinds == "CD4 T cell")
        if responder and len(helpers):
            for i in np.flatnonzero(kinds == "B cell"):
                if rng.random() < .8:
                    xy[i] = xy[rng.choice(helpers)] + rng.normal(0, 8, size=2)
        level = rng.lognormal(3.0, .35, size=(cells, len(MARKERS)))
        for i, kind in enumerate(kinds):
            for marker in TYPES[kind]:
                level[i, MARKERS.index(marker)] *= rng.lognormal(2.3, .25)
        values.append(level)
        obs.append(pd.DataFrame({"CellID": range(1, cells + 1), "X_centroid": xy[:, 0], "Y_centroid": xy[:, 1],
                                 "Area": rng.normal(90, 12, cells), "imageid": f"image_{p + 1:02d}",
                                 "patient": f"P{p // each + 1:02d}", "arm": "responder" if responder else "non-responder",
                                 "phenotype": kinds}))
    table = pd.concat(obs, ignore_index=True)
    table.index = [f"{i}_{c}" for i, c in zip(table["imageid"], table["CellID"])]
    for column in ("imageid", "patient", "arm", "phenotype"):
        table[column] = table[column].astype("category")
    data = ad.AnnData(np.vstack(values).astype("float32"), obs=table, var=pd.DataFrame(index=list(MARKERS)))
    data.raw = data.copy()
    path = Path(path)
    data.write_h5ad(path)
    return path


def notebook(root, name="demo", **kw) -> str:
    """A prepared notebook on the cohort, in the Plexora data root in use. Its id."""
    from plexora import api
    from plexora.plugins.scimap.server import notebooks, runner

    table = write(Path(root) / ("cohort.h5ad" if name == "demo" else f"{name}.h5ad"), **kw)
    api.create_table_project(str(table), name=name, split_by="imageid")
    dataset = next(d["id"] for d in api.list_datasets() if len(d.get("projects") or ()) == (kw.get("patients") or 12))
    made = notebooks.create("dataset", dataset, "Cohort", workflow_mode="custom")["id"]
    prepare = next(c for c in notebooks.view(made)["notebook"]["cells"] if c["tool"] == "prepare")
    job = runner.wait(notebooks.run_cell(made, prepare["id"])["job_id"], 300)
    if job["status"] != "done":
        raise RuntimeError(f"Prepare failed: {job}")
    return made


def step(notebook_id, tool, params=None, **op) -> tuple:
    """Add a step and run it: `(cell id, job)`."""
    from plexora.plugins.scimap.server import notebooks, runner

    before = {c["id"] for c in notebooks.view(notebook_id)["notebook"]["cells"]}
    notebooks.apply_ops(notebook_id, [{"op": "add_cell", "tool": tool, "params": params or {}, **op}])
    cell = next(c["id"] for c in notebooks.view(notebook_id)["notebook"]["cells"] if c["id"] not in before)
    return cell, runner.wait(notebooks.run_cell(notebook_id, cell)["job_id"], 300)
