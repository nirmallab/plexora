"""WP13 (proposal C5, A9b): one WebGL scatter for every coordinate pair, the
download drawn from the same view spec, and the label carry-overs.

- OWNER-REQ-04 / D5: every tissue map, the PCA and the UMAP are the page's
  scatter over every cell (no 40,000 cap), with positions y down, equal
  aspect, one image and a scale in µm.
- OWNER-01 / INTERPRETATION-05 (A9b): the download draws what the page shows,
  sized from its item count and point size.
- Carry-overs: a second label keeps the first (WP10), label writes run on the
  runner (WP09), a typed name equal to an obsm key or a layer is a clash (WP08).

Each test names the finding it covers.
"""

from __future__ import annotations

import base64
import threading

import numpy as np
import pytest

from plexora.plugins.scimap.server import embedding, figures, notebooks, store, views, working
from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, _wait, client  # noqa: F401
from plexora.plugins.scimap.tests.test_view_spec import _ctx, _file, _spec, _work
from plexora.plugins.scimap.tests.test_working_files import _first, _idle, _obs

API = "/plugins/scimap/api/notebooks"


def _bits(mask):
    return np.packbits(mask, bitorder="little").tobytes()


# -- every scatter is the one scatter (no SCIMAP Pro needed) -------------------------


def test_owner_req_04_every_tissue_map_pca_and_umap_is_the_one_webgl_scatter():
    work = _work(["CD3", "CD20"], unit="um")
    work["images"] = ["a", "b"]
    work["columns"][0]["categories"] = ["a", "b"]
    maps = [("cluster", "tissue", _ctx("cluster", work, label="kmeans")),
            ("umap", "tissue", _ctx("umap", work, label="X_umap", display={"color": "kmeans"})),
            ("distance", "tissue", _ctx("distance", work, label="dist")),
            ("quality", "tissue", _ctx("quality", work, label="kmeans")),
            ("svg", "tissue", _ctx("svg", work, label="svg"))]
    for tool, view_id, c in maps:
        view = views.find(tool, view_id, c)
        assert view is not None and view.kind == "embedding", (tool, view_id)
        spec = _spec(tool, view_id, c, {"image": "b", "points": 2.0})
        kw, sc = spec["kwargs"], spec["scatter"]
        # Every cell: no 40,000 cap on the page or in the download.
        assert "maxPoints" not in kw, tool
        assert sc["key"] == embedding.SPATIAL and sc["image"] == "b" == kw["subset"][0]
        assert sc["y_down"] and sc["equal"] and sc["unit"] == "µm" and sc["points"] == 2.0
        assert sc["color"] == kw["colorBy"][0], tool
    # The same colour column on the page and in the download, chosen on the plot.
    c = _ctx("cluster", work, label="kmeans")
    spec = _spec("cluster", "tissue", c, {"color": "CD3"})
    assert spec["scatter"]["color"] == "CD3" == spec["kwargs"]["colorBy"][0]
    assert _spec("svg", "tissue", _ctx("svg", work, label="svg"))["scatter"]["layer"] == "log"
    # PCA: the first two components, named on the axes, every cell.
    pca = _spec("pca", "pca", _ctx("pca", work, label="pca"), {"color": "kmeans"})
    assert pca["scatter"]["key"] == "X_pca" and pca["scatter"]["dims"] == [0, 1]
    assert pca["scatter"]["axes"] == ["PC1", "PC2"] and pca["kwargs"]["colorBy"] == "kmeans"
    assert "maxPoints" not in pca["kwargs"] and not pca["scatter"]["y_down"]
    # UMAP: its own obsm key, colour as the step shows it.
    umap = _spec("umap", "embedding", _ctx("umap", work, label="X_umap", display={"color": "kmeans"}))
    assert umap["scatter"]["key"] == "X_umap" and umap["scatter"]["color"] == "kmeans"
    # The page gets the spec with the view, not a plotly figure.
    entry = figures.draw("cluster", {"label": "kmeans"}, "unused.h5ad", work, "tissue", {"image": "a"})
    assert entry["kind"] == "embedding" and entry["scatter"]["image"] == "a" and "figure" not in entry


def test_owner_req_04_the_scale_is_in_micrometres_when_the_unit_is_known():
    assert embedding.scale_of({"coordinate_unit": "um"}) == {"unit": "µm", "microns_per_unit": 1.0}
    assert embedding.scale_of({"pixel_size": {"p": 0.65}}) == {"unit": "px", "microns_per_unit": 0.65}
    assert embedding.scale_of({"pixel_size": {"p": 0.65, "q": 0.5}})["microns_per_unit"] is None
    assert embedding.scale_of({"coordinate_unit": "px", "microns_per_unit": 0.325})["microns_per_unit"] == 0.325


# -- A9b: the download is sized from the view spec ------------------------------------


