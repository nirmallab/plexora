"""Result-text audit (2026-12-06): every sentence a result shows, checked against the numbers.

Each test names the sentence it covers and what was wrong with it, as found on the 4-image tonsil demo and a
12-image Damond pancreas IMC subset (3 donors, 4 images each).
"""

from __future__ import annotations

import math

import pandas as pd

from plexora.plugins.scimap.server import headlines, notebooks, reading, results, topmarkers, views, workflow

CLUSTERS = "leiden_r0p6_harmony_imageid"
UNIT = {"unit": "image", "n": 4, "n_images": 4, "describes": True, "text": "4 images, 39,408 cells – describes."}


def _texts(said) -> str:
    return " ".join(s["text"] for s in said)


# -- the name hover's neighbours: a top-marker note that contradicted the suggested name -----------------------


def test_top_marker_note_says_its_rule_not_that_nothing_sets_the_group_apart():
    # Damond cluster 2, suggested "Endothelial?" from CD31, read "No marker sets this group apart": CD31 was higher
    # there (AUROC 0.65), only not 1.5 times the other groups' mean.
    assert topmarkers.note([], 3, "markers") == "No marker is 1.5 times higher here than in the other groups"
    assert topmarkers.note(["CD31"], 3, "markers") == "Only 1 marker is 1.5 times higher here than in the other groups"
    assert topmarkers.note(["A", "B"], 3, "genes") == "Only 2 genes are 1.5 times higher here than in the other groups"
    assert topmarkers.note(["A", "B", "C"], 3, "markers") is None


# -- check lines -----------------------------------------------------------------------------------------------


GROUPS = [{"id": "0", "count": 900, "pct": 45.0}, {"id": "1", "count": 700, "pct": 35.0},
          {"id": "5", "count": 400, "pct": 20.0}]


def test_check_line_never_says_looks_fine_under_a_warning():
    body = {"groups": GROUPS, "warnings": ["Clusters 1 and 5 differ only by p_Rb: probably one cell type."]}
    line = workflow.check_line("cluster", body)
    assert line == {"tone": "warn", "text": "Check this first: clusters 1 and 5 differ only by p_Rb: probably one "
                                            "cell type."}


def test_check_line_reads_the_stability_verdict():
    body = {"groups": GROUPS, "stability": {"verdict": "continuum"}}
    line = workflow.check_line("cluster", body)
    assert line["tone"] == "warn" and "may not hold up" in line["text"]
    assert workflow.check_line("cluster", {"groups": GROUPS, "stability": {"verdict": "separated"}})["tone"] == "ok"


def test_neighborhoods_alike_check_says_neighborhoods():
    said = headlines.near_duplicate_domains([["domain_0", "domain_1", "domain_2"]], 3)
    assert said == ["All 3 neighborhoods hold nearly the same mix: likely one compartment."]
    line = workflow.check_line("neighborhoods", {"groups": GROUPS, "warnings": said})
    assert line["text"] == "Check this first: all 3 neighborhoods hold nearly the same mix: likely one compartment."
    assert headlines.near_duplicate_domains([["domain_0", "domain_1"]], 6) == [
        "Neighborhoods domain_0 and 1 hold nearly the same mix: likely one compartment."]


# -- headlines -------------------------------------------------------------------------------------------------


def test_near_duplicate_clusters_say_clusters():
    said = headlines.near_duplicate_clusters([{"groups": ["1", "5"], "left_out": "p_Rb"}])
    assert said == ["Clusters 1 and 5 differ only by p_Rb: probably one cell type."]
    named = headlines.near_duplicate_clusters([{"groups": ["T cell", "NK"], "same_without": True}])
    assert named == ["T cell and NK hold nearly the same profile: probably one cell type."]


def test_stability_doubt_is_a_sentence_not_a_fragment():
    found = {"verdict": "separated", "seed_ari": 0.91, "separation": 2.4, "loose": ["3"], "between": [],
             "groups": "clusters", "clusters": [{"name": "3"}, {"name": "0"}], "held": ["0"]}
    said = headlines.stability_words(found)
    assert said.endswith(" Cluster 3 does not hold up.") and "Except" not in said
    assert headlines.doubt_sentence(found).startswith("Check cluster 3 before naming it: it may not be a distinct "
                                                      "cell type.")


