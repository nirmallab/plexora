"""WP19 (owner request 2026-11-30, "simple to understand, do it for all"): "In your result".

3-5 short sentences under How to read this, read by fixed templates (`reading.in_result`) from the step's summary
and the view on screen, for every view family. Each sentence is tagged Computed or Could mean, names the group,
the marker and the number in plain words (no jargon in the sentence; the measure's name in its tip), and keeps
WP10's rules: p only when the test can reach it, the unit, proximity is not signalling, hand-drawn groups describe
only, tiny groups called out. Sentences carry the plot label they name (`target`), follow the view's image and
top-N choice, are cached with the drawn figure, and go into the HTML report.

The tests are named after the owner request (OWNER-WP19), one per view family, on synthetic summaries.
"""

from __future__ import annotations

import contextlib
import re

import pytest

from plexora.plugins.scimap.server import export, figures, notebooks, reading, results


def _check(said, at_least=3):
    """The rules every family keeps: 3-5 sentences, tagged, plain, the last one a Could mean."""
    assert at_least <= len(said) <= reading.MOST, said
    assert all(s["kind"] in ("computed", "hypothesis") for s in said)
    assert reading.jargon_in(said) == [], [s["text"] for s in said]
    assert sum(1 for s in said if s["kind"] == "hypothesis") <= 1
    # Cells are never called replicates, not even to deny it (A7, BIOLOGIST-05).
    assert not any("replicate" in s["text"] for s in said)
    return [s["text"] for s in said]


def _texts(said):
    return " | ".join(s["text"] for s in said)


UNIT_3 = {"unit": "image", "n": 3, "n_images": 3, "describes": True, "hand": False, "text": "3 images, each described"}

GROUPS = {
    "column": "leiden_r1", "n_cells": 1000,
    "groups": [{"id": "0", "count": 600, "pct": 60.0}, {"id": "1", "count": 370, "pct": 37.0},
               {"id": "2", "count": 30, "pct": 3.0}],
    "heat": {"markers": ["CD3", "CD20", "PANCK"], "layer": "log",
             "means": [[2.5, 0.2, 0.1], [0.3, 2.4, 0.2], [0.1, 0.1, 3.0]],
             "scaled": [[1.4, -0.7, -0.6], [-0.6, 1.4, -0.5], [-0.8, -0.7, 1.1]]},
    "top_markers": [["CD3"], ["CD20"], ["PANCK"]],
    "unit": UNIT_3, "contract": {},
}


# -- groups: heatmap, dot plot, violin, sizes, tissue map, % above the gate -------------------------------


def test_owner_wp19_groups_heatmap_names_marker_group_and_number():
    said = reading.in_result("cluster", "heatmap", GROUPS, mode="imaging")
    texts = _check(said)
    # The rest is the cell-weighted mean of the other groups' means in the summary: (0.3*370 + 0.1*30) / 400.
    rest = reading._val((0.3 * 370 + 0.1 * 30) / 400)  # noqa: SLF001
    assert f"CD3 is highest in cluster 0: 2.50 on average, against {rest} in the other groups." in texts
    assert any(t.startswith("CD20 is highest in cluster 1: 2.40") for t in texts)
    first = said[0]
    assert first["kind"] == "computed" and first["target"] == {"group": "1", "marker": "CD20"}
    assert "z-score" in first["tip"]  # the technical name sits in the tip, never the sentence
    assert said[-1]["kind"] == "hypothesis" and "cluster" in said[-1]["text"].lower()
    # A tiny group is called out.
    assert any("Cluster 2 has only 30 cells" in t for t in texts)


def test_owner_wp19_groups_follow_the_top_n_and_group_choice():
    entry = {"shows": {"markers": ["CD20", "PANCK"]}}
    said = reading.in_result("cluster", "dotplot", GROUPS, entry=entry, mode="imaging")
    assert "CD3 is highest" not in _texts(said)
    assert "CD20 is highest in cluster 1" in _texts(said)
    said = reading.in_result("cluster", "violin", GROUPS, opts={"groups": ["0", "2"]}, mode="imaging")
    assert "cluster 1" not in _texts(said).split("Could")[0].lower().replace("cluster 1:", "")
    assert all((s.get("target") or {}).get("group") in (None, "0", "2") for s in said)


