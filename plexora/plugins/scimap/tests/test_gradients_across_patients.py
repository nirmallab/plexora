"""Distance gradients tested across the patients (2026-12-26).

- Each image gives one trend per marker, over all cells and inside each cell type; the claim rests on the patients
  (`tl.summarizeSamples`), never on a cell's own p.
- A marker whose fall is the structure's own light, or whose rise is only the mix of cells, is said as that.
- Its plots are drawn from the stored tables: many images, many cell types, groups of patients.
- A SCIMAP Pro without the new part (0.1.47) still runs the step, over all cells.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (adapter, embedding, figures, gradientfigs, headlines, install, reading,
                                           resultpairs, results, tools, views)

pytest.importorskip("scimappro")
NEW = install.has_param("sp.spatialGradients", "groupBy")
needs_new = pytest.mark.skipif(not NEW, reason="needs a SCIMAP Pro after 0.1.47")
MARKERS = ["PDL1", "FOXP3", "KRT", "FLAT"]
IMAGES = [f"s{i:02d}" for i in range(14)]


def _work(path=None, images=IMAGES, types=("Mac", "Treg", "Tumor"), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X", "log"], "raw": False, "markers": MARKERS, "data_mode": "imaging", "x_logged": False,
            "columns": [{"name": "ct", "kind": "category", "n": len(types), "categories": list(types)},
                        {"name": "patient", "kind": "category", "n": 12, "categories": [f"p{i}" for i in range(12)]},
                        {"name": "arm", "kind": "category", "n": 2, "categories": ["A", "B"]},
                        {"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}], **extra}


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    monkeypatch.setattr(tools, "replicate_for", lambda document, work, roles=None: "patient")


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """14 images of 12 patients, a tumor on the left of each. Planted: PDL1 falls with distance inside macrophages;
    FOXP3 is a Treg marker that falls inside Tregs, and Tregs gather far away, so over all cells it rises; KRT is the
    tumor's, and leaks into what touches it; FLAT never changes."""
    import anndata as ad

    rng, frames, values = np.random.default_rng(3), [], []
    for i, img in enumerate(IMAGES):
        n = 1500
        x, y = rng.uniform(0, 600, n), rng.uniform(0, 600, n)
        away = np.clip(x - 200, 0, None)
        ct = np.where(x < 200, "Tumor", np.where(rng.random(n) < 0.15 + away / 600, "Treg", "Mac"))
        noise = rng.normal(0, 0.35, (n, 4))
        mac, treg, tumor = ct == "Mac", ct == "Treg", ct == "Tumor"
        values.append(np.column_stack([1 + mac * (1.5 - away / 300), 0.5 + treg * (3 - away / 400),
                                       0.5 + tumor * 4 + ~tumor * 2 * np.exp(-away / 40), np.ones(n)]) + noise)
        frames.append(pd.DataFrame({"imageid": img, "patient": f"p{min(i, 11)}", "arm": "AB"[min(i, 11) % 2], "ct": ct,
                                    "X_centroid": x, "Y_centroid": y}))
    obs = pd.concat(frames).reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "patient", "arm", "ct"):
        obs[c] = obs[c].astype("category")
    logged = np.vstack(values).astype("float32")
    made = ad.AnnData(X=np.expm1(np.clip(logged, 0, None)), obs=obs, var=pd.DataFrame(index=MARKERS))
    made.layers["log"] = np.clip(logged, 0, None)
    path = tmp_path_factory.mktemp("gradients") / "cohort.h5ad"
    made.write_h5ad(path)
    return str(path)


@pytest.fixture
def ran(world, cohort):
    eff = tools.effective("gradients", {"source": "ct", "reference": ["Tumor"], "max_distance": 300}, _work(cohort),
                          {"cells": []}, "c1")
    if eff["label"] not in _keys(cohort):
        for step in [eff, *eff.get("after", ())]:
            adapter.execute(cohort, step["key"], step["kwargs"], label=step.get("label"))
    eff["experimental_unit"] = adapter.evidence(cohort, eff["label"])["experimental_unit"]
    return eff, _work(cohort, n_cells=1500 * len(IMAGES), uns=_keys(cohort))


