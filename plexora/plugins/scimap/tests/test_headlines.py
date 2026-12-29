"""The results contract and the one headline generator (proposal A7, RC-9, owner D9).

Effect first, p only as a gate the test that ran can pass, the unit in words, thresholds
from the data, and the hand-drawn caveat. The first half checks `headlines` on its own;
the second runs SCIMAP Pro on a small cohort (6 patients, 2 images each, two arms) and
reads the summaries the page and the report print. Each test names the finding it covers.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import headlines, notebooks, pseudo, results, tools

WORK = {"images": ["s1"], "n_cells": 247_636, "data_mode": "st-cell"}


# -- the unit line ---------------------------------------------------------------------


def _all(made) -> str:
    """The headline and the notes under it: what a step says, wherever it says it."""
    return " ".join([headlines.text(made["headline"])] + [n["text"] for n in made.get("notes") or ()])


def test_biologist_05_interpretation_13_beginner_20_cells_are_never_called_replicates():
    line = headlines.unit_line({"unit": "cell", "nReplicates": 247_636}, WORK)
    assert line["text"] == "1 sample, 247,636 cells, each counted separately – describes this sample."
    assert "replicate" not in line["text"] and line["describes"]
    pairs = headlines.unit_line({"unit": "edge", "nReplicates": 448_686}, {**WORK, "data_mode": "imaging"})
    assert pairs["text"].startswith("1 image, 448,686 neighbor pairs – describes this image")
    assert "replicate" not in pairs["text"]
    # A step that is not a test describes the images it read.
    many = headlines.unit_line(None, {"images": ["a", "b", "c"], "n_cells": 9000, "data_mode": "imaging"})
    assert many["text"] == "3 images, 9,000 cells – describes these images."


def test_computational_r4_03_the_replicate_is_the_pinned_column_in_words_with_n_per_arm():
    line = headlines.unit_line({"unit": "patient", "nReplicates": 6}, {"images": list("abcdefghijkl")},
                               tested=True, groups=["A", "B"], per_group=[3, 3])
    assert line["text"] == "6 patients (3 A, 3 B), each counted once." and not line["describes"]
    image = headlines.unit_line({"unit": "imageid", "nReplicates": 12}, {"images": list("abcdefghijkl")},
                                tested=True)
    assert image["text"] == "12 images, each counted once."
    odd = headlines.unit_line({"unit": "Patient_ID", "nReplicates": 4}, {"images": list("abcd")}, tested=True)
    assert odd["text"] == "4 values of Patient_ID, each counted once."


# -- compare: effect first, p as a gate ------------------------------------------------------


def _row(feature, effect, padj, **extra):
    return {"feature": feature, "effect": effect, "effectType": "log2ShareRatio", "pval_adj": padj, **extra}


def test_biologist_03_computational_08_a_design_that_cannot_reach_p_describes_and_never_says_alike():
    params = {"groups": ["A", "B"], "nPerGroup": [3, 3], "unitOfReplication": "patient", "alpha": 0.05,
              "minP": 0.1, "minPAdjusted": 0.3, "canReachAlpha": False, "effectMeasure": "log2ShareRatio"}
    made = headlines.compare([_row("B cells", 1.06, 0.15, share_difference=21.7,
                                   ci_note="the design cannot bound this at 95%"),
                              _row("T cells", -0.2, 0.7)], params)
    said = headlines.text(made["headline"])
    # Nothing could pass, so that leads; the largest difference is told as only that.
    assert said.startswith("Too few patients to show a difference.")
    assert "The largest: B cells, 2.1x the share in B vs A" in said
    assert "+21.7 points" in said and "the design cannot bound this at 95%" in said
    assert "With 3 patients per group the test cannot reach p < 0.05 (smallest possible p 0.1)" in said
    assert "0 of" not in said
    assert "does not show the groups are alike" in said
    assert made["contract"]["can_reach_alpha"] is False and made["contract"]["min_p"] == 0.1


def test_interpretation_12_compare_leads_with_the_effect_then_counts_what_passes():
    params = {"groups": ["A", "B"], "nPerGroup": [6, 6], "unitOfReplication": "patient", "minP": 0.002,
              "canReachAlpha": True}
    made = headlines.compare([_row("Tumor", -0.07, 0.2, ci_low=-0.2, ci_high=0.04, ci_level=0.95),
                              _row("T", -1.43, 0.003, ci_low=-1.9, ci_high=-1.02, ci_level=0.95)], params)
    said = headlines.text(made["headline"])
    assert said.startswith("T: 0.37x the share in B vs A") and "95% interval 0.27x to 0.49x" in said
    assert "1 of 2 cell types pass an adjusted p below 0.05." in said
    none = headlines.compare([_row("T", -0.1, 0.4)], params)
    assert headlines.text(none["headline"]).startswith("T: no difference shown between the groups")
    assert "That does not show they are alike" in headlines.text(none["headline"])


def test_computational_r4_08_compare_ranks_a_tenfold_rare_change_above_a_large_small_one():
    # 30% -> 28% tumour against 0.2% -> 2% Treg: the log share ratio puts the Treg first.
    rows = [_row("Tumor", math.log2(28 / 30), 0.5, share_difference=-2.0),
            _row("Treg", math.log2(2 / 0.2), 0.5, share_difference=1.8)]
    made = headlines.compare(rows, {"groups": ["A", "B"], "nPerGroup": [6, 6], "minP": 0.002,
                                    "canReachAlpha": True})
    assert made["headline"]["strong"] == "No difference between the groups passes"
    assert "The largest: Treg, 10x the share" in made["headline"]["rest"]


def test_computational_r4_08_three_arms_name_the_arm_of_the_effect():
    made = headlines.compare([_row("B", 1.0, 0.005, effect_group="C", effect_reference="A")],
                             {"groups": ["A", "B", "C"], "nPerGroup": [4, 4, 4], "minP": 0.0001,
                              "canReachAlpha": True})
    assert made["headline"]["strong"] == "B: 2x the share in C vs A"


# -- interaction, distance, regions, SVG ------------------------------------------------------


def _pair(a, b, ratio, o=50.0, e=20.0, n=1, above=1):
    floored = e < headlines.COUNT_FLOOR  # the expected count only (COMPUTATIONAL-R5-01)
    return {"from": a, "to": b, "log_ratio": ratio, "observed": o, "expected": e, "n_images": n, "above": above,
            "floored": floored}


def _notes(made) -> str:
    """The caveats folded under a headline, as one text."""
    return " ".join(n["text"] for n in made.get("notes") or ())


def test_computational_02_r4_05_interaction_leads_by_ratio_reads_no_p_and_skips_floored_pairs():
    pairs = [_pair("A", "B", 1.3), _pair("A", "C", -1.0, o=5, e=10), _pair("C", "D", 4.0, o=2, e=0.1)]
    made = headlines.interaction(pairs, n_images=1, symmetric=True)
    said = headlines.text(made["headline"])
    # C-D is the largest ratio but rests on 2 contacts: never the lead.
    assert said == "A next to B: 2.5x chance; least: A next to C, 0.5x."
    # What is left unread is said under the headline, in its notes.
    assert "1 of 3 pairs rest on fewer than 3 expected neighbors and are not read." in _notes(made)
    assert " p " not in said and "significan" not in said
    assert made["contract"]["p_read"] is False and made["contract"]["count_floor"] == 3.0


def test_computational_r4_06_d8_interaction_states_the_null_and_that_proximity_is_not_signalling():
    made = headlines.interaction([_pair("A", "B", 1.0)], n_images=1, symmetric=False)
    said = _notes(made)
    assert "labels shuffled over the whole image, positions kept" in said
    assert "tissue compartments produce this too" in said and "does not show signalling" in said
    assert all(n["kind"] == "caveat" for n in made["notes"])
    assert "shuffled" not in headlines.text(made["headline"])


def test_computational_r4_03_interaction_across_images_counts_the_images_that_agree():
    made = headlines.interaction([_pair("A", "B", 0.8, n=3, above=2)], n_images=3, symmetric=True)
    assert headlines.text(made["headline"]) == "A next to B: 1.7x chance, above it in 2 of 3 images."
    # The lead's images are fewer than the step's: "with both".
    some = headlines.interaction([_pair("A", "B", 0.8, n=3, above=2)], n_images=4, symmetric=True)
    assert "above it in 2 of 3 images with both." in some["headline"]["rest"]
    # A signed-rank test over 3 images cannot reach 0.05 (floor 2/2^3).
    assert made["contract"]["across_images"] == {"n": 3, "min_p": 0.25, "can_reach_alpha": False, "tested": False}


def test_beginner_09_distance_reads_against_the_shuffle_or_says_why_rare_types_look_far():
    null = [{"from": "T", "to": "Tumor", "log_ratio": -1.0}, {"from": "B", "to": "T", "log_ratio": 0.5}]
    said = _all(headlines.distance(null, unit="µm", null=True))
    assert said.startswith("T to the nearest Tumor: 0.5x the distance expected by chance")
    assert headlines.DISTANCE_NULL in said
    plain = [{"from": "T", "to": "Tumor", "distance": 12.0}, {"from": "B", "to": "T", "distance": 80.0},
             {"from": "T", "to": "T", "distance": 3.0}]
    said = _all(headlines.distance(plain, unit="µm", null=False))
    assert said.startswith("Closest: T to the nearest Tumor, 12 µm; farthest: B to T, 80 µm")
    assert "rare types look far partly because there are few of them" in said


def test_qa_data_20_biologist_04_region_enrichment_leads_with_observed_over_expected_not_p():
    rows = [{"roi": "Tumour", "feature": "CD8 T", "image": "s1", "observed": 40, "expected": 10.0,
             "log2Ratio": 2.0, "pval_adj": 0.0},
            {"roi": "Tumour", "feature": "B", "image": "s1", "observed": 1, "expected": 1.5,
             "log2Ratio": -0.3, "pval_adj": 0.9},
            {"roi": "Tumour", "feature": "Stroma", "image": "s1", "observed": 5, "expected": 20.0,
             "log2Ratio": -2.0, "pval_adj": 0.0}]
    said = headlines.text(headlines.region_enrichment(rows, "ROI")["headline"])
    assert said.startswith("Most over-represented: CD8 T in Tumour (s1), 4x expected; most under-represented: "
                           "Stroma in Tumour (s1), 0.25x.")
    # The pairs not read are said under "In your result" (the contract), not in the headline.
    made = headlines.region_enrichment(rows, "ROI")
    assert made["contract"]["floored"] == 1 and "adjusted p below" not in said
    assert "Each image on its own." in said and made["contract"]["p_read"] is False


def test_interpretation_11_computational_10_svg_leads_by_moran_with_the_control_floor():
    values = {"LUM": 0.61, "FN1": 0.44}
    made = headlines.svg(["LUM", "FN1"], values, "Moran's I",
                         {"controlFloor": np.array([0.027]), "nAboveControls": np.array([38]), "nControls": 20},
                         541)
    said = headlines.text(made["headline"])
    assert said.startswith("Strongest spatial pattern: LUM (0.61), FN1 (0.44)")
    assert "38 of 541 genes are more patterned than the most patterned control probe (Moran's I 0.027)" in said
    assert "not a test" in said and "adjusted p" not in said
    bare = headlines.text(headlines.svg(["LUM"], values, "Moran's I", {}, 541)["headline"])
    assert "No control probes: ranked by Moran's I alone, with no cut-off" in bare


def test_interpretation_11_svg_summary_never_lists_a_control_probe_as_a_top_gene(monkeypatch):
    frame = pd.DataFrame({"feature": ["NegControlProbe_1", "LUM", "FN1"], "image": ["s1"] * 3, "rank": [1, 2, 3],
                          "value": [0.9, 0.6, 0.4], "zscore": [9.0, 8.0, 7.0], "pval_adj": [0.0, 0.0, 0.0],
                          "statistic": ["I"] * 3})
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: frame)
    monkeypatch.setattr(results, "_uns_dict", lambda path, key: {"controls": np.array(["NegControlProbe_1"])})
    body = results.svg_summary("x.h5ad", "svg", {"markers": []})
    assert body["tops"] == ["LUM", "FN1"] and body["headline"]["strong"].startswith("Strongest spatial pattern: LUM")


def test_d9_markers_rank_by_auroc_and_describe(monkeypatch):
    made = headlines.markers({"T": ["CD3"], "B": ["CD20"]}, {("T", "CD3"): 0.94, ("B", "CD20"): 0.9}, 2, "groups")
    said = _all(made)
    assert said.startswith("Top markers of 2 groups by AUROC: T: CD3 (0.94); B: CD20 (0.90).")
    assert "they do not test them" in said and made["contract"]["ranked_by"] == "auroc"


def test_beginner_r4_12_hand_drawn_groups_drop_p_and_say_so_in_the_unit_line():
    params = {"groups": ["in", "out"], "nPerGroup": [6, 6], "minP": 0.002, "canReachAlpha": True}
    made = headlines.compare([_row("CD8", 2.0, 0.001)], params, hand=True)
    said = headlines.text(made["headline"])
    assert "adjusted p" not in said and made["contract"]["drawn_by_hand"] and not made["contract"]["can_reach_alpha"]
    line = headlines.unit_line({"unit": "patient", "nReplicates": 12}, {"images": ["a"]}, tested=True, hand=True)
    assert line["text"].endswith("Groups drawn by hand on this data – describes, does not test.")
    assert line["describes"] and line["hand"]
    assert results.hand_used({"inputs": {"source": "hand", "by": "condition"}}, {"hand"})
    assert not results.hand_used({"inputs": {"source": "leiden"}}, {"hand"})


def test_beginner_r4_12_the_notebook_knows_which_labels_were_drawn_by_hand():
    doc = {"cells": []}
    made = pseudo.step(doc, "label_cells", "hand")
    assert notebooks.hand_drawn(doc) == set()
    made["run"] = {"drawn_by_hand": True}
    assert notebooks.hand_drawn(doc) == {"hand"}


def test_rc_9_the_run_list_gets_the_headline_as_text():
    assert headlines.text({"strong": "T: 2x the share", "rest": " in B vs A."}) == "T: 2x the share in B vs A."
    assert headlines.text(None) is None


def test_beginner_09_new_distance_steps_shuffle_labels_and_older_ones_call_as_before(monkeypatch):
    assert notebooks.NEW_STEP_PARAMS["distance"] == {"shuffles": 20, "reach": 20}
    monkeypatch.setattr(tools, "_named", lambda key, *names: names[0])
    eff = {"key": "sp.spatialDistance", "label": "d", "kwargs": {"phenotype": "x", "summary": "median", "nPerms": 20}}
    assert "20 shuffles" in tools.chips("distance", eff, {})
    assert "shuffles" not in " ".join(tools.chips("distance", {**eff, "kwargs": {"phenotype": "x"}}, {}))


# -- with SCIMAP Pro ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """6 patients x 2 images, two arms; T cells three times rarer in arm B."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(0)
    rows = []
    for p in range(6):
        for im in range(2):
            share = [0.3, 0.2, 0.5] if p < 3 else [0.1, 0.4, 0.5]
            for k in rng.choice(["T", "B", "Tumor"], 300, p=share):
                rows.append({"imageid": f"p{p}_i{im}", "patient": f"p{p}", "condition": "A" if p < 3 else "B",
                             "phenotype": k})
    obs = pd.DataFrame(rows, index=[f"c{i}" for i in range(len(rows))])
    obs["X_centroid"] = rng.uniform(0, 500, len(obs))
    obs["Y_centroid"] = rng.uniform(0, 500, len(obs))
    for c in ("imageid", "patient", "condition", "phenotype"):
        obs[c] = obs[c].astype("category")
    x = rng.lognormal(0, 1, (len(obs), 3))
    x[obs["phenotype"].to_numpy() == "T", 0] += 5
    path = tmp_path_factory.mktemp("cohort") / "cohort.h5ad"
    ad.AnnData(X=x.astype("float32"), obs=obs, var=pd.DataFrame(index=["CD3", "CD20", "PANCK"])).write_h5ad(path)
    for key, label, kw in (
            ("tl.compareGroups", "cmp", dict(groupBy="condition", what="proportion", values="phenotype",
                                             replicateBy="patient")),
            ("tl.compareGroups", "cmpi", dict(groupBy="condition", what="proportion", values="phenotype",
                                              replicateBy="imageid")),
            ("sc.rankFeatures", "mk", dict(groupBy="phenotype")),
            ("sp.spatialCooccurrence", "co", dict(phenotype="phenotype", graphMethod="radius", radius=30,
                                                  nPerms=100)),
            ("sp.spatialDistance", "dist", dict(phenotype="phenotype", nPerms=5))):
        adapter.execute(str(path), key, {**kw, "label": label}, label=label)
    work = {"images": sorted(set(obs["imageid"].astype(str))), "n_cells": len(obs), "data_mode": "imaging",
            "image_column": "imageid", "coordinate_unit": "px", "microns_per_unit": 0.5}
    return str(path), work