def test_owner_wp19_sizes_and_tissue_map():
    said = reading.in_result("cluster", "sizes", GROUPS, mode="imaging")
    texts = _check(said)
    assert "Cluster 0 is the largest: 600 cells (60%)." in texts
    assert "Cluster 2 is the smallest: 30 cells (3.0%)." in texts
    said = reading.in_result("cluster", "tissue", GROUPS, opts={"image": "img2"}, mode="imaging")
    assert any(s.get("target") == {"image": "img2"} for s in said)


def test_owner_wp19_celltypes_could_mean_is_the_gated_labels_reading():
    body = {**GROUPS, "column": "celltypes",
            "groups": [{"id": "T cell", "count": 600, "pct": 60.0}, {"id": "B cell", "count": 370, "pct": 37.0},
                       {"id": "Epithelial", "count": 330, "pct": 3.0}]}
    said = reading.in_result("celltypes", "heatmap", body, mode="imaging")
    _check(said)
    assert "CD3 is highest in T cell" in _texts(said)
    assert "gates" in said[-1]["text"]


def test_owner_wp19_above_gate_table():
    entry = {"table": {"columns": [{"key": "image"}, {"key": "group"}, {"key": "CD3"}, {"key": "CD20"}],
                       "rows": [["a", "0", 80.0, 2.0], ["a", "1", 4.0, 70.0], ["b", "0", 60.0, 1.0],
                                ["b", "1", 6.0, 50.0]]}}
    said = reading.in_result("cluster", "above_gate", GROUPS, entry=entry, mode="imaging")
    _check(said)
    assert "70% of cluster 0's cells are above the CD3 gate, the most of any group." in _texts(said)
    assert "60% of cluster 1's cells are above the CD20 gate" in _texts(said)


def test_owner_wp19_hand_drawn_groups_describe_only():
    body = {**GROUPS, "unit": {**UNIT_3, "hand": True}}
    said = reading.in_result("cluster", "heatmap", body, mode="imaging")
    assert any("drawn by hand" in s["text"] and "tests nothing" in s["text"] for s in said)


# -- expression (correlation from the drawn matrix) ---------------------------------------------------------


def test_owner_wp19_expression_and_correlation():
    said = reading.in_result("expression", "heatmap", GROUPS, mode="imaging")
    _check(said)
    fig = {"data": [{"type": "heatmap", "x": ["CD3", "CD20", "PANCK"], "y": ["CD3", "CD20", "PANCK"],
                     "z": [[1, 0.6, -0.4], [0.6, 1, -0.1], [-0.4, -0.1, 1]]}]}
    said = reading.in_result("expression", "correlation", GROUPS, entry={"figure": fig}, mode="imaging")
    texts = _check(said)
    assert "CD3 and CD20 rise and fall together the most (correlation 0.60)." in texts
    assert said[0]["target"] == {"pair": ["CD3", "CD20"]}
    assert any("go most in opposite directions (-0.40)" in t for t in texts)


# -- embedding, PCA, normalize ------------------------------------------------------------------------------


def test_owner_wp19_umap_names_its_colour_groups():
    body = {"n_total": 1000, "color": "leiden_r1", "color_groups": GROUPS["groups"]}
    said = reading.in_result("umap", "embedding", body, mode="imaging")
    texts = _check(said)
    assert texts[0] == "1,000 cells are drawn, colored by clusters."
    assert "Cluster 0 is the largest: 600 cells (60%)." in texts
    assert said[-1]["kind"] == "hypothesis"


def test_owner_wp19_pca_and_normalize_numbers():
    eff = {"before": [{"key": "pp.pca", "kwargs": {"nComps": 30, "layer": "log"}}], "kwargs": {"nNeighbors": 15}}
    body = results.pca_summary(eff, {})
    said = reading.in_result("pca", "pca", body, mode="st-cell")
    texts = _check(said)
    assert "30 components summarize every gene, from the log layer." in texts
    assert any("its 15 nearest neighbors" in t for t in texts)
    eff = {"before": [{"key": "pp.normalizeTotal", "kwargs": {"targetSum": 10000}}], "inputs": {"layer": "counts"},
           "kwargs": {"targetLayer": "log"}}
    body = results.normalize_summary(eff, {"data_mode": "st-cell"})
    texts = _check(reading.in_result("normalize", "histograms", body, mode="st-cell"))
    assert "Each cell's counts were scaled to 10,000 and logged, from counts into the layer log." in texts