def _keys(path):
    import h5py

    with h5py.File(path, "r") as f:
        return list(f["uns"]) if "uns" in f else []


def _said(made) -> str:
    return " ".join([headlines.text(made["headline"])] + [n["text"] for n in made.get("notes") or ()])


@needs_new
def test_the_headline_rests_on_patients_and_names_the_light_and_the_mix(ran, cohort):
    eff, work = ran
    assert eff["kwargs"]["groupBy"] == "ct" and eff["kwargs"]["binBy"] == "distance"
    assert eff["after"][-1]["kwargs"]["replicateBy"] == "patient"
    test = gradientfigs.across(cohort, eff["label"])
    assert test["n"] == 12, "14 images of 12 patients: each patient once"
    rows = test["rows"]
    assert rows[("PDL1", "Mac")]["median"] < -0.5 and rows[("PDL1", "Mac")]["p"] < 0.01
    assert rows[("FLAT", "Mac")]["p"] > 0.05 and rows[("FLAT", "all")]["p"] > 0.05
    assert rows[("FOXP3", "all")]["median"] > 0 > rows[("FOXP3", "Treg")]["median"]
    body = results.summarize("gradients", eff, cohort, work)
    said = _said(body)
    assert said.startswith(("PDL1 in Mac falls", "FOXP3 in Treg falls")) and "of 12 patients" in said
    assert "FOXP3 rises over all cells but falls inside Treg" in said
    assert "KRT falls with distance and is brighter in Tumor itself" in said and "light from it" in said
    assert body["contract"]["test"] == "signed-rank" and body["contract"]["unit"] == "patient"
    assert body["unit"]["text"].startswith("12 patients")
    assert views.context("gradients", eff, work).top in ("PDL1", "FOXP3")
    for view in ("trends", "profile", "samples"):
        facts = reading.in_result("gradients", view, body, mode="imaging",
                                  opts={"feature": "FOXP3", "within": "Treg"})
        assert facts and not reading.jargon_in(facts), view
    assert "goes the other way" in " ".join(f["text"] for f in facts)


@needs_new
def test_every_view_draws_from_the_stored_tables_and_downloads(ran, cohort):
    eff, work = ran
    c = views.context("gradients", eff, work)
    drawn = {v.id: figures.draw("gradients", eff, cohort, work, v.id) for v in views.offered("gradients", c)
             if v.id in ("trends", "profile", "samples", "mix", "images", "bytype")}
    assert list(drawn) == ["trends", "profile", "samples", "mix", "images", "bytype"]
    assert not {k: d["error"] for k, d in drawn.items() if d.get("error")}
    heat = drawn["trends"]["figure"]
    z = {(m, g): heat["data"][0]["z"][i][j] for i, m in enumerate(heat["data"][0]["y"])
         for j, g in enumerate(heat["data"][0]["x"])}
    assert z[("PDL1", "Mac")] < 0 and heat["data"][0]["colorscale"][0][1] == gradientfigs.NEAR
    assert heat["data"][0]["y"][-1] in ("KRT", "FLAT"), "the tumor's own marker is not what a reader sees first"
    boxes = [s for s in heat["layout"]["shapes"] if s["type"] == "rect"]
    outlined = {heat["data"][0]["y"][round((s["y0"] + s["y1"]) / 2)] for s in boxes}
    assert outlined >= {"PDL1", "FOXP3"} and "KRT" not in outlined, "the tumor carries KRT"
    assert "could be light from Tumor" in drawn["trends"]["note"]
    mix = drawn["mix"]["figure"]["data"]
    assert {t["name"] for t in mix} >= {"Mac", "Treg"}
    treg = next(t for t in mix if t["name"] == "Treg")["y"]
    assert treg[-1] > treg[0]
    both = figures.draw("gradients", eff, cohort, work, "profile", {
        "feature": "PDL1", "within": "Mac", "image_group": "arm"}, {"image_groups": ["arm"]})
    names = [t["name"] for t in both["figure"]["data"]]
    assert "A (n = 6)" in names and "B (n = 6)" in names and both["title"].endswith(", by arm")
    for view in drawn:
        if view != "bytype":
            png, _ = figures.export("gradients", eff, cohort, work, view, "png", view=view)
            assert png[:4] == b"\x89PNG", view


