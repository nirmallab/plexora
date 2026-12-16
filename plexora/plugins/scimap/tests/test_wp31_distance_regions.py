"""WP31: Spatial distance and the region steps.

- With shuffles, Spatial distance opens on "Against chance" (log2 observed /
  expected, diverging); the µm matrix is the second view; the colour bar names
  its unit; the download is in natural order on the page's sequential map
  (INTERPRETATION-R5-07, BEGINNER-R5-10, INTERPRETATION-R5-05).
- The reading guide matches the headline; no µm sentence on px data
  (BIOLOGIST-R5-03).
- The distance headline names pairs above the kind size floor, with counts
  (INTERPRETATION-R5-01).
- Expression between regions: counts on spatial RNA, mean log intensity on
  imaging, paired by image, the replicate from the shared resolver
  (COMPUTATIONAL-07, COMPUTATIONAL-R5-03); offered on imaging with regions
  (BIOLOGIST-17); a Cell labels field, pinned and named (DEFENDER-R2-01).
- Cell types by region: bars by default, a reading guide, a hypothesis line,
  the hand-drawn note on viewer regions, and "compare by category or by
  region name?" (BIOLOGIST-R5-12).
- Cell-level p in the SVG and region tables is headed "ranks only"
  (COMPUTATIONAL-R5-07).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, headlines, notebooks, reading, results, tools, views

OK = {"installed": True, "compatible": True}


@pytest.fixture
def roles(monkeypatch):
    now = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


def _work(path=None, images=("i0", "i1"), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["raw", "X"], "markers": ["m1", "m2"], "data_mode": "imaging",
            "columns": [{"name": "ct", "kind": "category", "n": 4, "categories": ["0", "1", "2", "10"]},
                        {"name": "ROI", "kind": "category", "n": 2}, {"name": "ROI_name", "kind": "category", "n": 3}],
            **extra}


# -- Spatial distance: views ----------------------------------------------------------------------


def _distance_eff(n_perms):
    kwargs = {"phenotype": "ct", "summary": "median", "imageId": "imageid"}
    if n_perms:
        kwargs["nPerms"] = n_perms
    return {"label": "spatialDistance", "inputs": {"source": "ct"}, "kwargs": kwargs}


def test_interpretation_r5_07_with_shuffles_the_step_opens_against_chance():
    c = views.context("distance", _distance_eff(20), _work())
    assert views.primary("distance", c).id == "chance"
    assert [v.id for v in views.offered("distance", c)][:2] == ["chance", "matrix"]
    spec = views.spec("distance", views.find("distance", "chance", c), c, {})
    assert spec["kwargs"]["value"] == "chance" and "observed / expected" in spec["title"]
    # Without shuffles there is nothing to compare with: the distance matrix, as before.
    c = views.context("distance", _distance_eff(0), _work())
    assert views.primary("distance", c).id == "matrix"
    assert "chance" not in {v.id for v in views.offered("distance", c)}


def test_interpretation_r5_05_beginner_r5_10_distance_matrix_names_its_unit_on_a_sequential_map():
    c = views.context("distance", _distance_eff(20), _work(coordinate_unit="um"))
    for view_id in ("matrix", "byimage"):
        kw = views.spec("distance", views.find("distance", view_id, c), c, {})["kwargs"]
        # Red near, blue far (owner, 2026-12-16): Plexora's own map, registered for the download.
        assert kw["cmap"] == "plexora_nearness" and kw["distanceUnit"] == "µm", view_id
    kw = views.spec("distance", views.find("distance", "chance", c), c, {})["kwargs"]
    # Signed and diverging at 0, reversed so closer than chance is red, as on neighbors against chance.
    assert kw["cmap"] == "RdBu"


@pytest.fixture(scope="module")
def spaced(tmp_path_factory):
    """Two images, kinds 0, 1, 2 and a rare 10, distances with 10 shuffles."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(3)
    frames = []
    for k in range(2):
        n = 600
        x, y = rng.uniform(0, 500, n), rng.uniform(0, 500, n)
        kind = np.where(x < 250, "0", "1").astype(object)
        kind[rng.random(n) < 0.25] = "2"
        kind[rng.choice(n, 12, replace=False)] = "10"
        frames.append(pd.DataFrame({"X_centroid": x, "Y_centroid": y, "imageid": f"i{k}", "ct": kind}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["ct"] = obs["ct"].astype("category")
    obs["imageid"] = obs["imageid"].astype("category")
    path = tmp_path_factory.mktemp("spaced") / "spaced.h5ad"
    ad.AnnData(X=rng.random((len(obs), 2)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2"])).write_h5ad(path)
    adapter.execute(str(path), "sp.spatialDistance",
                    {"phenotype": "ct", "summary": "median", "imageId": "imageid", "nPerms": 10,
                     "label": "spatialDistance"}, label="spatialDistance")
    return str(path)


def test_interpretation_r5_07_the_page_draws_the_ratio_the_headline_quotes(spaced):
    eff = {**_distance_eff(10), "display": {}}
    work = _work(spaced)
    drawn = figures.draw("distance", eff, spaced, work, "chance")
    assert "error" not in drawn, drawn.get("error")
    # The values' heatmap: kind 10 has 12 cells an image, under the 20 a pair needs, so a grey "not measured"
    # layer (hatched, "too few cells to measure") sits under it.
    trace = next(t for t in drawn["figure"]["data"] if t.get("colorbar"))
    assert "observed / expected" in str(trace.get("colorbar"))
    body = results.distance(spaced, "spatialDistance", "ct", work)
    pair = next(p for p in body["null"] if p["from"] == "0" and p["to"] == "1")
    z = dict(zip([str(v) for v in trace["y"]], trace["z"])) if isinstance(trace.get("z"), list) else None
    if z is not None:  # the page matrix holds the very medians the headline reads
        row = z["0"]
        assert row[[str(v) for v in trace["x"]].index("1")] == pytest.approx(pair["log_ratio"], abs=1e-6)


def test_interpretation_r5_05_download_in_natural_order_on_the_pages_map(spaced, tmp_path):
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    c = views.context("distance", _distance_eff(10), _work(spaced))
    spec = views.spec("distance", views.find("distance", "matrix", c), c, {})
    kw = {k: v for k, v in spec["kwargs"].items() if v is not None}
    table = sm.pl.spatialDistance(spaced, show=False, verbose=False, returnData=True, **kw)
    assert [str(v) for v in table.index] == ["0", "1", "2", "10"]
    assert [str(v) for v in table.columns] == ["0", "1", "2", "10"]
    views.register_cmaps()  # as figures._call does before every download
    made = sm.pl.spatialDistance(spaced, show=False, verbose=False, returnFig=True, **kw)
    fig = made[0] if isinstance(made, tuple) else made
    image = fig.axes[0].images[0]
    assert image.cmap.name.startswith("plexora_nearness")
    assert any("distance" in ax.get_ylabel() and "(px)" in ax.get_ylabel() for ax in fig.axes)


# -- Spatial distance: reading guide and headline ---------------------------------------------------


def test_beginner_r5_10_biologist_r5_03_reading_guide_matches_the_headline():
    # Text audit 2026-12-06: Against chance says what its shuffle cannot separate; the matrix, which compares
    # nothing with chance, points to Against chance rather than claiming it shows more.
    assert "beyond shared compartments (the shuffle keeps where cells are" in \
        reading.for_view("distance", "chance", "imaging", "µm")["cannot_conclude"]
    assert "that is Against chance" in reading.for_view("distance", "matrix", "imaging", "µm")["cannot_conclude"]
    for view_id in ("chance", "matrix"):
        entry = reading.for_view("distance", view_id, "imaging", "µm")
        assert "no chance comparison" not in entry["cannot_conclude"]
        assert "µm" not in str(entry)
    px = reading.for_view("distance", "matrix", "imaging", "px")
    assert "pixel distances as microns" in px["mistakes"]
    assert "px" not in reading.for_view("distance", "matrix", "imaging", "µm")
    assert "microns" not in reading.for_view("distance", "matrix", "imaging", "µm")["mistakes"]


def test_biologist_r5_03_the_page_reads_the_guide_for_the_datas_unit():
    c = views.context("distance", _distance_eff(20), _work())
    body = {"run_id": "r1", "catalogue": views.catalogue("distance", c), "figures": []}
    out = notebooks._with_reading(body, {"tool": "distance"}, _work())
    matrix = next(v for v in out["catalogue"]["views"] if v["id"] == "matrix")
    assert "pixel distances as microns" in matrix["how_to_read"]["mistakes"]
    out = notebooks._with_reading(body, {"tool": "distance"}, _work(coordinate_unit="um"))
    matrix = next(v for v in out["catalogue"]["views"] if v["id"] == "matrix")
    assert "microns" not in matrix["how_to_read"]["mistakes"]


def test_interpretation_r5_01_distance_headline_names_large_kinds_with_counts():
    kinds = {"0": {"cells": 600, "large": True}, "1": {"cells": 500, "large": True},
             "10": {"cells": 24, "large": False}}
    pairs = [{"from": "0", "to": "1", "log_ratio": 0.5}, {"from": "0", "to": "0", "log_ratio": -0.3},
             {"from": "10", "to": "1", "log_ratio": -2.5}, {"from": "1", "to": "10", "log_ratio": 3.0}]
    made = headlines.distance(pairs, unit="µm", null=True, kinds=kinds)
    text = made["headline"]["strong"] + made["headline"]["rest"] + " ".join(n["text"] for n in made["notes"])
    assert made["headline"]["strong"].startswith("0 (600 cells) to the nearest other 0 cell")
    assert "farthest against chance: 0 (600 cells) to the nearest 1" in text
    assert "The most extreme pairs involve kinds under 50 cells; see the matrix." in text
    assert made["contract"]["kind_floor"]["below"] == ["10"]
    # Without shuffles the same floor and counts.
    raw = [{"from": "0", "to": "1", "distance": 12.0}, {"from": "1", "to": "10", "distance": 300.0},
           {"from": "1", "to": "0", "distance": 40.0}]
    made = headlines.distance(raw, unit="µm", null=False, kinds=kinds)
    assert "farthest: 1 (500 cells) to 0, 40 µm" in made["headline"]["rest"]
    assert "left out of this line" in made["notes"][0]["text"]


def test_interpretation_r5_01_distance_floor_is_a_step_setting_read_by_the_summary(spaced, roles):
    roles.update({"ct": "labels"})
    eff = tools.effective("distance", {"source": "ct", "shuffles": 10, "min_cells": 100, "min_share": 1},
                          _work(spaced), {"cells": []}, "c1")
    assert eff["display"]["headline_floor"] == {"cells": 100.0, "share": 1.0}
    body = results.summarize("distance", {**eff, "label": "spatialDistance"}, spaced, _work(spaced))
    assert body["kinds"]["10"]["large"] is False and body["kinds"]["0"]["large"] is True
    assert "cells)" in body["headline"]["strong"]


# -- Expression between regions --------------------------------------------------------------------


def _region_roles(roles):
    roles.update({"ROI": "regions", "ROI_name": "regions", "ct": "labels", "kmeans": "clusters"})


def test_computational_07_imaging_compares_mean_log_intensity_paired_by_image(roles):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    _region_roles(roles)
    eff = tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S", "by_type": False},
                          _work(), {"cells": []}, "c1")
    k = eff["kwargs"]
    assert k["aggregate"] == "mean" and k["pairBy"] == "imageid" and k["replicateBy"] == "imageid"
    assert k["layer"] == "log"  # logged first when there is no log layer
    assert any(b["key"] in ("pp.transform", "pp.log1p") for b in eff["before"])
    chips = tools.chips("region_expression", eff, _work())
    assert "Paired by imageid" in chips and "Mean intensity" in chips


def test_computational_07_spatial_rna_sums_counts_never_the_log_layer(roles):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    _region_roles(roles)
    work = _work(data_mode="st-cell", layers=["raw", "X", "normalized", "log"], matrix={"raw": "counts"})
    eff = tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S", "by_type": False},
                          work, {"cells": []}, "c1")
    k = eff["kwargs"]
    assert k["layer"] == "raw" and k["aggregate"] == "sum" and k["pairBy"] == "imageid"
    assert not eff["before"]
    # Logged values only: refused, never summed.
    with pytest.raises(ValueError, match="raw counts"):
        tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S", "by_type": False},
                        _work(data_mode="st-cell", layers=["X", "log"], raw=False, x_logged=True,
                              matrix={"X": "log"}), {"cells": []}, "c1")


def test_biologist_17_expression_between_regions_is_offered_on_imaging_with_regions(roles, monkeypatch):
    from plexora.plugins.scimap.server import graph, gates, install, modes, validate

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    monkeypatch.setattr(gates, "any_set", lambda document: True)
    _region_roles(roles)
    work = _work(images=["i0"])
    row = tools.availability("region_expression", {"cells": []}, work, OK)
    assert row["enabled"] is True, row
    assert "region_expression" not in modes.hidden({"facts": {"mode": "imaging"}})
    assert graph.offer("region_expression", graph.Context({"cells": []}, work, OK)).get("not_for") is None


def _done(tool, source, label):
    return {"id": f"c_{label}", "tool": tool, "run": {"status": "done", "effective": {
        "label": label, "inputs": {"source": source}}}}


def test_defender_r2_01_cell_labels_default_to_the_spatial_steps_and_are_pinned(roles):
    _region_roles(roles)
    roles.update({"celltypes_2": "labels"})
    document = {"cells": [_done("interaction", "ct", "spatialCooccurrence"),
                          _done("celltypes", None, "celltypes_2")]}
    work = _work()
    eff = tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S"}, work, document, "c1")
    # The latest labels are celltypes_2; the spatial steps read ct.
    assert eff["kwargs"]["cellType"] == "ct" and eff["inputs"]["labels"] == "ct"
    assert tools.pins("region_expression", {}, eff)["labels"] == "ct"
    chips = tools.chips("region_expression", eff, work)
    assert "By cell type: ct" in chips
    # Chosen: used as given; gone: said.
    eff = tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S",
                                                "labels": "celltypes_2"}, work, document, "c1")
    assert eff["kwargs"]["cellType"] == "celltypes_2"
    with pytest.raises(ValueError):
        tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S", "labels": "gone"},
                        work, document, "c1")
    # No spatial step yet: the latest, as before, now named.
    eff = tools.effective("region_expression", {"roi": "ROI", "target": "T", "reference": "S"}, work,
                          {"cells": [_done("celltypes", None, "celltypes_2")]}, "c1")
    assert eff["kwargs"]["cellType"] == "celltypes_2"
    field = next(f for f in tools.TOOLS["region_expression"]["fields"] if f["name"] == "labels")
    assert field["role"] == "labels" and field["kind"] == "column"


