"""WP17 (proposal D, A7 leftovers): quality judged per image, a whole-image
check, spatial RNA transcript and control checks, "Leave flagged out" by
reason with a per-type report, clusters that follow images, the stability
check on demand, the interaction test across images and the regions too small
to test. Each test names the finding it covers."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import gates, headlines, install, notebooks, results, tools

sm = pytest.importorskip("scimappro")
per_image = pytest.mark.skipif(not install.has_param("pp.filterCells", "sampleBy"),
                               reason="the installed SCIMAP Pro has no per-image bounds")

WORK = {"markers": ["CD3", "CD8", "DNA1"], "image_column": "imageid", "images": ["a", "b", "c"],
        "columns": [{"name": "Area", "kind": "number"}], "exists": True}
DOC = {"cells": [{"id": "q", "tool": "quality", "params": {}}], "context": {"projects": ["a", "b", "c"]}}


@pytest.fixture(autouse=True)
def no_slide_check(monkeypatch):
    """These are the per-image checks; the slide effect check after them has its own tests (test_slide_effect)."""
    real = install.has_function
    monkeypatch.setattr(install, "has_function", lambda key: False if key == tools.SLIDE_CALL else real(key))


@pytest.fixture
def supported(monkeypatch):
    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: True if f == "quality_checks" else real(f))
    monkeypatch.setattr(gates, "qc_images", lambda document, work, skipped=None: ({}, None))


# -- the call ------------------------------------------------------------------


@per_image
def test_computational_r2_01_size_and_stain_are_judged_per_image_by_mads(supported):
    eff = tools.effective("quality", {"strict": "strict", "image_qc": False}, WORK, DOC, "q")
    label = eff["label"]
    calls = {b["label"]: b for b in eff["before"] if b["key"] == "pp.filterCells"}
    # Too small and too large are two findings of the QC review: a call each, with its own cut-off.
    small, large = calls[f"{label}_small"]["kwargs"], calls[f"{label}_large"]["kwargs"]
    dna = calls[f"{label}_dna"]["kwargs"]
    assert small["ranges"] == {"Area": {"minMads": 3.0}} and large["ranges"] == {"Area": {"maxMads": 3.0}}
    assert dna["markers"] == {"DNA1": {"minMads": 3.0}}
    assert small["sampleBy"] == large["sampleBy"] == dna["sampleBy"] == "imageid"
    assert small["minGroupCells"] == tools.MIN_IMAGE_CELLS
    # Nothing is a percentile any more: a clean image loses nothing by definition.
    assert "Percentile" not in json.dumps(eff["before"])
    assert f"uns:{label}_small_groups" in calls[f"{label}_small"]["writes"]
    chips = tools.chips("quality", eff, WORK)
    assert "3 MADs per image: size, DNA1" in chips and "Whole images: 2.5 MADs" in chips


def test_a_cut_off_moved_in_the_qc_review_is_the_steps_own_for_that_finding_alone(supported):
    """The QC review moves one finding's cut-off (`cutoffs`): that call takes it, the others keep the strictness."""
    p = {"strict": "standard", "image_qc": False,
         "cutoffs": {"small": 3.5, "dna": 7, "crowded": 8.0, "isolated": 2, "large": 999, "bogus": 1}}
    eff = tools.effective("quality", p, WORK, DOC, "q")
    label = eff["label"]
    calls = {b["label"]: b for b in eff["before"] if b["key"] in ("pp.filterCells", "sp.filterSpatialOutliers")}
    assert calls[f"{label}_small"]["kwargs"]["ranges"] == {"Area": {"minMads": 3.5}}
    assert calls[f"{label}_large"]["kwargs"]["ranges"] == {"Area": {"maxMads": 5.0}}  # 999 is out of range
    assert calls[f"{label}_dna"]["kwargs"]["markers"] == {"DNA1": {"minMads": 7.0}}
    assert calls[f"{label}_crowded"]["kwargs"]["nDeviations"] == 8.0
    assert eff["kwargs"]["minNeighbors"] == 2
    checks = eff["checks"]
    assert checks["position"]["min_neighbors"] == 2 and checks["position"]["default_mads"] == 5.0
    assert checks["moved"] == {"small": 3.5, "dna": 7.0, "crowded": 8.0, "isolated": 2}
    chips = tools.chips("quality", eff, WORK)
    assert "Standard" in chips
    assert "Moved in the QC review: Too small 3.5 MADs, Faint nucleus 7 MADs, Crowded 8 MADs, Isolated 2 neighbors" in chips