def test_times_keeps_a_small_change_visible():
    # Two significant figures read 1.04 as "1x" (no change) while 0.96 read "0.96x".
    assert headlines.times(math.log2(1.04)) == "1.04x"
    assert headlines.times(0.0) == "1x"
    assert headlines.times(math.log2(0.96)) == "0.96x"
    assert headlines.times(math.log2(2.6)) == "2.6x"


def test_a_share_above_zero_never_reads_zero():
    made = headlines.hotspots([{"feature": "CD3", "image": "a", "hot": 16, "cold": 0, "cells": 39_408}],
                              marker=True)
    assert headlines.text(made["headline"]).startswith("CD3: 16 hot cells (<0.1%)")


def test_distance_says_when_no_pair_sits_farther_than_chance():
    kinds = {k: {"cells": 900, "large": True} for k in ("2", "5", "10")}
    pairs = [{"from": "2", "to": "10", "log_ratio": math.log2(0.92)},
             {"from": "10", "to": "5", "log_ratio": math.log2(1.01)},
             {"from": "5", "to": "5", "log_ratio": math.log2(0.95)}]
    made = headlines.distance(pairs, unit="px", null=True, kinds=kinds, column=CLUSTERS)
    said = headlines.text(made["headline"])
    assert said.startswith("Cluster 2 (900 cells) to the nearest cluster 10: 0.92x the distance expected by chance")
    assert said.endswith("; no pair sits clearly farther apart than chance.") and "1.01x" not in said
    own = headlines.distance([{"from": "4", "to": "4", "log_ratio": -0.86}, {"from": "0", "to": "6", "log_ratio": 2.4}],
                             unit="px", null=True, column=CLUSTERS)
    assert "Cluster 4 to the nearest other cluster 4 cell: 0.55x" in headlines.text(own["headline"])


def test_compare_names_every_label_with_its_column():
    rows = [{"feature": "5", "effect": math.log2(0.62), "effectType": "log2ShareRatio", "pval_adj": 0.26},
            {"feature": "3", "effect": math.log2(0.71), "effectType": "log2ShareRatio", "pval_adj": 0.5},
            {"feature": "4", "effect": math.log2(1.4), "effectType": "log2ShareRatio", "pval_adj": 0.5}]
    made = headlines.compare(rows, {"groups": ["a", "b"], "reference": "a", "nPerGroup": [6, 6]},
                             column=CLUSTERS, noun="clusters")
    said = headlines.text(made["headline"])
    assert said.startswith("No difference between the groups passes: of 3 clusters")
    assert "The largest: Cluster 5, 0.62x the share in b vs a" in said


def test_region_enrichment_names_the_label():
    rows = [{"feature": "2", "roi": "interior", "image": "t2", "log2Ratio": 0.26, "expected": 50},
            {"feature": "2", "roi": "interface", "image": "t2", "log2Ratio": -0.3, "expected": 50}]
    made = headlines.region_enrichment(rows, "boundary_r42", column=CLUSTERS)
    assert headlines.text(made["headline"]).startswith("Most over-represented: cluster 2 in interior (t2), 1.2x")


def test_hazard_ratio_bounds_stay_readable():
    assert headlines.hazard_text(1.3e24) == ">100"
    assert headlines.hazard_text(1e-9) == "<0.01"
    assert headlines.hazard_text(0.734) == "0.73"
    made = headlines.survival([{"feature": "5", "hazardRatio": 1e-12, "ci_low": 1e-30, "ci_high": 1e30,
                                "pval_adj": 0.73, "perUnit": "10 percentage points"}],
                              {"nSamples": 12, "nEvents": 5}, column=CLUSTERS)
    said = headlines.text(made["headline"])
    assert "hazard ratio <0.01 per 10 percentage points, 95% interval <0.01 to >100" in said


def test_svg_headline_says_markers_and_medians():
    made = headlines.svg(["CD4", "SMA"], {"CD4": 0.0043, "SMA": 0.0036}, "Moran's I", {}, 11, features="markers",
                         n_images=4)
    said = headlines.text(made["headline"])
    assert said.startswith("Strongest spatial pattern: CD4 (0.0043), SMA (0.0036) (medians over 4 images)")
    assert "Genes" not in said and "A marker specific to a cell type" in said


