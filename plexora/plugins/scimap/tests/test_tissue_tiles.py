"""The notebook's tissue viewer reads its image without the main viewer's one loaded project (server/tissue.py).

A synthetic project with a real pyramid, mask and cell table is prepared in a notebook over the HTTP routes the
page uses; the frame lines the working file's positions up with the image, a tile decodes to the 8-bit plane the
page's colourise pass expects, the mask comes back as exact labels, and none of it loads a project into
`data_model`, which would reload the user's open project.
"""

from __future__ import annotations

import io
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import plexora
from plexora.server import plugins as plugin_registry
from tests.agent_fixtures import make_synthetic_project
from tests.helpers import use_data_root

pytest.importorskip("scimappro")

API = "/plugins/scimap/api/notebooks"


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import runner, tissue

    deadline = time.time() + 120
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)
    use_data_root(monkeypatch, tmp_path)
    tissue.clear()
    info = make_synthetic_project(tmp_path, name="synth")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    client = plexora.app.test_client()
    made = _ok(client.post(API, json={"kind": "project", "ref": "synth"}))
    nb = made["notebook_id"]
    cell = made["view"]["notebook"]["cells"][0]["id"]
    _ok(client.post(f"{API}/{nb}/cells/{cell}/run", json={}))
    deadline = time.time() + 300
    while time.time() < deadline:
        view = _ok(client.get(f"{API}/{nb}"))["view"]
        state = next(c for c in view["notebook"]["cells"] if c["id"] == cell)["state"]
        if state not in ("queued", "running"):
            break
        time.sleep(0.2)
    assert state == "done"
    yield client, nb, view["working"], info
    tissue.clear()


def _frame(client, nb, image):
    return _ok(client.get(f"{API}/{nb}/tissue/frame", query_string={"image": image}))["frame"]


def test_the_frame_lines_the_cells_up_with_the_image_and_names_every_channel(prepared):
    client, nb, work, info = prepared
    image = work["images"][0]
    frame = _frame(client, nb, image)
    assert not frame.get("none"), frame
    assert frame["project"] == "synth" and frame["width"] == 512 and frame["height"] == 512
    assert frame["channels"] == ["DNA", "CD8"] and frame["mask"] is True and frame["kind"] == "fluorescence"
    ax, bx, ay, by = frame["transform"]
    # The table is in the image's own pixels: the identity, to well under a pixel.
    assert abs(ax - 1) < 1e-6 and abs(ay - 1) < 1e-6 and abs(bx) < 1e-3 and abs(by) < 1e-3
    assert frame["error_px"] < 0.5 and frame["version"]
    for name in ("DNA", "CD8"):
        w = frame["windows"][name]
        assert w["qmin"] <= w["lo"] < w["hi"] <= w["qmax"]
    # The second answer is the cached one, and the same.
    assert _frame(client, nb, image) == frame


def test_a_tile_is_the_8_bit_plane_over_the_channels_window_and_is_cached_by_its_version(prepared):
    from PIL import Image

    client, nb, work, info = prepared
    frame = _frame(client, nb, work["images"][0])
    full = 9  # ceil(log2(512))
    url = f"{API}/{nb}/tissue/tile/synth/{full}/0_0.webp"
    response = client.get(url, query_string={"ch": "CD8", "c": frame["version"]})
    assert response.status_code == 200 and response.mimetype == "image/webp"
    assert "immutable" in response.headers["Cache-Control"]
    plane = np.asarray(Image.open(io.BytesIO(response.data)).convert("L"))
    assert plane.shape == (512, 512)
    # Quantised over the window: the bright blobs reach the top of the byte range, the background stays low.
    w = frame["windows"]["CD8"]
    expected = np.clip((info["image"][1] - w["qmin"]) / (w["qmax"] - w["qmin"]) * 255, 0, 255)
    assert np.abs(plane.astype(float) - expected).mean() < 3.0
    # Without the version the browser asks again (no-cache), with an ETag.
    again = client.get(url, query_string={"ch": "CD8"})
    assert "no-cache" in again.headers["Cache-Control"] and again.headers["ETag"]
    # A coarser level is the whole image in one smaller tile.
    small = client.get(f"{API}/{nb}/tissue/tile/synth/{full - 2}/0_0.webp", query_string={"ch": "DNA"})
    assert Image.open(io.BytesIO(small.data)).size == (128, 128)
    assert client.get(f"{API}/{nb}/tissue/tile/synth/{full}/3_0.webp", query_string={"ch": "DNA"}).status_code != 200


