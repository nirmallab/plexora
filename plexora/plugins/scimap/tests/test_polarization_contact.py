"""Cell polarization, Point toward Where they touch, end to end on a scene of touching cells.

Square cells 62 px wide on a 64 px grid touch their neighbours across a 2 px gap (SCIMAP Pro counts cells within
3 px as touching). Columns 0-2 are CD8 cells with CD8 painted on their right side; columns 3-5 are PD-1 cells with
PD-1 painted on their left side. Only columns 2 and 3 touch the other type, across the vertical line x = 192, so a
CD8 cell that touches a PD-1 cell does so on its right, and points toward it.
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
GRID, SPACING, SIDE = 6, 64, 62
SIZE = GRID * SPACING
BORDER = 3 * SPACING  # the line between the two types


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
            cx, cy = (column + 0.5) * SPACING, (row + 0.5) * SPACING
            x0, x1 = round(cx - half), round(cx + half)
            y0, y1 = round(cy - half), round(cy + half)
            labels[y0:y1, x0:x1] = cid
            xs = np.arange(x0, x1, dtype=np.float32)
            ramp = (xs - cx) / half  # -1 left .. +1 right
            image[0, y0:y1, x0:x1] = 3000.0
            cd8 = column < 3
            if cd8:
                image[1, y0:y1, x0:x1] = 3000.0 * (1.0 + 0.8 * ramp)[None, :]
                image[2, y0:y1, x0:x1] = 60.0
            else:
                image[1, y0:y1, x0:x1] = 60.0
                image[2, y0:y1, x0:x1] = 3000.0 * (1.0 - 0.8 * ramp)[None, :]
            cells.append({"id": cid, "x": float(cx), "y": float(cy), "column": column, "cd8": cd8,
                          "DNA": 3000.0, "CD8": 3000.0 if cd8 else 60.0, "PD1": 60.0 if cd8 else 3000.0})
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
    """Load, cluster into the two types, then the step with Where they touch, Compare
    against Reference marker (left empty: the DNA stain) and Each other on CD8 cells' CD8 and PD-1 cells' PD-1."""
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
    _cluster, cluster_cell, _view = _ran(client, nb, "cluster", {"method": "kmeans", "k": 2})
    label = cluster_cell["run"]["effective"]["label"]
    with h5py.File(work["path"], "r") as f:
        obs = read_elem(f["obs"])
    ids = obs["CellID"].astype(int).to_numpy()
    types = obs[label].astype(str).to_numpy()
    by_id = {c["id"]: c for c in cells}
    cd8_types = {types[i] for i, cid in enumerate(ids) if by_id[int(cid)]["cd8"]}
    pd1_types = {types[i] for i, cid in enumerate(ids) if not by_id[int(cid)]["cd8"]}
    assert len(cd8_types) == len(pd1_types) == 1 and cd8_types != pd1_types, "k-means splits the two types"
    a, b = cd8_types.pop(), pd1_types.pop()
    cid, cell, view = _ran(client, nb, "polarization", {
        "markers": ["CD8", "PD1"], "source": label, "direction": "contact", "against": "reference",
        "reciprocal": True, "rec_from": a, "rec_from_marker": "CD8", "rec_to": b, "rec_to_marker": "PD1",
        "permutations": 20, "target_negative": False})
    yield {"client": client, "nb": nb, "cid": cid, "cell": cell, "work": view["working"], "a": a, "b": b,
           "ids": ids, "by_id": by_id}
    tissue.clear()


def test_the_step_asks_scimap_pro_for_contacts_and_the_reference(touched):
    """Where they touch measures contacts and 16 slices, tests at the contact, and takes no reach; the reference
    left empty is the DNA stain; Each other passes the one pair."""
    eff = touched["cell"]["run"]["effective"]
    kw = eff["kwargs"]
    assert eff["key"] == "sp.spatialPolarization"
    assert kw["direction"] == "contact" and kw["interface"] is True
    assert kw["null"] == "reference" and kw["reference"] == "DNA"
    assert kw["reciprocal"] == {touched["a"]: "CD8", touched["b"]: "PD1"}
    assert kw.get("maxDistance") is None and "distanceBins" not in kw
    measure = next(b for b in eff["before"] if b["key"] == "im.polarization")
    assert measure["kwargs"]["contacts"] is True and measure["kwargs"]["sectors"] == 16
    assert set(measure["kwargs"]["markers"]) >= {"CD8", "PD1", "DNA"}


def test_toward_is_where_they_touch_and_the_arcs_sit_on_the_border(touched):
    """The toward byte of a CD8 cell that touches a PD-1 cell is the cosine to where they touch: close to +1,
    since CD8 was painted on that side; a CD8 cell that touches none has no target. The Contacts layer's bars sit on
    x = 192, one per touching pair, brighter on the CD8 cell's side (log2 > 0)."""
    client, nb, cid, work = touched["client"], touched["nb"], touched["cid"], touched["work"]
    image = work["images"][0]
    meta, arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/polar.bin", query_string={
        "image": image, "marker": "CD8", "from": touched["a"], "to": touched["b"]}).data)
    assert meta["tested"] is True and meta["direction"] == "contact"
    ids, by_id = touched["ids"], touched["by_id"]
    toward = arrays["pol"].reshape(-1, 4)[:, 3]
    border = [k for k, r in enumerate(arrays["rows"]) if by_id[int(ids[r])]["column"] == 2]
    inner = [k for k, r in enumerate(arrays["rows"]) if by_id[int(ids[r])]["column"] < 2]
    assert border and inner
    cos = toward[border].astype(float) / 254 * 2 - 1
    # The corner cells of the column also touch a PD-1 cell diagonally, which turns their contact off +x.
    assert (toward[border] != 255).all() and cos.min() > 0 and np.median(cos) > 0.8, cos
    assert (toward[inner] == 255).all(), "no contact with a PD-1 cell: no target"
    assert meta["n_in_reach"] == len(border)

    assert meta["n_arcs"] == len(border) == len(arrays["arc_rows"])
    assert {by_id[int(ids[r])]["column"] for r in arrays["arc_rows"]} == {2}
    assert {by_id[int(ids[r])]["column"] for r in arrays["arc_to"]} == {3}
    at = arrays["arc_at"].reshape(-1, 2)
    assert np.abs(at[:, 0] - BORDER).max() < 3, at[:, 0]
    value = arrays["arc_pol"].reshape(-1, 4)[:, 3]
    assert (value != 255).all() and (value > 127).all(), "brighter on the side that touches"

    # The hover card's exact numbers say the same, with the length of the shared border.
    row = int(arrays["rows"][border[0]])
    got = client.get(f"{API}/{nb}/cells/{cid}/polar/cell", query_string={
        "image": image, "marker": "CD8", "from": touched["a"], "to": touched["b"], "row": row}).get_json()
    assert got["direction"] == "contact" and got["border"] > 30 and got["distance"] is None


