"""The exported script is the stored effective calls, and it reproduces the
notebook (proposal A9a; RC-7, POWER-USER-01/02/10/11, BEGINNER-19, QA-STATE-09,
ADVQA-R4-11).

One notebook is built with the real SCIMAP Pro over the page's routes: Sample
details, Prepare, a step of every tool that runs on an imaging table without
the viewer, two hand labels (one undone) and a step reading a label. The
exported `.py` is then run in a fresh Python, and every step's output in its
`results.h5ad` is checked against the notebook's working file, tool by tool.
A `.scimap` export is imported back and opened.
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project, use_data_root

pytest.importorskip("scimappro")

API = "/plugins/scimap/api/notebooks"
MARKERS = ["CD3", "CD4", "CD8", "CD20", "CD68", "PANCK"]
BRIGHT = {0: ["CD3", "CD4"], 1: ["CD3", "CD8"], 2: ["CD20"], 3: ["CD68"]}
N = 1500


def _table(path, n=N, seed=1):
    rng = np.random.default_rng(seed)
    kinds = rng.integers(0, 4, n)
    X = rng.gamma(2.0, 30.0, (n, len(MARKERS)))
    for kind, names in BRIGHT.items():
        rows = np.flatnonzero(kinds == kind)
        for name in names:
            X[rows, MARKERS.index(name)] *= 12
    frame = pd.DataFrame(X, columns=MARKERS)
    frame.insert(0, "CellID", np.arange(1, n + 1))
    frame["X_centroid"] = rng.uniform(0, 1200, n)
    frame["Y_centroid"] = rng.uniform(0, 1200, n)
    frame.to_csv(path, index=False)


@pytest.fixture
def client(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import runner

    deadline = time.time() + 120
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)
    use_data_root(monkeypatch, tmp_path)
    table = tmp_path / "tables" / "cells.csv"
    table.parent.mkdir()
    _table(table)
    (tmp_path / "config.json").write_text(json.dumps({
        "tonsil": project("tonsil", dataset=csv_spec(str(table), markers=MARKERS),
                          image=image_spec(channels=("DNA", "CD3"), src="/tmp/tonsil.ome.tif"), confirmed=ALL_CONFIRMED).to_entry(),
    }), encoding="utf-8")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    c = plexora.app.test_client()
    c.table = table
    return c


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


def _cells(client, nb):
    return {c["id"]: c for c in _ok(client.get(f"{API}/{nb}"))["view"]["notebook"]["cells"]}


def _run(client, nb, cell):
    _ok(client.post(f"{API}/{nb}/cells/{cell}/run", json={}))
    deadline = time.time() + 300
    while time.time() < deadline:
        step = _cells(client, nb)[cell]
        if step["state"] not in ("queued", "running"):
            assert step["state"] == "done", (step.get("run") or {}).get("error")
            return step
        time.sleep(0.2)
    raise AssertionError("step did not finish")


def _add(client, nb, tool, params=None):
    body = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": tool, "params": params or {}}]}))
    return body["created"][0]


def _label(client, nb, column, value, rows, n, **flags):
    mask = np.zeros(n, dtype=bool)
    mask[rows] = True
    bits = base64.b64encode(np.packbits(mask, bitorder="little").tobytes()).decode()
    return _ok(client.post(f"{API}/{nb}/labels", json={"column": column, "label": value, "cells": bits, **flags}))


def _exec(script_text, folder, table):
    """Run an exported script in a fresh Python, beside a copy of the table."""
    folder.mkdir()
    (folder / "data").mkdir()
    shutil.copy(table, folder / "data" / table.name)
    path = folder / "notebook.py"
    path.write_text(script_text, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "SCIMAP_EXPORT_ROOT": str(folder),
           "MPLBACKEND": "Agg"}
    done = subprocess.run([sys.executable, str(path)], cwd=str(folder), env=env, capture_output=True, text=True,
                          timeout=900)
    assert done.returncode == 0, f"{done.stdout[-3000:]}\n{done.stderr[-6000:]}"


def _labels(frame, column):
    return ["" if pd.isna(v) else str(v) for v in frame[column].tolist()]


def test_rc_7_a9a_the_exported_script_reproduces_every_step(client, tmp_path):
    import anndata as ad

    from plexora.plugins.scimap.server import store

    nb = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))["notebook_id"]
    # POWER-USER-11: sample details travel with the script.
    _ok(client.put(f"{API}/{nb}/samples", json={"samples": {"columns": ["patient", "arm"],
                                                            "rows": {"tonsil": {"patient": "P7", "arm": "A"}}}}))
    prepare = next(iter(_cells(client, nb)))
    _run(client, nb, prepare)
    made = {}
    made["cluster"] = _add(client, nb, "cluster", {})  # leiden on the log layer (D7): dtype-sensitive
    made["kmeans"] = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    for tool in ("cluster", "kmeans"):
        _run(client, nb, made[tool])
    made["umap"] = _add(client, nb, "umap", {"seed": 0})
    made["markers"] = _add(client, nb, "markers", {"source": "kmeans_k4"})
    made["name_groups"] = _add(client, nb, "name_groups", {"source": "kmeans_k4", "names": {"0": "zero", "1": "one"}})
    made["composition"] = _add(client, nb, "composition", {"source": "kmeans_k4"})
    made["expression"] = _add(client, nb, "expression", {"source": "kmeans_k4"})
    made["distance"] = _add(client, nb, "distance", {"source": "kmeans_k4"})
    made["interaction"] = _add(client, nb, "interaction", {"source": "kmeans_k4", "permutations": 20})
    made["neighborhoods"] = _add(client, nb, "neighborhoods", {"source": "kmeans_k4", "n": 3})
    made["pca"] = _add(client, nb, "pca", {"components": 4})
    made["quality"] = _add(client, nb, "quality", {"image_qc": False})
    made["subset"] = _add(client, nb, "subset", {"where": {"kmeans_k4": ["0", "1"]}, "name": "Two groups"})
    for tool in ("umap", "markers", "name_groups", "composition", "expression", "distance", "interaction",
                 "neighborhoods", "pca", "quality", "subset"):
        _run(client, nb, made[tool])
    # Hand labels: two passes into one column, and one undone (A6 runs).
    _label(client, nb, "hand", "picked", np.arange(0, 16), N, new=True)
    _label(client, nb, "hand", "rest", np.arange(100, 140), N)
    _label(client, nb, "drawn", "oops", np.arange(5, 9), N, new=True)
    _ok(client.post(f"{API}/{nb}/labels/undo", json={}))
    made["by_hand"] = _add(client, nb, "composition", {"source": "hand"})
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_data", "id": made["by_hand"], "data_id": "main"}]}))
    _run(client, nb, made["by_hand"])

    document = store.load(nb)
    work = document["working"]
    assert work.get("dtype") == "float32"  # recorded by Prepare (POWER-USER-02)
    script = client.get(f"{API}/{nb}/export?format=py").get_data(as_text=True)
    assert str(tmp_path) not in script
    # POWER-USER-02: cast to the stored type right after reading.
    assert "adata.X = adata.X.astype('float32')" in script
    # POWER-USER-11: the sample table as the tl.addMetadata call that wrote it.
    assert "samples = pd.DataFrame([['tonsil', 'P7', 'A']], columns=['imageid', 'patient', 'arm'])" in script
    # A hand label is replayed before the first step that reads it, an undone one never.
    assert script.index("value='rest'") < script.index("yAxis='hand'")
    assert "value='oops'" not in script
    # POWER-USER-01: PCA's neighbors with the run's own arguments, its scale and pca before it.
    assert "sm.pp.neighbors(adata, nNeighbors=15, randomState=0, recompute=True)" in script
    assert "nComps" not in script.split("sm.pp.neighbors(")[1].split(")")[0]

    _exec(script, tmp_path / "run1", client.table)
    ours = ad.read_h5ad(work["path"])
    theirs = ad.read_h5ad(tmp_path / "run1" / "results.h5ad")
    assert theirs.n_obs == ours.n_obs and theirs.X.dtype == ours.X.dtype

    def label_of(tool):
        return (_cells(client, nb)[made[tool]]["run"]["effective"] or {}).get("label")

    mismatched = {}
    # Every step that writes cell labels: identical, cell for cell.
    for tool in ("cluster", "kmeans", "name_groups", "neighborhoods", "quality"):
        column = label_of(tool)
        if column not in theirs.obs or _labels(theirs.obs, column) != _labels(ours.obs, column):
            mismatched[tool] = column
    for column in ("patient", "arm"):
        if column not in theirs.obs or set(theirs.obs[column].astype(str)) != {"P7" if column == "patient" else "A"}:
            mismatched[f"sample details {column}"] = column
    expected = np.full(N, None, dtype=object)
    expected[0:16], expected[100:140] = "picked", "rest"
    if "hand" not in theirs.obs or _labels(theirs.obs, "hand") != ["" if v is None else v for v in expected]:
        mismatched["label cells"] = "hand"
    if "drawn" in theirs.obs and theirs.obs["drawn"].notna().any():
        mismatched["undone label"] = "drawn"
    # Embeddings and graphs are made with the run's arguments and seed.
    embedding = label_of("umap")
    if embedding not in theirs.obsm or theirs.obsm[embedding].shape != ours.obsm[embedding].shape:
        mismatched["umap"] = embedding
    if "X_pca" not in theirs.obsm or theirs.obsm["X_pca"].shape[1] != 4:
        mismatched["pca"] = "X_pca"
    if not np.allclose(np.abs(theirs.obsm["X_pca"]), np.abs(ours.obsm["X_pca"]), atol=1e-4):
        mismatched["pca values"] = "X_pca"
    # Tables and matrices land in uns under the step's own key.
    for tool in ("markers", "distance", "interaction"):
        key = label_of(tool)
        if key and key not in theirs.uns and not any(str(k).startswith(str(key)) for k in theirs.uns):
            mismatched[tool] = key
    subset_file = tmp_path / "run1" / "two_groups.h5ad"
    if not subset_file.is_file() or ad.read_h5ad(subset_file).n_obs != int((ours.obs["kmeans_k4"].astype(str)
                                                                            .isin(["0", "1"])).sum()):
        mismatched["subset"] = "two_groups.h5ad"
    assert not mismatched, mismatched

    # BEGINNER-19: a step out of date on the page is commented out, and listed.
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_params", "id": made["kmeans"], "params": {"seed": 3}}]}))
    _run(client, nb, made["kmeans"])
    assert _cells(client, nb)[made["name_groups"]]["state"] == "outdated"
    again = client.get(f"{API}/{nb}/export?format=py").get_data(as_text=True)
    assert "# Out of date in the notebook, so commented out below:" in again
    block = again.split("Name groups")[2]
    assert "# Out of date in the notebook:" in block and "# sm.tl.rename(" in block
    assert "\nsm.tl.rename(" not in again


def test_qa_state_09_adv_qa_r4_11_scimap_import_remaps_ids_and_shows_the_exported_results(client, tmp_path):
    from plexora.plugins.scimap.server import export, notebooks, store

    nb = _ok(client.post(API, json={"kind": "project", "ref": "tonsil"}))["notebook_id"]
    prepare = next(iter(_cells(client, nb)))
    _run(client, nb, prepare)
    cluster = _add(client, nb, "cluster", {"method": "kmeans", "k": 4})
    _run(client, nb, cluster)
    subset = _add(client, nb, "subset", {"where": {"kmeans_k4": ["0", "1"]}, "name": "Two"})
    _run(client, nb, subset)
    on_subset = _add(client, nb, "composition", {"source": "kmeans_k4"})
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_data", "id": on_subset, "data_id": f"d_{subset}"}]}))
    source = store.load(nb)
    source_subset = notebooks.data_object(source, f"d_{subset}")["path"]

    native = client.get(f"{API}/{nb}/export?format=scimap&include=results").data
    with zipfile.ZipFile(io.BytesIO(native)) as zf:
        assert str(tmp_path) not in zf.read("notebook.json").decode()  # no data or lineage paths
    made = _ok(client.post("/plugins/scimap/api/import",
                           data={"file": (io.BytesIO(native), "nb.scimap"), "kind": "project", "ref": "tonsil"},
                           content_type="multipart/form-data"))["notebook_id"]
    copy = store.load(made)
    old_ids = [c["id"] for c in source["cells"]]
    new_ids = [c["id"] for c in copy["cells"]]
    # New step ids, the old ones kept; every reference follows.
    assert not set(old_ids) & set(new_ids)
    assert [c["imported_id"] for c in copy["cells"]] == old_ids
    new_subset = new_ids[old_ids.index(subset)]
    entry = next(d for d in copy["data"] if d["id"] != "d_valid")
    assert entry["id"] == f"d_{new_subset}" and entry["path"] is None
    assert copy["cells"][old_ids.index(on_subset)].get("data_id") in (None, f"d_{new_subset}")
    text = json.dumps({**copy, "cells": [{k: v for k, v in c.items() if k != "imported_id"} for c in copy["cells"]]})
    assert subset not in text and source_subset not in text
    # The exported results open as the exported notebook's, not recomputed here.
    view = _ok(client.get(f"{API}/{made}"))["view"]
    step = next(c for c in view["notebook"]["cells"] if c["id"] == new_ids[old_ids.index(cluster)])
    assert step["state"] == "outdated" and step["stale"]["reason"] == export.IMPORTED
    body = _ok(client.get(f"{API}/{made}/cells/{step['id']}/result"))["result"]
    assert body["imported"] and len(body["groups"]) == 4
    assert step["stale"]["kind"] == "imported"  # the page says Imported and offers Run, not Keep
    figs = _ok(client.get(f"{API}/{made}/cells/{step['id']}/figures"))["figures"]
    assert figs["imported"] and figs["figures"] == []  # its plots need a run here
    kept = client.patch(f"{API}/{made}", json={"ops": [{"op": "keep", "id": step["id"]}]})
    assert kept.status_code == 400 and "exported notebook" in kept.get_json()["message"]
    history = _ok(client.get(f"{API}/{made}/cells/{step['id']}/history"))["history"]
    assert [v["version"] for v in history["versions"]] == [1]
    # The data here is asked for, as for a new notebook (owner D1).
    assert copy["data_choice"]["notebooks"] == ["Analysis"]
    _ok(client.post(f"{API}/{made}/data_choice", json={"data": "copy"}))
    # Run here, the subset is made in this notebook's own cache (never the results folder).
    for cell in (new_ids[0], step["id"], new_subset):
        _run(client, made, cell)
    rebuilt = notebooks.data_object(store.load(made), f"d_{new_subset}")["path"]
    assert rebuilt and rebuilt != source_subset and os.path.isfile(rebuilt)
    assert str(store.cache_dir(made)) in rebuilt
