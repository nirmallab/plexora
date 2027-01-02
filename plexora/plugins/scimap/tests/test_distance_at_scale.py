"""Spatial distance over many images and cell types (2026-12-26).

- With shuffles and 3 images or more, each pair's ratio to chance is tested across the replicates, the patient counted
  once when it has several images. Against chance grays the pairs that fail; the headline names two different types,
  says how many images agree and how many pairs pass.
- By image shows the pairs furthest from chance with the images group by group. It was one image's matrix at a time,
  which is One image now.
- An image with too few cells to measure to is out of the per-image table a comparison reads.
"""
import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import adapter, figures, headlines, install, results, tools, views

IMAGES = [f"{arm}{i}" for i in range(6) for arm in ("ctrl", "trt")]  # the groups alternate by name order
KINDS = ["B cell", "CD8 T cell", "Macrophage", "Stroma", "Tumor", "Unknown"]
ROWS = {i: {"arm": i[:-1], "patient": i[:-1] + str(int(i[-1]) // 2)} for i in IMAGES}  # two images a patient

pytestmark = pytest.mark.skipif(not install.has_param("pl.spatialDistance", "groupBy"),
                                reason="needs a SCIMAP Pro with pl.spatialDistance(kind='images')")


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Tumor on the left, the B cells in one patch among the CD8 T cells. Treated images hold three times the CD8 T
    cells, and ctrl0 only five B cells."""
    rng = np.random.default_rng(0)
    frames = []
    for img in IMAGES:
        n = 180 if img.startswith("trt") else 60
        parts = [("Tumor", [0, 0], [400, 1000], 400), ("Stroma", [400, 0], [1000, 1000], 400),
                 ("CD8 T cell", [500, 300], [900, 700], n),
                 ("B cell", [600, 400], [800, 600], 5 if img == "ctrl0" else 80),
                 ("Macrophage", [0, 0], [1000, 1000], 120), ("Unknown", [0, 0], [1000, 1000], 60)]
        xy = np.concatenate([rng.uniform(lo, hi, (k, 2)) for _n, lo, hi, k in parts])
        frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": img, **ROWS[img],
                                    "ct": np.repeat([p[0] for p in parts], [p[3] for p in parts])}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs = obs.astype({k: "category" for k in ("ct", "imageid", "arm", "patient")})
    path = tmp_path_factory.mktemp("dscale") / "t.h5ad"
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"])).write_h5ad(path)
    return path


def _work(path):
    return {"exists": True, "path": str(path), "images": sorted(IMAGES), "image_column": "imageid",
            "uns": list(ad.read_h5ad(path, backed="r").uns), "layers": ["X"], "raw": False, "markers": ["m"],
            "data_mode": "imaging",
            "columns": [{"name": "imageid", "kind": "category", "n": len(IMAGES), "categories": sorted(IMAGES)},
                        {"name": "ct", "kind": "category", "n": len(KINDS), "categories": KINDS},
                        {"name": "arm", "kind": "category", "n": 2, "categories": ["ctrl", "trt"]},
                        {"name": "patient", "kind": "category", "n": 6, "categories": sorted({r["patient"] for r in ROWS.values()})},
                        {"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}]}


@pytest.fixture
def step(tissue, monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {
        "ct": "labels", "arm": "samples", "patient": "samples"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["arm", "patient"])
    eff = tools.effective("distance", {"source": "ct", "shuffles": 20, "replicate": "patient"}, _work(tissue),
                          {"cells": []}, "c1")
    if eff["label"] not in _work(tissue)["uns"]:
        adapter.execute(str(tissue), eff["key"], eff["kwargs"], label=eff["label"])
        for after in eff["after"]:
            adapter.execute(str(tissue), after["key"], after["kwargs"], label=after["label"])
    return eff, _work(tissue)


def test_each_pair_is_tested_across_patients_not_images(step):
    eff, work = step
    assert eff["kwargs"]["minCells"] == views.DISTANCE_MIN_CELLS
    assert [a["key"] for a in eff["after"]] == ["tl.summarizeSamples"]
    assert eff["after"][0]["kwargs"]["values"] == f"{eff['label']}_chance"
    assert eff["across"] == {"replicate": "patient", "n": 6}
    assert "Across 6 patients" in tools.chips("distance", eff, work)
    c = views.context("distance", eff, work, {})
    assert c.significance["n"] == 6 and c.significance["unit"] == "patient" and c.significance["can_reach"]


def test_no_test_without_shuffles_or_with_two_images(tissue, monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    work = _work(tissue)
    assert not tools.effective("distance", {"source": "ct", "shuffles": 0}, work, {"cells": []}, "c1").get("after")
    two = {**work, "images": work["images"][:2]}
    assert not tools.effective("distance", {"source": "ct", "shuffles": 20}, two, {"cells": []}, "c1").get("after")


def test_the_headline_names_two_types_and_the_test(step, tissue):
    eff, work = step
    body = results.distance(str(tissue), eff["label"], "ct", work)
    said = body["headline"]["strong"] + body["headline"]["rest"]
    assert body["headline"]["strong"].startswith("B cell") and "the nearest CD8 T cell" in said
    assert "the nearest other" not in said and "Unknown" not in said
    # Shuffled labels: the pairs the test passes are a note, and the line says what gives them by itself.
    assert ", closer in 12 of 12 images" in said and said.endswith(headlines.SHUFFLE_SAID)
    noted = " ".join(n["text"] for n in body["notes"])
    assert "Across 6 patients, " in noted and " of 36 pairs are closer than " in noted and body["contract"]["chance_model"] == "randomLabels"
    assert body["contract"]["p_read"] and body["experimental_unit"]["unit"] == "patient"
    unit = headlines.unit_line(body["experimental_unit"], work, n_cells=100)
    assert unit["text"].startswith("6 patients, each counted once in the test across images (12 images, 100 cells")


def test_too_few_cells_to_measure_to_are_out_of_the_table_a_comparison_reads(step, tissue):
    eff, work = step
    for name in ("_samples", "_chance_samples"):
        frame = results._uns_frame(str(tissue), eff["label"] + name)
        assert np.isnan(float(frame.loc["ctrl0", "Tumor::B cell"])) and np.isfinite(float(frame.loc["ctrl1", "Tumor::B cell"]))
        assert np.isfinite(float(frame.loc["ctrl0", "B cell::Tumor"]))
    body = results.distance(str(tissue), eff["label"], "ct", work)
    assert sorted(a for a, b in body["left_out"] if b == "B cell") == sorted(KINDS)
    assert {b for _a, b in body["left_out"]} == {"B cell"}


def _draw(eff, tissue, work, view, opts, display=None):
    return figures.draw("distance", eff, str(tissue), work, view, opts, display or {})


def test_against_chance_grays_nothing_and_the_hover_names_its_p_for_what_it_is(step, tissue):
    """A pair's p against shuffled labels inside images is no evidence for the pair (2027-01-01): every pair is drawn,
    and the hover names the p by what it is against."""
    eff, work = step
    entry = _draw(eff, tissue, work, "chance", {})
    assert "Gray" not in entry["note"] and "adjusted p" not in entry["note"]
    heat = next(t for t in entry["figure"]["data"] if t["type"] == "heatmap" and "shuffled labels" in str(t.get("hovertemplate")))
    assert "P vs shuffled labels, corrected, across patients" in heat["hovertemplate"] and "Patients tested" in heat["hovertemplate"]
    c = views.context("distance", eff, work, {})
    view = views.find("distance", "chance", c)
    for opts in ({}, {"significant": True}, {"significant": False}, {"images": ["ctrl0", "trt0"]}):
        assert "significance" not in views.spec("distance", view, c, opts)["kwargs"]
    assert "significant" not in next(v for v in views.catalogue("distance", c)["views"] if v["id"] == "chance")["controls"]


def test_by_image_shows_the_leading_pairs_group_by_group(step, tissue):
    eff, work = step
    # By the column a step of the notebook compares by; offered, and not what the plot opens on, without one.
    assert _draw(eff, tissue, work, "images", {"pair_count": 6}, {"image_groups": ["arm"]})["title"] == "Distance against chance in each image"
    display = {"image_groups": ["arm"], "images_by": "arm"}
    entry = _draw(eff, tissue, work, "images", {"pair_count": 6}, display)
    assert entry["title"] == "Distance against chance in each image, by arm"
    assert entry["note"].startswith("6 of 25 pairs in 12 images")
    heat = next(t for t in entry["figure"]["data"] if t["type"] == "heatmap" and len(t.get("y") or ()) == 6)
    assert heat["y"][0] == "B cell to CD8 T cell" and not any("Unknown" in y for y in heat["y"])
    assert [x[:-1] for x in heat["x"]] == ["ctrl"] * 6 + ["trt"] * 6
    # The same rows as measured, so the two are read side by side.
    plain = _draw(eff, tissue, work, "images", {"pair_count": 6, "measured": "distance"}, display)
    again = next(t for t in plain["figure"]["data"] if t["type"] == "heatmap" and len(t.get("y") or ()) == 6)
    assert again["y"] == heat["y"] and plain["title"].startswith("Median distance (px) in each image")
    # From and To: one direction, not its mirror.
    one = _draw(eff, tissue, work, "images", {"from": ["Tumor"], "to": ["B cell"]}, display)
    assert next(t for t in one["figure"]["data"] if t["type"] == "heatmap" and t.get("y"))["y"] == ["Tumor to B cell"]
    c = views.context("distance", eff, work, display)
    assert views.find("distance", "byimage", c).name == "One image"


def test_forty_types_over_three_hundred_images_read_in_seconds():
    import time

    kinds = [f"K{i:02d}" for i in range(40)]
    rng = np.random.default_rng(0)
    a, b = np.meshgrid(np.arange(40), np.arange(40), indexing="ij")
    frame = pd.DataFrame({
        "image": np.repeat([f"I{i:03d}" for i in range(300)], 1600), "source": np.tile(np.array(kinds)[a.ravel()], 300),
        "target": np.tile(np.array(kinds)[b.ravel()], 300), "nTarget": 100.0})
    effect = np.linspace(-2, 2, 1600)
    frame["log2Ratio"] = np.tile(effect, 300) + rng.normal(0, .1, len(frame))
    real, results._uns_frame = results._uns_frame, lambda path, key: frame
    try:
        t0 = time.perf_counter()
        ranked = results._distance_ranked("x", 0, "at-scale", 20)
        took = time.perf_counter() - t0
    finally:
        results._uns_frame = real
    assert took < 5 and len(ranked) == 1600
    lead = results.leading_pairs(ranked, 30, directed=True)
    assert len(lead) == 30 and all(x != y for x, y in lead)
    assert {x for x, _y in lead[:15]} == {"K00"} and {x for x, _y in lead[15:]} == {"K39"}


def test_small_images_still_name_the_pair_the_test_across_them_reads():
    """Forty types share each small image, so none fills one: the line said only "No pair ... to read"."""
    kinds = {k: {"cells": 9000, "large": False} for k in ("CD8 T cell", "Tumor")}
    pair = {"from": "CD8 T cell", "to": "Tumor", "log_ratio": 1.0, "distance": 9.0, "n_images": 300, "above": 280,
            "below": 20, "p": 1e-9, "p_adjusted": 1e-8, "n": 150}
    across = {"n": 150, "unit": "patient", "min_p": 0.0, "can_reach_alpha": True, "n_tested": 1, "test": "wilcoxon",
              "adjusted_over": 1}

    said = headlines.distance([pair], unit="px", null=True, kinds=kinds, across=across, n_images=300)
    assert "CD8 T cell" in said["headline"]["strong"] and "in 280 of 300 images" in said["headline"]["rest"]
    assert "read what holds across images" in said["notes"][0]["text"]
    alone = headlines.distance([{**pair, "p": None}], unit="px", null=True, kinds=kinds, n_images=1)
    assert alone["headline"]["strong"].startswith("No pair of kinds")


def test_a_pair_left_out_of_some_images_is_not_said_left_out():
    """"1600 pairs left out" of 1600, over 300 images, read as no result."""
    note = headlines.sparse_targets_note(1600, 20, 300)
    assert note == "1,600 pairs leave out the images with under 20 cells of the target type."
    assert headlines.sparse_targets_note(3, 20) == "3 pairs left out: under 20 cells of the target type in an image."


def test_a_split_shows_every_group(step, tissue):
    """Split by drew the first group alone: the others sat behind a menu the page does not have."""
    eff, work = step
    entry = _draw(eff, tissue, work, "distribution", {"from": ["Tumor"], "split": "arm"})
    assert entry["title"].startswith("Distance from each Tumor cell to the nearest cell of each kind")
    drawn = {t["name"] for t in entry["figure"]["data"] if t["type"] == "violin" and t.get("visible") is not False}
    layout = entry["figure"]["layout"]
    assert drawn == {"ctrl", "trt"} and layout.get("showlegend") is not False
    assert layout["xaxis"]["categoryarray"] == layout["xaxis"]["tickvals"] == results.natural(KINDS)


def test_one_row_keeps_a_color_bar_that_reads(step, tissue):
    """From one type: the upright bar beside one row was a stub, its title cut off."""
    eff, work = step
    entry = _draw(eff, tissue, work, "chance", {"from": ["Tumor"]})
    bar = next(t["colorbar"] for t in entry["figure"]["data"] if t["type"] == "heatmap" and t.get("colorbar"))
    assert bar["orientation"] == "h" and bar["len"] >= 260 and "<br>" not in bar["title"]["text"].removesuffix("<br>")
    tall = _draw(eff, tissue, work, "chance", {})
    assert not any((t.get("colorbar") or {}).get("orientation") == "h" for t in tall["figure"]["data"])


def test_a_small_square_matrix_keeps_its_color_bar_beside_it_and_group_names_get_room():
    from plexora.plugins.scimap.server import figures

    bar = {"title": {"text": "log2 distance vs chance (median over images)"}}
    names = ["A", "B", "C"]
    square = {"data": [{"type": "heatmap", "x": names, "y": names, "z": [[0, 1, 2]] * 3, "colorbar": dict(bar)}],
              "layout": {}}
    fig, _ = figures.restyle(square, {"fn": "spatialDistance", "kwargs": {}})
    assert fig["data"][0]["colorbar"].get("orientation") != "h"
    wide = {"data": [{"type": "heatmap", "x": ["i1", "i2", "i3", "i4"], "y": ["A to B"], "z": [[0, 1, 2, 3]],
                      "colorbar": dict(bar)}], "layout": {}}
    plain, _ = figures.restyle({**wide, "data": [dict(wide["data"][0], colorbar=dict(bar))]},
                               {"fn": "spatialDistance", "kwargs": {}})
    wide["layout"] = {"annotations": [{"name": "column group", "text": "dMMR"}]}
    grouped, _ = figures.restyle(wide, {"fn": "spatialDistance", "kwargs": {}})
    assert grouped["layout"]["margin"]["t"] > plain["layout"]["margin"]["t"]