# -- composition and compare --------------------------------------------------------------------------------


COMPOSITION = {
    "column": "celltypes", "categories": ["B cell", "T cell", "Epithelial"], "images": ["a", "b", "c", "d"],
    "counts": [[500, 300, 200], [100, 700, 200], [450, 350, 200], [120, 680, 200]],
    "pcts": [[50.0, 30.0, 20.0], [10.0, 70.0, 20.0], [45.0, 35.0, 20.0], [12.0, 68.0, 20.0]],
    "pooled_pcts": [29.25, 50.75, 20.0], "n_cells": 4000,
    "image_groups": {"a": "reactive", "b": "normal", "c": "reactive", "d": "normal"},
}


def test_owner_wp19_composition_stacked_and_one_image():
    said = reading.in_result("composition", "stacked", COMPOSITION, mode="imaging")
    texts = _check(said)
    assert "T cell is the largest share: 51% of the cells (2,030)." in texts
    assert "T cell varies most between images: 30% in a to 70% in b." in texts
    assert "B cell: 48% of cells on average in reactive images, 11% in normal." in texts
    assert any("Compare groups tests a difference" in t for t in texts)
    said = reading.in_result("composition", "kinds", COMPOSITION, opts={"image": "a"}, mode="imaging")
    assert said[0]["text"] == "B cell is the largest share in a: 50% of the cells (500)."


def test_whether_alike_images_share_a_group_is_counted():
    """It was guessed from one cell type's shares (2026-12-30)."""
    said = _texts(reading.in_result("composition", "similarity", {**COMPOSITION, "by": "arm"}, mode="imaging"))
    assert "The most similar image is of the same arm for 4 of 4 images; by chance it would be about 1." in said
    assert "same arm" not in _texts(reading.in_result("composition", "similarity", {**COMPOSITION, "image_groups": {}}, mode="imaging"))


def test_owner_wp19_compare_tested_reads_p_only_when_reachable():
    table = {"columns": [{"key": "type"}, {"key": "effect"}, {"key": "lo"}, {"key": "hi"}, {"key": "p"},
                         {"key": "padj"}, {"key": "test"}],
             "rows": [["B cell", 1.25, 0.2, 2.0, 0.01, 0.03, "t"], ["T cell", -0.5, -1, 0.1, 0.2, 0.3, "t"]]}
    contract = {"effect": "log2ShareRatio", "reference": "normal", "groups": ["normal", "reactive"],
                "per_group": [4, 4], "n_tests": 2, "alpha": 0.05, "can_reach_alpha": True, "passing": 1}
    said = reading.in_result("compare", "forest", {"table": table, "contract": contract}, mode="imaging")
    texts = _check(said)
    assert "B cell: 2.4x the share in reactive vs normal." in texts
    assert "1 of 2 pass an adjusted p below 0.05." in texts
    assert "Each image counted once: 4 normal, 4 reactive." in texts
    low = {**contract, "can_reach_alpha": False, "per_group": [2, 2], "min_p": 0.33}
    said = reading.in_result("compare", "forest", {"table": table, "contract": low}, mode="imaging")
    assert "With 2 images per group, no test can reach p below 0.05" in _texts(said)
    assert "pass an adjusted p" not in _texts(said)
    hand = {**contract, "drawn_by_hand": True}
    said = reading.in_result("compare", "table", {"table": table, "contract": hand}, mode="imaging")
    assert "no p is read" in _texts(said) and "pass an adjusted p" not in _texts(said)


def test_compare_guesses_at_a_difference_only_where_one_passed():
    """"CD8 T cell may truly differ between the groups" stood under "None of 30 passes"."""
    table = {"columns": [{"key": "type"}, {"key": "effect"}, {"key": "group"}], "rows": [["B cell", 1.0, "tumor"]]}
    contract = {"groups": ["normal", "tumor"], "reference": "normal", "effect": "log2ShareRatio",
                "per_group": [5, 28], "n_tests": 30, "alpha": 0.05, "can_reach_alpha": True}
    for passing in (0, 1):
        said = reading.in_result("compare", "forest", {"table": table, "contract": {**contract, "passing": passing}},
                                 mode="imaging")
        assert any(s["kind"] == "hypothesis" for s in said) is bool(passing)