def test_owner_01_interpretation_05_a_dot_plots_download_is_sized_from_its_items_and_point_size():
    work = _work([f"G{i}" for i in range(60)], mode="st-cell")
    c = _ctx("expression", work, source="kmeans")
    spec = _spec("expression", "dotplot", c, {"all": True})
    spec["kwargs"]["markers"] = [f"G{i}" for i in range(60)]
    one = figures.export_layout(spec, work, {"points": 1.0})
    two = figures.export_layout(spec, work, {"points": 2.0})
    # 60 genes never fall below the floor pitch: a dot is at least 9 pt wide
    # (it was 0.65 pt with 541 genes in a capped 7.2 in figure).
    assert one["pitch"] == figures.EXPORT_PITCH[0]
    assert one["maxDotSize"] >= (0.8 * figures.EXPORT_PITCH[0] * 72) ** 2 - 1e-6
    # The page's point size reaches the download (byte-identical before).
    assert two["maxDotSize"] == pytest.approx(4 * one["maxDotSize"], rel=1e-3)
    few = dict(spec, kwargs={**spec["kwargs"], "markers": ["G0", "G1", "G2"]})
    assert figures.export_layout(few, work, {})["pitch"] == figures.EXPORT_PITCH[1]
    # What the step's Advanced lines set is kept.
    set_by_hand = dict(spec, kwargs={**spec["kwargs"], "figsize": (4, 3)})
    assert "pitch" not in figures.export_layout(set_by_hand, work, {})


def test_owner_01_the_download_draws_what_the_page_shows_for_a_tissue_map(tmp_path, monkeypatch):
    path, genes = _file(tmp_path, n_genes=8)
    work = _work(genes, mode="st-cell")
    work["n_cells"] = 480
    eff = {"label": "kmeans"}
    page = figures.draw("cluster", eff, str(path), work, "tissue", {"image": "a", "points": 2.0, "color": "G1"})
    assert page["scatter"]["color"] == "G1" and page["scatter"]["image"] == "a"
    seen = []
    real = figures._call
    monkeypatch.setattr(figures, "_call", lambda spec, data, **kw: (seen.append(spec), real(spec, data, **kw))[1])
    data, name = figures.export("cluster", eff, str(path), work, "tissue", "png", view="tissue",
                                opts={"image": "a", "points": 2.0, "color": "G1"})
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    kw = seen[-1]["kwargs"]
    assert kw["colorBy"] == ["G1"] and kw["subset"] == ["a"]
    assert kw.get("maxPoints") is None  # every cell, as the page draws them
    # The tissue's own shape (500 x 500 here), 6 in wide; marker size x 2^2.
    assert kw["figsize"][0] == figures.MAP_WIDTH_IN and 5 <= kw["figsize"][1] <= 7
    plain = figures.export_layout(dict(seen[-1], kwargs={k: v for k, v in kw.items() if k != "s"}), work,
                                  {"points": 1.0})
    assert "s" not in plain and kw["s"] > 0


def test_interpretation_05_the_page_point_size_changes_the_downloaded_dot_plot(tmp_path):
    path, genes = _file(tmp_path)
    work = _work(genes, mode="st-cell")
    eff = {"inputs": {"source": "kmeans"}}
    one, _ = figures.export("expression", eff, str(path), work, "dotplot", "png", view="dotplot",
                            opts={"points": 1.0})
    two, _ = figures.export("expression", eff, str(path), work, "dotplot", "png", view="dotplot",
                            opts={"points": 2.0})
    assert one[:8] == two[:8] == b"\x89PNG\r\n\x1a\n"
    assert one != two  # byte-identical before WP13


# -- through a notebook ---------------------------------------------------------------


def test_owner_req_04_positions_are_every_cell_of_one_image_y_down(client):
    nb, _clus, _comp = _first(client)
    _idle()
    info = _ok(client.get(f"{API}/{nb}/embedding"))["embedding"]
    pos = info["positions"]
    assert pos and pos["key"] == "spatial" and pos["y_down"] and pos["equal"] and pos["images"]
    work = notebooks.work_of(store.load(nb))
    n = int(work["n_cells"])
    meta, arrays = unpack(client.get(f"{API}/{nb}/embedding/coords?key=spatial").data)
    xy = arrays["xy"].reshape(-1, 2)
    # Every cell, in working-file row order: a lasso here is the same bitmask as on the UMAP.
    assert xy.shape == (n, 2) and np.isfinite(xy).all() and meta["y_down"] and meta["equal"]
    x = np.asarray(_obs(work["path"], work.get("x_column") or "X_centroid"), dtype=float)
    assert np.allclose(xy[:, 0], x)
    image = pos["images"][-1]
    meta, arrays = unpack(client.get(f"{API}/{nb}/embedding/coords?key=spatial&image={image}").data)
    one = arrays["xy"].reshape(-1, 2)
    mine = np.asarray(_obs(work["path"], work["image_column"])).astype(str) == image
    assert one.shape == (n, 2) and np.isfinite(one[mine]).all() and np.isnan(one[~mine]).all()
    assert meta["image"] == image and meta["extent"][0] == pytest.approx(float(one[mine, 0].min()))
    assert meta["unit"] in ("µm", "px") and "microns_per_unit" in meta
    refused = client.get(f"{API}/{nb}/embedding/coords?key=spatial&image=nope")
    assert refused.status_code == 400 and "no image nope" in refused.get_json()["message"]
    # A marker read from a named layer, for a gene map on log values.
    marker = work["markers"][0]
    meta, arrays = unpack(client.get(f"{API}/{nb}/embedding/color?column={marker}&layer=raw").data)
    assert meta["kind"] == "number" and meta["layer"] == "raw" and arrays["values"].size == n


