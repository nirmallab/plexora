"""The case the notebook foundations were written for, end to end, with the
real Scimap Pro, over the routes the page uses.

An imaging AnnData used in place: its image column is `section_id`, whose
one value (`s04_cycif_LSP35766A`) is not the project's name
(`lsp35766_p193_2`); X holds raw intensities with -1 for unmeasured values,
declared in `uns['measurement']`, some after row 2,000. Before: 0 images,
Subset refused the image, PCA failed on infinity. After: one image, the
measured cells left out and said, PCA and clustering run on them.
"""

from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests.helpers import ALL_CONFIRMED, anndata_spec, image_spec, project, use_data_root

sm = pytest.importorskip("scimappro")
if not (hasattr(sm.pp, "flagInvalid") and hasattr(sm.io, "checkData")):  # pragma: no cover
    pytest.skip("needs Scimap Pro 0.1.31 (pp.flagInvalid, io.checkData)", allow_module_level=True)

ad = pytest.importorskip("anndata")

PROJECT = "lsp35766_p193_2"
VALUE = "s04_cycif_LSP35766A"
MARKERS = ["CD3", "CD8", "PANCK", "CD20", "CD68"]
N = 3000
UNMEASURED = [5, 2100, 2500, 2999]  # some after row 2,000


@pytest.fixture
def client(tmp_path, monkeypatch):
    return _make(tmp_path, monkeypatch)


def _make(tmp_path, monkeypatch, xy=None):
    use_data_root(monkeypatch, tmp_path)
    rng = np.random.default_rng(3)
    X = rng.lognormal(6.0, 0.8, (N, len(MARKERS))).astype(np.float32)
    X[UNMEASURED, 1:3] = -1.0
    obs = pd.DataFrame({"cell_id": np.arange(N).astype(str),
                        "section_id": pd.Categorical([VALUE] * N),
                        "X_centroid": rng.uniform(0, 900, N), "Y_centroid": rng.uniform(0, 900, N),
                        "reg_x_px": rng.uniform(0, 900, N), "reg_y_px": rng.uniform(0, 900, N),
                        "area_px": rng.integers(40, 400, N).astype(float)},
                       index=np.arange(N).astype(str))
    adata = ad.AnnData(X=X, obs=obs, var=pd.DataFrame(index=MARKERS))
    adata.uns["measurement"] = {"X": "mean intensity per cell; -1 unmeasured"}
    folder = tmp_path / "crc"
    folder.mkdir()
    path = folder / "cells.h5ad"
    adata.write_h5ad(path)
    spec = anndata_spec(str(path), cell_id="cell_id", image_id="section_id", markers=MARKERS,
                        obs_columns=tuple(obs.columns))
    if xy:
        import dataclasses

        spec = dataclasses.replace(spec, coordinates={"source": "obs", "x_column": xy[0], "y_column": xy[1]})
    (tmp_path / "config.json").write_text(json.dumps({
        PROJECT: project(PROJECT, dataset=spec, image=image_spec(channels=("DNA", "CD3"), width=900, height=900),
                         confirmed=ALL_CONFIRMED).to_entry(),
    }), encoding="utf-8")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


def _wait(client, nb, cell, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]
        step = next(c for c in view["notebook"]["cells"] if c["id"] == cell)
        if step["state"] not in ("queued", "running"):
            return view, step
        time.sleep(0.2)
    raise AssertionError("step did not finish")


def _add(client, nb, tool, params=None):
    body = _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                            json={"ops": [{"op": "add_cell", "tool": tool, "params": params or {}}]}))
    return body["created"][0]


def _run(client, nb, cell):
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/cells/{cell}/run", json={}))
    view, step = _wait(client, nb, cell)
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    return view, step