def test_owner_wp19_compare_described_says_no_test():
    body = {**COMPOSITION, "described": True,
            "image_groups": {"a": "reactive", "b": "normal", "c": "reactive", "d": "reactive"}}
    said = reading.in_result("compare", "described", body, mode="imaging")
    _check(said)
    assert "with no test and no p" in _texts(said)


# -- interaction and distance -------------------------------------------------------------------------------


def _pair(a, b, r, above, o=40.0, e=20.0, n=3, floored=False):
    return {"from": a, "to": b, "log_ratio": r, "observed": o, "expected": e, "n_images": n, "above": above,
            "absent": 0, "floored": floored}


INTERACTION = {
    "categories": ["B cell", "T cell", "Epithelial", "Mast"], "images": ["a", "b", "c"],
    "pairs": [_pair("B cell", "T cell", 0.848, 3), _pair("B cell", "Epithelial", -1.32, 0),
              _pair("T cell", "T cell", 1.2, 3), _pair("Mast", "T cell", 3.0, 3),
              _pair("Epithelial", "T cell", 2.5, 3, o=1, e=2, floored=True)],
    "kinds": {"B cell": {"cells": 900, "large": True}, "T cell": {"cells": 900, "large": True},
              "Epithelial": {"cells": 900, "large": True}, "Mast": {"cells": 20, "large": False}},
    "kind_floor": {"cells": 50, "share": 0.5},
    "matrices": {"a": {"log_ratio": [[0, 0.3, -2, None], [0.3, 1, 0, None], [-2, 0, 0, None], [None] * 4],
                       "observed": [[1, 30, 0, None], [30, 1, 1, None], [0, 1, 1, None], [None] * 4],
                       "expected": [[1, 20, 9, None], [20, 1, 1, None], [9, 1, 1, None], [None] * 4]}},
    "contract": {"across_images": {"n": 3, "unit": "patient", "can_reach_alpha": False}},
    "unit": UNIT_3,
}


def test_owner_wp19_interaction_names_the_pair_the_multiple_and_the_images():
    said = reading.in_result("interaction", "matrix", INTERACTION, mode="imaging")
    texts = _check(said)
    assert "B cell and T cell are neighbors 1.8x more often than by chance, in 3 of 3 images." in texts
    assert "B cell and Epithelial are neighbors less often than by chance (0.4x), in 3 of 3 images." in texts
    assert said[0]["target"] == {"pair": ["B cell", "T cell"]}
    assert "log ratio" in said[0]["tip"]
    # Tiny kinds and floored pairs are never named as a finding.
    assert "Mast and T cell are neighbors" not in _texts(said)
    assert "Epithelial and T cell are neighbors" not in _texts(said)
    # Proximity is not signalling, and p is not read when the test cannot reach it.
    assert said[-1]["kind"] == "hypothesis" and "not proof that they signal" in said[-1]["text"]
    assert "cannot reach p below 0.05" in _texts(said)


def test_owner_wp19_interaction_follows_the_image():
    said = reading.in_result("interaction", "matrix", INTERACTION, opts={"image": "a"}, mode="imaging")
    texts = _texts(said)
    assert "B cell and T cell are neighbors 1.2x more often than by chance in a." in texts
    assert "B cell and Epithelial are never neighbors in a, though about 9 were expected." in texts


