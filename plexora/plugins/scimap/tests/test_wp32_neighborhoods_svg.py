"""WP32: Neighborhoods and spatially variable genes.

- Neighborhood detection scores each neighborhood against the tissue-wide mix (SCIMAP Pro
  sp.domainEnrichment), opens on that heatmap (raw shares second), names near-duplicate neighborhoods in the
  headline, drops "each neighborhood is a compartment" and offers Merge (BIOLOGIST-13, BEGINNER-R5-09).
- Check stability is offered for neighborhoods (COMPUTATIONAL-R5-08).
- After a clustering, pairs that agree but for one feature are named with Merge and Leave-out offers
  (BIOLOGIST-R5-06, Clustering part).
- Spatially variable genes gets "Within each cell type" (BIOLOGIST-14); its tissue map opens on the step's
  top gene and names it (INTERPRETATION-R5-15).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, headlines, notebooks, reading, results, tools, views


@pytest.fixture
def roles(monkeypatch):
    now = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


def _work(path=None, images=("i0", "i1"), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m1", "m2", "m3"], "data_mode": "imaging",
            "columns": [{"name": "ct", "kind": "category", "n": 4, "categories": ["T", "B", "M", "Tumour"]},
                        {"name": "nbh", "kind": "category", "n": 4,
                         "categories": ["domain_0", "domain_1", "domain_2", "domain_3"]}],
            **extra}


@pytest.fixture(scope="module")
def domains(tmp_path_factory):
    """Two images; four quadrants per image: two hold the same T/B/M mix, one is tumour, one is B. The
    neighborhoods step's own calls run on it (sp.spatialDomains, then sp.domainEnrichment)."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(0)
    mixes = [([0.6, 0.3, 0.1, 0.0], (0, 0)), ([0.6, 0.3, 0.1, 0.0], (600, 0)),
             ([0.05, 0.05, 0.1, 0.8], (0, 600)), ([0.1, 0.8, 0.1, 0.0], (600, 600))]
    kinds = np.array(["T", "B", "M", "Tumour"])
    rows = []
    for image in ("i0", "i1"):
        for mix, (x0, y0) in mixes:
            for kind in rng.choice(kinds, 400, p=mix):
                rows.append({"X_centroid": x0 + rng.uniform(0, 500), "Y_centroid": y0 + rng.uniform(0, 500),
                             "imageid": image, "ct": kind})
    obs = pd.DataFrame(rows)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for column in ("imageid", "ct"):
        obs[column] = obs[column].astype("category")
    path = tmp_path_factory.mktemp("domains") / "domains.h5ad"
    ad.AnnData(X=rng.random((len(obs), 3)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2", "m3"])).write_h5ad(path)
    work = _work(str(path), n_cells=len(obs))
    eff = tools.effective("neighborhoods", {"source": "ct", "n": 4, "radius": 60, "graph": "radius",
                                            "label": "nbh"}, work, {"cells": []}, "c1")
    adapter.execute(str(path), eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff["after"]:
        adapter.execute(str(path), step["key"], step["kwargs"], label=step.get("label"))
    return str(path), eff


def test_biologist_13_neighborhoods_score_each_against_the_tissue(roles):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    roles.update({"ct": "labels"})
    eff = tools.effective("neighborhoods", {"source": "ct", "label": "nbh"}, _work(), {"cells": []}, "c1")
    after = [s for s in eff.get("after") or () if s["key"] == "sp.domainEnrichment"]
    assert after and after[0]["kwargs"]["domains"] == "nbh" and after[0]["kwargs"]["phenotype"] == "ct"
    assert after[0]["label"] == "nbh_enrichment"


def test_biologist_13_the_step_opens_on_the_enrichment_heatmap_raw_shares_second(domains):
    path, eff = domains
    c = views.context("neighborhoods", eff, _work(path))
    assert views.primary("neighborhoods", c).id == "enrichment"
    assert [v.id for v in views.offered("neighborhoods", c)][:2] == ["enrichment", "holds"]
    drawn = figures.draw("neighborhoods", eff, path, _work(path), "enrichment")
    assert "error" not in drawn, drawn.get("error")
    assert drawn["title"] == "Each neighborhood against the tissue (log2 ratio)"
    trace = drawn["figure"]["data"][0]
    # Diverging around 0: the tumour quadrant is far above the tissue for Tumour.
    assert "share in neighborhood / share in tissue" in str(trace.get("colorbar"))
    # A run without the enrichment (older SCIMAP Pro) opens on the raw shares, as before.
    old = {k: v for k, v in eff.items() if k != "after"}
    assert views.primary("neighborhoods", views.context("neighborhoods", old, _work(path))).id == "holds"
    # A renamed neighborhood column has no phenotype beside it: no enrichment view either.
    assert "enrichment" not in {v.id for v in views.CATALOGUE["nbh_labels"]}


def test_beginner_r5_09_near_duplicate_neighborhoods_are_named_in_the_headline(domains):
    path, eff = domains
    body = results.summarize("neighborhoods", eff, path, _work(path))
    dup = body["near_duplicates"]
    assert len(dup) == 1 and len(dup[0]) == 2
    text = body["headline"]["rest"]
    a, b = dup[0]
    assert f"{a} and {b.split('_')[-1]} hold nearly the same mix: likely one compartment." in text


def test_beginner_r5_09_short_names_say_the_prefix_once():
    assert headlines.short_names(["domain_0", "domain_1", "domain_2", "domain_4"]) == "domain_0, 1, 2 and 4"
    assert headlines.short_names(["domain_0", "domain_1"], joiner="+") == "domain_0+1"
    assert headlines.short_names(["3", "12"]) == "3 and 12"
    assert headlines.near_duplicate_domains([["domain_0", "domain_1", "domain_2", "domain_4"]]) == [
        "Neighborhoods domain_0, 1, 2 and 4 hold nearly the same mix: likely one compartment."]


def test_beginner_r5_09_the_compartment_line_is_dropped_and_merge_offered():
    document = {"cells": [], "working": {"data_mode": "imaging"}}
    said = reading.line("neighborhoods", {}, "imaging")
    assert "each neighborhood is a tissue compartment" in said["text"]
    body = {"column": "nbh", "near_duplicates": [["domain_0", "domain_1", "domain_2"]]}
    said, body = notebooks._near_duplicates(document, "neighborhoods", body, said)  # noqa: SLF001
    assert "compartment" not in said["text"].replace("fewer compartments", "") and said["kind"] == "hypothesis"
    offer = body["notes"][0]["offer"]
    assert offer["tool"] == "name_groups" and offer["label"] == "Merge domain_0, 1 and 2"
    assert offer["params"] == {"source": "nbh", "names": {"domain_0": "domain_0+1+2", "domain_1": "domain_0+1+2",
                                                          "domain_2": "domain_0+1+2"}}
    assert "the original column is kept" in body["notes"][0]["text"]


def test_beginner_r5_09_reading_guide_has_the_enrichment_view_and_the_mixed_voronoi():
    guide = reading.for_view("neighborhoods", "enrichment", "imaging")
    assert guide and "tissue as a whole" in guide["question"]
    voronoi = reading.for_view("neighborhoods", "voronoi", "imaging")
    assert any("mixed everywhere" in p["see"] for p in voronoi["patterns"])


def test_computational_r5_08_check_stability_runs_for_neighborhoods(domains, monkeypatch):
    path, eff = domains
    found = results.stability_check(path, eff, _work(path, n_cells=3200))
    assert found["verdict"] in ("separated", "unstable", "continuum", "unknown"), found
    assert found["n"] > 0 and "neighborhoods" in found["text"]
    assert found["seed_ari"] is not None and found["seed_ari"] > 0.5
    # The notebook route accepts a Neighborhood detection step.
    document = {"cells": [{"id": "c1", "tool": "neighborhoods", "run": {"status": "done", "run_id": "r1",
                                                                         "effective": eff}}]}
    monkeypatch.setattr(notebooks.store, "load", lambda nid: document)
    monkeypatch.setattr(notebooks.store, "get_result", lambda nid, key: {"verdict": "separated", "text": "kept"})
    assert notebooks.stability("nb", "c1")["text"] == "kept"


def test_computational_r5_08_a_failed_neighborhoods_check_says_neighborhoods():
    found = results.stability_check("/nope.h5ad", {"key": "sp.spatialDomains", "label": "nbh"}, _work())
    assert found["verdict"] == "failed" and "neighborhoods" in found["text"] and "clusters" not in found["text"]


# -- Clustering: pairs that agree but for one feature -------------------------------------------------


def test_biologist_r5_06_clustering_scores_its_pairs_after_the_run(roles):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    eff = tools.effective("cluster", {"method": "kmeans", "k": 5, "label": "km"}, _work(), {"cells": []}, "c1")
    after = [s for s in eff.get("after") or () if s["key"] == "tl.groupDistinctness"]
    assert after and after[0]["kwargs"]["groupBy"] == "km" and after[0]["kwargs"]["leaveOut"] == 1


@pytest.fixture(scope="module")
def split(tmp_path_factory):
    """Five clusters over 20 genes; A1 and A2 are one type cut by a 1-count gene G0 (BIOLOGIST-R5-06)."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(1)
    base = {t: rng.gamma(2.0, 1.0, 20) for t in "ABCD"}
    rows, labels = [], []
    for cluster, kind in (("A1", "A"), ("A2", "A"), ("B", "B"), ("C", "C"), ("D", "D")):
        mean = base[kind].copy()
        mean[0] = 1.0 if cluster == "A1" else 0.0
        rows.append(rng.poisson(mean, (300, 20)))
        labels += [cluster] * 300
    obs = pd.DataFrame({"imageid": "i0", "km": pd.Categorical(labels),
                        "X_centroid": rng.uniform(0, 100, len(labels)),
                        "Y_centroid": rng.uniform(0, 100, len(labels))},
                       index=[f"c{i}" for i in range(len(labels))])
    path = tmp_path_factory.mktemp("split") / "split.h5ad"
    ad.AnnData(X=np.log1p(np.vstack(rows)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["G0"] + [f"G{i}" for i in range(1, 20)])).write_h5ad(path)
    adapter.execute(str(path), "tl.groupDistinctness",
                    {"groupBy": "km", "profile": "expression", "layer": None, "leaveOut": 1,
                     "label": "km_distinctness", "recompute": True}, label="km_distinctness")
    return str(path)


def test_biologist_r5_06_a_cluster_split_by_one_gene_is_named_in_the_headline(split):
    work = _work(split, images=["i0"], markers=["G0"] + [f"G{i}" for i in range(1, 20)])
    eff = {"key": "tl.cluster", "label": "km", "kwargs": {"method": "kmeans", "k": 5}, "inputs": {}}
    body = results.summarize("cluster", eff, split, work)
    assert body["near_duplicates"][0]["groups"] == ["A1", "A2"]
    assert body["near_duplicates"][0]["left_out"] == "G0"
    assert "A1 and A2 differ only by G0: probably one cell type." in body["headline"]["rest"]
    assert "A1 and A2 differ only by G0: probably one cell type." in body["warnings"]


def test_biologist_r5_06_merge_and_leave_out_are_offered():
    document = {"working": {"data_mode": "st-cell"},
                "cells": [{"id": "c5", "tool": "cluster", "params": {"method": "leiden", "resolution": 1.0,
                                                                    "label": "leiden_r1"},
                           "run": {"effective": {"label": "leiden_r1"}}}]}
    body = {"column": "leiden_r1", "near_duplicates": [
        {"groups": ["3", "12"], "left_out": "MTRNR2L11", "r": 0.99, "same_without": False}]}
    said = {"kind": "hypothesis", "text": "These clusters may not be distinct cell types: check them before naming any."}
    said, body = notebooks._near_duplicates(document, "cluster", body, said)  # noqa: SLF001
    merge, leave = body["notes"]
    assert merge["offer"] == {"label": "Merge clusters 3 and 12", "tool": "name_groups",
                              "params": {"source": "leiden_r1", "names": {"3": "3+12", "12": "3+12"}}}
    assert leave["offer"]["tool"] == "cluster" and leave["offer"]["label"] == "Leave MTRNR2L11 out and cluster again"
    assert leave["offer"]["params"] == {"method": "leiden", "resolution": 1.0, "leave_out": ["MTRNR2L11"]}
    assert "every gene but MTRNR2L11" in leave["text"]


def test_biologist_r5_06_words_for_pairs():
    words = headlines.near_duplicate_clusters([
        {"groups": ["0", "5"], "left_out": "MTRNR2L11", "same_without": False},
        {"groups": ["2", "10"], "left_out": "X", "same_without": True},
        {"groups": ["3", "12"], "left_out": "MTRNR2L11", "same_without": False},
        {"groups": ["4", "13"], "left_out": "MTRNR2L11", "same_without": False}])
    assert words[0] == "Clusters 0 and 5 differ only by MTRNR2L11: probably one cell type."
    assert words[1] == "Clusters 2 and 10 hold nearly the same profile: probably one cell type."
    assert words[-1] == "1 more pair alike."


# -- Spatially variable genes ---------------------------------------------------------------------------


def test_biologist_14_within_each_cell_type_passes_the_labels_pinned_and_named(roles):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    roles.update({"ct": "labels", "celltypes_2": "labels"})
    document = {"cells": [{"id": "c_i", "tool": "interaction", "run": {"status": "done", "effective": {
        "label": "spatialCooccurrence", "inputs": {"source": "ct"}}}}]}
    eff = tools.effective("svg", {"within": True}, _work(), document, "c1")
    assert eff["kwargs"]["groupBy"] == "ct" and eff["inputs"]["labels"] == "ct"
    assert tools.pins("svg", {}, eff)["labels"] == "ct"
    assert "Within each ct" in tools.chips("svg", eff, _work())
    eff = tools.effective("svg", {"within": True, "labels": "celltypes_2"}, _work(), document, "c1")
    assert eff["kwargs"]["groupBy"] == "celltypes_2"
    # Off by default: the call is as before.
    assert "groupBy" not in tools.effective("svg", {}, _work(), document, "c1")["kwargs"]
    names = [f["name"] for f in tools.TOOLS["svg"]["fields"]]
    assert "within" in names and "labels" in names


def test_biologist_14_svg_headline_says_within_or_the_lineage_caveat():
    plain = headlines.svg(["LUM"], {"LUM": 0.4}, "Moran's I", {}, 10)
    assert "Genes that mark a cell type are patterned wherever that type clusters." in plain["headline"]["rest"]
    within = headlines.svg(["HIF1A"], {"HIF1A": 0.2}, "Moran's I", {"groupBy": "celltypes"}, 10)
    assert "Within each celltypes: each type's mean was taken out first." in within["headline"]["rest"]
    assert within["contract"]["within"] == "celltypes"


@pytest.fixture(scope="module")
def gradient(tmp_path_factory):
    """A lineage gene patterned only because its cell type sits on the left; a state gene rising top to
    bottom within both types (BIOLOGIST-14)."""
    pytest.importorskip("scimappro")
    import anndata as ad

    rng = np.random.default_rng(0)
    xs, ys = np.meshgrid(np.arange(40), np.arange(40))
    x, y = xs.ravel() * 10.0, ys.ravel() * 10.0
    kind = np.where(x < 200, "T", "S")
    # Intensities, so above zero: the step logs them first.
    lineage = 10.0 + np.where(kind == "T", 50.0, 0.0) + rng.gamma(2.0, 2.0, x.size)
    state = 10.0 + y / y.max() * 30.0 + rng.gamma(2.0, 2.0, x.size)
    obs = pd.DataFrame({"imageid": "i0", "X_centroid": x, "Y_centroid": y, "ct": pd.Categorical(kind)},
                       index=[f"c{i}" for i in range(x.size)])
    path = tmp_path_factory.mktemp("gradient") / "gradient.h5ad"
    ad.AnnData(X=np.c_[lineage, state, 10.0 + rng.gamma(2.0, 2.0, x.size)].astype("float32"), obs=obs,
               var=pd.DataFrame(index=["LINEAGE", "STATE", "NOISE"])).write_h5ad(path)
    return str(path)


def test_biologist_14_interpretation_r5_15_within_type_run_and_map_open_on_the_top_gene(gradient, roles):
    from plexora.plugins.scimap.server import adapter

    roles.update({"ct": "labels"})
    work = _work(gradient, images=["i0"], markers=["LINEAGE", "STATE", "NOISE"])
    for within, top in ((False, "LINEAGE"), (True, "STATE")):
        eff = tools.effective("svg", {"within": within, "graph": "radius", "radius": 15,
                                      "label": f"svg_{int(within)}"}, work, {"cells": []}, "c1")
        for step in eff["before"]:
            adapter.execute(gradient, step["key"], step["kwargs"], label=step.get("label"))
        adapter.execute(gradient, eff["key"], eff["kwargs"], label=eff["label"])
        body = results.summarize("svg", eff, gradient, work)
        assert body["tops"][0] == top, (within, body["tops"])
        # INTERPRETATION-R5-15: the tissue map opens on that gene and names it.
        c = views.context("svg", eff, work)
        assert c.top == top
        spec = views.spec("svg", views.find("svg", "tissue", c), c, {})
        assert spec["title"].startswith(f"{top} (the top gene) in ")
        assert spec["kwargs"]["colorBy"] in (top, [top])
        # A gene chosen on the page wins, and the title names it.
        spec = views.spec("svg", views.find("svg", "tissue", c), c, {"markerA": "NOISE"})
        assert spec["title"].startswith("NOISE in ") and spec["kwargs"]["colorBy"] in ("NOISE", ["NOISE"])