def test_label_tiles_are_the_exact_mask_and_are_served_past_full_resolution(prepared):
    from PIL import Image

    client, nb, work, info = prepared
    _frame(client, nb, work["images"][0])
    full = 9
    response = client.get(f"{API}/{nb}/tissue/labels/synth/{full}/0_0.png")
    assert response.status_code == 200 and response.mimetype == "image/png"
    rgba = np.asarray(Image.open(io.BytesIO(response.data)).convert("RGBA"))
    labels = rgba[..., 0].astype(np.uint32) | (rgba[..., 1].astype(np.uint32) << 8) \
        | (rgba[..., 2].astype(np.uint32) << 16) | (rgba[..., 3].astype(np.uint32) << 24)
    assert np.array_equal(labels, info["labels"].astype(np.uint32))
    # Two levels past full resolution: a quarter of the image, each mask pixel drawn 4x4.
    deep = client.get(f"{API}/{nb}/tissue/labels/synth/{full + 2}/0_0.png")
    rgba = np.asarray(Image.open(io.BytesIO(deep.data)).convert("RGBA"))
    assert rgba.shape[:2] == (512, 512)
    assert np.array_equal(rgba[::4, ::4, 0], info["labels"][:128, :128].astype(np.uint32) & 255)
    # Zoomed out, the mask is served too (as the main viewer serves it, every level): each tile pixel the label of
    # every 8th mask pixel, so Outlines and Filled draw the cells at any zoom.
    far = client.get(f"{API}/{nb}/tissue/labels/synth/{full - 3}/0_0.png")
    assert far.status_code == 200
    rgba = np.asarray(Image.open(io.BytesIO(far.data)).convert("RGBA"))
    h, w = info["labels"].shape
    assert np.array_equal(rgba[:len(range(0, h, 8)), :len(range(0, w, 8)), 0],
                          info["labels"][::8, ::8].astype(np.uint32) & 255)


def test_nothing_here_loads_a_project_into_the_main_viewers_one_slot(prepared):
    from plexora.server.models import data_model

    client, nb, work, info = prepared
    before = getattr(data_model, "_loaded_source", None)
    frame = _frame(client, nb, work["images"][0])
    client.get(f"{API}/{nb}/tissue/tile/synth/9/0_0.webp", query_string={"ch": "DNA", "c": frame["version"]})
    client.get(f"{API}/{nb}/tissue/labels/synth/9/0_0.png")
    assert getattr(data_model, "_loaded_source", None) == before


def test_a_tile_url_never_reads_a_project_the_notebook_does_not_hold(prepared, tmp_path):
    client, nb, work, info = prepared
    make_synthetic_project(tmp_path, name="other", seed=3)
    response = client.get(f"{API}/{nb}/tissue/tile/other/9/0_0.webp", query_string={"ch": "DNA"})
    assert response.status_code != 200
    assert client.get(f"{API}/{nb}/tissue/frame", query_string={"image": "nowhere"}).status_code != 200


def test_a_warm_tile_is_quick(prepared):
    client, nb, work, info = prepared
    frame = _frame(client, nb, work["images"][0])
    url = f"{API}/{nb}/tissue/tile/synth/9/0_0.webp"
    client.get(url, query_string={"ch": "CD8", "c": frame["version"]})
    from plexora.plugins.scimap.server import tissue

    tissue._TILES.clear()  # noqa: SLF001 - the read and encode, not the byte cache
    started = time.perf_counter()
    client.get(url, query_string={"ch": "CD8", "c": frame["version"]})
    assert (time.perf_counter() - started) < 0.25


def _unpack(data):
    import json
    import struct

    assert data[:4] == b"PXB1"
    (n,) = struct.unpack("<I", data[4:8])
    meta = json.loads(data[8:8 + n])
    base = 8 + n
    arrays = {a["name"]: np.frombuffer(data, dtype=a["dtype"], count=a["length"], offset=base + a["offset"])
              for a in meta["arrays"]}
    return meta, arrays