@pytest.fixture(scope="module")
def zoned(tmp_path_factory):
    """Three images, each with a Tumour and a Stroma region drawn in one category (Imported) and named;
    m1 is higher in every tumour; each image has its own level."""
    pytest.importorskip("scimappro")
    import anndata as ad

    rng = np.random.default_rng(0)
    rows, values = [], []
    for k in range(4):
        level = rng.normal(0, 2.0)
        for roi, up in (("Tumour", 0.4), ("Stroma", 0.0)):
            for _ in range(250):
                ct = "T" if (rng.random() < (0.7 if roi == "Tumour" else 0.3)) else "B"
                rows.append({"X_centroid": rng.uniform(0, 100) + (0 if roi == "Tumour" else 200),
                             "Y_centroid": rng.uniform(0, 100), "imageid": f"i{k}", "ROI": "Imported",
                             "ROI_name": roi, "ct": ct})
                values.append(np.exp([4.0 + level + up, 4.0 + level]) + rng.normal(0, 1.0, 2))
    obs = pd.DataFrame(rows)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in obs.columns:
        if obs[c].dtype == object:
            obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("zoned") / "zoned.h5ad"
    ad.AnnData(X=np.abs(np.asarray(values, dtype="float32")), obs=obs,
               var=pd.DataFrame(index=["m1", "m2"])).write_h5ad(path)
    return str(path)


