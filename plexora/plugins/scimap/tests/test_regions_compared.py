"""One region of the tissue against another, patient by patient: Cell composition's Compare with, Leave out and Per mm²,
Marker expression between two ROIs, their views, and Compare groups on both."""
import time

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (adapter, figures, graph, headlines, install, notebooks, reading, results,
                                           resultpairs, tools, views)

new = pytest.mark.skipif(not install.has_function("pl.roiContrast"),
                         reason="this SCIMAP Pro compares a region with the whole image only")

KINDS = ["Tumor cell", "CD4", "CD8", "Mac"]


def _cohort(path, patients=10, kinds=KINDS, markers=("m1", "m2"), regions=("Tumor", "Stroma"), cells=160, seed=3,
            arms=("x", "y")):
    """Two images for the first two patients, one for the rest. The tumor holds 60% tumor cells, few CD4, and as many
    CD8 among its other cells as the stroma; m1 is higher in its macrophages, most in the first arm. One image has a tumor
    only."""
    import anndata as ad

    rng = np.random.default_rng(seed)
    rows, values = [], []
    plan = [(f"P{i:03d}", f"i{i:03d}{part}") for i in range(patients) for part in (("a", "b") if i < 2 else ("a",))]
    others = [k for k in kinds if k != "Tumor cell"]
    for patient, image in plan:
        arm = arms[int(patient[1:]) % len(arms)]
        for j, region in enumerate(regions):
            if image == "i000b" and region != "Tumor":
                continue
            weights = np.ones(len(others))
            if region == "Tumor":
                weights[others.index("CD4") if "CD4" in others else 0] = 0.25
            weights = weights * rng.uniform(0.85, 1.15, len(others))
            share = 0.6 if region == "Tumor" else 0.02
            picked = np.where(rng.random(cells) < share, "Tumor cell",
                              rng.choice(others, cells, p=weights / weights.sum()))
            level = rng.normal(4.0, 0.05, (cells, len(markers)))
            if region == "Tumor":
                level[picked == "Mac", 0] += 0.9 if arm == arms[0] else 0.3
            rows.append(pd.DataFrame({"X_centroid": rng.uniform(0, 300, cells) + 400 * j,
                                      "Y_centroid": rng.uniform(0, 300, cells), "imageid": image, "ROI": region,
                                      "ct": picked, "patient": patient, "arm": arm}))
            values.append(np.exp(level))
    obs = pd.concat(rows, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ROI", "ct", "patient", "arm"):
        obs[c] = obs[c].astype("category")
    ad.AnnData(X=np.concatenate(values).astype("float32"), obs=obs,
               var=pd.DataFrame(index=list(markers))).write_h5ad(path)
    return obs


def _work(path, obs, markers=("m1", "m2"), **extra):
    cats = {c: [str(v) for v in obs[c].cat.categories] for c in ("ct", "ROI", "arm", "patient", "imageid")}
    return {"exists": True, "path": str(path), "images": cats["imageid"], "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": list(markers), "data_mode": "imaging", "x_logged": False,
            "columns": [{"name": c, "kind": "category", "n": len(v), "categories": v} for c, v in cats.items()],
            "x_column": "X_centroid", "y_column": "Y_centroid", **extra}


@pytest.fixture
def cohort(tmp_path, monkeypatch):
    path = tmp_path / "cohort.h5ad"
    obs = _cohort(path)
    monkeypatch.setattr(tools, "column_roles", lambda *_a, **_k: {
        "ct": "labels", "ROI": "regions", "arm": "samples", "patient": "samples"})
    monkeypatch.setattr(tools, "replicate_for", lambda *_a, **_k: "patient")
    monkeypatch.setattr(tools, "_replicate", lambda p, *_a: p.get("replicate") or "patient")
    monkeypatch.setattr(tools, "replicate_count", lambda *_a: 10)
    return str(path), _work(path, obs)


def _run(path, eff):
    for step in eff.get("before") or []:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff.get("after") or []:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))


COMPOSED = {"source": "ct", "split_by": "ROI", "against": "Stroma", "leave_out": ["Tumor cell"]}
EXPRESSED = {"source": "ROI", "target": "Tumor", "reference": "Stroma", "labels": "ct"}


