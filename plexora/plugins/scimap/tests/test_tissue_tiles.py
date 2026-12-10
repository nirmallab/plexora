"""The notebook's tissue viewer reads its image without the main viewer's one loaded project (server/tissue.py).

A synthetic project with a real pyramid, mask and cell table is prepared in a notebook over the HTTP routes the
page uses; the frame lines the working file's positions up with the image, a tile decodes to the 8-bit plane the
page's colourise pass expects, the mask comes back as exact labels, and none of it loads a project into
`data_model`, which would reload the user's open project.
"""

from __future__ import annotations

import io
import time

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


def test_edges_and_nearest_links_are_the_pairs_a_kd_tree_finds(prepared):
    from scipy.spatial import cKDTree

    client, nb, work, info = prepared
    image = work["images"][0]
    _cluster_id, label = _clustered(client, nb)
    coords = _unpack(client.get(f"{API}/{nb}/embedding/coords", query_string={"key": "spatial", "image": image}).data)
    xy = coords[1]["xy"].reshape(-1, 2)
    groups = _unpack(client.get(f"{API}/{nb}/embedding/color", query_string={"column": label}).data)
    codes = groups[1][next(iter(groups[1]))]

    meta, arrays = _unpack(client.get(f"{API}/{nb}/embedding/edges.bin",
                                      query_string={"image": image, "radius": 80}).data)
    pairs = arrays["pairs"].reshape(-1, 2)
    expected = cKDTree(xy).query_pairs(80, output_type="ndarray")
    assert meta["n"] == len(expected) == len(pairs)
    assert np.all(np.hypot(*(xy[pairs[:, 0]] - xy[pairs[:, 1]]).T) <= 80 + 1e-4)

    cats = groups[0]["categories"]
    meta, arrays = _unpack(client.get(f"{API}/{nb}/embedding/edges.bin", query_string={
        "image": image, "radius": 80, "column": label, "a": cats[0], "b": cats[1]}).data)
    pairs = arrays["pairs"].reshape(-1, 2)
    assert len(pairs) and np.all(codes[pairs[:, 0]] != codes[pairs[:, 1]])

    meta, arrays = _unpack(client.get(f"{API}/{nb}/embedding/links.bin", query_string={
        "image": image, "column": label, "source": cats[0], "target": cats[1]}).data)
    pairs, dist = arrays["pairs"].reshape(-1, 2), arrays["distance"]
    src = np.flatnonzero(codes == 0)
    dst = np.flatnonzero(codes == 1)
    want, _idx = cKDTree(xy[dst]).query(xy[src])
    assert meta["n"] == len(src) and np.allclose(np.sort(dist), np.sort(want), atol=1e-3)
    assert np.all(codes[pairs[:, 0]] == 0) and np.all(codes[pairs[:, 1]] == 1)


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
                  columns={}, layer="raw", log=None, x="X", y="Y", linked=True, graph={"radius": 30.0})
    overlay = next(v for v in views.CATALOGUE["interaction"] if v.id == "overlay")
    spec = views.spec("interaction", overlay, c, {"from": ["T"], "to": ["B"], "edges": True})
    assert spec["scatter"]["overlay"]["edges"] == {"column": "phenotype", "a": "T", "b": "B", "radius": 30.0}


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