def test_computational_07_imaging_region_expression_runs_paired_end_to_end(zoned, roles):
    from plexora.plugins.scimap.server import adapter

    _region_roles(roles)
    work = _work(zoned, images=["i0", "i1", "i2", "i3"], layers=["X"], raw=False)
    eff = tools.effective("region_expression", {"roi": "ROI", "by_name": "name", "target": "Tumour",
                                                "reference": "Stroma", "by_type": False}, work, {"cells": []}, "c1")
    assert eff["kwargs"]["roiColumn"] == "ROI_name"
    for step in eff["before"]:
        adapter.execute(zoned, step["key"], step["kwargs"], label=step.get("label"))
    adapter.execute(zoned, eff["key"], eff["kwargs"], label=eff["label"])
    body = results.summarize("region_expression", eff, zoned, work)
    params = results._uns_dict(zoned, f"{eff['label']}_params")
    assert params["paired"] in (True, 1) and params["aggregate"] == "mean" and int(params["nReplicates"]) == 4
    # The gene names survive the table (they are its index): the headline leads with m1, Tumour above Stroma.
    assert body["headline"]["strong"].startswith("m1: ") and "in Tumour vs Stroma" in body["headline"]["strong"]
    assert body["table"]["columns"][0]["key"] == "feature"
    assert body["unit"]["text"].startswith("4 images")


