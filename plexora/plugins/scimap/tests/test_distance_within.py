"""Spatial distance's Within distance: how many cells of one type have another nearby, in bands, with each
image's numbers under the plot (SCIMAP Pro `pl.spatialDistance(kind="within")`, read from the stored distances)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, install, reading, results, views


def _work(path=None, images=("a", "b", "c"), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X"], "markers": ["m1"], "data_mode": "imaging",
            "columns": [{"name": "ct", "kind": "category", "n": 3, "categories": ["B", "Other", "T"]}], **extra}


EFF = {"label": "spatialDistance", "inputs": {"source": "ct"},
       "kwargs": {"phenotype": "ct", "summary": "median", "imageId": "imageid"}}
PAIR = {"pair_from": "T", "pair_to": "B", "reach": 10, "bin_count": 5}

needs = pytest.mark.skipif(not install.has_param("pl.spatialDistance", "maxDistance"),
                           reason="the installed SCIMAP Pro has no kind='within'")


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Every T sits a known distance from its own B, the pairs 1,000 apart. a: 1, 3, 5, 50. b: 9, 9, 50, 50 and 50.
    c holds T alone."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rows = []
    for image, gaps in (("a", (1, 3, 5, 50)), ("b", (9, 9, 50, 50, 50)), ("c", (None, None))):
        for i, gap in enumerate(gaps):
            rows.append((1000.0 * i, 0.0, image, "T"))
            if gap is not None:
                rows.append((1000.0 * i, float(gap), image, "B"))
        rows.append((500.0, 500.0, image, "Other"))
    obs = pd.DataFrame(rows, columns=["X_centroid", "Y_centroid", "imageid", "ct"])
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["ct"], obs["imageid"] = obs["ct"].astype("category"), obs["imageid"].astype("category")
    path = tmp_path_factory.mktemp("within") / "within.h5ad"
    ad.AnnData(X=np.zeros((len(obs), 1), dtype="float32"), obs=obs, var=pd.DataFrame(index=["m1"])).write_h5ad(path)
    adapter.execute(str(path), "sp.spatialDistance", {**EFF["kwargs"], "label": "spatialDistance"},
                    label="spatialDistance")
    return str(path)


def test_hidden_until_scimap_pro_has_it(monkeypatch):
    c = views.context("distance", EFF, _work())
    monkeypatch.setattr(views, "_distance_has", lambda name: False)
    assert "nearby" not in [v.id for v in views.offered("distance", c)]
    monkeypatch.setattr(views, "_distance_has", lambda name: True)
    assert "nearby" in [v.id for v in views.offered("distance", c)]


def test_settings_reach_scimap_pro_and_are_kept(monkeypatch):
    monkeypatch.setattr(views, "_distance_has", lambda name: True)
    c = views.context("distance", EFF, _work())
    view = views.find("distance", "nearby", c)
    assert set(view.controls) <= set(views.controls(c))
    kept = views.clean_opts({**PAIR, "band_value": "count"})
    assert set(kept) == {*PAIR, "band_value"}
    kw = views.spec("distance", view, c, kept)["kwargs"]
    assert (kw["distanceFrom"], kw["distanceTo"], kw["maxDistance"], kw["nBins"], kw["unit"]) == ("T", "B", 10, 5, "cell")
    assert isinstance(kw["nBins"], int)
    # Several images open on the mean share, one on the count; junk falls back to the defaults.
    assert views.spec("distance", view, c, PAIR)["kwargs"]["unit"] == "sample"
    one = views.context("distance", EFF, _work(images=("a",)))
    assert views.spec("distance", view, one, PAIR)["kwargs"]["unit"] == "cell"
    kw = views.spec("distance", view, c, {**PAIR, "reach": "junk", "bin_count": -4})["kwargs"]
    assert (kw["maxDistance"], kw["nBins"]) == (20, 10)


def test_it_opens_on_whole_numbers(monkeypatch):
    """29 px of 0.325 µm is 9.43 µm: ten bins of 1 µm, never of 0.942508 (owner, 2026-12-28)."""
    monkeypatch.setattr(views, "_distance_has", lambda name: True)
    c = views.context("distance", EFF, _work())
    for far, opens in ((9.42508, (10, 10)), (20, (20, 10)), (14, (14, 7)), (9, (9, 9)), (12, (12, 12)), (30, (30, 6)), (47.3, (50, 10)),
                       (100, (100, 10)), (3.2, (4, 4)), (1, (1, 10)), (None, (20, 10))):
        c.own_reach = far
        assert views.whole_bins(c) == opens, far
        view = views.find("distance", "nearby", c)
        assert (view.defaults["reach"](c), view.defaults["bin_count"](c)) == opens


def test_the_reach_is_in_microns_where_the_pixel_size_is_known(monkeypatch):
    monkeypatch.setattr(views, "_distance_has", lambda name: True)
    c = views.context("distance", EFF, _work())
    view = views.find("distance", "nearby", c)
    c.unit, c.um_per_px = "px", 0.325
    made = views.spec("distance", view, c, PAIR)
    assert made["kwargs"]["micronsPerUnit"] == 0.325 and "within 10 µm of" in made["title"]
    c.unit, c.um_per_px = "px", None
    made = views.spec("distance", view, c, PAIR)
    assert made["kwargs"]["micronsPerUnit"] is None and made["kwargs"]["distanceUnit"] == "px"
    c.unit, c.um_per_px = "µm", 0.325  # stored in µm already: never scaled twice
    assert views.spec("distance", view, c, PAIR)["kwargs"]["micronsPerUnit"] is None


@needs
def test_the_numbers_of_every_image(tissue):
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", PAIR)
    assert "error" not in entry, entry.get("error")
    table = entry["table"]
    shown = [col["label"] for col in table["columns"] if not col.get("hidden")]
    assert shown == ["Image", "T", "B", "Within 10 px", "% within 10 px", "Mean distance (px)"]
    assert [col["label"] for col in table["columns"] if col.get("hidden")] == ["0–2 px", "2–4 px", "4–6 px", "6–8 px", "8–10 px"]
    rows = {row[0]: row[1:] for row in table["rows"]}
    assert rows["a"] == [4, 4, 3, 75.0, 14.75, 1, 1, 1, 0, 0]
    assert rows["b"] == [5, 5, 2, 40.0, pytest.approx(33.6), 0, 0, 0, 0, 2]
    assert rows["c"][:5] == [2, 0, 0, None, None]  # no B: not a zero
    bars = next(t for t in entry["figure"]["data"] if t["type"] == "bar")
    assert list(figures._decode(bars["y"])) == pytest.approx([12.5, 12.5, 12.5, 0, 20])
    assert entry["note"] == "57.5% within 10 px, the mean of 2 images"


@needs
def test_one_image_reads_as_a_count(tissue):
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", {**PAIR, "images": ["a"], "band_value": "count"})
    assert entry["title"] == "T within 10 px of the nearest B in a"
    assert entry["note"] == "3 of 4 within 10 px (75%)"
    assert [row[0] for row in entry["table"]["rows"]] == ["a"]


@needs
def test_every_cell_type_as_the_target_asks_for_one(tissue):
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", {**PAIR, "pair_to": views.ALL_KINDS})
    assert entry["unavailable"] == "Choose the cell type to measure to." and "figure" not in entry


@needs
def test_a_type_to_itself_and_from_every_cell(tissue):
    same = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", {**PAIR, "pair_from": "B"})
    assert "error" not in same and [col["label"] for col in same["table"]["columns"]][:2] == ["Image", "B"]
    assert [col["key"] for col in same["table"]["columns"]].count("targets") == 0
    every = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", {**PAIR, "pair_from": views.ALL_KINDS})
    assert "error" not in every and every["title"].startswith("Cells within 10 px")


@needs
def test_in_your_result_says_the_pair_on_show(tissue):
    body = results.distance(tissue, "spatialDistance", "ct", _work(tissue))
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", PAIR)
    said = [s["text"] for s in reading.in_result("distance", "nearby", body, opts=PAIR, entry=entry, mode="imaging")]
    assert said[0] == "58% of T have B within 10 px, the mean of 2 images."
    assert said[1].startswith("From 40") and said[1].endswith("in a.")
    assert any(s.startswith("The share follows how many B") for s in said)
    one = {**PAIR, "images": ["a"]}
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", one)
    said = [s["text"] for s in reading.in_result("distance", "nearby", body, opts=one, entry=entry, mode="imaging")]
    assert said[0] == "3 of 4 T (75%) have B within 10 px."


@needs
def test_the_download_is_the_same_plot(tissue):
    data, name = figures.export("distance", EFF, tissue, _work(tissue), "nearby", "png", view="nearby", opts=PAIR)
    assert data[:4] == b"\x89PNG" and name == "spatialDistance_nearby.png"


def test_own_bins_are_read_as_typed_and_nothing_else():
    assert views.own_bins({"band_edges": "50, 10 20;20"}) == [10, 20, 50]
    assert views.own_bins({"band_edges": "junk, -3, 0, 12.5"}) == [12.5]
    assert views.own_bins({}) == [] and views.own_bins({"band_edges": ""}) == []


@pytest.mark.skipif(not install.has_param("pl.spatialDistance", "bands"), reason="the installed SCIMAP Pro has equal bins alone")
def test_bins_of_your_own(tissue):
    opts = views.clean_opts({**PAIR, "band_edges": "2, 5, 10"})
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", opts)
    assert "error" not in entry, entry.get("error")
    table = entry["table"]
    assert [col["label"] for col in table["columns"] if col.get("hidden")] == ["0–2 px", "2–5 px", "5–10 px"]
    rows = {row[0]: row[1:] for row in table["rows"]}
    assert rows["a"][2:] == [3, 75.0, 14.75, 1, 1, 1]  # 1, 3 and 5: a bin starts at its near edge
    # A distance past the last bin moves how far counts, whatever Within was.
    entry = figures.draw("distance", EFF, tissue, _work(tissue), "nearby", {**opts, "band_edges": "20, 60"})
    assert "within 60 px" in entry["title"] and {r[0]: r[3] for r in entry["table"]["rows"]}["a"] == 4


def test_the_bins_and_the_table_download_are_on_the_plot():
    static = views.__file__.replace("server/views.py", "static/")
    read = lambda name: open(static + name, encoding="utf-8").read()  # noqa: E731
    page, side, bins = read("scimapViews.js"), read("scimapInspector.js"), read("scimapBins.js")
    assert "binsButton(s, p, k, c)" in page and 'c.type === "bins"' in side
    assert page.count("tableUnder(s, p, entry.table)") == 2 and '"Download table"' in page
    assert "band_edges: null" in bins and "reach: far, bin_count: n" in bins