def test_svg_ranks_by_the_median_over_images(monkeypatch):
    # The rank is per image: CD68 led one image (0.0071) and was last in another (-0.0071); listed in rank order
    # the headline jumped between images and its values were out of order.
    frame = pd.DataFrame([
        ("a", "CD4", 1, "I", 0.0086), ("a", "KI67", 2, "I", 0.0063), ("a", "CD68", 3, "I", -0.0071),
        ("b", "CD68", 1, "I", 0.0071), ("b", "CD4", 2, "I", 0.0040), ("b", "KI67", 3, "I", -0.0050),
        ("c", "SMA", 1, "I", 0.0041), ("c", "CD4", 2, "I", 0.0030), ("c", "CD68", 3, "I", 0.0001),
        ("c", "KI67", 4, "I", 0.0000), ("a", "SMA", 4, "I", 0.0035), ("b", "SMA", 4, "I", 0.0036)],
        columns=["image", "feature", "rank", "statistic", "value"]).assign(zscore=0.0, pval=0.001, pval_adj=0.01)
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: frame)
    monkeypatch.setattr(results, "_uns_dict", lambda *a, **k: {})
    body = results.svg_summary("x.h5ad", "svg", {"markers": ["CD4", "KI67", "CD68", "SMA"], "data_mode": "imaging"})
    assert body["tops"][:2] == ["CD4", "SMA"]
    assert headlines.text(body["headline"]).startswith("Strongest spatial pattern: CD4 (0.004), SMA (0.0036)")
    said = reading.in_result("svg", "table", body, mode="imaging")
    assert said[0]["text"] == "CD4 has the strongest spatial pattern: a median score of 0.004 over 3 images (1 is a " \
                              "perfect pattern, 0 none)."


def test_pca_says_markers_on_imaging_data():
    eff = {"before": [{"key": "pp.pca", "kwargs": {"nComps": 10, "layer": "scaled"}}], "kwargs": {"nNeighbors": 15}}
    said = headlines.text(results.pca_summary(eff, {"data_mode": "imaging"})["headline"])
    assert said.startswith("10 principal components of every marker, from the scaled layer")


# -- "In your result" ------------------------------------------------------------------------------------------


def _pair(a, b, r, above, n=4):
    return {"from": a, "to": b, "log_ratio": r, "observed": 40.0, "expected": 20.0, "n_images": n, "above": above,
            "absent": 0, "floored": False}


def test_interaction_facts_name_clusters_and_say_a_ratio_under_one_plainly():
    body = {"categories": ["2", "4", "10"], "images": ["a", "b", "c", "d"], "label_column": CLUSTERS,
            "pairs": [_pair("4", "10", 0.38, 3), _pair("2", "4", -0.38, 0)],
            "kinds": {k: {"cells": 900, "large": True} for k in ("2", "4", "10")}, "unit": UNIT}
    texts = _texts(reading.in_result("interaction", "matrix", body, mode="imaging"))
    assert "Cluster 4 and cluster 10 are neighbors 1.3x more often than by chance, in 3 of 4 images." in texts
    assert "Cluster 2 and cluster 4 are neighbors less often than by chance (0.77x), in 4 of 4 images." in texts
    assert "Group" not in texts and "less often than by chance (0.77x)" in texts and "x less" not in texts


def test_spatial_facts_never_say_a_bare_number():
    agg = {"label_column": CLUSTERS, "contract": {"in_aggregates": 0.29, "purity": 60,
                                                  "types": {"8": 2167, "0": 1970, "6": 1458}}}
    texts = _texts(reading.in_result("aggregates", "tissue", agg, mode="imaging"))
    assert "Patches of cluster 8 and cluster 0 hold the most of them." in texts
    assert "Most of them" not in texts  # 2 of 11 types held 36% of the patch cells
    hot = {"label_column": CLUSTERS, "names": ["4"], "contract": {"alpha": 0.05},
           "table": {"columns": [{"key": k} for k in ("feature", "image", "hot", "cold", "cells", "pct_hot")],
                     "rows": [["4", "a", 893, 0, 39_408, 2.3]]}}
    texts = _texts(reading.in_result("hotspots", "tissue", hot, mode="imaging"))
    assert texts.startswith("Cluster 4: 893 cells are hot") and "hot area of cluster 4" in texts
    prox = {"label_column": CLUSTERS, "kinds": ["3", "7"],
            "table": {"columns": [{"key": "image"}, {"key": "volume"}, {"key": "density"}],
                      "rows": [["a", 5.8, 18.0], ["b", 8.0, 23.0]]}}
    texts = _texts(reading.in_result("proximity", "scores", prox, mode="imaging"))
    assert "of the cluster 3 and cluster 7 cells are in the zone" in texts