@needs_new
def test_the_tissue_shows_the_marker_in_one_kind_of_cell(ran, cohort):
    eff, work = ran
    c = views.context("gradients", eff, work)
    view = views.find("gradients", "overlay", c) or views.find("gradients", "tissue", c)
    spec = views.spec("gradients", view, c, {"tint": "marker", "feature": "PDL1", "within": "Mac"})
    color = spec["scatter"]["color"]
    assert color == embedding.only("ct", "Mac", "PDL1") and spec["scatter"]["color_title"] == "PDL1 in Mac"
    assert ":" in color, "the page keeps a color that is no column only with a colon in it (scimapEmbed.load)"
    meta, values = embedding.color(work, color, "log")
    import anndata as ad

    mac = (ad.read_h5ad(cohort, backed="r").obs["ct"] == "Mac").to_numpy()
    assert np.isfinite(values[mac]).all() and np.isnan(values[~mac]).all() and meta["kind"] == "number"
    far = views.spec("gradients", view, c, {})["scatter"]
    assert far["color"] == f"{eff['label']}_distance" and far["cmap"] == "nearness"
    assert far["color_range"] == [0.0, float(c.far)], "the scale ends where the step stopped reading"
    assert "color_range" not in spec["scatter"] and spec["scatter"]["color_note"] == "log values"
    if view.id == "overlay":
        assert spec["scatter"]["overlay"]["channels"] == ["PDL1"], "the marker's own stain under its values"


@needs_new
def test_compare_groups_reads_a_trend_in_each_kind_of_cell(ran, cohort):
    eff, _work_now = ran
    names = list(gradientfigs.samples(cohort, eff["label"]).columns)
    assert "PDL1::Mac" in names and "PDL1::all" in names
    assert resultpairs.VALUES["gradients"]["parts"] == "{0} in {1}"
    said = [resultpairs.name(n, {"tool": "gradients"}) for n in ("PDL1::Mac", "PDL1::all")]
    assert said == ["PDL1 in Mac", "PDL1 in all cells"]


def test_several_values_are_one_structure(world):
    work = _work()
    eff = tools.effective("gradients", {"source": "ct", "reference": ["Tumor", "Treg"], "markers": ["PDL1"]}, work,
                          {"cells": []}, "c1")
    assert eff["kwargs"]["referenceValue"] == ["Tumor", "Treg"] and eff["inputs"]["reference"] == "Tumor or Treg"
    assert "From Tumor or Treg of ct" in tools.chips("gradients", eff, work)
    # A notebook from before the field took several.
    one = tools.effective("gradients", {"source": "ct", "reference": "Tumor"}, work, {"cells": []}, "c1")
    assert one["kwargs"]["referenceValue"] == "Tumor"


@pytest.mark.parametrize("held", [True, False])
def test_the_new_part_is_asked_for_only_where_it_is_kept(world, monkeypatch, held):
    monkeypatch.setattr(install, "has_param", lambda key, name: held)
    ask = {"source": "ct", "reference": "Tumor", "max_distance": 200}
    eff = tools.effective("gradients", ask, _work(), {"cells": []}, "c1")
    for name in ("groupBy", "binBy", "minReference"):
        assert (name in eff["kwargs"]) is held, name
    assert eff["after"][-1]["key"] == "tl.summarizeSamples", "the test across patients needs nothing new"
    near = {**ask, "min_distance": 30}
    if held:
        assert tools.effective("gradients", near, _work(), {"cells": []}, "c1")["kwargs"]["minDistance"] == 30
    else:
        with pytest.raises(ValueError, match="newer SCIMAP Pro"):
            tools.effective("gradients", near, _work(), {"cells": []}, "c1")
    with pytest.raises(ValueError, match="nearest distance must be below"):
        tools.effective("gradients", {**ask, "min_distance": 200}, _work(), {"cells": []}, "c1")