def test_the_crc_file_prepares_with_one_image_and_its_unmeasured_cells_left_out(client):
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": PROJECT}))
    nb = made["notebook_id"]
    assert made["view"]["workflow"]["mode"] is None  # a page notebook asks Guided or Custom
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/workflow",
                    json={"ops": [{"op": "choose_mode", "mode": "custom"}]}))
    view, _ = _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])

    work = view["working"]
    assert work["mode"] == "in_place" and work["image_column"] == "section_id"
    assert work["images"] == [VALUE], "the image list is read from the file's own column"
    checks = view["checks"]
    assert checks["deep"] and not [i for i in checks["issues"] if i["level"] == "error"]
    assert work["left_out"]["cells"] == len(UNMEASURED)
    measured = next(d for d in view["data"] if d["id"] == "d_valid")
    assert measured["n_cells"] == N - len(UNMEASURED)
    assert view["notebook"]["data_current"] == "d_valid"
    # The file's own values are untouched: one obs column was added.
    back = ad.read_h5ad(work["path"])
    assert (back.obs["section_id"].astype(str) == VALUE).all()
    assert float(back.X[UNMEASURED[0], 1]) == -1.0
    assert set(back.obs["prepare_check"].astype(str)) == {"keep", "unmeasured"}

    # PCA & neighbours, then clustering, on the measured cells: no infinity.
    pca = _add(client, nb, "pca")
    _, step = _run(client, nb, pca)
    assert step["data_id"] == "d_valid"
    keys = [s["key"] for s in step["run"]["effective"]["before"]]
    assert "pp.highlyVariableGenes" not in keys and keys[-1] == "pp.pca"
    assert step["run"]["left_out"][0]["cells"] == len(UNMEASURED)
    cluster = _add(client, nb, "cluster")
    _run(client, nb, cluster)

    # On all cells, an expression step is refused with the fix, never run on -1.
    switched = _add(client, nb, "cluster")
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                     json={"ops": [{"op": "set_data", "id": switched, "data_id": "main"}]}))
    answer = client.post(f"/plugins/scimap/api/notebooks/{nb}/cells/{switched}/run", json={})
    body = answer.get_json()
    if answer.status_code == 200:
        _, step = _wait(client, nb, switched)
        assert step["state"] == "failed" and step["run"]["error"]["code"] == "validation_blocked"
    else:
        assert body["error"] == "validation_blocked"

    # A Subset names the table's own image value, and previews it.
    preview = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subset/preview",
                              json={"where": {"area_px": {"min": 100}}, "image": VALUE}))["preview"]
    assert 0 < preview["kept"] < preview["total"]
    count = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subset/count",
                            json={"where": {"area_px": {"min": 100}}}))
    assert count["count"] == preview["kept"]
    assert preview["images_total"] == 1 and preview["images_kept"] == 1

    # Measured cells says how many images it holds, for the top bar.
    data = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]["data"]
    assert next(d for d in data if d["id"] == "d_valid")["n_images"] == 1

    # The coordinate picker draws a seeded sample of the pair's positions on the image.
    drawn = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/settings/points",
                            json={"x_column": "X_centroid", "y_column": "Y_centroid"}))["points"]
    assert drawn["image"] == VALUE and drawn["project"] == PROJECT
    assert drawn["of"] == N and drawn["n"] == len(drawn["x"]) == len(drawn["y"]) <= N
    if drawn["width"]:
        assert drawn["on_image"] > 0.99
    again = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/settings/points",
                            json={"x_column": "X_centroid", "y_column": "Y_centroid"}))["points"]
    assert again["x"] == drawn["x"], "the sample is seeded"
    refused = client.post(f"/plugins/scimap/api/notebooks/{nb}/settings/points",
                          json={"x_column": "nope", "y_column": "Y_centroid"})
    assert refused.status_code == 400 and refused.get_json()["error"] == "invalid_input"

    # A step's intro, once read, is remembered with the notebook (not the browser).
    seen = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/intros", json={"stage": "quality"}))["seen"]
    assert seen == ["quality"]
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/intros", json={"stage": ["quality", "identity"]}))
    view = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}"))["view"]
    assert view["workflow"]["intros_seen"] == ["quality", "identity"]
    assert client.post(f"/plugins/scimap/api/notebooks/{nb}/intros", json={}).status_code == 400

    # A Subset of All cells leaves the unmeasured cells out too, so an
    # expression step runs on it.
    sub = _add(client, nb, "subset", {"where": {"area_px": {"min": 100}}, "name": "Big cells"})
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                     json={"ops": [{"op": "set_data", "id": sub, "data_id": "main"}]}))
    view, step = _run(client, nb, sub)
    assert step["run"]["effective"]["kwargs"]["where"]["prepare_check"] == ["keep"]
    assert step["run"]["effective"]["conditions"] == preview["conditions"]
    made = next(d for d in view["data"] if d["id"] == f"d_{sub}")
    on_all = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subset/preview",
                             json={"cell": sub, "where": {"area_px": {"min": 100}}}))["preview"]
    assert made["n_cells"] == on_all["kept"]
    on_big = _add(client, nb, "cluster")
    _ok(client.patch(f"/plugins/scimap/api/notebooks/{nb}",
                     json={"ops": [{"op": "set_data", "id": on_big, "data_id": made["id"]}]}))
    _run(client, nb, on_big)

    # View data reads the structure.
    shape = _ok(client.get(f"/plugins/scimap/api/notebooks/{nb}/dataview/structure"))["structure"]
    assert shape["n_obs"] == N and shape["n_vars"] == len(MARKERS)
    window = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/dataview/table",
                             json={"block": "obs", "start": 0, "stop": 10}))["window"]
    assert len(window["rows"]) == 10


def test_in_place_prepare_uses_the_chosen_position_columns(tmp_path, monkeypatch):
    """The file holds X_centroid too; the chosen pair is what the notebook reads."""
    client = _make(tmp_path, monkeypatch, xy=("reg_x_px", "reg_y_px"))
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": PROJECT}))
    nb = made["notebook_id"]
    _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/workflow",
                    json={"ops": [{"op": "choose_mode", "mode": "custom"}]}))
    view, _ = _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    work = view["working"]
    assert work["mode"] == "in_place"
    assert (work["x_column"], work["y_column"], work["coordinates"]) == ("reg_x_px", "reg_y_px", "px")