def _clustered(client, nb):
    """A k-means step (k=2) run on the notebook: `(cell id, its label column)`."""
    cluster = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": "cluster",
                                                             "params": {"method": "kmeans", "k": 2}}]}))["created"][0]
    _ok(client.post(f"{API}/{nb}/cells/{cluster}/run", json={}))
    deadline = time.time() + 300
    while time.time() < deadline:
        view = _ok(client.get(f"{API}/{nb}"))["view"]
        state = next(c for c in view["notebook"]["cells"] if c["id"] == cluster)["state"]
        if state not in ("queued", "running"):
            break
        time.sleep(0.2)
    assert state == "done"
    return cluster, next(c for c in view["notebook"]["cells"] if c["id"] == cluster)["run"]["effective"]["label"]


def _ran(client, nb, tool, params):
    """A step added and run: its id and effective call."""
    cid = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": tool,
                                                         "params": params}]}))["created"][0]
    _ok(client.post(f"{API}/{nb}/cells/{cid}/run", json={}))
    deadline = time.time() + 300
    while time.time() < deadline:
        view = _ok(client.get(f"{API}/{nb}"))["view"]
        cell = next(c for c in view["notebook"]["cells"] if c["id"] == cid)
        if cell["state"] not in ("queued", "running"):
            break
        time.sleep(0.2)
    assert cell["state"] == "done", cell
    return cid, cell["run"]["effective"]


def test_a_pair_on_the_tissue_is_what_the_step_scored(prepared):
    """Cell-cell interaction: the edges of the pair are the step's own (their count is the `observed` it stored);
    Spatial distance: each line's length is the distance the step stored for that cell."""
    import h5py
    from anndata.io import read_elem

    client, nb, work, info = prepared
    image = work["images"][0]
    _cluster_id, label = _clustered(client, nb)
    coords = _unpack(client.get(f"{API}/{nb}/embedding/coords", query_string={"key": "spatial", "image": image}).data)
    xy = coords[1]["xy"].reshape(-1, 2)
    groups = _unpack(client.get(f"{API}/{nb}/embedding/color", query_string={"column": label}).data)
    codes = groups[1][next(iter(groups[1]))]
    cats = groups[0]["categories"]

    cid, eff = _ran(client, nb, "interaction", {"source": label, "radius": 80, "permutations": 10})
    got = client.get(f"{API}/{nb}/cells/{cid}/pair.bin", query_string={"image": image, "from": cats[0],
                                                                         "to": cats[1]})
    meta, arrays = _unpack(got.data)
    with h5py.File(work["path"], "r") as f:
        stored = read_elem(f["uns"][eff["label"]])
    row = stored[(stored["image"].astype(str) == str(image)) & (stored["phenotype"].astype(str) == cats[0])
                 & (stored["neighbour_phenotype"].astype(str) == cats[1])]
    assert meta["observed"] == int(row["observed"].iloc[0]) > 0
    pairs = arrays["pairs"].reshape(-1, 2)
    assert meta["lines"] == len(pairs) == meta["observed"], "a radius graph: one line per scored pair of two types"
    assert np.all(np.hypot(*(xy[pairs[:, 0]] - xy[pairs[:, 1]]).T) <= 80 + 1e-4)
    ends = np.sort(codes[pairs], axis=1)
    assert np.all(ends == [0, 1])
    flag = arrays["flag"]
    from_ends = np.where(codes[pairs[:, 0]] == 0, pairs[:, 0], pairs[:, 1])
    assert int(((flag & 4) > 0).sum()) == meta["n_from_with"] == len(np.unique(from_ends))
    assert arrays["count"].sum() == meta["observed"]

    cid, eff = _ran(client, nb, "distance", {"source": label})
    meta, arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/pair.bin", query_string={
        "image": image, "from": cats[0], "to": cats[1], "lines": "1"}).data)
    pairs = arrays["pairs"].reshape(-1, 2)
    value = arrays["value"]
    assert meta["lines"] == len(pairs) == int(((arrays["flag"] & 1) > 0).sum())
    assert np.all(codes[pairs[:, 0]] == 0) and np.all(codes[pairs[:, 1]] == 1)
    assert np.allclose(np.hypot(*(xy[pairs[:, 0]] - xy[pairs[:, 1]]).T), value[pairs[:, 0]], atol=1e-3)
    # With no To: each cell's nearest other type, and that distance.
    meta, arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/pair.bin", query_string={
        "image": image, "from": cats[0]}).data)
    measured = (arrays["flag"] & 1) > 0
    assert np.all(arrays["near"][measured] == 1) and sum(meta["shares"]) == int(measured.sum())