def test_biologist_03_computational_r4_03_compare_three_patients_per_arm_describes(cohort):
    path, work = cohort
    body = results.summarize("compare", {"label": "cmp", "inputs": {"source": "phenotype", "by": "condition"}},
                             path, work)
    said = headlines.text(body["headline"])
    assert said.startswith("Too few patients to show a difference.") and "T, 0.33x the share in B vs A" in said
    assert "With 3 patients per group the test cannot reach p < 0.05 (smallest possible p 0.1)" in said
    assert body["unit"]["text"] == "6 patients (3 A, 3 B), each counted once."
    assert body["contract"]["can_reach_alpha"] is False and body["contract"]["unit"] == "patient"
    assert body["table"]["columns"][1]["label"] == "Share ratio (log2)"
    assert [r[0] for r in body["table"]["rows"]][0] == "T"  # largest effect first


def test_interpretation_12_compare_twelve_images_can_reach_p_and_gates_on_it(cohort):
    path, work = cohort
    body = results.summarize("compare", {"label": "cmpi", "inputs": {"source": "phenotype", "by": "condition"}},
                             path, work)
    said = headlines.text(body["headline"])
    assert said.startswith("T: 0.37x the share in B vs A") and "of 3 cell types pass an adjusted p below 0.05" in said
    assert body["unit"]["text"] == "12 images (6 A, 6 B), each counted once."