@per_image
def test_computational_r4_13_three_images_or_more_get_a_whole_image_check_folded_first(supported, monkeypatch):
    eff = tools.effective("quality", {"image_qc": False}, WORK, DOC, "q")
    label = eff["label"]
    images = next(b for b in eff["before"] if b["label"] == f"{label}_images")["kwargs"]
    assert images["ranges"] == {"Area": {"minGroupMads": 3.5, "maxGroupMads": 3.5}}
    assert images["markers"] == {"DNA1": {"minGroupMads": 3.5}}
    folds = [a["kwargs"] for a in eff["after"]]
    assert [f["value"] for f in folds] == ["odd image", "size", "size", "faint nucleus"]
    assert folds[0]["where"] == {f"{label}_images": "fail", label: "keep"}
    two = tools.effective("quality", {"image_qc": False}, {**WORK, "images": ["a", "b"]}, DOC, "q")
    assert not any(b["label"] == f"{label}_images" for b in two["before"])
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {})
    note = results._quality_checks_note(two, results._image_check("w.h5ad", two))
    assert "needs 3 images or more" in note


@per_image
def test_st_transcript_count_and_control_share_are_checked_per_image(supported):
    st = {**WORK, "data_mode": "st-cell", "markers": [], "layers": ["raw"],
          "columns": [{"name": "cell_area", "kind": "number"}, {"name": "control_counts", "kind": "number"}]}
    eff = tools.effective("quality", {"image_qc": False}, st, DOC, "q")
    label = eff["label"]
    keys = [b["key"] for b in eff["before"]]
    assert keys[0] == "pp.qcMetrics" and eff["before"][0]["kwargs"]["layer"] == "raw"
    calls = {b["label"]: b["kwargs"] for b in eff["before"] if b["key"] == "pp.filterCells"}
    assert calls[f"{label}_transcripts"]["ranges"] == {"total_counts": {"minMads": 5.0, "maxMads": 5.0}}
    assert calls[f"{label}_controls"]["ranges"] == {"pct_counts_control": {"maxMads": 5.0}}
    assert calls[f"{label}_images"]["ranges"]["total_counts"] == {"minGroupMads": 3.5}
    assert [a["kwargs"]["value"] for a in eff["after"]] == ["odd image", "size", "size", "transcript count",
                                                            "control probes"]
    assert "pp.qcMetrics" in [c["key"] for c in __import__(
        "plexora.plugins.scimap.server.graph", fromlist=["load"]).load()["tools"]["quality"]["calls"]]


# -- end to end ------------------------------------------------------------------


def _cells(tmp_path, *, dim="c", types=False):
    import anndata

    rng = np.random.default_rng(3)
    frames = []
    for image, n in (("a", 400), ("b", 400), ("c", 400)):
        frames.append(pd.DataFrame({
            "imageid": image, "X_centroid": rng.uniform(0, 800, n), "Y_centroid": rng.uniform(0, 800, n),
            "Area": np.exp(rng.normal(5, 0.25, n)),
            "DNA1": np.exp(rng.normal(7, 0.15, n)) * (0.2 if image == dim else 1.0),
            "CD3": rng.gamma(2.0, 30.0, n), "CD8": rng.gamma(2.0, 30.0, n)}))
    frame = pd.concat(frames, ignore_index=True)
    frame.loc[[0, 1, 2], "Area"] = 3.0      # fragments in image a
    obs = frame[["imageid", "X_centroid", "Y_centroid", "Area"]].copy()
    obs["imageid"] = pd.Categorical(obs["imageid"])
    if types:
        kinds = np.where(np.arange(len(obs)) % 4 == 0, "T", "B")
        kinds[[0, 1, 2]] = "T"
        obs["phenotype"] = pd.Categorical(kinds)
    obs.index = [str(i) for i in range(len(obs))]
    adata = anndata.AnnData(frame[["CD3", "CD8", "DNA1"]].to_numpy("float32"), obs=obs,
                            var=pd.DataFrame(index=["CD3", "CD8", "DNA1"]))
    return adata