def test_see_in_tissue_opens_the_viewer_with_the_same_pair(prepared):
    """The pair map's export: the viewer colours the same cells as the map (one label each, through Cell
    Explorer's annotation), and draws the step's own lines over the image, in the image's pixels."""
    from plexora import api
    from plexora.plugins.scimap.server import overlay as overlay_module

    client, nb, work, info = prepared
    _cluster_id, label = _clustered(client, nb)
    groups = _unpack(client.get(f"{API}/{nb}/embedding/color", query_string={"column": label}).data)
    a, b = groups[0]["categories"][:2]
    cid, _eff = _ran(client, nb, "interaction", {"source": label, "radius": 80, "permutations": 10})
    shown = _ok(client.post(f"{API}/{nb}/cells/{cid}/view", json={
        "pair": {"from": a, "to": b, "links": True, "density": False, "scale": "log", "stops": ["#000000"]}}))
    assert shown["annotation"] == "scimap"
    public = _ok(client.get("/plugins/scimap/api/overlay"))["overlay"]
    assert public["kind"] == "pair" and {k: public["pair"][k] for k in ("tool", "from", "to", "links", "density")} == {
        "tool": "interaction", "from": a, "to": b, "links": True, "density": False}
    # What the viewer's pair bar offers: every cell type for From and To, in the notebook's colours.
    assert a in public["pair"]["choices"] and b in public["pair"]["choices"] and public["pair"]["scale"] == "log"
    assert "work" not in public["pair"] and "effective" not in public["pair"]
    record = overlay_module.get()
    ds = api.project_data(shown["project"])
    body = overlay_module.provider(ds)["scimap"]
    values = [v for v in body["values"] if v is not None]
    assert f"{a}, next to {b}" in body["categories"] and set(body["categories"]) <= set(body["colors"])
    assert [layer["id"] for layer in body["layers"]] == ["links", "density"]
    assert body["layers"][0]["on"] is True and body["layers"][1]["on"] is False

    # The lines are the pair map's: as many as the step scored in the images this project shows.
    expected = 0
    for image in record["images_by_project"][shown["project"]]:
        meta, _arrays = _unpack(client.get(f"{API}/{nb}/cells/{cid}/pair.bin", query_string={
            "image": image, "from": a, "to": b}).data)
        expected += meta["lines"]
    got = client.get(f"/plugins/scimap/api/overlay/layer/links", query_string={"project": shown["project"]})
    lines = np.frombuffer(got.data, dtype=np.float32).reshape(-1, 4)
    assert len(lines) == expected > 0
    # Each line joins two cells within the radius the step scored (the table's pixels are the step's here).
    assert np.all(np.hypot(lines[:, 0] - lines[:, 2], lines[:, 1] - lines[:, 3]) <= 80 + 1e-3)
    # Every cell with a partner is in a colour of its type; the labelled cells are the map's flagged ones.
    with_partner = sum(1 for v in values if ", next to " in v)
    assert with_partner > 0
    density = client.get(f"/plugins/scimap/api/overlay/layer/density", query_string={"project": shown["project"]})
    assert np.frombuffer(density.data, dtype=np.float32).size % 3 == 0
    assert client.get("/plugins/scimap/api/overlay/layer/nope", query_string={"project": "x"}).status_code == 404
    # Every other cell is left to the image, as on the notebook's map: hidden at first, the legend can show it.
    if "Other" in body["categories"]:
        assert body["hidden"] == ["Other"]

    # The viewer's own pair bar: another To, Density on; the same record, drawn again with the new pair.
    changed = _ok(client.post("/plugins/scimap/api/overlay/pair", json={"from": b, "to": a, "density": True}))["overlay"]
    assert changed["pair"]["from"] == b and changed["pair"]["to"] == a and changed["pair"]["density"] is True
    assert changed["title"].endswith(f"{b} \u2192 {a}")
    assert overlay_module.get()["pair"]["range"] is None, "a colour range set for one pair goes with it"
    body = overlay_module.provider(ds)["scimap"]
    assert f"{b}, next to {a}" in body["categories"] and body["layers"][1]["on"] is True
    # A cell type the column does not hold is no side; with neither side left there is no pair to show.
    assert _ok(client.post("/plugins/scimap/api/overlay/pair", json={"to": "no such type"}))["overlay"]["pair"]["to"] is None
    assert client.post("/plugins/scimap/api/overlay/pair", json={"from": None, "to": None}).status_code == 400