@pytest.mark.skipif(NEW, reason="the released SCIMAP Pro only")
def test_the_released_scimap_pro_runs_the_step_over_all_cells(ran, cohort):
    eff, work = ran
    assert "groupBy" not in eff["kwargs"]
    test = gradientfigs.across(cohort, eff["label"])
    assert test["n"] == 12 and {g for _, g in test["rows"]} == {"all"}
    assert "of 12 patients" in _said(results.summarize("gradients", eff, cohort, work))
    c = views.context("gradients", eff, work)
    ids = [v.id for v in views.offered("gradients", c)]
    assert "trends" in ids and "profile" in ids and "mix" not in ids
    for view in ("trends", "profile", "samples", "images"):
        assert not figures.draw("gradients", eff, cohort, work, view).get("error"), view


def test_two_images_are_not_tested_across(world):
    eff = tools.effective("gradients", {"source": "ct", "reference": "Tumor"}, _work(images=IMAGES[:2]),
                          {"cells": []}, "c1")
    assert not eff.get("after")


def _trend(marker, cells, median, p, n=30, light=False, carrier=False):
    near = n - 4 if median < 0 else 4
    return {"marker": marker, "cells": cells, "median": median, "p": p, "n": n, "near": near, "far": n - near,
            "light": light, "carrier": carrier}


def test_the_lead_is_inside_the_cells_that_carry_it_never_light_or_the_mix():
    found = [_trend("KRT", "Mac", -0.7, 1e-9, light=True), _trend("CD3", "Mac", 0.3, 1e-8),
             _trend("CD3", "all", 0.4, 1e-9), _trend("PDL1", "Mac", -0.1, 0.004, carrier=True),
             _trend("RARE", "Treg", -0.6, 1e-3, n=9, carrier=True), _trend("FLAT", "Mac", 0.01, 0.8, carrier=True)]
    order = [(t["marker"], t["cells"]) for t in headlines.trend_rank(found)]
    assert order == [("PDL1", "Mac"), ("CD3", "Mac"), ("CD3", "all"), ("RARE", "Treg"), ("KRT", "Mac"),
                     ("FLAT", "Mac")]
    made = headlines.trends(found, "Tumor", n=30, unit="patient", types="ct")
    assert made["headline"]["strong"] == "PDL1 in Mac falls with distance from Tumor in 26 of 30 patients"
    assert "5 of 6 trends hold across the patients" in made["headline"]["rest"]
    none = headlines.trends(found[-1:], "Tumor", n=30, unit="patient", types="ct")
    assert none["headline"]["strong"] == "No marker rises or falls with distance from Tumor across the patients"
    few = headlines.trends(found[-1:], "Tumor", n=4, unit="patient", min_p=0.125, types="ct")
    assert "nothing can pass" in _said(few)


def test_a_trend_only_the_mix_makes_is_said():
    found = [_trend("CD8", "all", 0.3, 1e-4), _trend("CD8", "T", 0.0, 0.9, carrier=True), _trend("CD8", "Mac", 0.01, 0.8)]
    said = _said(headlines.trends(found, "Tumor", n=30, unit="patient", types="ct"))
    assert "CD8 rises over all cells but not the same way inside any cell type" in said


# -- hundreds of images, many types ------------------------------------------------------------------------------