def test_boundary_facts_use_the_headline_words():
    made = headlines.boundary([{"image": "a", "region": "non-significant", "faces": "8", "cells": 1734,
                                "share": 0.063}], {"a": (19_700, 39_408)},
                              composition=[{"region": "non-significant", "faces": "8", "phenotype": "8",
                                            "share": 0.847}],
                              regions="aggregates_p60_r42", labels=CLUSTERS, below="non-significant", foreign=0.25)
    body = {"contract": made["contract"], "label_column": CLUSTERS}
    texts = _texts(reading.in_result("boundary", "meets", body, mode="imaging"))
    assert "The largest interface is cells outside aggregates facing cluster 8 aggregates: 1,734 cells." in texts
    assert "Most of its cells are cluster 8 (85%)." in texts and "non-significant" not in texts


def test_region_and_fold_change_facts_say_ratios_under_one_as_multiples():
    regions = {"label_column": CLUSTERS, "contract": {},
               "table": {"columns": [{"key": k} for k in ("feature", "roi", "image", "log2Ratio", "expected")],
                         "rows": [["2", "interior", "t2", 0.26, 50], ["2", "interface", "t2", -0.3, 50]]}}
    texts = _texts(reading.in_result("region_enrichment", "bars", regions, mode="imaging"))
    assert "Cluster 2 is 1.2x more common in interior (t2) than expected." in texts
    assert "Cluster 2 is less common in interface (t2) than expected (0.81x)." in texts
    fold = {"label_column": CLUSTERS, "samples": ["Onset"], "contract": {"reference": ["Non-diabetic"]},
            "table": {"columns": [{"key": k} for k in ("sample", "type", "ratio", "log2", "share", "ref")],
                      "rows": [["Onset", "4", 2.6, math.log2(2.6), 4.6, 1.8],
                               ["Onset", "3", 0.55, math.log2(0.55), 5.0, 9.0]]}}
    texts = _texts(reading.in_result("fold_change", "heatmap", fold, mode="imaging"))
    assert "Cluster 4: 2.6x its share in Non-diabetic (4.6% against 1.8%)." in texts
    assert "Cluster 3: 0.55x its share in Non-diabetic (5.0% against 9.0%)." in texts


def test_compare_facts_count_the_replicate_the_test_counted():
    body = {"label_column": CLUSTERS, "unit": {"unit": "donor", "text": "6 donors, each counted once."},
            "contract": {"groups": ["ctrl", "trt"], "reference": "ctrl", "effect": "log2ShareRatio",
                         "per_group": [3, 3], "can_reach_alpha": True, "n_tests": 1},
            "table": {"columns": [{"key": "type"}, {"key": "effect"}],
                      "rows": [["5", math.log2(0.62)]]}}
    texts = _texts(reading.in_result("compare", "forest", body, mode="imaging"))
    assert "Cluster 5: 0.62x the share in trt vs ctrl." in texts and "less of the share" not in texts
    assert "Each donor counted once: 3 ctrl, 3 trt." in texts


def test_umap_facts_say_the_column_in_words_and_name_no_island():
    body = {"n_total": 1000, "color": CLUSTERS,
            "color_groups": [{"id": "8", "count": 600, "pct": 60.0}, {"id": "2", "count": 400, "pct": 40.0}]}
    said = reading.in_result("umap", "embedding", body, mode="imaging")
    assert said[0]["text"] == "1,000 cells are drawn, colored by clusters."
    # Nothing measures which group is an island: the largest one is not named as one.
    assert "such as" not in said[-1]["text"]


# -- offers, confirms and titles -------------------------------------------------------------------------------


def test_merge_offer_says_clusters():
    offer = notebooks._merge_offer(CLUSTERS, ["1", "5"], "cluster", "Epithelial")
    assert offer["offer"]["label"] == "Merge clusters 1 and 5 as Epithelial"
    assert offer["text"].startswith("Adds a Name groups step that names clusters 1 and 5 as one cluster, Epithelial,")