def test_a_pair_map_opened_from_a_heatmap_keeps_the_way_back(prepared):
    """See in tissue keeps the heatmap it came from (`back`), saved with the panel, so a reload still returns."""
    client, nb, work, info = prepared
    _cluster_id, label = _clustered(client, nb)
    cid, _eff = _ran(client, nb, "interaction", {"source": label, "radius": 80, "permutations": 10})
    back = {"view": "matrix", "opts": {"order": "cluster"}}
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_views", "id": cid, "views": [
        {"id": "a", "view": "overlay", "opts": {"pair_from": "*", "pair_to": "*"}, "back": back}]}]}))
    figures = _ok(client.get(f"{API}/{nb}/cells/{cid}/figures"))["figures"]
    first = figures["figures"][0]
    assert first["view"] == "overlay" and first["back"]["view"] == "matrix"
    actions = next(v for v in figures["catalogue"]["views"] if v["id"] == "matrix")["actions"]
    assert actions[0]["label"] == "See in tissue" and actions[0]["view"] == "overlay" and actions[0]["pair"] is True
    # A back to a view the step does not have is dropped.
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "set_views", "id": cid, "views": [
        {"id": "a", "view": "overlay", "opts": {}, "back": {"view": "nope"}}]}]}))
    assert "back" not in _ok(client.get(f"{API}/{nb}/cells/{cid}/figures"))["figures"]["figures"][0]


def test_a_linked_step_offers_its_image_overlay_and_its_spec_says_how_to_draw_it(prepared):
    from plexora.plugins.scimap.server import views

    client, nb, work, info = prepared
    cluster, label = _clustered(client, nb)
    figures = _ok(client.get(f"{API}/{nb}/cells/{cluster}/figures"))["figures"]
    offered = [v["id"] for v in figures["catalogue"]["views"]]
    # One map of the tissue (owner, 2026-12-09): where an image is linked the overlay is the Tissue map.
    assert "overlay" in offered and "tissue" not in offered
    drawn = _ok(client.post(f"{API}/{nb}/cells/{cluster}/draw",
                            json={"view": "overlay", "opts": {"mask": "filled", "show": "image", "junk": 1}}))["figure"]
    scatter = drawn["scatter"]
    assert scatter["color"] == label and scatter["image"] == work["images"][0]
    assert scatter["overlay"]["mask"] == "filled" and scatter["overlay"]["show"] == "image"
    # A Tissue map kept from before opens as the overlay: the same map, its Image toggle off draws the cells alone.
    kept = _ok(client.post(f"{API}/{nb}/cells/{cluster}/draw", json={"view": "tissue", "opts": {}}))["figure"]
    assert kept["view"] == "overlay" and "overlay" in kept["scatter"]
    assert views.clean_opts({"mask": "outlines", "show": "both", "links": True, "nope": 1}) == {
        "mask": "outlines", "show": "both", "links": True}


def test_no_image_linked_no_image_overlay():
    from plexora.plugins.scimap.server import views

    groups = views.CATALOGUE["groups"]
    overlay = next(v for v in groups if v.id == "overlay")
    c = views.Ctx(tool="cluster", label="kmeans", source=None, image="imageid", images=["A"], markers=["CD3"],
                  columns={}, layer="raw", log=None, x="X_centroid", y="Y_centroid", group="kmeans")
    assert not overlay.when(c)
    c.linked = True
    assert overlay.when(c)
    spec = views.overlay_spec(overlay, c, {"mask": "nonsense", "range": ["1", "9"]})
    assert spec["mask"] == "outlines" and spec["show"] == "both" and spec["range"] == [1.0, 9.0]