def test_owner_req_04_a_distance_map_is_coloured_by_the_stored_result(client):
    nb, _clus, _comp = _first(client)
    dist = _add(client, nb, "distance", {"source": "groups"})
    _run(client, nb, dist)
    _idle()
    view = _ok(client.get(f"{API}/{nb}"))["view"]
    step = next(c for c in view["notebook"]["cells"] if c["id"] == dist)
    label = (step["run"]["effective"] or {})["label"]
    work = notebooks.work_of(store.load(nb))
    meta, arrays = unpack(client.get(f"{API}/{nb}/embedding/color?column={label}:0").data)
    assert meta["kind"] == "number" and arrays["values"].size == int(work["n_cells"])
    assert np.isfinite(arrays["values"]).any()


def unpack(blob):
    import json
    import struct

    assert blob[:4] == b"PXB1"
    (length,) = struct.unpack("<I", blob[4:8])
    meta = json.loads(blob[8:8 + length])
    start = 8 + length
    arrays = {a["name"]: np.frombuffer(blob, dtype=a["dtype"], count=a["length"], offset=start + a["offset"])
              for a in meta["arrays"]}
    return meta, arrays


def test_carry_over_wp10_a_second_label_on_a_column_keeps_the_first(client):
    nb, _clus, _comp = _first(client)
    _idle()
    path = store.load(nb)["working"]["path"]
    n = int(notebooks.work_of(store.load(nb))["n_cells"])
    a = np.zeros(n, bool)
    a[:16] = True
    b = np.zeros(n, bool)
    b[16:40] = True
    post = lambda body: client.post(f"{API}/{nb}/labels", json=body)  # noqa: E731
    _ok(post({"column": "drawn", "label": "picked", "cells": base64.b64encode(_bits(a)).decode(), "new": True}))
    # A step reads the column between the two labels, as in the live walk.
    comp = _add(client, nb, "composition", {"source": "drawn"})
    _run(client, nb, comp)
    got = _ok(post({"column": "drawn", "label": "rest", "cells": base64.b64encode(_bits(b)).decode()}))["labels"]
    assert got["counts"] == {"picked": 16, "rest": 24}
    values = np.asarray(_obs(path, "drawn")).astype(str)
    assert (values[:16] == "picked").all() and (values[16:40] == "rest").all()
    assert not np.isin(values[40:], ["picked", "rest"]).any()


def test_carry_over_wp09_label_writes_run_on_the_runner(client, monkeypatch):
    nb, _clus, _comp = _first(client)
    _idle()
    n = int(notebooks.work_of(store.load(nb))["n_cells"])
    rows = np.zeros(n, bool)
    rows[:5] = True
    threads = []
    real = embedding._label_with_scimappro
    monkeypatch.setattr(embedding, "_label_with_scimappro",
                        lambda *a, **k: (threads.append(threading.current_thread().name), real(*a, **k))[1])
    out = notebooks.label_cells(nb, "hand", "tumour", _bits(rows))
    assert out["labelled"] == 5 and threads == ["scimap-runner"]
    notebooks.undo_label(nb)
    assert threads[1:] and set(threads) == {"scimap-runner"}
    # While a step writes the working file a label is refused at once, not queued for minutes.
    path = store.load(nb)["working"]["path"]
    with working.writing(path):
        with pytest.raises(notebooks.RunError, match="label when it finishes"):
            notebooks.label_cells(nb, "hand", "tumour", _bits(rows))


def test_carry_over_wp08_a_typed_name_equal_to_an_obsm_key_or_a_layer_is_a_clash(client):
    nb, _clus, _comp = _first(client)
    _idle()
    document = store.load(nb)
    work = dict(notebooks.work_of(document))
    work["obsm"] = list(work.get("obsm") or []) + ["X_umap"]
    work["layers"] = list(work.get("layers") or []) + ["log"]
    umap = {"id": "u1", "tool": "umap"}
    found = notebooks.clash(document, umap, work, {"key": "tl.umap", "label": "X_umap"})
    assert found and found["slot"] == "obsm" and found["kind"] == "imported"
    assert found["keep_both"] != "X_umap" and found["keep_both"].startswith("X_umap")
    norm = {"id": "n1", "tool": "normalize"}
    found = notebooks.clash(document, norm, work, {"key": "pp.normalizeTotal", "label": "log"})
    assert found and found["slot"] == "layers"
    # A free name, or an obs column name typed for an embedding, is no clash.
    assert notebooks.clash(document, umap, work, {"key": "tl.umap", "label": "X_umap2"}) is None
    assert notebooks.clash(document, umap, work, {"key": "tl.umap", "label": "groups"}) is None