def test_owner_wp19_distance_against_chance_and_raw():
    body = {"categories": ["B", "T", "E"], "images": ["a", "b"], "unit_scale": 0.5,
            "null": [{"from": "B", "to": "T", "log_ratio": -1.0, "observed": 20.0, "expected": 40.0, "n_images": 2},
                     {"from": "E", "to": "B", "log_ratio": 0.6, "observed": 60.0, "expected": 40.0, "n_images": 2}],
            "matrices": {"a": [[5, 20, 90], [20, 5, 50], [90, 50, 5]], "b": [[5, 30, 70], [30, 5, 60], [70, 60, 5]]},
            "kinds": {k: {"cells": 900, "large": True} for k in "BTE"}, "unit": UNIT_3}
    said = reading.in_result("distance", "chance", body, mode="imaging")
    texts = _check(said)
    assert ("From B, the nearest T is closer than by chance (median of 2 images): 10.0 µm against 20.0 (0.5x)."
            in texts)
    assert "not proof that they signal" in said[-1]["text"]
    said = reading.in_result("distance", "matrix", body, mode="imaging")
    texts = _check(said)
    assert "From B, the nearest T is 12.5 µm away (median of 2 images), the closest of any two kinds." in texts
    assert "From E, the nearest B is 40.0 µm away, the farthest." in texts


# -- neighborhoods, markers, SVG, regions, quality, stability -----------------------------------------------


def test_owner_wp19_neighborhoods_enrichment_and_holds():
    body = {"column": "spatial_domains",
            "groups": [{"id": "0", "count": 500, "pct": 50.0}, {"id": "1", "count": 500, "pct": 50.0}],
            "composition": {"kinds": ["B cell", "T cell"], "fractions": [[0.8, 0.2], [0.2, 0.8]]},
            "near_duplicates": [], "unit": UNIT_3}
    said = reading.in_result("neighborhoods", "enrichment", body, mode="imaging")
    texts = _check(said)
    assert "Neighborhood 0 holds 1.6x the tissue's share of B cell: 80% against 50%." in texts
    said = reading.in_result("neighborhoods", "holds", body, mode="imaging")
    assert "Neighborhood 1 is mostly T cell: 80% of its cells." in _texts(said)
    dup = {**body, "near_duplicates": [["0", "1"]]}
    assert "hold nearly the same mix" in _texts(reading.in_result("neighborhoods", "holds", dup, mode="imaging"))


def test_owner_wp19_markers_plain_auroc_with_its_name_in_the_tip():
    body = {"column": "leiden_r1", "ranked_by": "auroc", "tops": {"0": ["CD3"], "1": ["CD20"]}, "weak": ["1"],
            "table": {"columns": [{"key": "group"}, {"key": "rank"}, {"key": "marker"}, {"key": "auroc"}],
                      "rows": [["0", 1, "CD3", 0.94], ["0", 2, "CD20", 0.3], ["1", 1, "CD20", 0.58]]},
            "unit": UNIT_3}
    said = reading.in_result("markers", "ranked", body, mode="imaging")
    texts = _check(said)
    assert ("CD3 sets cluster 0 apart the most: a cell of cluster 0 is higher in CD3 than one from the rest 94% of "
            "the time.") in texts
    assert "AUROC (0.94)" in said[0]["tip"]
    assert any(t.startswith("No marker sets cluster 1 apart well") for t in texts)  # every weak group is named
    assert any("tests nothing" in t for t in texts)


def test_owner_wp19_svg_table_and_map():
    body = {"tops": ["CD3", "PAX5", "KRT8"],
            "table": {"columns": [{"key": "gene"}, {"key": "image"}, {"key": "rank"},
                                  {"key": "stat", "label": "Moran's I"}, {"key": "z"}, {"key": "padj"}],
                      "rows": [["CD3", "a", 1, 0.45, 9.0, 0.0], ["PAX5", "a", 2, 0.3, 7.0, 0.0]]},
            "contract": {"n_above_controls": [12], "n_controls": 4}}
    said = reading.in_result("svg", "table", body, mode="st-cell")
    texts = _check(said)
    assert "CD3 has the strongest spatial pattern: a score of 0.45 (1 is a perfect pattern, 0 none)." in texts
    assert "Moran's I" in said[0]["tip"]
    assert "12 genes are more patterned than the most patterned control probe." in texts
    said = reading.in_result("svg", "tissue", body, mode="st-cell")
    assert "The map shows CD3, the top gene." in _texts(said)