def test_a_group_clicked_on_a_heatmap_is_shown_on_the_image(prepared):
    client, nb, work, info = prepared
    cluster, label = _clustered(client, nb)
    figures = _ok(client.get(f"{API}/{nb}/cells/{cluster}/figures"))["figures"]
    heatmap = next(v for v in figures["catalogue"]["views"] if v["id"] == "heatmap")
    show = [a for a in heatmap["actions"] if a.get("view") == "overlay"]
    assert show and show[0]["set"] == {"group": "y"}
    drawn = _ok(client.post(f"{API}/{nb}/cells/{cluster}/draw", json={"view": "overlay", "opts": {"group": "1"}}))
    assert drawn["figure"]["scatter"]["overlay"]["focus"] == "1"


def test_every_family_with_cells_in_place_has_an_overlay_and_each_reads_its_own_column():
    from plexora.plugins.scimap.server import views

    with_overlay = {f for f, vs in views.CATALOGUE.items() if any(v.id == "overlay" for v in vs)}
    assert {"groups", "embedding", "composition", "expression", "distance", "interaction", "neighborhoods",
            "markers", "proximity", "aggregates", "hotspots", "gradients", "boundary", "quality", "svg",
            "nbh_labels"} <= with_overlay
    # No per-cell result, no overlay.
    assert not with_overlay & {"compare", "association", "survival", "mixed_model", "fold_change", "graph"}
    c = views.Ctx(tool="expression", label=None, source=None, image="imageid", images=["A"],
                  markers=["CD3", "CD8"], columns={}, layer="raw", log=None, x="X", y="Y", linked=True)
    overlay = next(v for v in views.CATALOGUE["expression"] if v.id == "overlay")
    spec = views.spec("expression", overlay, c, {"markerA": "CD8"})
    assert spec["scatter"]["color"] == "CD8" and spec["scatter"]["overlay"]["channels"] == ["CD8"]
    c = views.Ctx(tool="interaction", label="co", source="phenotype", image="imageid", images=["A"], markers=[],
                  columns={"phenotype": {"categories": ["B", "T"]}}, layer="raw", log=None, x="X", y="Y",
                  linked=True, graph={"radius": 30.0})
    overlay = next(v for v in views.CATALOGUE["interaction"] if v.id == "overlay")
    spec = views.spec("interaction", overlay, c, {"pair_from": "T", "pair_to": "B"})
    # The pair is read on the page from the step's own graph (server/pairs.py), not drawn from a second one.
    # Density on and each cell a dot, as a pair opens (owner, 2026-12-11).
    assert spec["scatter"]["pair"] == {"tool": "interaction", "from": "T", "to": "B", "links": True,
                                       "density": True, "unit": c.unit}
    assert spec["scatter"]["overlay"]["mask"] == "centroids"
    assert spec["scatter"]["overlay"]["edges"] is None
    # The pair's controls are drawn on the plot (scimapEmbed.js pair bar), so the sidebar leaves them out
    # (owner, 2026-12-11: no control in two places).
    shown = next(v for v in views.catalogue("interaction", c)["views"] if v["id"] == "overlay")
    assert set(shown["on_plot"]) == {"pair_from", "pair_to", "links", "pair_density", "image"}
    c = views.Ctx(tool="distance", label="d", source="phenotype", image="imageid", images=["A"], markers=[],
                  columns={"phenotype": {"categories": ["B", "T"]}}, layer="raw", log=None, x="X", y="Y",
                  linked=True)
    overlay = next(v for v in views.CATALOGUE["distance"] if v.id == "overlay")
    spec = views.spec("distance", overlay, c, {"pair_from": "T", "pair_to": "B"})
    # Nearest links on as a distance pair opens (owner, 2026-12-11); its Density (near cells, owner 2026-12-22) is
    # offered on the plot, off as it opens.
    assert spec["scatter"]["pair"]["links"] is True and spec["scatter"]["pair"]["density"] is False
    shown = next(v for v in views.catalogue("distance", c)["views"] if v["id"] == "overlay")
    assert set(shown["on_plot"]) == {"pair_from", "pair_to", "scale", "links", "pair_density", "image"}


def test_a_16_bit_plane_is_rescaled_whatever_its_byte_order_or_layout():
    """Orion's 16-bit reads reached the tile resize big-endian or strided, and Pillow refused the mode named for
    them ("Invalid mode for data type"): every tile of the image failed. The resize takes any dtype now."""
    import numpy as np

    from plexora.plugins.scimap.server import tissue

    base = (np.arange(64 * 48, dtype=np.uint16).reshape(64, 48) * 7)
    for plane in (base, base.astype(">u2"), base[:, ::2], np.asfortranarray(base)):
        out = tissue._fit_to(plane, 40, 30)  # noqa: SLF001
        assert out.shape == (30, 40)
        assert np.isfinite(out).all() and out.max() > 0