def test_every_neighborhood_alike_offers_no_merge_into_one():
    body = {"column": "neighborhoods_r42_n6", "groups": [{"id": f"domain_{i}"} for i in range(3)],
            "near_duplicates": [["domain_0", "domain_1", "domain_2"]]}
    said, out = notebooks._near_duplicates({"cells": []}, "neighborhoods", body, None)
    assert not [n for n in out.get("notes") or () if n.get("kind") == "merge"]
    assert "ask for fewer neighborhoods" in said["text"]


def test_compare_confirm_says_the_replicate_in_words(monkeypatch):
    monkeypatch.setattr(notebooks.tools, "column_roles", lambda *a, **k: {})
    monkeypatch.setattr(notebooks.tools, "compare_prefill",
                        lambda *a, **k: {"by": "stage", "replicate": "imageid", "why": None})
    asked = notebooks.compare_confirm({"cells": []}, {"params": {}}, {"data_mode": "imaging"})
    assert asked["text"] == "Compare stage, counting each image once. Confirm before the first run."


def test_titles_say_a_colour_column_in_words():
    class C:
        image = "imageid"
        source = CLUSTERS
    assert views._color_said(C, "imageid") == "image"
    assert views._color_said(C, CLUSTERS) == "clusters"
    assert views._color_said(C, "CD3") == "CD3"
    assert views._label_said(C, "4") == "cluster 4"


def test_quality_never_reads_the_join_column_as_cell_types(monkeypatch):
    monkeypatch.setattr(notebooks.tools, "column_roles", lambda *a, **k: {"batch": "labels", CLUSTERS: "clusters"})
    monkeypatch.setattr(notebooks.tools, "_latest", lambda choices, document: choices[0])
    assert notebooks._types_column({}, {"mode": "concatenate"}) == CLUSTERS


def test_statistics_views_open_on_the_headline_lead(monkeypatch):
    frame = pd.DataFrame({"feature": ["1", "5"], "hazardRatio": [1.2, 1e-9], "pval": [0.01, 0.02],
                          "pval_adj": [0.73, 0.73]})
    monkeypatch.setattr(results, "_uns_frame", lambda *a, **k: frame)
    assert results.stat_top("x.h5ad", "survival") == "5"