# -- Cell types by region ---------------------------------------------------------------------------


def test_biologist_r5_12_region_step_opens_on_bars_with_a_reading_guide_and_a_hypothesis():
    eff = {"label": "roiEnrichment", "inputs": {"source": "ct", "roi": "ROI"}, "kwargs": {"roi": "ROI"}}
    c = views.context("region_enrichment", eff, _work())
    view = views.primary("region_enrichment", c)
    assert view.id == "bars" and view.fn == "volcano"
    spec = views.spec("region_enrichment", view, c, {})
    assert spec["kwargs"]["kind"] == "bars" and spec["kwargs"]["groupBy"] == "roi"
    guide = reading.for_view("regions", "bars", "imaging")
    for words in ("fewer than 3 expected", "chosen by eye", "not independent"):
        assert words in str(guide), words
    line = reading.line("region_enrichment", {})
    assert line["kind"] == "hypothesis" and line["text"].startswith("Could mean")
    assert reading.check("regions") == []


def test_biologist_r5_12_viewer_regions_carry_the_hand_drawn_note(zoned):
    from plexora.plugins.scimap.server import adapter

    document = {"cells": [{"id": "c_r", "tool": "regions", "run": {"status": "done", "outputs": [
        "obs:ROI", "obs:ROI_name"], "effective": {"label": "ROI"}}}]}
    hand = notebooks.hand_drawn(document)
    assert {"ROI", "ROI_name"} <= hand
    adapter.execute(zoned, "sp.roiEnrichment", {"roi": "ROI_name", "feature": "ct", "imageId": "imageid",
                                                "perImage": True, "minCells": 10, "label": "roiEnrichment",
                                                "exclude": ["Outside", "No regions"]}, label="roiEnrichment")
    eff = {"label": "roiEnrichment", "inputs": {"roi": "ROI_name", "source": "ct"},
           "kwargs": {"roi": "ROI_name", "feature": "ct"}}
    work = _work(zoned, images=["i0", "i1", "i2", "i3"])
    body = results.summarize("region_enrichment", eff, zoned, work, hand=hand)
    assert body["contract"]["drawn_by_hand"] is True
    assert headlines.HAND_NOTE.rstrip(".") in body["unit"]["text"]
    # And the bars draw from the very table.
    drawn = figures.draw("region_enrichment", eff, zoned, work, "bars")
    assert "error" not in drawn, drawn.get("error")
    assert drawn["figure"]["data"][0]["type"] == "bar"


