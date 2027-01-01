"""Neighborhood detection over many images (2026-12-26).

- A patient with several images counts once in "In N of M", and the patient that holds most of a neighborhood is
  named: "in 80 of 100 patients" hides that half its cells are one patient's.
- By image: the share of every image each neighborhood holds, the images standing group by group.
- Bars and names in number order (domain_2 before domain_10), and hover text in words.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, headlines, install, notebooks, reading, results, tools, views

KINDS = [f"kind {i:02d}" for i in range(30)]
N_IMAGES, N = 120, 24


def _work(path, images):
    return {"exists": True, "path": path, "images": images, "image_column": "imageid", "uns": [], "layers": ["X"],
            "raw": False, "markers": ["m1", "m2"], "data_mode": "imaging",
            "columns": [{"name": "ct", "kind": "category", "n": len(KINDS), "categories": KINDS},
                        {"name": "patient", "kind": "category", "n": 100, "categories": [f"P{i:03d}" for i in range(100)]},
                        {"name": "arm", "kind": "category", "n": 3, "categories": ["a", "b", "c"]}]}


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """120 images of 100 patients (the first 20 have two), 30 cell types in patches; one type's patches are nearly
    all in patient P000."""
    pytest.importorskip("scimappro")
    if not (install.has_param("sp.domainEnrichment", "replicateBy")
            and install.has_param("pl.domainEnrichment", "groupBy")):
        pytest.skip("SCIMAP Pro without sp.domainEnrichment(replicateBy=)")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(0)
    images = [f"s{i:03d}" for i in range(N_IMAGES)]
    rows = []
    for i, image in enumerate(images):
        patient = i if i < 100 else i - 100
        patches = list(rng.choice(np.arange(1, 30), 5, replace=False)) + ([0] * 20 if patient == 0 else [])
        for k, patch in enumerate(patches):
            for kind in np.where(rng.random(40) < 0.85, patch, rng.integers(1, 30, 40)):
                rows.append((image, f"P{patient:03d}", "abc"[patient % 3], KINDS[kind],
                             200 * k + rng.uniform(0, 100), rng.uniform(0, 100)))
    obs = pd.DataFrame(rows, columns=["imageid", "patient", "arm", "ct", "X_centroid", "Y_centroid"])
    obs.index = [f"c{i}" for i in range(len(obs))]
    for column in ("imageid", "patient", "arm", "ct"):
        obs[column] = obs[column].astype("category")
    path = str(tmp_path_factory.mktemp("cohort") / "cohort.h5ad")
    ad.AnnData(X=rng.random((len(obs), 2)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2"])).write_h5ad(path)
    work = _work(path, images)
    patch = pytest.MonkeyPatch()
    patch.setattr(tools, "column_roles", lambda document, w: {"ct": "labels", "patient": "replicates"})
    patch.setattr(tools, "replicate_for", lambda document, w, roles: "patient")
    patch.setattr(tools, "replicate_count", lambda document, w, column: 100)
    try:
        eff = tools.effective("neighborhoods", {"source": "ct", "n": N, "radius": 60, "graph": "radius",
                                                "label": "nbh"}, work, {"cells": []}, "c1")
    finally:
        patch.undo()
    adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff["after"]:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    # As working.py lists the new column: SCIMAP Pro stores its categories in string order.
    work["columns"].append({"name": "nbh", "kind": "category", "n": N,
                            "categories": sorted(f"domain_{i}" for i in range(N))})
    return path, eff, work


def test_a_patient_counts_once_and_the_one_that_holds_a_neighborhood_is_named(cohort):
    path, eff, work = cohort
    step = next(s for s in eff["after"] if s["key"] == "sp.domainEnrichment")
    assert step["kwargs"]["replicateBy"] == "patient" and eff["inputs"]["replicate"] == "patient"
    niches = results.niche_calls(results.neighborhoods(path, "nbh", "ct", work)["niches"])
    assert (niches["n_images"], niches["word"], niches["words"]) == (100, "patient", "patients")
    assert len(niches["rows"]) == N and all(r["present"] <= 100 for r in niches["rows"])
    owned = [r for r in niches["rows"] if r["mostly_one"]]
    assert [r["top"]["name"] for r in owned] == ["P000"] and owned[0]["verdict"] == "Doubtful"
    note = headlines.niche_one(niches)
    assert note["kind"] == "warning" and "from P000" in note["text"] and "one patient" in note["text"]
    assert "few patients" in headlines.niche_hypothesis(niches)


def test_half_of_a_neighborhood_in_one_of_a_few_images_is_not_a_flag():
    def rows(n):
        return {"rows": [{"id": "domain_0", "name": "T", "present": n, "n_images": n, "types": [],
                          "top": {"name": "i0", "share": 0.6}}], "n_images": n, "testable": False, "min_p": None}

    assert results.niche_calls(rows(4))["rows"][0]["mostly_one"] is False  # of a few images, one often holds half
    assert results.niche_calls(rows(5))["rows"][0]["mostly_one"] is True
    assert headlines.niche_one(results.niche_calls(rows(4))) is None and headlines.niche_one(None) is None


def _draw(cohort, view, opts=None):
    path, eff, work = cohort
    drawn = figures.draw("neighborhoods", eff, path, {**work, "image_groups": ["arm"]}, view, opts or {})
    assert "error" not in drawn, drawn.get("error")
    return drawn


def test_by_image_is_one_column_per_image_group_by_group(cohort):
    path, eff, work = cohort
    alone = views.context("neighborhoods", eff, work, display={"image_groups": ["arm", "gone"], "images_by": "gone"})
    view = next(v for v in views.offered("neighborhoods", alone) if v.id == "byimage")
    assert alone.image_groups == ["arm"] and views.defaults(view, alone)["image_group"] == "", "nobody compared by arm"
    c = views.context("neighborhoods", eff, work, display={"image_groups": ["arm", "gone"], "images_by": "arm"})
    assert c.image_groups == ["arm"] and views.defaults(view, c)["image_group"] == "arm"
    kw = view.kw(c, views.defaults(view, c))
    assert (kw["value"], kw["groupBy"], kw["clusterColumns"]) == ("images", "arm", True)
    drawn = _draw(cohort, "byimage")
    trace = next(t for t in drawn["figure"]["data"] if t["type"] == "heatmap")
    assert len(trace["x"]) == N_IMAGES and trace["y"][:3] == ["domain_0", "domain_1", "domain_2"]
    assert "% of the image's cells" in trace["customdata"][0][0][0] and "domain" not in trace["hovertemplate"]


def test_the_matrix_and_the_bars_read_in_words_and_in_number_order(cohort):
    trace = _draw(cohort, "enrichment")["figure"]["data"][0]
    said = trace["customdata"][0][0][0]
    assert "of the neighborhood's cells" in said and "x its share of the tissue" in said and "e+" not in str(trace["customdata"])
    assert "share in neighborhood" in str(trace["colorbar"])
    bars = _draw(cohort, "holds")
    order = bars["figure"]["layout"]["xaxis"]["ticktext"]
    assert list(order)[:12] == [f"domain_{i}" for i in range(12)]
    names = [f"domain_{i}" for i in range(12)]
    assert sorted(reversed(names), key=results._natural) == names
    assert sorted(["b", "10", "2", "a"], key=results._natural) == ["2", "10", "a", "b"]


def test_the_heatmaps_note_names_two_that_are_alike_and_counts_the_rest():
    note = "9 rows (nbh) x 4 columns (ct); against every cell pooled; " + "; ".join(
        f"domain_{i}, domain_{i + 1} hold nearly the same mix" for i in range(0, 8, 2))
    said = figures._pairs_note({"fn": "domainEnrichment"}, None, note)
    assert said.count("same mix") == 2 and said.endswith("; 2 more alike") and "against every cell pooled" in said
    assert figures._pairs_note({"fn": "domainEnrichment"}, None, "9 rows") == "9 rows"


def test_in_your_result_reads_by_image():
    rows = [{"id": "domain_0", "present": 20, "n_images": 33, "top": {"name": "P27", "share": 0.56}},
            {"id": "domain_1", "present": 33, "n_images": 33, "top": {"name": "P29", "share": 0.07}}]
    body = {"groups": [{"id": "domain_0", "count": 50}, {"id": "domain_1", "count": 60}],
            "composition": {"column": "ct", "kinds": ["T"], "fractions": [[1.0], [1.0]]},
            "niches": {"rows": rows, "word": "patient", "words": "patients"}}
    said = str(reading._neighborhoods("neighborhoods", "byimage", body, {}, {}, "imaging"))
    assert "56% of domain_0 comes from P27." in said and "In every patient: domain_1." in said


def test_compare_by_offers_no_patient_and_no_name_of_one_image_each(monkeypatch):
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell: {"images": ["a"] * 9})
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {})
    monkeypatch.setattr(tools, "columns_for", lambda role, roles, work: ["patient", "batch", "Side", "MMR"])
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {"i": {}})
    monkeypatch.setattr(tools, "image_groups", lambda document, work: ["batch", "Side", "MMR"])
    monkeypatch.setattr(tools, "compare_prefill", lambda document, work, roles: {"by": "MMR", "replicate": "patient"})
    monkeypatch.setattr(tools, "group_tally", lambda document, work, by, unit: {"a": 1, "b": 1} if by == "batch" else {"x": 5, "y": 28})
    offers = notebooks._niche_compare({}, "c1", "nbh", 9)["offers"]
    assert [o["label"] for o in offers] == ["MMR", "Side"]
