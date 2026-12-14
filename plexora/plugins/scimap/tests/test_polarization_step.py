"""Cell polarization in the notebook, end to end on a synthetic project whose direction is planted.

The scene is the agent fixture's grid of round cells, with each CD8-positive cell's CD8 painted brighter on one
side: the right in even rows, the left in odd rows. The step measures it from the image and its mask
(`im.polarization`) and tests every pair (`sp.spatialPolarization`); the page reads one pair from `polar.bin`,
and what it draws must be what SCIMAP Pro scored (`sp.spatialPolarization.pairCells`).
"""

from __future__ import annotations

import dataclasses
import json
import time

import numpy as np
import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests import agent_fixtures as fx
from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project, use_data_root

pytest.importorskip("scimappro")
pytest.importorskip("scimappro.im")

API = "/plugins/scimap/api/notebooks"
SIZE, GRID, RADIUS = 512, 8, 18


def _planted(folder):
    """The fixture's scene with CD8 gathered to one side of each positive cell: `(info, side by cell id)`."""
    image, labels, cells = fx.blob_scene(seed=0, size=SIZE, grid=GRID, radius=RADIUS)
    image = image.astype(np.float32)
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    side = {}
    spacing = SIZE / GRID
    for cell in cells:
        if cell["group"] != "positive":
            continue
        row = int(cell["y"] // spacing)
        sign = 1.0 if row % 2 == 0 else -1.0
        inside = labels == cell["id"]
        ramp = 1.0 + 0.8 * sign * (xx[inside] - cell["x"]) / RADIUS
        image[1][inside] = cell["cd8"] * ramp
        side[cell["id"]] = sign
    image = np.clip(image, 0, 65535).astype(np.uint16)
    image_path = fx.write_image_pyramid(folder / "image.ome.tif", image)
    mask_path = fx.write_mask_pyramid(folder / "mask.tif", labels)
    csv_path = fx.write_table(folder / "cells.csv", cells)
    return image_path, mask_path, csv_path, cells, side


def _register(data_root, name="polar"):
    folder = data_root / f"_{name}_files"
    folder.mkdir(parents=True, exist_ok=True)
    image_path, mask_path, csv_path, cells, side = _planted(folder)
    record = project(name, dataset=csv_spec(csv_path, markers=fx.CHANNELS, metadata=()),
                     segmentation=str(mask_path),
                     image=image_spec(channels=fx.CHANNELS, width=SIZE, height=SIZE, src=str(image_path)),
                     confirmed=ALL_CONFIRMED)
    record = dataclasses.replace(record, image=dataclasses.replace(record.image, max_level=2, tile_width=128,
                                                                   tile_height=128))
    config_path = data_root / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    config[name] = record.to_entry()
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return cells, side


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


def _wait(client, nb, cid):
    deadline = time.time() + 300
    while time.time() < deadline:
        view = _ok(client.get(f"{API}/{nb}"))["view"]
        cell = next(c for c in view["notebook"]["cells"] if c["id"] == cid)
        if cell["state"] not in ("queued", "running"):
            return view, cell
        time.sleep(0.2)
    raise AssertionError("the run did not finish")


def _ran(client, nb, tool, params):
    cid = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": tool,
                                                         "params": params}]}))["created"][0]
    _ok(client.post(f"{API}/{nb}/cells/{cid}/run", json={}))
    view, cell = _wait(client, nb, cid)
    assert cell["state"] == "done", json.dumps(cell.get("run"), default=str)[:3000]
    return cid, cell, view


def _unpack(data):
    import struct

    assert data[:4] == b"PXB1", data[:400]
    (n,) = struct.unpack("<I", data[4:8])
    meta = json.loads(data[8:8 + n])
    base = 8 + n
    arrays = {a["name"]: np.frombuffer(data, dtype=a["dtype"], count=a["length"], offset=base + a["offset"])
              for a in meta["arrays"]}
    return meta, arrays


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import runner, tissue

    deadline = time.time() + 120
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)
    use_data_root(monkeypatch, tmp_path)
    tissue.clear()
    cells, side = _register(tmp_path)
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    client = plexora.app.test_client()
    made = _ok(client.post(API, json={"kind": "project", "ref": "polar"}))
    nb = made["notebook_id"]
    first = made["view"]["notebook"]["cells"][0]["id"]
    _ok(client.post(f"{API}/{nb}/cells/{first}/run", json={}))
    view, cell = _wait(client, nb, first)
    assert cell["state"] == "done"
    yield client, nb, view["working"], cells, side
    tissue.clear()