def test_biologist_r5_12_a_category_holding_named_regions_asks_category_or_name(zoned):
    from plexora.plugins.scimap.server import adapter

    adapter.execute(zoned, "sp.roiEnrichment", {"roi": "ROI", "feature": "ct", "imageId": "imageid",
                                                "perImage": True, "minCells": 10, "label": "roiByCategory",
                                                "exclude": ["Outside", "No regions"]}, label="roiByCategory")
    eff = {"label": "roiByCategory", "inputs": {"roi": "ROI", "source": "ct"}, "kwargs": {"roi": "ROI"}}
    body = results.summarize("region_enrichment", eff, zoned, _work(zoned, images=["i0", "i1", "i2", "i3"]))
    assert "Imported pools 2 named ROIs: set Compare by to ROI name to see each." in body["headline"]["rest"]
    assert body["contract"]["pooled_names"] == {"Imported": ["Stroma", "Tumour"]}
    field = next(f for f in tools.TOOLS["region_enrichment"]["fields"] if f["name"] == "by_name")
    assert [c[0] for c in field["choices"]] == ["category", "name"]


# -- COMPUTATIONAL-R5-07: cell-level p is headed as a ranking -------------------------------------


def test_computational_r5_07_region_table_heads_cell_level_p_as_ranks_only(zoned):
    from plexora.plugins.scimap.server import adapter

    # Its own run: the module's file is shared, and a parallel worker never ran the test that wrote this before.
    adapter.execute(zoned, "sp.roiEnrichment", {"roi": "ROI_name", "feature": "ct", "imageId": "imageid",
                                                "perImage": True, "minCells": 10, "label": "roiEnrichment",
                                                "exclude": ["Outside", "No regions"]}, label="roiEnrichment")
    eff = {"label": "roiEnrichment", "inputs": {"roi": "ROI_name", "source": "ct"},
           "kwargs": {"roi": "ROI_name", "feature": "ct"}}
    body = results.summarize("region_enrichment", eff, zoned, _work(zoned, images=["i0", "i1", "i2", "i3"]))
    labels = {c["key"]: c["label"] for c in body["table"]["columns"]}
    assert labels["pval"] == "p (cells as observations; ranks only)"
    assert labels["pval_adj"] == "Adjusted p (cells as observations; ranks only)"