def _run_quality(adata, eff):
    for step in eff["before"]:
        if step["key"] == "hl.syncFromViewer":
            continue
        ns, fn = step["key"].split(".")
        adata = getattr(getattr(sm, ns), fn)(adata, **step["kwargs"], verbose=False) or adata
    adata = sm.sp.filterSpatialOutliers(adata, **eff["kwargs"], verbose=False) or adata
    for step in eff.get("after") or []:
        adata = sm.tl.labelCells(adata, **step["kwargs"], verbose=False) or adata
    return adata


@per_image
def test_computational_r4_13_a_dim_image_is_flagged_whole_and_named(tmp_path, supported):
    eff = tools.effective("quality", {"image_qc": False}, WORK, DOC, "q")
    adata = _run_quality(_cells(tmp_path), eff)
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    reasons = adata.obs[eff["label"]].astype(str)
    in_c = reasons[adata.obs["imageid"] == "c"]
    # Every cell of the dim image is flagged; those no position reason named first say "odd image".
    assert (in_c != "keep").all() and (in_c == "odd image").mean() > 0.5
    # The per-image MAD bounds still find the fragments in image a.
    assert set(reasons.iloc[[0, 1, 2]]) <= {"size", "isolated", "crowded", "overlapping"}
    body = results.quality_summary(path, eff["label"], WORK, eff)
    assert body["images_failed"] == ["c"]
    rest = body["headline"]["rest"]
    assert "Flagged as a whole: c (DNA1 median 0.2x the other images')" in rest
    notes = " ".join(n["text"] for n in body["notes"])
    assert "each against its own image" in notes and "by definition" not in notes + rest
    assert {"value": "odd image", "label": "Odd image", "n": int((reasons == "odd image").sum())} in body["reasons"]


@per_image
def test_computational_r2_01_leave_flagged_out_by_reason_with_the_share_per_type(tmp_path, supported):
    eff = tools.effective("quality", {"image_qc": False}, WORK, DOC, "q")
    adata = _run_quality(_cells(tmp_path, dim=None, types=True), eff)
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    by_type = results._flagged_by_type(path, eff["label"], "phenotype", WORK)
    rows = {r["type"]: r for r in by_type["rows"]}
    assert rows["T"]["flagged"] >= 3
    assert by_type["column"] == "phenotype" and by_type["overall"] is not None
    # What leaves is decided in the QC review (test_qc_review), not on a leave-out bar under the step.
    label = eff["label"]
    doc = {"cells": [{"id": "q", "tool": "quality", "run": {"status": "done", "effective": {"label": label}}}]}
    assert notebooks._followups(doc["cells"][0], doc) == []


def test_computational_r2_01_the_type_report_speaks_only_when_one_type_loses_far_more(monkeypatch):
    table = pd.DataFrame({"keep": [90, 400], "size": [10, 0]}, index=["T", "B"])
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: table.copy())
    made = results._flagged_by_type("p", "q", "phenotype", WORK)
    assert made["text"].startswith("Leaving the flagged cells out would remove 10% of T, against 2.0%")
    even = pd.DataFrame({"keep": [95, 380], "size": [5, 20]}, index=["T", "B"])
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: even.copy())
    assert results._flagged_by_type("p", "q", "phenotype", WORK)["text"] == ""
    assert results._flagged_by_type("p", "q", None, WORK) is None


# -- clusters and images -----------------------------------------------------------