@new
def test_the_tumor_against_the_stroma_counts_each_patient_once(cohort):
    path, work = cohort
    eff = tools.effective("composition", dict(COMPOSED), work, {"cells": []}, "c1")
    k = eff["kwargs"]
    assert k["reference"] == "Stroma" and k["omit"] == ["Tumor cell"] and "measure" not in k
    assert [s["key"] for s in eff["after"]] == ["tl.summarizeSamples"]
    assert eff["after"][0]["kwargs"]["replicateBy"] == "patient"
    assert tools.chips("composition", eff, work)[2:] == ["Against Stroma", "Without Tumor cell", "Each patient once"]
    _run(path, eff)
    body = results.summarize("composition", eff, path, work)
    rows = {r["type"]: r for r in body["regions"]}
    assert set(rows) == {"CD4", "CD8", "Mac"}, "the type the region was drawn around is out of the count"
    # Twelve images, ten patients: the image with a tumor only leaves its patient's other image to stand for them.
    assert rows["CD4"]["n"] == 10 and rows["CD4"]["lower"] == 10
    assert body["headline"]["strong"].startswith("CD4: 0.") and "in Tumor vs Stroma" in body["headline"]["strong"]
    assert "lower in 10 of 10 patients" in body["headline"]["rest"]
    assert body["unit"]["text"].startswith("10 patients") and not body["unit"]["describes"]
    assert [c["label"] for c in body["enrichment"]["table"]["columns"]][:4] == [
        "Cell type", "Median %, Tumor", "Median %, Stroma", "Times Stroma"]
    notes = " ".join(n["text"] for n in body["notes"])
    assert "Tumor cell left out of the count." in notes and "because of the drawing" in notes
    c = views.context("composition", eff, work, {"image_groups": ["arm"]})
    assert [p["view"] for p in views.default_panels("composition", c)] == ["contrast", "patients"]
    assert "enrichment" not in {v.id for v in views.offered("composition", c)}
    for view_id in ("contrast", "patients", "stacked"):
        drawn = figures.draw("composition", eff, path, work, view_id)
        assert "error" not in drawn, (view_id, drawn.get("error"))
        lines = reading.lines("composition", view_id, body, {}, drawn, "imaging") if hasattr(reading, "lines") else ()
        assert "expected" not in " ".join(str(x) for x in lines)


@new
def test_cells_per_area_need_a_reference_and_the_pixel_size(cohort, monkeypatch):
    path, work = cohort
    monkeypatch.setattr(tools.units, "scale", lambda *_a: {"microns_per_unit": 0.5})
    dense = {**COMPOSED, "measure": "density"}
    with pytest.raises(ValueError, match="choose Compare with"):
        tools.effective("composition", {**dense, "against": None}, work, {"cells": []}, "c1")
    eff = tools.effective("composition", dense, work, {"cells": []}, "c1")
    assert eff["kwargs"]["measure"] == "density" and eff["kwargs"]["micronsPerUnit"] == 0.5
    assert eff["kwargs"]["xCoordinate"] == "X_centroid"
    _run(path, eff)
    body = results.summarize("composition", eff, path, work)
    assert "the cells per mm² in Tumor vs Stroma" in body["headline"]["strong"]
    assert not any("add to 100%" in n["text"] for n in body["notes"])
    monkeypatch.setattr(tools.units, "scale", lambda *_a: {"ask": ["i000a"]})
    with pytest.raises(ValueError, match="pixel size"):
        tools.effective("composition", dense, work, {"cells": []}, "c1")


@new
def test_expression_between_two_regions_reads_inside_each_cell_type(cohort):
    path, work = cohort
    eff = tools.effective("expression", dict(EXPRESSED), work, {"cells": []}, "c1")
    _run(path, eff)
    body = results.summarize("expression", eff, path, work)
    assert body["headline"]["strong"].startswith("m1 in Mac: ")
    assert "across 10 patients" in body["headline"]["rest"]
    assert [c["label"] for c in body["table"]["columns"]][:3] == ["Marker", "In cells", "Log difference"]
    c = views.context("expression", eff, work, {"image_groups": ["arm"]})
    assert (c.top, c.top_within) == ("m1", "Mac")
    assert [p["view"] for p in views.default_panels("expression", c)] == ["contrast", "patients"]
    for view_id in ("contrast", "patients", "volcano"):
        drawn = figures.draw("expression", eff, path, work, view_id)
        assert "error" not in drawn, (view_id, drawn.get("error"))


def test_no_marker_is_led_with_when_none_passes():
    rows = [{"feature": "m1", "logFC": 0.7, "pval_adj": 0.4}, {"feature": "m2", "logFC": 0.1, "pval_adj": 0.9}]
    made = headlines.region_expression(rows, "Tumor", "Stroma", {"aggregate": "mean", "canReachAlpha": True})
    assert made["headline"]["strong"] == "No marker differs between Tumor and Stroma"