def _cell_ids(work):
    import h5py
    from anndata.io import read_elem

    with h5py.File(work["path"], "r") as f:
        obs = read_elem(f["obs"])
    return obs["CellID"].astype(int).to_numpy(), obs


def _pair_cells(work, label, marker, toward, image, group=None):
    from scimappro._store import openTable
    from scimappro.sp.spatialPolarization import pairCells

    return pairCells(openTable(str(work["path"]), path="", writable=False), label, marker, toward, image,
                     group=group)


def test_the_measured_arrows_point_where_the_signal_was_planted(prepared):
    """Without cell labels the step tests every marker pair; the vectors it measured point to the side each
    positive cell's CD8 was painted on (image frame, y down), and the map serves SCIMAP Pro's per-cell
    recomputation of the pair: the same cells, the same cleaned vectors."""
    from plexora.plugins.scimap.server import polar

    client, nb, work, cells, side = prepared
    image = work["images"][0]
    cid, cell, view = _ran(client, nb, "polarization", {"markers": ["CD8", "DNA"], "radius": 40})
    eff = cell["run"]["effective"]
    assert eff["key"] == "sp.spatialPolarization"
    assert eff["kwargs"].get("toward") is None and eff["kwargs"].get("groupBy") is None
    x, y, _strength = polar.vectors(work, eff["display"]["vectors"], "CD8")
    ids, _obs = _cell_ids(work)
    right = left = agree = 0
    for row in np.flatnonzero(np.isfinite(x)):
        sign = side.get(int(ids[row]))
        if sign is None:
            continue
        agree += (x[row] > 0) == (sign > 0) and abs(x[row]) > abs(y[row])
        right += sign > 0
        left += sign < 0
    assert right and left, "both sides planted are measured"
    assert agree >= 0.9 * (right + left)
    meta, arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/polar.bin",
                                      query_string={"image": image, "marker": "CD8", "to": "DNA"}).data)
    assert meta["tested"] is True and meta["to"] == "DNA" and meta["n_sources"] == len(arrays["rows"]) > 0
    truth = _pair_cells(work, eff["label"], "CD8", "DNA", image)
    drawn = truth[np.isfinite(truth["u"]) & np.isfinite(truth["v"])]
    assert sorted(arrays["rows"].tolist()) == sorted(drawn["row"].tolist())
    result = _ok(client.get(f"{API}/{nb}/cells/{cid}/result"))["result"]
    assert result["tested"] is True and "spatial blocks" in json.dumps(result)
    # The step's own View in tissue (no map state, no cell labels): the viewer still gets the arrows.
    _ok(client.post(f"{API}/{nb}/cells/{cid}/view", json={"image": image}))
    public = _ok(client.get("/plugins/scimap/api/overlay"))["overlay"]
    assert public["kind"] == "polar" and public["polar"]["marker"] in ("CD8", "DNA")
    _ok(client.delete("/plugins/scimap/api/overlay"))


def test_a_new_step_keeps_its_own_radius(prepared):
    """Polarization does not take the radius other steps derive from the cells' spacing: its 60 px holds."""
    client, nb, _work, _cells, _side = prepared
    made = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": "polarization", "params": {}},
                                                        {"op": "add_cell", "tool": "interaction", "params": {}}]}))
    view = _ok(client.get(f"{API}/{nb}"))["view"]
    params = {c["id"]: c.get("params") or {} for c in view["notebook"]["cells"]}
    polarization, interaction = made["created"]
    assert "radius" not in params[polarization] or params[polarization]["radius"] == 60
    assert params[interaction].get("radius") not in (None, 60), "the other steps still derive theirs"


def test_markers_left_as_shown_read_every_marker_but_the_nuclear_stain(prepared):
    """The field untouched reads "n of m selected, DNA left out": that is what is measured. Toward Markers needs
    two of them, and says so; toward Cell types one is enough."""
    from plexora.plugins.scimap.server import tools

    client, nb, work, _cells, _side = prepared
    cid = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": "polarization",
                                                         "params": {}}]}))["created"][0]
    response = client.post(f"{API}/{nb}/cells/{cid}/run", json={})
    if response.status_code == 200:
        _view, cell = _wait(client, nb, cid)
        said = json.dumps(cell.get("run") or cell, default=str)
    else:
        said = json.dumps(response.get_json())
    assert "two markers" in said
    cluster = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": "cluster",
                                                             "params": {"method": "kmeans", "k": 2}}]}))["created"][0]
    _ok(client.post(f"{API}/{nb}/cells/{cluster}/run", json={}))
    _view, cluster_cell = _wait(client, nb, cluster)
    label = cluster_cell["run"]["effective"]["label"]
    _cid, cell, _view = _ran(client, nb, "polarization", {"source": label, "toward": "types"})
    eff = cell["run"]["effective"]
    every = [str(m) for m in work["markers"]]
    assert eff["kwargs"]["markers"] == [m for m in every if not m.upper().startswith("DNA")]
    assert eff["kwargs"]["toward"] == label and eff["kwargs"]["groupBy"] == label
    assert tools.TOOLS["polarization"]["call"] == "sp.spatialPolarization"