def test_computational_r4_14_clusters_that_follow_images_are_said_without_an_integration_offer():
    follows = pd.DataFrame({"0": [300, 2, 1], "1": [1, 290, 3], "2": [0, 4, 310]}, index=["a", "b", "c"])
    note = results.follows_images(follows, {})
    assert note["kind"] == "follows" and note["text"].startswith("Clusters follow images")
    assert "integrat" not in note["text"].lower() and "batch correct" not in note["text"].lower()
    mixed = pd.DataFrame({"0": [100, 100, 100], "1": [100, 110, 90], "2": [90, 2, 1]}, index=["a", "b", "c"])
    note = results.follows_images(mixed, {})
    assert note["kind"] == "composition" and "1 of 3 clusters comes mostly from one image" in note["text"]
    assert "cluster 2: 96.8% from a" in note["text"]
    shared = pd.DataFrame({"0": [100, 100], "1": [100, 110]}, index=["a", "b"])
    assert results.follows_images(shared, {})["kind"] == "shared"
    assert results.follows_images(pd.DataFrame({"0": [5]}, index=["a"]), {}) is None
    st = results.follows_images(follows, {"data_mode": "st-cell"})
    assert "samples" in st["text"]


# -- the stability check -------------------------------------------------------------


def _clustered(tmp_path, kind):
    import anndata

    rng = np.random.default_rng(0)
    n = 900
    if kind == "noise":
        X = rng.normal(100, 1, (n, 6))
    else:
        kinds = rng.integers(0, 3, n)
        X = rng.normal(0, 1, (n, 6))
        X[np.arange(n), kinds * 2] += 10
    obs = pd.DataFrame({"imageid": rng.choice(["a", "b"], n)}, index=[str(i) for i in range(n)])
    adata = anndata.AnnData(X.astype("float32"), obs=obs, var=pd.DataFrame(index=[f"m{i}" for i in range(6)]))
    kwargs = {"method": "kmeans", "k": 3, "layer": None, "log": False, "label": "kmeans_k3"}
    sm.tl.cluster(adata, **kwargs, verbose=False)
    path = tmp_path / f"{kind}.h5ad"
    adata.write_h5ad(path)
    return path, {"label": "kmeans_k3", "kwargs": kwargs}


def test_qa_data_01_computational_r4_15_stability_says_noise_may_be_one_population(tmp_path):
    path, eff = _clustered(tmp_path, "noise")
    found = results.stability_check(path, eff, {"image_column": "imageid", "n_cells": 900})
    assert found["verdict"] == "continuum" and found["separation"] < results.SEPARATION_FLOOR
    assert "may be a continuum or one population" in found["text"]
    path, eff = _clustered(tmp_path, "groups")
    found = results.stability_check(path, eff, {"image_column": "imageid", "n_cells": 900})
    assert found["verdict"] == "separated" and found["seed_ari"] >= 0.9
    assert found["text"].startswith("Reproducible: reseeded runs agree")
    # Read-only: the working file has no stability record afterwards.
    import h5py

    with h5py.File(path, "r") as f:
        assert not any("stability" in k or "quality" in k for k in f["uns"].keys())


def test_qa_data_01_the_stability_check_is_kept_per_run_and_only_for_clustering(monkeypatch):
    doc = {"id": "nb", "cells": [{"id": "k", "tool": "cluster", "run": {"status": "done", "run_id": "r1",
                                                                         "effective": {"label": "x"}}},
                                 {"id": "m", "tool": "markers", "run": {"status": "done", "run_id": "r2"}}]}
    kept = {}
    monkeypatch.setattr(notebooks.store, "load", lambda nb: doc)
    monkeypatch.setattr(notebooks.store, "get_result", lambda nb, key: kept.get(key))
    monkeypatch.setattr(notebooks.store, "put_result", lambda nb, key, body: kept.__setitem__(key, body))
    monkeypatch.setattr(notebooks, "_shown_run", lambda cell: cell["run"])
    assert notebooks.stability("nb", "k") is None
    kept["r1:stability:1"] = {"text": "kept"}
    assert notebooks.stability("nb", "k", compute=True) == {"text": "kept"}
    with pytest.raises(notebooks.RunError, match="Only a Clustering or Neighborhood detection step"):
        notebooks.stability("nb", "m")