def test_the_viewers_distance_colours_skip_the_darkest_stops():
    """The main viewer draws a distance pair over the image: a record sent with viridis's or magma's own stops (an
    older page) is lifted on the server as the notebook's map lifts it, and lifting twice changes nothing."""
    from plexora.plugins.scimap.server import pairs

    magma = ["#000004", "#1c1044", "#4f127b", "#812581", "#b5367a", "#e55064", "#fb8761", "#fec287", "#fcfdbf"]
    lifted = pairs.lighter_stops(magma)
    assert lifted[0] != "#000004" and all(pairs._luminance(s) >= pairs.LIFT_LUMINANCE for s in lifted[:1])
    assert pairs.lighter_stops(lifted) == lifted
    assert len(pairs.lighter_stops(["#000000", "#010101", "#020202", "#030303"])) == 3


def test_near_to_far_keeps_its_red_over_the_image():
    """Near to far sits at one lightness (0.09-0.13), all under LIFT_LUMINANCE: the cut kept only its last four
    blue stops, so a distance over the image had no red for near (owner, 2026-12-22). An evenly lit map is whole:
    Near to far has its own lighter stops for a dark image, the page's the same, and lifting them again is no change."""
    from plexora.plugins.scimap.server import pairs, views

    stops = list(views.NEARNESS_STOPS)
    assert pairs.evenly_lit(stops)
    lit = pairs.lighter_stops(stops)
    assert lit == list(views.NEARNESS_LIT) and len(lit) == len(stops)
    assert min(map(pairs._luminance, lit)) > 2 * max(map(pairs._luminance, stops))
    assert pairs.lighter_stops(lit) == lit
    page = (Path(views.__file__).parents[1] / "static" / "scimapColormaps.js").read_text(encoding="utf-8")
    block = page.split("const NEARNESS_LIT = [")[1].split("]")[0]
    assert [s.strip().strip('"') for s in block.split(",")] == lit
    viridis = ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"]
    assert not pairs.evenly_lit(viridis) and pairs.lighter_stops(viridis)[0] != "#440154"


def test_an_interaction_pair_map_opens_on_the_most_enriched_pair(tmp_path):
    """The interaction's Image overlay opened on every cell type, which draws no pair. It opens on the pair of two
    named types with the highest median log ratio over the images where they met often enough (owner,
    2026-12-11); self pairs, Unknown and pairs that met under 10 times are not picked."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    rows = []
    for image, ratios in (("A", {("B", "B"): 5.0, ("T", "B"): 1.2, ("T", "Unknown"): 3.0, ("M", "T"): 0.4, ("M", "B"): 4.0}),
                          ("B", {("B", "B"): 5.0, ("T", "B"): 1.0, ("T", "Unknown"): 3.0, ("M", "T"): 0.8, ("M", "B"): 4.0})):
        for (a, b), r in ratios.items():
            rows.append({"image": image, "phenotype": a, "neighbour_phenotype": b, "observed": 3.0 if a == "M" and b == "B" else 50.0,
                         "expected": 10.0, "logRatio": r})
    data = ad.AnnData(np.zeros((2, 1), dtype=np.float32))
    data.uns["co"] = pd.DataFrame(rows)
    path = tmp_path / "w.h5ad"
    data.write_h5ad(path)
    assert results.interaction_top(str(path), "co") == ("T", "B")
    data.uns["co"] = pd.DataFrame([dict(r, logRatio=-1.0) for r in rows])
    data.write_h5ad(path)
    assert results.interaction_top(str(path), "co") is None


def test_a_distance_map_opens_on_the_pair_closest_against_chance(tmp_path):
    """The distance's Image overlay opened on every cell to the first cell type of the list. It opens on the pair of
    two named types closest against chance over the images with enough of the To type; not on a kind and itself, a
    pair with Unknown, or one met in a single image. Without shuffles it opens on every cell, as before."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results, views

    rows = [{"image": image, "source": a, "target": b, "log2Ratio": r, "nTarget": n}
            for image in "ABC"
            for a, b, r, n in (("B", "B", -5.0, 50), ("T", "B", -1.2, 50), ("T", "Unknown", -3.0, 50),
                               ("M", "T", -0.4, 50), ("M", "B", -4.0, 5))]
    rows.append({"image": "A", "source": "B", "target": "M", "log2Ratio": -6.0, "nTarget": 50})
    data = ad.AnnData(np.zeros((2, 1), dtype=np.float32))
    data.uns["d_null"] = pd.DataFrame(rows)
    path = tmp_path / "w.h5ad"
    data.write_h5ad(path)
    assert results.distance_top(str(path), "d") == ("T", "B")
    assert results.distance_top(str(path), "other") is None
    data.uns["d_null"] = pd.DataFrame([dict(r, log2Ratio=1.0) for r in rows])
    data.write_h5ad(path)
    assert results.distance_top(str(path), "d") is None

    c = SimpleNamespace(tool="distance", kinds=["B", "M", "T"], top_pair=("T", "B"))
    o = {"pair_from": "T", "pair_to": "B"}
    assert (views.pair_value(c, o, "pair_from"), views.pair_value(c, o, "pair_to")) == ("T", "B")
    old = dict(o, target="M")  # a map kept from before pairs: every cell to its Distance to
    assert (views.pair_value(c, old, "pair_from"), views.pair_value(c, old, "pair_to")) == (None, "M")