def test_final_card_counts_donors_when_images_nest_in_them(monkeypatch):
    rows = {f"i{k}": {"donor": f"d{k % 3}", "stage": "x"} for k in range(12)}
    from plexora.plugins.scimap.server import tools

    monkeypatch.setattr(tools, "column_roles", lambda *a, **k: {})
    monkeypatch.setattr(tools, "compare_prefill", lambda *a, **k: {"by": "stage", "replicate": "donor"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    assert workflow._nested_unit({}, {"images": list(rows), "image_column": "imageid"}) == ("donors", 3)
    monkeypatch.setattr(tools, "compare_prefill", lambda *a, **k: {"by": "stage", "replicate": "imageid"})
    assert workflow._nested_unit({}, {"images": list(rows), "image_column": "imageid"}) is None


def test_mixed_model_points_are_percentage_points_of_a_proportion():
    # tl.mixedModel fits each image's proportion (0 to 1): "points" are that times 100, in the headline and table.
    said, interval = headlines._mixed_effect({"effect": 0.052, "ci_low": 0.01, "ci_high": 0.094}, True)  # noqa: SLF001
    assert said == "+5.2 points of share" and interval == "95% interval +1.0 to +9.4"


def test_distance_matrix_title_says_the_average_it_draws():
    class C:
        unit = length_unit = "µm"
        many = True
    assert views._distance_title(C, {}) == ("Mean of each image's median distance to the nearest cell of each kind "
                                            "(µm)")
    assert views._distance_title(C, {"averaged": "cell"}).startswith("Mean distance to the nearest cell of each kind, "
                                                                      "every cell pooled")
    C.many = False
    assert views._distance_title(C, {}).startswith("Median distance")


# -- round 2 (2026-12-06) --------------------------------------------------------------------------------------


def test_numbered_compare_groups_are_said_with_their_column():
    # Damond, compared by an event column: "Cluster 5: 0.62x the share in 1.0 vs 0.0", "7 0.0, 5 1.0".
    params = {"groups": ["0.0", "1.0"], "reference": "0.0", "groupBy": "dead", "nPerGroup": [7, 5]}
    assert headlines.group_words(params) == {"0.0": "dead = 0", "1.0": "dead = 1"}
    assert headlines.group_words({**params, "groups": ["ctrl", "trt"]}) == {}
    rows = [{"feature": "5", "effect": math.log2(0.62), "effectType": "log2ShareRatio", "pval_adj": 0.26,
             "effect_group": "1.0"}]
    made = headlines.compare(rows, params, column=CLUSTERS, noun="clusters")
    said = headlines.text(made["headline"])
    assert said.startswith("Cluster 5: no difference shown between the groups")
    assert "0.62x the share in dead = 1 vs dead = 0" in said and "1.0" not in said
    assert made["contract"]["groups"] == ["0.0", "1.0"]  # the stored values stay as they are
    body = {"label_column": CLUSTERS, "unit": {"unit": "image"}, "contract": {**made["contract"], "per_group": [7, 5]},
            "table": {"columns": [{"key": "type"}, {"key": "effect"}], "rows": [["5", math.log2(0.62)]]}}
    texts = _texts(reading.in_result("compare", "forest", body, mode="imaging"))
    assert "It does not pass an adjusted p below 0.05; that does not show they are alike." in texts
    assert "Each image counted once: 7 with dead = 0, 5 with dead = 1." in texts


def test_heatmap_tip_names_the_layer_read():
    # Means read the log layer when there is one, as the heatmap does (COMPUTATIONAL-15); the tip says so in the
    # note's words, never "layer X".
    assert results.summary_layer({"data_mode": "imaging", "layers": ["log", "scaled"]}) == "log"
    assert results.summary_layer({"data_mode": "imaging", "layers": ["X", "scaled"]}) is None
    assert results.reads_words("log", {}) == "the log layer (log1p values)"
    assert results.reads_words(None, {"x_logged": True}) == "the main matrix (log1p values)"
    body = {"column": CLUSTERS, "groups": [{"id": "0", "count": 10}, {"id": "1", "count": 10}],
            "heat": {"markers": ["CD3"], "means": [[2.0], [0.5]], "scaled": [[1.0], [-1.0]], "layer": "log",
                     "reads": "the log layer (log1p values)"}}
    said = reading.in_result("cluster", "heatmap", body, mode="imaging")
    assert said[0]["tip"].startswith("Mean of the log layer (log1p values) in each group")
    assert "layer X" not in said[0]["tip"]


def _imaging_file(tmp_path, *, log_layer):
    import anndata as ad
    import numpy as np

    rng = np.random.default_rng(15)
    cl = np.repeat(["0", "1"], 200)
    X = rng.gamma(2.0, 50.0, (400, 2)).astype("float32")
    X[cl == "0", 0] *= 20  # CD3 high in cluster 0, with a long raw tail
    a = ad.AnnData(X=X, obs=pd.DataFrame({"leiden": pd.Categorical(cl), "imageid": pd.Categorical(["img1"] * 400)},
                                         index=[str(i) for i in range(400)]))
    a.var_names = ["CD3", "CD20"]
    if log_layer:
        a.layers["log"] = np.log1p(X)
    path = tmp_path / ("log.h5ad" if log_layer else "x.h5ad")
    a.write_h5ad(path)
    work = {"image_column": "imageid", "images": ["img1"], "markers": ["CD3", "CD20"], "data_mode": "imaging",
            "layers": ["X", "log"] if log_layer else ["X"]}
    return path, work, a, cl


def test_computational_15_heatmap_sentence_reads_the_log_layer_the_heatmap_draws(tmp_path):
    # "CD3 is highest in cluster 0: ... on average" averaged raw intensities in X while the heatmap drew the log
    # layer: the number in the sentence was not one the heatmap showed.
    import numpy as np
    import pytest

    pytest.importorskip("scimappro")
    path, work, a, cl = _imaging_file(tmp_path, log_layer=True)
    body = results.labels_summary(str(path), "leiden", work)
    assert body["heat"]["layer"] == "log" and body["heat"]["reads"] == "the log layer (log1p values)"
    assert body["heat"]["means"][0][0] == pytest.approx(float(a.layers["log"][cl == "0", 0].mean()), abs=1e-3)
    said = reading.in_result("cluster", "heatmap", {**body, "column": "leiden"}, mode="imaging")
    first = next(s for s in said if s["text"].startswith("CD3 is highest"))
    assert f"{body['heat']['means'][0][0]:.2f}" in first["text"]
    assert first["tip"].startswith("Mean of the log layer (log1p values) in each group")

    # No log layer: the main matrix, said as such.
    path, work, a, cl = _imaging_file(tmp_path, log_layer=False)
    body = results.labels_summary(str(path), "leiden", work)
    assert body["heat"]["layer"] == "X" and body["heat"]["reads"] == "the main matrix"
    assert body["heat"]["means"][0][0] == pytest.approx(float(a.X[cl == "0", 0].mean()), rel=1e-3)
    said = reading.in_result("cluster", "heatmap", {**body, "column": "leiden"}, mode="imaging")
    assert next(s for s in said if s["text"].startswith("CD3 is highest"))["tip"].startswith(
        "Mean of the main matrix in each group")
    assert np.isfinite(body["heat"]["means"]).all()


def test_batch_headline_reads_plainly():
    rows = [{"metric": "iLISI", "before": 3.42, "after": 3.44}]
    made = headlines.batch(rows, 4, "imageid", {"data_mode": "imaging"}, method="harmony", rep="r")
    assert headlines.text(made["headline"]).startswith("Image mixing barely changed: 3.42 → 3.44 (of 4 images; iLISI)")


def test_a_kind_next_to_itself_is_said_as_cells_next_to_each_other():
    kinds = {"2": {"cells": 1306, "large": True}, "4": {"cells": 1479, "large": True}}
    pairs = [{"from": "4", "to": "2", "log_ratio": 0.4, "observed": 50, "expected": 30, "n_images": 4, "above": 4,
              "absent": 0, "floored": False},
             {"from": "2", "to": "2", "log_ratio": -0.42, "observed": 20, "expected": 30, "n_images": 4, "above": 0,
              "absent": 0, "floored": False}]
    made = headlines.interaction(pairs, n_images=4, symmetric=True, kinds=kinds, column=CLUSTERS)
    said = headlines.text(made["headline"])
    assert "least: cluster 2 cells next to each other (1,306 cells), 0.75x" in said
    assert "cluster 2 next to cluster 2" not in said
    assert headlines.cells_of("T cell") == "T cells" and headlines.cells_of("B cells") == "B cells"


def test_svg_says_no_clear_pattern_when_none_passes_scimap_pros_threshold(monkeypatch):
    # Tonsil: Moran's I about 0.004, every adjusted p 0.68 to 0.95, headlined "Strongest spatial pattern".
    frame = pd.DataFrame([("a", "CD4", 1, "I", 0.0086, 0.94), ("b", "CD4", 1, "I", 0.004, 0.8),
                          ("a", "SMA", 2, "I", 0.0035, 0.95), ("b", "SMA", 2, "I", 0.0036, 0.8)],
                         columns=["image", "feature", "rank", "statistic", "value", "pval_adj"]).assign(zscore=0.0,
                                                                                                          pval=0.5)
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: frame)
    monkeypatch.setattr(results, "_uns_dict", lambda *a, **k: {})
    work = {"markers": ["CD4", "SMA"], "data_mode": "imaging"}
    body = results.svg_summary("x.h5ad", "svg", work)
    said = headlines.text(body["headline"])
    assert said.startswith("No marker shows a clear spatial pattern (most patterned: CD4, Moran's I 0.0063, the "
                           "median over images; none passes an adjusted p below 0.05 in any image)")
    facts = reading.in_result("svg", "table", body, mode="imaging")
    assert facts[0]["text"].startswith("No marker shows a clear spatial pattern: the most patterned, CD4, has")
    assert not [f for f in facts if f["kind"] == "hypothesis"]
    # One image where it passes: the pattern is named as before.
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: frame.assign(
        pval_adj=[0.001, 0.8, 0.95, 0.8]))
    assert headlines.text(results.svg_summary("x.h5ad", "svg", work)["headline"]).startswith(
        "Strongest spatial pattern: CD4")