def test_owner_wp19_regions_enrichment_and_expression():
    body = {"table": {"columns": [{"key": "feature"}, {"key": "roi"}, {"key": "image"}, {"key": "observed"},
                                  {"key": "expected"}, {"key": "log2Ratio"}],
                      "rows": [["B cell", "Follicle", "a", 80, 20, 2.0], ["T cell", "Follicle", "a", 10, 40, -2.0],
                               ["Mast", "Follicle", "a", 1, 1, 5.0]]},
            "contract": {"floored": 1, "too_small": ["Crypt"]}, "unit": UNIT_3}
    said = reading.in_result("region_enrichment", "bars", body, mode="imaging")
    texts = _check(said)
    assert "B cell is 4.0x more common in Follicle (a) than expected." in texts
    assert "T cell is less common in Follicle (a) than expected (0.25x)." in texts
    assert "Mast" not in texts[0] + texts[1]
    body = {"table": {"columns": [{"key": "feature"}, {"key": "logFC"}, {"key": "pval_adj"}],
                      "rows": [["CD3", 1.0, 0.2], ["CD20", -0.5, 0.4]]},
            "contract": {"reference": "Stroma", "target": "Tumor", "can_reach_alpha": False, "min_p": 0.25}}
    said = reading.in_result("region_expression", "table", body, mode="imaging")
    texts = _check(said)
    assert "CD3 is 2.7x higher in Tumor than in Stroma." in texts
    assert any("cannot reach p below 0.05" in t for t in texts)


def test_owner_wp19_quality():
    body = {"n_cells": 10000, "flagged": 1200, "reasons": [{"value": "small", "label": "Too small", "n": 900}],
            "images_failed": ["c"],
            "table": {"columns": [], "rows": [["a", 5000, 200, 4.0], ["b", 4000, 600, 15.0], ["c", 1000, 400, 40.0]]}}
    said = reading.in_result("quality", "perimage", body, mode="imaging")
    texts = _check(said)
    assert "1,200 of 10,000 cells are flagged (12%)." in texts
    assert "The most common reason is too small: 900 cells." in texts
    assert "c has the most flagged: 40% of its cells." in texts
    assert "c failed the image check as a whole." in texts


def test_owner_wp19_stability_in_plain_words():
    found = {"seed_ari": 0.91, "separation": 2.3, "n": 5000, "seeds": 3, "verdict": "separated", "text": "x"}
    said = reading.stability(found, "cluster", "imaging")
    texts = _check(said)
    assert "Run again with 3 other seeds, the clusters come out nearly the same: agreement 0.91 out of 1." in texts
    assert "Adjusted Rand" in said[0]["tip"]
    cont = reading.stability({**found, "separation": 1.1, "verdict": "continuum"}, "cluster", "imaging")
    assert "continuum" in cont[-1]["text"]


def test_owner_wp19_every_family_has_a_reader_and_none_uses_jargon():
    from plexora.plugins.scimap.server import views

    readers = set(reading._FAMILIES)  # noqa: SLF001
    assert set(views.CATALOGUE) <= readers
    for word in ("z-score", "AUROC", "log2", "Moran"):
        assert reading.jargon_in([{"text": f"the {word} is high"}])


# -- cached with the figure, sent with the stability check, in the report ----------------------------------