def test_a_figure_pdfs_scale_bar_and_legend_are_editable(tmp_path):
    """The Image overlay's PDF (scimapFigureFile.js): the map is one picture (embed.figureModel), and the scale bar
    and the legend are shapes and text, each on a named layer (optional content), so they can be edited (owner,
    2026-12-11: cells and links stay in the picture, as shapes they break on a large image)."""
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    pypdf = pytest.importorskip("pypdf")
    source = (Path(__file__).resolve().parents[1] / "static" / "scimapFigureFile.js").read_text(encoding="utf-8")
    out = tmp_path / "fig.pdf"
    script = """
        globalThis.window = globalThis;
        globalThis.document = { createElement: () => ({ getContext: () => ({ font: "", measureText: (s) => ({ width: s.length * 5 }) }) }) };
    """ + source + """
        const fig = { width: 300, height: 200, background: "#ffffff", layers: [
            { name: "Map", clip: [0, 0, 200, 200], items: [{ t: "rect", x: 0, y: 0, w: 200, h: 200, color: [0, 0, 0] }] },
            { name: "Scale bar", clip: [0, 0, 200, 200], items: [{ t: "rect", x: 16, y: 183, w: 50, h: 3, color: [255, 255, 255], alpha: 0.9 },
                { t: "text", x: 16, y: 180, text: "100 µm", size: 11.5, color: [255, 255, 255], baseline: "bottom" }] },
            { name: "Legend", clip: null, items: [{ t: "text", x: 210, y: 10, text: "B cell – CD4 T cell", size: 11.5, bold: true, color: [0, 0, 0], baseline: "top" },
                { t: "dots", xs: [215], ys: [36], r: 4.5, color: [92, 65, 231], alpha: 1 },
                { t: "lines", segs: [210, 60, 222, 60], color: [43, 50, 75], alpha: 0.8, width: 1.5 },
                { t: "ramp", x: 210, y: 80, w: 80, h: 8, stops: ["#000000", "#ffffff"] }] },
        ] };
        ScimapFigureFile.pdf(fig).then(async (blob) => {
            require("fs").writeFileSync(process.argv[2], Buffer.from(await blob.arrayBuffer()));
        });
    """
    done = subprocess.run([node, "-", str(out)], input=script, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    reader = pypdf.PdfReader(str(out))
    names = [o.get_object()["/Name"] for o in reader.trailer["/Root"]["/OCProperties"]["/OCGs"]]
    assert names == ["Map", "Scale bar", "Legend"]
    content = reader.pages[0].get_contents().get_data().decode("latin-1")
    assert "(100 \\265m) Tj" in content and "(B cell \\226 CD4 T cell) Tj" in content  # text, WinAnsi
    assert "/F2 " in content  # the legend's title in Helvetica-Bold
    assert content.count(" c h") == 1 and "\nS\n" in content  # a swatch and a line sample, as shapes
    text = reader.pages[0].extract_text()
    assert "100 µm" in text and "B cell" in text