# -- interaction across images ----------------------------------------------------------


def test_computational_r4_03_interaction_is_tested_across_three_images_or_more():
    work = {**WORK, "columns": [{"name": "phenotype", "kind": "category"}], "x_column": "X_centroid",
            "y_column": "Y_centroid"}
    doc = {"cells": [{"id": "i", "tool": "interaction", "params": {}}]}
    eff = tools.effective("interaction", {"source": "phenotype"}, work, doc, "i")
    across = eff["after"][0]
    assert across["key"] == "tl.summarizeSamples"
    assert across["kwargs"] == {"values": eff["label"], "nullValue": 0.0, "replicateBy": "imageid",
                                "label": f"{eff['label']}_across", "recompute": True}
    two = tools.effective("interaction", {"source": "phenotype"}, {**work, "images": ["a", "b"]}, doc, "i")
    assert "after" not in two
    assert "tl.summarizeSamples" in [c["key"] for c in __import__(
        "plexora.plugins.scimap.server.graph", fromlist=["load"]).load()["tools"]["interaction"]["calls"]]


def test_computational_r4_03_the_headline_reads_p_across_images_only_as_a_gate():
    pairs = [{"from": "A", "to": "B", "log_ratio": 1.2, "observed": 40, "expected": 18, "n_images": 8,
              "above": 8, "floored": False, "p_adjusted": 0.01},
             {"from": "A", "to": "A", "log_ratio": -0.5, "observed": 20, "expected": 28, "n_images": 8,
              "above": 1, "floored": False, "p_adjusted": 0.3}]
    made = headlines.interaction(pairs, n_images=8, symmetric=True,
                                 across={"n": 8, "unit": "image", "min_p": 0.0078, "can_reach_alpha": True,
                                         "n_tested": 2})
    # Against shuffled labels the test across images is told below the headline, which leads with what was measured.
    assert "Against shuffled labels" in made["headline"]["rest"]
    assert any("Across 8 images, 1 of 2 pairs are neighbors more often than with shuffled labels and 1 less often." in n["text"] for n in made["notes"])
    assert made["contract"]["p_read"] is True and made["contract"]["across_images"]["tested"]
    small = headlines.interaction(pairs, n_images=3, symmetric=True,
                                  across={"n": 3, "unit": "patient", "min_p": 0.25, "can_reach_alpha": False,
                                          "n_tested": 2})
    assert any(n["text"].startswith("Across 3 patients the test cannot reach p < 0.05 (smallest possible p 0.25): "
                                    "this describes") for n in small["notes"])
    assert small["contract"]["p_read"] is False