def test_the_tissue_arrows_are_what_scimap_pro_scored(prepared):
    """Toward cell types, each arrow's colour on the page is the cosine SCIMAP Pro's `pairCells` gives for that
    cell (grey where it was not scored), the cells of one cell type when Cells names one; the hover card says
    the same."""
    client, nb, work, cells, side = prepared
    image = work["images"][0]
    cluster = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": "cluster",
                                                             "params": {"method": "kmeans", "k": 2}}]}))["created"][0]
    _ok(client.post(f"{API}/{nb}/cells/{cluster}/run", json={}))
    view, cluster_cell = _wait(client, nb, cluster)
    label = cluster_cell["run"]["effective"]["label"]
    cid, cell, view = _ran(client, nb, "polarization", {"markers": ["CD8"], "source": label, "toward": "types",
                                                        "radius": 80})
    eff = cell["run"]["effective"]
    assert eff["key"] == "sp.spatialPolarization"
    kinds = sorted({str(k) for k in _cell_ids(work)[1][label].astype(str)})
    toward, group = kinds[0], kinds[1]
    meta, arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/polar.bin",
                                      query_string={"image": image, "marker": "CD8", "to": toward,
                                                    "from": group}).data)
    assert meta["to"] == toward and meta["from"] == group
    truth = _pair_cells(work, eff["label"], "CD8", toward, image, group=group)
    truth = truth[np.isfinite(truth["u"]) & np.isfinite(truth["v"]) & (truth["group"] == group)]
    got = dict(zip(arrays["rows"].tolist(), arrays["pol"].reshape(-1, 4)[:, 3].tolist()))
    assert set(truth["row"].tolist()) == set(got), "the same cells"
    for row, scored, cos in zip(truth["row"], truth["scored"], truth["cos"]):
        byte = got[int(row)]
        if scored and np.isfinite(cos):
            assert byte != 255 and abs(byte / 254 * 2 - 1 - cos) <= 1 / 254 + 1e-9
        else:
            assert byte == 255
    assert set(arrays["targets"].tolist()) == set(
        _pair_cells(work, eff["label"], "CD8", toward, image).query("carriesY and not carriesX")["row"].tolist())
    lengths = np.hypot(truth["u"], truth["v"]).to_numpy()
    assert meta["typical"] == pytest.approx(float(np.nanpercentile(lengths, 90)), rel=1e-6)
    row = int(truth["row"].iloc[0])
    card = _ok_json(client.get(f"{API}/{nb}/cells/{cid}/polar/cell",
                               query_string={"image": image, "marker": "CD8", "row": row, "to": toward,
                                             "from": group}))
    assert card["measured"] and card["u"] == pytest.approx(float(truth["u"].iloc[0]))


def _ok_json(response):
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def test_without_a_mask_the_step_is_off_and_says_why(tmp_path, monkeypatch):
    """A project with no cell mask: the step is offered, blocked with the reason, never run."""
    from plexora.plugins.scimap.server import tissue

    use_data_root(monkeypatch, tmp_path)
    tissue.clear()
    fx.make_synthetic_project(tmp_path, name="plain", mask=False)
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    client = plexora.app.test_client()
    made = _ok(client.post(API, json={"kind": "project", "ref": "plain"}))
    nb = made["notebook_id"]
    first = made["view"]["notebook"]["cells"][0]["id"]
    _ok(client.post(f"{API}/{nb}/cells/{first}/run", json={}))
    view, _cell = _wait(client, nb, first)
    said = (view.get("availability") or {}).get("polarization") or {}
    assert said.get("enabled") is False
    assert "cell mask" in (said.get("reason") or "")


