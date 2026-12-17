"""Cell polarization, Neighbors Touching, end to end on a scene of touching cells.

Square cells 30 px wide on a 32 px grid touch their neighbours across a 2 px gap (SCIMAP Pro counts cells within
3 px as touching). In even rows, columns 0-7 are CD8 cells and columns 8-15 PD-1 cells; odd rows are plain cells
(DNA only), so every marked cell also touches cells that carry neither marker, which the contact contrast compares
against. A margin of empty glass gives the background. Each cell's marker is painted on a random side, except along the line the border line where the two types meet:
column 7's CD8 on its right, column 8's PD-1 on its left. The page must show what SCIMAP Pro computed: its per-cell scores (`pairCells`) on the map, its stored border
values as the Contacts layer, its table in the views and the summary.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

import plexora
from plexora.plugins.scimap.tests.test_polarization_step import (
    API,
    _ok,
    _pair_cells,
    _ran,
    _unpack,
    _wait,
)
from plexora.server import plugins as plugin_registry
from tests import agent_fixtures as fx
from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project, use_data_root

pytest.importorskip("scimappro")
pytest.importorskip("scimappro.im")

CHANNELS = ("DNA", "CD8", "PD1")
GRID, SPACING, SIDE = 16, 32, 30
#: Empty glass around the cells: `im.polarization` reads the background 3 px or more from any cell.
PAD = 24
SIZE = GRID * SPACING + 2 * PAD
BORDER = PAD + (GRID // 2) * SPACING  # the line between the two types
#: Small enough blocks and rows for a scene of 256 cells to be tested (the defaults suit whole images).
ADVANCED = {"sp.spatialPolarization": "blockSize = 64"}


def _scene(folder: Path):
    rng = np.random.default_rng(0)
    image = np.full((len(CHANNELS), SIZE, SIZE), 40.0, dtype=np.float32)
    image += rng.normal(0, 4, size=image.shape).astype(np.float32)
    labels = np.zeros((SIZE, SIZE), dtype=np.uint32)
    cells = []
    half = SIDE / 2
    for row in range(GRID):
        for column in range(GRID):
            cid = row * GRID + column + 1
            cx, cy = PAD + (column + 0.5) * SPACING, PAD + (row + 0.5) * SPACING
            x0, x1 = round(cx - half), round(cx + half)
            y0, y1 = round(cy - half), round(cy + half)
            labels[y0:y1, x0:x1] = cid
            kind = "plain" if row % 2 else "cd8" if column < GRID // 2 else "pd1"
            if column == GRID // 2 - 1:
                angle = 0.0  # toward the PD-1 cells
            elif column == GRID // 2:
                angle = np.pi  # toward the CD8 cells
            else:
                angle = rng.uniform(0, 2 * np.pi)
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
            ramp = (np.cos(angle) * (xx - cx) + np.sin(angle) * (yy - cy)) / half
            image[0, y0:y1, x0:x1] = 3000.0
            if kind != "plain":
                image[1 if kind == "cd8" else 2, y0:y1, x0:x1] = 3000.0 * (1.0 + 0.8 * ramp)
            cells.append({"id": cid, "x": float(cx), "y": float(cy), "column": column, "kind": kind,
                          "DNA": 3000.0, "CD8": 3000.0 if kind == "cd8" else 40.0,
                          "PD1": 3000.0 if kind == "pd1" else 40.0})
    image = np.clip(image, 0, 65535).astype(np.uint16)
    image_path = fx.write_image_pyramid(folder / "image.ome.tif", image)
    mask_path = fx.write_mask_pyramid(folder / "mask.tif", labels)
    lines = ["CellID,X_centroid,Y_centroid," + ",".join(CHANNELS)]
    lines += [f"{c['id']},{c['x']:.3f},{c['y']:.3f},{c['DNA']:.1f},{c['CD8']:.1f},{c['PD1']:.1f}" for c in cells]
    csv_path = folder / "cells.csv"
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return image_path, mask_path, csv_path, cells


def _register(data_root: Path, name="touch"):
    folder = data_root / f"_{name}_files"
    folder.mkdir(parents=True, exist_ok=True)
    image_path, mask_path, csv_path, cells = _scene(folder)
    record = project(name, dataset=csv_spec(csv_path, markers=CHANNELS, metadata=()),
                     segmentation=str(mask_path),
                     image=image_spec(channels=CHANNELS, width=SIZE, height=SIZE, src=str(image_path)),
                     confirmed=ALL_CONFIRMED)
    record = dataclasses.replace(record, image=dataclasses.replace(record.image, max_level=2, tile_width=128,
                                                                   tile_height=128))
    config_path = data_root / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    config[name] = record.to_entry()
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return cells


@pytest.fixture
def touched(tmp_path, monkeypatch):
    """Load, cluster into the three kinds, then the step on CD8 and PD-1, toward each cell type, over the cells
    that touch."""
    import time

    import h5py
    from anndata.io import read_elem

    from plexora.plugins.scimap.server import runner, tissue

    root = tmp_path
    deadline = time.time() + 120
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)
    use_data_root(monkeypatch, root)
    tissue.clear()
    cells = _register(root)
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    client = plexora.app.test_client()
    made = _ok(client.post(API, json={"kind": "project", "ref": "touch"}))
    nb = made["notebook_id"]
    first = made["view"]["notebook"]["cells"][0]["id"]
    _ok(client.post(f"{API}/{nb}/cells/{first}/run", json={}))
    view, cell = _wait(client, nb, first)
    assert cell["state"] == "done"
    work = view["working"]
    _cluster, cluster_cell, _view = _ran(client, nb, "cluster", {"method": "kmeans", "k": 3})
    label = cluster_cell["run"]["effective"]["label"]
    with h5py.File(work["path"], "r") as f:
        obs = read_elem(f["obs"])
    ids = obs["CellID"].astype(int).to_numpy()
    types = obs[label].astype(str).to_numpy()
    by_id = {c["id"]: c for c in cells}
    kinds = {k: {types[i] for i, cid in enumerate(ids) if by_id[int(cid)]["kind"] == k} for k in ("cd8", "pd1")}
    cd8_types, pd1_types = kinds["cd8"], kinds["pd1"]
    assert len(cd8_types) == len(pd1_types) == 1 and cd8_types != pd1_types, "k-means splits the kinds"
    a, b = cd8_types.pop(), pd1_types.pop()
    cid, cell, view = _ran(client, nb, "polarization", {
        "markers": ["CD8", "PD1"], "source": label, "toward": "types", "neighbors": "contact",
        "min_cells": 5, "advanced": ADVANCED})
    yield {"client": client, "nb": nb, "cid": cid, "cell": cell, "work": view["working"], "a": a, "b": b,
           "ids": ids, "by_id": by_id, "label": label}
    tissue.clear()


def test_the_step_asks_scimap_pro_for_contacts(touched):
    """Neighbors Touching measures the contacts and 16 slices with the vectors, and tests over the contact
    graph; the cell labels are both what the markers point toward and the cells results are split by."""
    eff = touched["cell"]["run"]["effective"]
    kw = eff["kwargs"]
    assert eff["key"] == "sp.spatialPolarization"
    assert kw["graphMethod"] == "contact" and kw["toward"] == touched["label"] == kw["groupBy"]
    assert kw["minCells"] == 5  # Fewest cells
    measure = next(b for b in eff["before"] if b["key"] == "im.polarization")
    assert measure["kwargs"]["contacts"] is True and measure["kwargs"]["sectors"] == 16
    assert set(measure["kwargs"]["markers"]) == {"CD8", "PD1"}


def test_the_map_and_the_contacts_are_what_scimap_pro_computed(touched):
    """The toward byte of each CD8 cell is SCIMAP Pro's cosine for it toward the PD-1 type (grey where it was
    not scored); only cells of column 7 touch a PD-1 cell. The Contacts layer's bars sit on the border line, one per
    touching pair, brighter on the CD8 cell's side (log2 > 0), where CD8 was painted."""
    client, nb, cid, work = touched["client"], touched["nb"], touched["cid"], touched["work"]
    image = work["images"][0]
    label = touched["cell"]["run"]["effective"]["label"]
    meta, arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/polar.bin", query_string={
        "image": image, "marker": "CD8", "from": touched["a"], "to": touched["b"]}).data)
    assert meta["tested"] is True and meta["direction"] == "contact"
    truth = _pair_cells(work, label, "CD8", touched["b"], image, group=touched["a"]).set_index("row")
    ids, by_id = touched["ids"], touched["by_id"]
    toward = arrays["pol"].reshape(-1, 4)[:, 3]
    for row, byte in zip(arrays["rows"].tolist(), toward.tolist()):
        cos = truth.loc[row, "cos"] if truth.loc[row, "scored"] else np.nan
        if np.isfinite(cos):
            assert byte != 255 and abs(byte / 254 * 2 - 1 - cos) <= 1 / 254 + 1e-9
        else:
            assert byte == 255
    scored = [by_id[int(ids[r])]["column"] for r in truth.index[truth["scored"]]]
    assert {by_id[int(ids[r])]["kind"] for r in truth.index[truth["scored"]]} == {"cd8"}
    assert scored and set(scored) == {GRID // 2 - 1}, "only the cells along the border touch a PD-1 cell"
    assert meta["n_in_reach"] == len(scored)

    assert meta["n_arcs"] == len(arrays["arc_rows"]) > 0
    assert {by_id[int(ids[r])]["column"] for r in arrays["arc_rows"]} == {GRID // 2 - 1}
    assert {by_id[int(ids[r])]["column"] for r in arrays["arc_to"]} == {GRID // 2}
    at = arrays["arc_at"].reshape(-1, 2)
    assert np.abs(at[:, 0] - BORDER).max() < 3, at[:, 0]
    value = arrays["arc_pol"].reshape(-1, 4)[:, 3]
    measured = value[value != 255]
    assert measured.size and (measured > 127).mean() > 0.8, "brighter on the side that touches"

    row = int(truth.index[truth["scored"]][0])
    got = client.get(f"{API}/{nb}/cells/{cid}/polar/cell", query_string={
        "image": image, "marker": "CD8", "from": touched["a"], "to": touched["b"], "row": row}).get_json()
    assert got["direction"] == "contact" and got["score"] == pytest.approx(float(truth.loc[row, "score"]))


def test_the_views_draw_and_the_result_reads_them(touched):
    """The heatmap, By cell type, the rose, the distance profile and the table draw from what the run stored
    and download; the result's headline names a marker and what it points toward, and its notes read the
    contact columns."""
    client, nb, cid = touched["client"], touched["nb"], touched["cid"]
    pair = {"polar_marker": "CD8", "polar_toward": touched["b"]}
    for view, opts in (("matrix", {}), ("groups", pair), ("rose", pair), ("profile", pair)):
        response = client.post(f"{API}/{nb}/cells/{cid}/draw", json={"view": view, "opts": opts})
        body = _ok(response)["figure"]
        text = json.dumps(body, default=str)
        assert '"error"' not in text, (view, text[:2000])
        svg = client.get(f"{API}/{nb}/cells/{cid}/figures/{view}.svg",
                         query_string={"view": view, "opts": json.dumps(opts)})
        assert svg.status_code == 200 and b"<svg" in svg.data[:2000], view
    result = _ok(client.get(f"{API}/{nb}/cells/{cid}/result"))["result"]
    assert result["direction"] == "contact" and result["tested"] is True
    assert " points " in result["headline"]["strong"]
    texts = [n["text"] for n in result["notes"]]
    assert any(t.startswith("At the contact:") for t in texts), json.dumps(result.get("interface"))
    assert result["table"]["rows"], "the tested rows, one per image, marker, cell type and type pointed toward"