@new
@pytest.mark.parametrize("arms", [("x", "y"), ("x", "y", "z")])
def test_compare_groups_reads_both_for_two_and_three_groups(tmp_path, monkeypatch, arms):
    path = tmp_path / "arms.h5ad"
    obs = _cohort(path, patients=24, arms=arms)
    work = _work(path, obs)
    monkeypatch.setattr(tools, "column_roles", lambda *_a, **_k: {"ct": "labels", "ROI": "regions"})
    for tool_id, params in (("composition", COMPOSED), ("expression", EXPRESSED)):
        assert tool_id in resultpairs.COMPARED
        eff = tools.effective(tool_id, dict(params), work, {"cells": []}, "c1")
        _run(str(path), eff)
        label = eff["label"]
        adapter.execute(str(path), "tl.compareGroups",
                        {"what": "result", "values": label, "groupBy": "arm", "replicateBy": "patient",
                         "label": f"{tool_id}_arms"}, label=f"{tool_id}_arms")
        found = results._uns_frame(str(path), f"{tool_id}_arms")  # noqa: SLF001
        if tool_id == "expression":
            p = found[found.index.astype(str) == "Mac::m1"] if "Mac::m1" in found.index else \
                found[found["feature"].astype(str) == "Mac::m1"]
            assert float(p["pval_adj"].min()) < 0.05, "the first arm's macrophages carry more m1"
        pairs = {"tool": tool_id}
        assert resultpairs.name("Tumor::CD4", pairs) == "CD4 in Tumor"
        assert resultpairs.effect(-1.0, pairs)


def test_regions_drawn_by_eye_are_read_when_each_patient_is_set_against_themselves():
    region = {"id": "r", "tool": "regions", "run": {"status": "done", "outputs": ["obs:ROI", "obs:ROI_name"]}}
    document = {"cells": [region]}
    paired = {"key": "sp.roiPseudobulkDE", "kwargs": {"pairBy": "imageid", "roiColumn": "ROI"}}
    assert notebooks.drawn_for(document, paired) == set()
    assert notebooks.drawn_for(document, {"key": "sp.roiPseudobulkDE", "kwargs": {}}) == {"ROI", "ROI_name"}
    assert notebooks.drawn_for(document, {"key": "sp.roiEnrichment", "after": []}) == {"ROI", "ROI_name"}


def test_a_scimap_pro_without_the_comparison_shows_nothing_of_it(cohort, monkeypatch):
    path, work = cohort
    real = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: False if key == "sp.roiEnrichment" else real(key, name))
    monkeypatch.setattr(install, "has_kind", lambda *_a: False)
    eff = tools.effective("composition", dict(COMPOSED), work, {"cells": []}, "c1")
    assert "reference" not in eff["kwargs"] and "omit" not in eff["kwargs"]
    _run(path, eff)
    c = views.context("composition", eff, work)
    offered = {v.id for v in views.offered("composition", c)}
    assert "enrichment" in offered and not {"contrast", "patients", "regions"} & offered


@new
def test_hundreds_of_images_many_regions_and_thirty_types_stay_quick(tmp_path, monkeypatch):
    kinds = ["Tumor cell", "CD4", "Mac"] + [f"type {i}" for i in range(27)]
    regions = ("Tumor", "Stroma") + tuple(f"zone {i}" for i in range(8))
    markers = tuple(f"m{i}" for i in range(1, 121))
    path = tmp_path / "wide.h5ad"
    obs = _cohort(path, patients=250, kinds=kinds, regions=regions, markers=markers, cells=38)
    work = _work(path, obs, markers=markers)
    monkeypatch.setattr(tools, "column_roles", lambda *_a, **_k: {"ct": "labels", "ROI": "regions"})
    monkeypatch.setattr(tools, "_replicate", lambda *_a: "patient")
    start = time.time()
    eff = tools.effective("composition", dict(COMPOSED), work, {"cells": []}, "c1")
    _run(str(path), eff)
    c = views.context("composition", eff, work)
    assert len(c.contrast["regions"]) == 9 and len(c.features) == 29
    body = results.summarize("composition", eff, str(path), work)
    assert body["headline"]["strong"].startswith("CD4: ")
    for view_id in ("contrast", "patients", "regions", "stacked"):
        drawn = figures.draw("composition", eff, str(path), work, view_id)
        assert "error" not in drawn, (view_id, drawn.get("error"))
    assert "together" in views.spec("composition", views.find("composition", "stacked", c), c, {})["title"]
    took = time.time() - start
    assert took < 90, f"{took:.0f} s"