def test_computational_r5_07_svg_table_heads_cell_level_p_as_ranks_only(monkeypatch):
    frame = pd.DataFrame({"feature": ["g1", "g2"], "image": ["i0", "i0"], "rank": [1, 2], "value": [0.4, 0.1],
                          "zscore": [5.0, 1.0], "pval_adj": [1e-90, 0.2], "statistic": ["I", "I"]})
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: frame)
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {})
    body = results.svg_summary("x.h5ad", "svg", {"markers": ["g1", "g2"]})
    labels = [c["label"] for c in body["table"]["columns"]]
    assert "Adjusted p (cells as observations; ranks only)" in labels


def test_computational_07_region_headline_reads_scimap_pros_natural_log_difference():
    import math

    rows = [{"feature": "m1", "logFC": math.log(2.0)}, {"feature": "m2", "logFC": 0.1}]
    made = headlines.region_expression(rows, "Tumour", "Stroma", {"aggregate": "mean", "paired": True,
                                                                 "nReplicates": 4, "unitOfReplication": "imageid"})
    assert made["headline"]["strong"] == "m1: 2x mean intensity in Tumour vs Stroma"
    assert made["contract"]["effect"] == "difference of mean log intensity" and made["contract"]["paired"] is True
    made = headlines.region_expression(rows, "Tumour", "Stroma", {"aggregate": "sum"})
    assert made["headline"]["strong"] == "m1: 2x in Tumour vs Stroma"


def test_interpretation_r5_07_the_chance_and_bars_notes_say_each_image_counts_once():
    c = views.context("distance", _distance_eff(20), _work())
    view = views.find("distance", "chance", c)
    note = figures._pooling_note(view, c, views.spec("distance", view, c, {}), {}, "", "")
    assert note == "The median of the 2 images' log2 ratios, each image counted once"
    eff = {"label": "roiEnrichment", "inputs": {"source": "ct", "roi": "ROI"}, "kwargs": {"roi": "ROI"}}
    c = views.context("region_enrichment", eff, _work())
    view = views.find("region_enrichment", "bars", c)
    note = figures._pooling_note(view, c, views.spec("region_enrichment", view, c, {}), {}, "", "")
    assert "pooled" not in note and "each image computed on its own" in note