def test_beginner_r4_12_compare_on_a_hand_drawn_label_has_no_p_columns(cohort):
    path, work = cohort
    body = results.summarize("compare", {"label": "cmpi", "inputs": {"source": "phenotype", "by": "condition"}},
                             path, work, hand={"condition"})
    keys = [c["key"] for c in body["table"]["columns"]]
    assert "p" not in keys and "padj" not in keys
    assert "adjusted p" not in headlines.text(body["headline"])
    assert body["unit"]["hand"] and "describes, does not test" in body["unit"]["text"]


def test_computational_r4_08_find_markers_ranks_by_auroc(cohort):
    path, work = cohort
    body = results.summarize("markers", {"label": "mk", "inputs": {"source": "phenotype"},
                                         "experimental_unit": {"unit": "cell", "nReplicates": 3600}}, path, work)
    assert body["ranked_by"] == "auroc" and body["tops"]["T"][0] == "CD3"
    assert "AUROC" in [c["label"] for c in body["table"]["columns"]]
    assert body["unit"]["text"] == "12 images, 3,600 cells, each counted separately – describes these images."


def test_computational_01_r4_04_interaction_draws_the_median_stored_log_ratio(cohort):
    path, work = cohort
    body = results.summarize("interaction", {"label": "co", "inputs": {"source": "phenotype"},
                                             "experimental_unit": {"unit": "edge", "nReplicates": 1}}, path, work)
    assert body["statistic"] == "log_ratio" and body["symmetric"]
    # Radius graph: K(K+1)/2 pairs, each the median over images of SCIMAP Pro's stored value.
    assert len(body["pairs"]) == 6
    import anndata as ad

    stored = ad.read_h5ad(path).uns["co"]
    tb = stored[(stored["phenotype"] == "T") & (stored["neighbour_phenotype"] == "B")]["logRatio"]
    pair = next(p for p in body["pairs"] if {p["from"], p["to"]} == {"B", "T"})
    assert pair["log_ratio"] == pytest.approx(float(np.median(tb)))
    assert "observed" in body["matrices"][work["images"][0]]
    assert "neighbor pairs – describes these images" in body["unit"]["text"]


def test_beginner_09_computational_14_distance_headline_reads_scimappros_shuffle(cohort):
    path, work = cohort
    body = results.summarize("distance", {"label": "dist", "inputs": {"source": "phenotype"}}, path, work)
    assert body["null"] and body["contract"]["null"] == headlines.DISTANCE_NULL
    assert "the distance expected by chance" in body["headline"]["strong"]