def test_owner_wp19_sentences_are_cached_with_the_drawn_view(monkeypatch):
    stored = {}
    monkeypatch.setattr(notebooks.store, "get_result", lambda nb, key: None)
    monkeypatch.setattr(notebooks.store, "put_result", lambda nb, key, body: stored.update({key: body}))
    monkeypatch.setattr(notebooks.working, "reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(notebooks, "_summary", lambda nb, cell_id: GROUPS)
    monkeypatch.setattr(figures, "draw", lambda *a, **k: {"view": "heatmap", "figure": {"data": []},
                                                          "shows": {"markers": ["CD20"]}})
    run = {"run_id": "r1"}
    entry = notebooks._drawn("nb", {"id": "c1", "tool": "cluster"}, run, {"path": "x", "data_mode": "imaging"},  # noqa: SLF001
                             {}, {}, "heatmap", {})
    assert entry["in_result"] and "CD20 is highest in cluster 1" in entry["in_result"][0]["text"]
    assert list(stored.values())[0]["in_result"] == entry["in_result"]


def test_owner_wp19_figure_records_what_it_shows():
    spec = {"fn": "heatmap", "kwargs": {"subsetMarkers": ["CD3", "CD8"], "imageId": "imageid", "subset": ["a"]}}
    assert figures.shows(spec) == {"markers": ["CD3", "CD8"], "images": ["a"]}
    assert figures.shows({"fn": "dotplot", "kwargs": {"markers": ["CD3"]}}) == {"markers": ["CD3"]}


def test_owner_wp19_stability_check_carries_its_sentences(monkeypatch):
    monkeypatch.setattr(notebooks, "work_for", lambda document, cell_id: {"data_mode": "imaging"})
    found = {"seed_ari": 0.3, "separation": 1.2, "n": 900, "seeds": 3, "verdict": "continuum", "text": "x"}
    out = notebooks._stability_read(found, {"id": "c", "tool": "cluster"}, {})  # noqa: SLF001
    assert out["text"] == "x" and out["in_result"][-1]["kind"] == "hypothesis"
    assert notebooks._stability_read(None, {"id": "c"}, {}) is None  # noqa: SLF001


def test_owner_wp19_html_report_has_in_your_result(monkeypatch):
    cell = {"id": "c1", "tool": "cluster", "views": [{"id": "p1", "view": "sizes", "opts": {}}]}
    run = {"run_id": "r1", "effective": {"label": "leiden_r1"}}
    monkeypatch.setattr(export, "_header", lambda d: {"title": "T", "context": "c", "exported": "now",
                                                      "versions": {}})
    monkeypatch.setattr(export, "_done_cells", lambda d: [(1, cell, run)])
    monkeypatch.setattr(export, "_held", lambda d, c, r: (GROUPS, None))
    monkeypatch.setattr(export.tools, "chips", lambda *a: [])
    monkeypatch.setattr(export, "_colors_of", lambda *a: None)
    page = export.report({"id": "nb"}, {"data_mode": "imaging"})
    assert "In your result" in page
    assert re.search(r"Computed</span> Cluster 0 is the largest: 600 cells \(60%\)\.", page)
    assert "Could mean</span>" in page


@pytest.mark.parametrize("family_tool", ["cluster", "composition", "interaction", "markers", "quality"])
def test_owner_wp19_nothing_to_read_gives_no_sentences_and_never_fails(family_tool):
    assert reading.in_result(family_tool, "heatmap", None) == []
    assert isinstance(reading.in_result(family_tool, "heatmap", {"groups": "broken"}), list)


def test_owner_wp19_one_sample_reads_as_one_sample():
    one = {**COMPOSITION, "images": ["a"], "counts": COMPOSITION["counts"][:1], "pcts": COMPOSITION["pcts"][:1]}
    said = reading.in_result("composition", "kinds", one, mode="st-cell")
    _check(said)
    assert said[-1]["text"] == "B cell may be the main cell type of this tissue; one sample cannot say how typical that is."
    body = {"column": "leiden", "ranked_by": "auroc", "tops": {"0": ["CD3"]},
            "table": {"columns": [{"key": "group"}, {"key": "marker"}, {"key": "auroc"}], "rows": [["0", "CD3", 0.9]]},
            "unit": {**UNIT_3, "n_images": 1}}
    assert "the ranking describes this sample and tests nothing" in _texts(reading.in_result("markers", "ranked", body,
                                                                                            mode="st-cell"))


def test_owner_wp19_near_chance_is_not_called_closer_and_imaging_pca_says_markers():
    body = {"categories": ["B", "T"], "images": ["a"],
            "null": [{"from": "B", "to": "T", "log_ratio": -0.05, "observed": 24.3, "expected": 25.2, "n_images": 1}],
            "matrices": {"a": [[5, 20], [20, 5]]}, "kinds": {k: {"cells": 900, "large": True} for k in "BT"}}
    texts = _texts(reading.in_result("distance", "chance", body, mode="imaging"))
    assert "No two kinds sit clearly closer than by chance." in texts and "1.0x" not in texts
    eff = {"before": [{"key": "pp.pca", "kwargs": {"nComps": 12}}], "kwargs": {"nNeighbors": 15}}
    said = reading.in_result("pca", "pca", results.pca_summary(eff, {}), mode="imaging")
    assert said[0]["text"] == "12 components summarize every marker, from the X layer."