@pytest.fixture
def large(monkeypatch):
    """300 images of 250 patients, 40 markers, 40 cell types, 10 steps of distance; no file behind them."""
    rng = np.random.default_rng(1)
    images, types = [f"image_{i:03d}" for i in range(300)], [f"Cell type number {i}" for i in range(40)]
    markers = [f"M{i}" for i in range(40)]
    names = [f"{m}::{g}" for m in markers for g in ["all", *types]]
    trends = pd.DataFrame(rng.normal(0, 0.2, (300, len(names))), index=images, columns=names)
    trends = trends.mask(rng.random(trends.shape) < 0.2)
    patients = trends.groupby([f"p{i % 250:03d}" for i in range(300)]).mean()
    rows = {gradientfigs.split(n): {"key": n, "n": int(patients[n].notna().sum()), "p": float(rng.random()),
                                    "median": float(patients[n].median()), "near": int((patients[n] < 0).sum()),
                                    "far": int((patients[n] > 0).sum()), "low": None, "high": None} for n in names}
    frame = pd.DataFrame([(b, i, g, 30.0 * b, 30.0 * b + 30, 30.0 * b + 15, 50) for i in images
                          for g in ["all", *types[:6]] for b in range(10)],
                         columns=["bin", "image", "group", "start", "stop", "distance", "nCells"])
    frame = pd.concat([frame, pd.DataFrame(rng.normal(5, 1, (len(frame), 40)), columns=markers)], axis=1)
    monkeypatch.setattr(gradientfigs, "across", lambda p, label: {"unit": "patient", "n": 250, "min_p": 0.0,
                                                                   "can_reach": True, "rows": rows, "values": patients})
    monkeypatch.setattr(gradientfigs, "samples", lambda p, label: trends)
    monkeypatch.setattr(gradientfigs, "profile", lambda p, label: frame)
    monkeypatch.setattr(gradientfigs, "light", lambda p, label: {})
    monkeypatch.setattr(gradientfigs, "_structure_mean", lambda *a: 5.0)
    monkeypatch.setattr(gradientfigs, "carriers", lambda p, label: {m: types[i] for i, m in enumerate(markers)})
    monkeypatch.setattr(gradientfigs, "_of_images", lambda path, c, column: {
        i: (f"p{k % 250:03d}" if column == "patient" else "ABC"[k % 250 % 3]) for k, i in enumerate(images)})
    c = views.Ctx(tool="gradients", label="g", source="ct", image="imageid", images=images, markers=markers, columns={},
                  layer=None, log=None, x="X", y="Y")
    c.reference, c.unit, c.group = "Tumor", "px", "ct"
    return c


def _draw(c, kind, **kwargs):
    spec = {"fn": None, "kind": "lines", "title": "t", "own": True,
            "kwargs": {"draw": kind, "feature": "M1", "within": "all", "by": None, "log": False, "markers": None,
                       "cut": 0.05, **kwargs}}
    eff = {"inputs": {"replicate": "patient"}}
    return gradientfigs.entry(spec, "none.h5ad", c, eff), spec, eff


def test_every_plot_holds_at_hundreds_of_images_and_forty_types(large):
    heat, spec, eff = _draw(large, "trends")
    assert len(heat["figure"]["data"][0]["x"]) == 41 and len(heat["figure"]["data"][0]["y"]) == 40
    assert "Median over 250 patients" in heat["note"]
    lines, *_ = _draw(large, "against")
    assert len(lines["figure"]["data"]) <= 4, "250 single lines are a smear: the median and the middle half stand alone"
    groups, *_ = _draw(large, "against", by="arm")
    names = {str(t["name"]) for t in groups["figure"]["data"] if "n = " in str(t["name"])}
    assert len(names) == 3
    bars, *_ = _draw(large, "patients", by="arm")
    assert bars["figure"]["layout"]["xaxis"]["showticklabels"] is False
    images, spec, eff = _draw(large, "images", by="arm")
    assert images["figure"]["layout"]["xaxis"]["showticklabels"] is False
    assert [a["text"].split(" ")[0] for a in images["figure"]["layout"]["annotations"]] == ["A", "B", "C"]
    assert gradientfigs.export(spec, "none.h5ad", large, eff, "png")[:4] == b"\x89PNG"


def test_structure_offers_the_labels_of_a_column_made_on_a_subset(monkeypatch):
    """Structure read "Nothing to choose yet" on Passed quality: the page knew the whole data's columns only."""
    from plexora.plugins.scimap.server import notebooks

    roles = {"ct": "labels"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: roles)
    subset = {"exists": True, "path": None, "markers": ["m"], "images": ["a"], "layers": [], "uns": [], "columns": [
        {"name": "ct", "kind": "category", "n": 2, "categories": ["Mac", "Tumor"]}]}
    step = {"id": "c", "tool": "gradients", "params": {}, "run": None, "stale": None}
    view = notebooks._cell_view(step, {"cells": [step], "context": {}}, subset, roles)  # noqa: SLF001
    assert view["column_values"] == {"ct": ["Mac", "Tumor"]} and view["choice_defaults"]["source"] == "ct"