def test_the_viewer_shows_the_same_arrows_and_its_bar_restyles_them(prepared):
    """"See in tissue", then the share button: the viewer colours the cells as the map does (Cell Explorer's
    annotation, in classes of the toward cosine) and draws the step's arrows over the image, one per cell with a
    vector. Its bar's sliders restyle without reading the arrows again; a new marker or pair reads them again."""
    from plexora import api
    from plexora.plugins.scimap.server import overlay as overlay_module

    client, nb, work, cells, side = prepared
    image = work["images"][0]
    cluster = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": "cluster",
                                                             "params": {"method": "kmeans", "k": 2}}]}))["created"][0]
    _ok(client.post(f"{API}/{nb}/cells/{cluster}/run", json={}))
    _view, cluster_cell = _wait(client, nb, cluster)
    label = cluster_cell["run"]["effective"]["label"]
    cid, _cell, _view = _ran(client, nb, "polarization", {"markers": ["CD8"], "source": label, "toward": "types",
                                                         "radius": 80})
    shown = _ok(client.post(f"{API}/{nb}/cells/{cid}/view", json={"image": image, "polar": {
        "marker": "CD8", "from": None, "to": None, "layers": "both", "color": "toward", "scale": 1.5,
        "opacity": 0.7, "min": 0.0}}))
    assert shown["annotation"] == "scimap"
    public = _ok(client.get("/plugins/scimap/api/overlay"))["overlay"]
    assert public["kind"] == "polar" and public["polar"]["marker"] == "CD8" and public["polar"]["tested"] is True
    assert public["polar"]["markers"] == ["CD8"] and public["polar"]["choices"] and public["polar"]["towards"]
    assert "work" not in public["polar"] and "effective" not in public["polar"]
    assert public["title"].startswith("Cell polarization: CD8")

    ds = api.project_data(shown["project"])
    body = overlay_module.provider(ds)["scimap"]
    assert set(body["categories"]) <= set(body["colors"])
    assert body["categories"]
    [arrows] = body["layers"]
    assert arrows["kind"] == "arrows" and arrows["on"] is True and arrows["switch"] is False
    style = arrows["style"]
    assert style["color"] == "toward" and style["scale"] == 1.5 and style["opacity"] == 0.7
    assert style["spacing"] > 0 and style["typical"] > 0

    # One arrow per cell that carries a vector, as polar.bin serves the notebook's map.
    meta, served = _unpack(client.get(f"{API}/{nb}/cells/{cid}/polar.bin",
                                      query_string={"image": image, "marker": "CD8"}).data)
    got = client.get(arrows["url"].split("?")[0],
                     query_string={"project": shown["project"]})
    frame = np.frombuffer(got.data, dtype=np.float32).reshape(-1, 6)
    assert len(frame) == meta["n_sources"] == len(served["rows"]) > 0
    # Its toward values are the map's bytes, cell for cell (as a multiset: the two are ordered differently).
    toward = served["pol"].reshape(-1, 4)[:, 3]
    mapped = np.where(toward == 255, np.nan, toward / 254 * 2 - 1)
    assert np.isnan(frame[:, 4]).sum() == np.isnan(mapped).sum()
    np.testing.assert_allclose(np.sort(frame[:, 4][~np.isnan(frame[:, 4])]), np.sort(mapped[~np.isnan(mapped)]),
                               atol=1.5 / 254)

    # The bar: a slider restyles (same arrows URL); a colour or a layer switch too; a new pair reads again.
    url = arrows["url"]
    _ok(client.post("/plugins/scimap/api/overlay/polar", json={"scale": 3, "layers": "vectors"}))
    body = overlay_module.provider(ds)["scimap"]
    assert body["layers"][0]["url"] == url and body["layers"][0]["style"]["scale"] == 3
    assert any(c.endswith("cells") or c == "Cells with a vector" for c in body["categories"])
    choice = public["polar"]["choices"][0]
    changed = _ok(client.post("/plugins/scimap/api/overlay/polar", json={"from": choice}))["overlay"]
    assert changed["polar"]["from"] == choice and choice in changed["title"]
    body = overlay_module.provider(ds)["scimap"]
    assert body["layers"][0]["url"] != url
    # Out-of-range values are kept in range; an unknown Toward is no choice (the strongest pair is shown).
    changed = _ok(client.post("/plugins/scimap/api/overlay/polar", json={"scale": 99, "to": "nope"}))["overlay"]
    assert changed["polar"]["scale"] == 4.0 and changed["polar"]["to"] is None
    _ok(client.delete("/plugins/scimap/api/overlay"))
    assert client.post("/plugins/scimap/api/overlay/polar", json={"scale": 1}).status_code == 400