def test_computational_r4_03_interaction_across_six_images_end_to_end(tmp_path):
    import anndata

    rng = np.random.default_rng(2)
    frames = []
    for image in range(6):
        n = 300
        x, y = rng.uniform(0, 600, n), rng.uniform(0, 600, n)
        kinds = np.where(x < 300, "A", "B")           # A and B sit apart in every image
        frames.append(pd.DataFrame({"imageid": f"i{image}", "X_centroid": x, "Y_centroid": y,
                                    "phenotype": kinds}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [str(i) for i in range(len(obs))]
    adata = anndata.AnnData(np.zeros((len(obs), 1), dtype="float32"), obs=obs)
    images = [f"i{i}" for i in range(6)]
    work = {**WORK, "images": images, "columns": [{"name": "phenotype", "kind": "category"}],
            "x_column": "X_centroid", "y_column": "Y_centroid"}
    doc = {"cells": [{"id": "i", "tool": "interaction", "params": {}}]}
    eff = tools.effective("interaction", {"source": "phenotype", "radius": 40, "permutations": 100}, work, doc,
                          "i")
    sm.sp.spatialCooccurrence(adata, **eff["kwargs"], verbose=False)
    for step in eff["after"]:
        sm.tl.summarizeSamples(adata, **step["kwargs"], verbose=False)
    path = tmp_path / "i.h5ad"
    adata.write_h5ad(path)
    body = results.interaction(path, eff["label"], "phenotype", work)
    across = body["contract"]["across_images"]
    assert across["tested"] and across["n"] == 6 and across["can_reach_alpha"]
    assert any("Across 6 images" in n["text"] for n in body["notes"]), "told below the headline against shuffled labels"
    ab = next(p for p in body["pairs"] if {p["from"], p["to"]} == {"A", "B"})
    assert ab["log_ratio"] < 0 and ab["p_adjusted"] is not None


# -- regions too small to test ------------------------------------------------------------


def test_qa_data_20_regions_left_out_for_too_few_cells_are_named():
    rows = [{"image": "img", "roi": "Tumour", "feature": "A", "log2Ratio": 1.0, "observed": 40, "expected": 20}]
    made = headlines.region_enrichment(rows, "ROI", too_small=np.asarray(["Stroma in img (1)", "Box in img (0)"]),
                                       min_cells=10)
    # Named under "In your result" (reading.py reads the contract), not in the headline.
    assert made["contract"]["too_small"] == ["Stroma in img (1)", "Box in img (0)"]
    assert "Left out" not in made["headline"]["rest"]
    assert "too_small" not in headlines.region_enrichment(rows, "ROI")["contract"]


# -- small data ------------------------------------------------------------------------------


def test_small_data_no_neighbour_in_reach_is_refused_in_plain_words():
    """64 cells 128 px apart at radius 30: SCIMAP Pro now says why (it raised
    "No objects to concatenate" and "Length of values (0)..." before), and the
    step says it in the notebook's words."""
    from plexora.plugins.scimap.server import errors

    for raised in ("No two labelled cells are neighbours within a radius of 30 in any image, so there is "
                   "nothing to count. Increase `radius`, or use graphMethod='knn'.",
                   "No cell has a labelled neighbour within a radius of 30, so there are no neighbourhoods "
                   "to group. Increase `radius`, or use graphMethod='knn'."):
        err = errors.translate(ValueError(raised))
        assert err.code == "invalid_input"
        assert err.message == ("No two cells are within this radius of each other, so there are no neighbors to count. "
                               "Use a larger radius, or Nearest cells.")
        assert "`" not in err.message and "graphMethod" not in err.message


def test_small_data_interaction_and_neighborhoods_raise_the_plain_reason_on_64_cells():
    import anndata

    xs, ys = np.meshgrid(np.arange(8) * 128.0, np.arange(8) * 128.0)
    obs = pd.DataFrame({"X_centroid": xs.ravel(), "Y_centroid": ys.ravel(), "imageid": "synth",
                        "groups": pd.Categorical(np.arange(64) % 3)}, index=[f"c{i}" for i in range(64)])
    adata = anndata.AnnData(np.zeros((64, 1), dtype="float32"), obs=obs)
    with pytest.raises(ValueError, match="No two labelled cells are neighbours within a radius of 30"):
        sm.sp.spatialCooccurrence(adata.copy(), phenotype="groups", radius=30.0, nPerms=20, verbose=False)
    with pytest.raises(ValueError, match="No cell has a labelled neighbour within a radius of 30"):
        sm.sp.spatialDomains(adata.copy(), method="count", phenotype="groups", nDomains=3, radius=30.0,
                             verbose=False)
    sm.sp.spatialCooccurrence(adata, phenotype="groups", graphMethod="knn", knn=8, nPerms=20, label="ix",
                              verbose=False)
    assert len(adata.uns["ix"])


# -- cyclic imaging: SCIMAP Pro's pp.cycleRetention, called with what only Plexora knows ----------------------

ORDER = ["Nucleus", "CD3", "CD8", "Nucleus2", "SOX9", "NGFR"]
CYCLIC = {**WORK, "markers": ["CD3", "CD8", "SOX9", "NGFR"],
          "columns": [{"name": "Area", "kind": "number"}, {"name": "Nucleus", "kind": "number"},
                      {"name": "Nucleus2", "kind": "number"}, {"name": "AF3", "kind": "number"}]}


@pytest.fixture
def retention(monkeypatch):
    real = install.has_function
    monkeypatch.setattr(install, "has_function", lambda key: True if key == "pp.cycleRetention" else real(key))
    monkeypatch.setattr(tools, "channel_order", lambda work: ORDER)
    monkeypatch.setattr(tools, "_qc_cycle_groups", lambda work: None)


def _call(eff):
    return next((b for b in eff["before"] if b["key"] == "pp.cycleRetention"), None)


@per_image
def test_cycles_are_one_scimappro_call_with_the_channel_order(supported, retention):
    # pca 6: Nucleus2 at zero in 22% of one image's cells, which a MAD bound on Nucleus2 alone never caught.
    eff = tools.effective("quality", {"image_qc": False}, CYCLIC, DOC, "q")
    call = _call(eff)
    assert call["kwargs"]["channelOrder"] == ORDER and call["kwargs"]["stains"] is None
    assert call["kwargs"]["imageId"] == "imageid" and call["kwargs"]["label"] == f"{eff['label']}_cycles"
    # Not a Quality reason: the leave-out keeps cells by the column itself.
    assert not any("lost" in str(a["kwargs"].get("value")) for a in eff["after"])
    assert eff["checks"]["cycles"]["column"] == f"{eff['label']}_cycles"
    assert "Cycles checked" in tools.chips("quality", eff, CYCLIC)


@per_image
def test_stains_chosen_in_advanced_and_qc_cycles_are_handed_over(supported, retention, monkeypatch):
    eff = tools.effective("quality", {"image_qc": False, "cycle_stains": ["Nucleus", "Nucleus2"]}, CYCLIC, DOC, "q")
    assert _call(eff)["kwargs"]["stains"] == ["Nucleus", "Nucleus2"] and _call(eff)["kwargs"]["cycles"] is None
    groups = [["Nucleus", "CD3", "CD8"], ["Nucleus2", "SOX9", "NGFR"]]
    monkeypatch.setattr(tools, "_qc_cycle_groups", lambda work: groups)
    eff = tools.effective("quality", {"image_qc": False}, CYCLIC, DOC, "q")
    assert _call(eff)["kwargs"]["cycles"] == groups


@per_image
def test_one_stain_runs_nothing_and_says_nothing(supported, retention):
    eff = tools.effective("quality", {"image_qc": False}, WORK, DOC, "q")
    assert _call(eff) is None and "cycle_problem" not in eff["checks"] and "cycle_note" not in eff["checks"]


@per_image
def test_no_stain_is_a_note_and_one_chosen_stain_a_headline(supported, retention):
    eff = tools.effective("quality", {"image_qc": False}, {**WORK, "markers": ["CD3", "CD8"]}, DOC, "q")
    assert _call(eff) is None and "under Advanced" in eff["checks"]["cycle_note"]
    eff = tools.effective("quality", {"image_qc": False, "cycle_stains": ["Nucleus"]}, CYCLIC, DOC, "q")
    assert _call(eff) is None and "at least two" in results._skipped_checks(eff)[-1]


@per_image
def test_centred_values_without_raw_skip_the_cycles_and_say_so(supported, retention):
    """z-scores hold no intensity to take a share of: SCIMAP Pro raises on them, and the step would stop with it.
    With raw values kept, or the stains in obs, the check runs."""
    held = {**CYCLIC, "markers": ORDER, "raw": False, "x_centred": True}
    eff = tools.effective("quality", {"image_qc": False}, held, DOC, "q")
    assert _call(eff) is None and any("only centered ones" in line for line in results._skipped_checks(eff))
    for work in ({**held, "raw": True}, {**CYCLIC, "raw": False, "x_centred": True}):
        assert _call(tools.effective("quality", {"image_qc": False}, work, DOC, "q"))


def test_centred_values_are_told_from_the_first_rows():
    from plexora.plugins.scimap.server import working

    def facts(values):
        return working._matrix_facts_of(False, [], lambda key: None, lambda: values)

    rng = np.random.default_rng(0)
    assert facts(rng.normal(size=(50, 4)))["x_centred"] is True
    assert "x_centred" not in facts(rng.gamma(2, 500, (50, 4))) and "x_centred" not in facts(rng.random((50, 4)))


@per_image
def test_an_older_scimappro_says_the_cycles_were_not_checked(supported, monkeypatch):
    monkeypatch.setattr(tools, "channel_order", lambda work: ORDER)
    real = install.has_function
    monkeypatch.setattr(install, "has_function", lambda key: False if key == "pp.cycleRetention" else real(key))
    eff = tools.effective("quality", {"image_qc": False}, CYCLIC, DOC, "q")
    assert _call(eff) is None
    assert any("pp.cycleRetention" in line for line in results._skipped_checks(eff))


def test_the_cycle_section_reads_scimappros_tables(monkeypatch):
    images = pd.DataFrame({"nCells": [24957, 108930], "cycle1": [1.0, 1.0], "cycle2": [0.5985, 0.5783]},
                          index=["a", "b"])
    cycles = pd.DataFrame({"stain": ["Nucleus", "Nucleus2"], "markers": ["CD3,CD8", "SOX9,NGFR"],
                           "nMarkers": [2, 2], "failed": [False, True], "medianPassing": [1.0, 0.4]},
                          index=["1", "2"])
    opts = pd.DataFrame({"kind": ["best"], "through": [2], "out": ["a"], "markers": [4], "ofMarkers": [4],
                         "cells": [63000], "ofCells": [133887], "images": [1], "ofImages": [2], "data": [0.47]})
    frames = {"q_cycles": images, "q_cycles_cycles": cycles, "q_cycles_options": opts}
    monkeypatch.setattr(results, "_uns_frame", lambda path, key: frames[key])
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"suggestThrough": 1, "suggestOut": "a,b",
                                                                 "keepShare": 0.95, "imageOut": 0.7})
    panel = results.cycle_panel("w.h5ad", "q", WORK, {"cycles": {"column": "q_cycles", "said": "the channel names"}})
    assert panel["column"] == "q_cycles" and panel["suggest_through"] == 1 and panel["suggest_out"] == ["a", "b"]
    assert panel["cycles"][1] == {"index": 2, "stain": "Nucleus2", "markers": ["SOX9", "NGFR"], "failed": True}
    assert panel["images"][0] == {"image": "a", "n": 24957, "kept": [1.0, 0.5985]}
    assert panel["options"][0]["out"] == ["a"] and "Nucleus2 looks failed" in panel["warnings"][0]