def test_each_other_reads_the_reciprocity_scimap_pro_stored(touched):
    """The Each other scatter's points are the pairs SCIMAP Pro tested: the mean product of the two inward
    projections is its `reciprocity`."""
    import h5py
    from anndata.io import read_elem

    from plexora.plugins.scimap.server import polarviews

    work, eff = touched["work"], touched["cell"]["run"]["effective"]
    image = work["images"][0]
    got = polarviews.reciprocal_pairs(work, eff, image)
    with h5py.File(work["path"], "r") as f:
        table = read_elem(f["uns"][eff["kwargs"]["label"] + "_reciprocal"])
    row = table[table["image"].astype(str) == str(image)].iloc[0]
    assert len(got["zi"]) == int(row["nPairs"]) > 0
    assert float(np.mean(got["zi"] * got["zj"])) == pytest.approx(float(row["reciprocity"]), rel=1e-6, abs=1e-9)
    assert (got["zi"] > 0).all() and (got["zj"] > 0).all(), "both painted toward the other"


def test_the_new_views_draw_and_the_result_reads_them(touched):
    """At the contact, Each other and Around the cell draw from what the run stored and download; the result's
    headline says where it touches, and its notes read the contact test and Each other."""
    client, nb, cid = touched["client"], touched["nb"], touched["cid"]
    # Six touching pairs are fewer than the ten cells the view's default pair needs: choose it.
    pair = {"pair_from": touched["a"], "pair_to": touched["b"]}
    for view in ("contact", "each", "around"):
        opts = pair if view == "around" else {}
        response = client.post(f"{API}/{nb}/cells/{cid}/draw", json={"view": view, "opts": opts})
        body = _ok(response)["figure"]
        text = json.dumps(body, default=str)
        assert '"error"' not in text, (view, text[:2000])
        svg = client.get(f"{API}/{nb}/cells/{cid}/figures/{view}.svg",
                         query_string={"view": view, "opts": json.dumps(opts)})
        assert svg.status_code == 200 and b"<svg" in svg.data[:2000], view
    result = _ok(client.get(f"{API}/{nb}/cells/{cid}/result"))["result"]
    assert result["direction"] == "contact"
    assert "where it touches" in result["headline"]["strong"]
    texts = [n["text"] for n in result["notes"]]
    assert any(t.startswith("At the contact:") for t in texts), texts
    assert any(t.startswith("Each other") for t in texts), texts
    assert any("middle of the border" in t for t in texts)