def test_each_reason_has_one_category_in_the_leave_out():
    assert tools.quality_category("image QC") == "image_qc"
    assert tools.quality_category("odd image") == "images"
    assert tools.quality_category("faint nucleus") == "cells"
    assert tools.quality_category("crowded") == "position"
    assert tools.quality_category("something new") == "other"


def test_a_flat_subset_keeps_only_the_markers_it_is_given(monkeypatch):
    from plexora.plugins.scimap.server import subsetstep

    real = install.supports
    monkeypatch.setattr(install, "supports", lambda f: True if f in ("subset", "subset_markers") else real(f))
    monkeypatch.setattr(subsetstep, "with_leave_out", lambda document, work, where: where)
    monkeypatch.setattr(subsetstep, "target", lambda document, cell_id, name: "/tmp/x.h5ad")
    work = {**CYCLIC, "columns": CYCLIC["columns"] + [{"name": "q", "kind": "category"},
                                                     {"name": "imageid", "kind": "category"}]}
    plan = subsetstep.plan(DOC, work, {"where": {"q": ["keep"]}, "markers": ["CD3", "CD8", "GONE"]}, "s")
    assert plan["kwargs"]["markers"] == ["CD3", "CD8"]
    assert plan["data"]["markers"] == ["CD3", "CD8"]
