"""Advanced, batch 3: Mixed model and Fold change.

- Mixed model (`tl.mixedModel`): whether each label's share (or a spatial step's per-image result) differs between
  groups when several images come from each patient, the patient a random intercept, so the p-value rests on the
  patients. Refused in plain words before the run when each patient has one image (Compare groups answers that;
  SCIMAP Pro itself fits it without a word), when a patient sits in two groups (a paired question), or with fewer
  than 3 patients in a group (SCIMAP Pro's `minGroups`). The headline names the patients and images per group.
- Fold change (`tl.foldChange`, `pl.foldChange`): each cell type's share in each To value over its share in the
  From values pooled, for values of the image column or of a sample column (its images' cells pooled). A ratio of
  one against another: no test, said in the headline.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (adapter, figures, graph, headlines, reading, results, tools,
                                           views)
from plexora.plugins.scimap.server.adapter import RunError

pytest.importorskip("scimappro")

OK = {"installed": True, "compatible": True}
ROLES = {"ct": "labels", "condition": "samples", "patient": "samples", "site": "samples"}


def _all(made) -> str:
    """The headline and the notes under it: what a step says, wherever it says it."""
    return " ".join([headlines.text(made["headline"])] + [n["text"] for n in made.get("notes") or ()])


def _cohort_rows():
    """Eight patients, alternately ctrl and trt, with 1, 2 or 3 images each (15 images: 7 ctrl, 8 trt)."""
    rows = {}
    for p in range(8):
        for k in range(1 + p % 3):
            rows[f"P{p}_{k}"] = {"condition": "trt" if p % 2 else "ctrl", "patient": f"P{p}",
                                 "site": "A" if p < 4 else "B"}
    return rows


ROWS = _cohort_rows()


def _columns(rows):
    def cat(name):
        values = sorted({r[name] for r in rows.values()})
        return {"name": name, "kind": "category", "n": len(values), "categories": values}

    return ([{"name": "imageid", "kind": "category", "n": len(rows), "categories": sorted(rows)},
             {"name": "ct", "kind": "category", "n": 3, "categories": ["B", "Mac", "T"]}]
            + [cat(c) for c in ("condition", "patient", "site")]
            + [{"name": n, "kind": "number"} for n in ("X_centroid", "Y_centroid")])


def _work(path=None, rows=ROWS, **extra):
    return {"exists": True, "path": path, "images": sorted(rows), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["CD3", "CD20"], "data_mode": "imaging",
            "columns": _columns(rows), "x_logged": False, **extra}


@pytest.fixture
def world(monkeypatch):
    now = dict(ROLES)
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: ROWS)
    return now


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """15 images of 8 patients; T cells about 0.45 of the cells when treated, 0.25 otherwise; Mac absent from
    P0_0 (the fold change's reference) on purpose."""
    import anndata as ad

    rng = np.random.default_rng(5)
    frames = []
    for img, row in ROWS.items():
        n = 500
        t = 0.45 if row["condition"] == "trt" else 0.25
        kinds = ["T", "B"] if img == "P0_0" else ["T", "B", "Mac"]
        probs = [t, 1 - t] if img == "P0_0" else [t, 0.75 - t, 0.25]
        frames.append(pd.DataFrame({"imageid": img, "ct": rng.choice(kinds, n, p=probs),
                                    "X_centroid": rng.uniform(0, 400, n), "Y_centroid": rng.uniform(0, 400, n),
                                    **row}))
    obs = pd.concat(frames).reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ct", "condition", "patient", "site"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("advanced3") / "cohort.h5ad"
    ad.AnnData(X=rng.lognormal(0, 1, (len(obs), 2)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["CD3", "CD20"])).write_h5ad(path)
    return str(path)


def _run(path, eff):
    adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    eff["experimental_unit"] = adapter.evidence(path, eff["label"])["experimental_unit"]


# -- the sidebar --------------------------------------------------------------------------------------------


def test_the_two_steps_close_advanced():
    cats = {c["id"]: c for c in tools.describe()}
    assert [t["id"] for t in cats["advanced"]["tools"]][-3:] == ["mixed_model", "fold_change", "function"]
    assert tools.TOOLS["mixed_model"]["call"] == "tl.mixedModel"
    assert tools.TOOLS["fold_change"]["call"] == "tl.foldChange"
    assert "counting each patient once" in tools.TOOLS["mixed_model"]["summary"]
    assert tools.TOOLS["fold_change"]["summary"].endswith("No test.")
    # Both belong to Advanced, never Statistics.
    assert not {"mixed_model", "fold_change"} & set(tools.STAT_TOOLS)


def test_availability_mixed_model_needs_samples_and_fold_change_needs_labels(monkeypatch):
    from plexora.plugins.scimap.server import install, validate

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    roles = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles))
    work = _work()
    off = tools.availability("mixed_model", {"cells": []}, work, OK)
    assert off == {"enabled": False, "reason": "Requires sample columns for the groups and the patient, in Prepare "
                                               "data", "link": "prepare"}
    assert tools.availability("fold_change", {"cells": []}, work, OK)["reason"] == "Requires cell labels"
    roles.update(ROLES)
    for tool_id in ("mixed_model", "fold_change"):
        assert tools.availability(tool_id, {"cells": []}, work, OK)["enabled"], tool_id
    one = {**work, "images": ["P0_0"]}
    assert tools.availability("mixed_model", {"cells": []}, one, OK)["reason"] == \
        "Requires a dataset of several samples"


# -- Mixed model --------------------------------------------------------------------------------------------


def test_mixed_model_arguments_patient_from_the_nesting_rule_and_chips(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("mixed_model", {"by": "condition", "source": "ct"}, work, doc, "c1")
    k = eff["kwargs"]
    assert (k["values"], k["groupBy"], k["replicateBy"], k["nestedIn"], k["minGroups"]) == \
        ("ct", "condition", "imageid", "patient", 3)
    assert "covariates" not in k and "reference" not in k
    assert eff["display"]["groups"] == {"ctrl": 4, "trt": 4}
    assert eff["display"]["per_patient"] == [1, 3] and eff["display"]["n_images"] == 15
    assert eff["display"]["images"] == {"ctrl": 7, "trt": 8}
    assert tools.pins("mixed_model", {"by": "condition"}, eff) == {"source": "ct", "patient": "patient"}
    chips = tools.chips("mixed_model", eff, work)
    assert chips[:4] == ["By condition", "Share of ct", "Images within each patient", "Each patient once"]
    eff = tools.effective("mixed_model", {"by": "condition", "source": "ct", "patient": "patient",
                                          "covariate": "site", "reference": "trt"}, work, doc, "c1")
    assert eff["kwargs"]["covariates"] == ["site"] and eff["kwargs"]["reference"] == "trt"
    assert {"Adjusted for site", "Against trt"} <= set(tools.chips("mixed_model", eff, work))
    with pytest.raises(ValueError, match="nope is not a group of condition"):
        tools.effective("mixed_model", {"by": "condition", "source": "ct", "reference": "nope"}, work, doc, "c1")
    with pytest.raises(ValueError, match="Choose another column for Patient"):
        tools.effective("mixed_model", {"by": "patient", "source": "ct", "patient": "patient"}, work, doc, "c1")
    with pytest.raises(ValueError, match="Model a spatial result after"):
        tools.effective("mixed_model", {"by": "condition", "what": "result"}, work, doc, "c1")


def test_mixed_model_refuses_one_image_per_patient_in_plain_words(monkeypatch, world):
    single = {img: row for img, row in ROWS.items() if img.endswith("_0")}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: single)
    with pytest.raises(RunError) as said:
        tools.effective("mixed_model", {"by": "condition", "source": "ct", "patient": "patient"},
                        _work(rows=single), {"cells": []}, "c1")
    assert said.value.code == "one_image_per_patient"
    assert said.value.message.startswith("Each patient has one image: use Compare groups, which counts each "
                                         "patient once.")
    assert said.value.action["target"] == "compare"


def test_mixed_model_refuses_too_few_patients_and_a_patient_in_both_groups(monkeypatch, world):
    few = {img: row for img, row in ROWS.items() if row["patient"] not in ("P1", "P3")}  # trt: P5, P7 left
    monkeypatch.setattr(tools, "_sample_rows", lambda document: few)
    with pytest.raises(RunError) as said:
        tools.effective("mixed_model", {"by": "condition", "source": "ct", "patient": "patient"}, _work(rows=few),
                        {"cells": []}, "c1")
    assert said.value.code == "too_few_samples"
    assert said.value.message == "Testing needs 3 patients per group; condition has ctrl 4, trt 2. No test was run."
    both = {**ROWS, "P2_1": {**ROWS["P2_1"], "condition": "trt"}}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: both)
    with pytest.raises(ValueError, match="P2 has images in ctrl and trt of condition: a patient seen in both groups "
                                         "is a paired question. Use Compare groups with Paired by patient."):
        tools.effective("mixed_model", {"by": "condition", "source": "ct", "patient": "patient"}, _work(rows=both),
                        {"cells": []}, "c1")


def test_mixed_model_headline_names_patients_images_and_the_effect_in_points():
    rows = [{"feature": "T", "group": "trt", "effect": 0.2, "ci_low": 0.15, "ci_high": 0.25, "pval_adj": 0.001,
             "test": "randomIntercept", "singular": False, "converged": True},
            {"feature": "B", "group": "trt", "effect": -0.19, "ci_low": -0.24, "ci_high": -0.14, "pval_adj": 0.002,
             "test": "randomIntercept", "singular": False, "converged": True},
            {"feature": "Mac", "group": "trt", "effect": None, "test": "insufficient"}]
    made = headlines.mixed_model(rows, {"reference": "ctrl", "nestedIn": "patient", "nImages": 16, "minGroups": 3},
                                 groups={"ctrl": 4, "trt": 4}, images={"ctrl": 7, "trt": 9}, per_patient=[1, 3])
    said = headlines.text(made["headline"])
    assert said.startswith("T: +20.0 points of share in trt vs ctrl (95% interval +15.0 to +25.0; 4 vs 4 patients, "
                           "9 vs 7 images; adjusted p 0.001); then B -19.0 points.")
    assert "2 of 2 cell types pass an adjusted p below 0.05." in said
    assert "From 1 to 3 images per patient" in said and "1 not fitted: fewer than 3 patients in a group." in said
    balanced = headlines.mixed_model(rows[:1], {"reference": "ctrl", "nestedIn": "patient"},
                                     groups={"ctrl": 3, "trt": 3}, per_patient=[2, 2])
    assert "Every patient has 2 images: Compare groups with Count each patient gives the same answer" in \
        headlines.text(balanced["headline"])


def test_mixed_model_runs_and_reads_on_the_patients(world, cohort):
    work = _work(cohort)
    eff = tools.effective("mixed_model", {"by": "condition", "source": "ct"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("mixed_model", eff, cohort, work)
    said = headlines.text(body["headline"])
    assert body["headline"]["strong"].startswith(("T: +", "B: -"))
    assert "points of share in trt vs ctrl" in said and "4 vs 4 patients" in said and "adjusted p" in said
    assert body["unit"]["text"] == "8 patients (4 ctrl, 4 trt), each counted once."
    labels = [c["label"] for c in body["table"]["columns"]]
    assert {"Effect (points of share)", "n patient", "n images", "Adjusted p", "Fit"} <= set(labels)
    c = views.context("mixed_model", eff, work)
    assert [v.id for v in views.offered("mixed_model", c)] == ["forest", "samples", "table"]
    assert views.primary("mixed_model", c).id == "forest" and c.top in c.features
    assert views.spec("mixed_model", views.find("mixed_model", "forest", c), c, {})["title"] == \
        "Difference in the share of each cell type, each patient its own baseline"
    for view_id in ("forest", "samples"):
        drawn = figures.draw("mixed_model", eff, cohort, work, view_id)
        assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    assert "each patient its own baseline" in figures.draw("mixed_model", eff, cohort, work, "forest")["note"]
    facts = reading.in_result("mixed_model", "forest", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)
    assert any(f["text"].startswith("Each patient counted once: 4 ctrl, 4 trt, over 15 images") for f in facts)


# -- Fold change --------------------------------------------------------------------------------------------


def test_fold_change_arguments_and_refusals(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("fold_change", {"source": "ct", "from": ["P0_0"], "to": ["P1_0", "P1_1"]}, work, doc,
                          "c1")
    k = eff["kwargs"]
    assert (k["fromGroup"], k["toGroup"], k["imageId"], k["phenotype"], k["normalize"]) == \
        (["P0_0"], ["P1_0", "P1_1"], "imageid", "ct", True)
    assert eff["inputs"]["by"] == "imageid" and eff["label"] == "fold_change_P00_P10_P11"
    assert tools.chips("fold_change", eff, work) == ["Of ct", "From P0_0", "To P1_0, P1_1", "Shares", "No test"]
    eff = tools.effective("fold_change", {"source": "ct", "by": "condition", "from": "ctrl", "normalize": False},
                          work, doc, "c1")
    assert eff["kwargs"]["imageId"] == "condition" and "toGroup" not in eff["kwargs"]
    assert eff["kwargs"]["normalize"] is False and eff["display"]["pooled"]
    assert {"To every other", "Cells pooled by condition", "Raw counts"} <= set(tools.chips("fold_change", eff, work))
    with pytest.raises(ValueError, match="Choose the reference in From: one or more values of imageid, such as P0_0."):
        tools.effective("fold_change", {"source": "ct"}, work, doc, "c1")
    with pytest.raises(ValueError, match="condition has no placebo: choose from ctrl, trt."):
        tools.effective("fold_change", {"source": "ct", "by": "condition", "from": ["placebo"]}, work, doc, "c1")
    with pytest.raises(ValueError, match="P0_0 is in both From and To"):
        tools.effective("fold_change", {"source": "ct", "from": ["P0_0"], "to": ["P0_0"]}, work, doc, "c1")
    with pytest.raises(ValueError, match="Every value of condition is in From"):
        tools.effective("fold_change", {"source": "ct", "by": "condition", "from": ["ctrl", "trt"]}, work, doc, "c1")


def test_fold_change_headline_reads_common_types_first_and_says_no_test():
    rows = [{"sample": "S2", "feature": "T", "ratio": 2.0, "share": 0.4, "reference": 0.2},
            {"sample": "S2", "feature": "Rare", "ratio": 8.0, "share": 0.004, "reference": 0.0005},
            {"sample": "S2", "feature": "B", "ratio": 0.5, "share": 0.3, "reference": 0.6},
            {"sample": "S2", "feature": "Mac", "ratio": float("inf"), "share": 0.1, "reference": 0.0}]
    made = headlines.fold_change(rows, {"fromGroup": ["S1"], "normalize": True})
    said = _all(made)
    # Under 0.5% in the reference, Rare is not named however large its ratio: a few cells make it (the table has it).
    assert said.startswith("T: 2x the share in S2 vs S1 (40.0% vs 20.0%); then B 0.5x.")
    assert "Rare" not in said
    assert "Absent from the reference, so no ratio: Mac." in said
    assert said.endswith("no test and no p-value; Compare groups tests the shares across samples.")
    assert made["contract"]["tested"] is False and made["contract"]["p_read"] is False


def test_fold_change_runs_with_a_heatmap_a_table_and_a_description(world, cohort):
    work = _work(cohort)
    eff = tools.effective("fold_change", {"source": "ct", "from": ["P0_0"], "to": ["P1_0", "P1_1", "P3_0"]}, work,
                          {"cells": []}, "c1")
    _run(cohort, eff)
    body = results.summarize("fold_change", eff, cohort, work)
    said = _all(body)
    assert " the share in P" in body["headline"]["strong"] and " vs P0_0" in body["headline"]["strong"]
    assert "Absent from the reference, so no ratio: Mac." in said and "no test and no p-value" in said
    assert body["unit"]["describes"] and "describes these images" in body["unit"]["text"]
    labels = [c["label"] for c in body["table"]["columns"]]
    assert labels == ["Image", "Cell type", "Share ratio", "log2 ratio", "% here", "% in the reference", "Note"]
    assert any(r[-1] == "Absent from the reference" for r in body["table"]["rows"])
    c = views.context("fold_change", eff, work)
    assert [v.id for v in views.offered("fold_change", c)] == ["heatmap", "table"]
    drawn = figures.draw("fold_change", eff, cohort, work, "heatmap")
    assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    assert drawn["title"].startswith("Each cell type's share against P0_0")
    assert "a ratio, not a test" in drawn["note"]
    facts = reading.in_result("fold_change", "heatmap", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)


# -- registered everywhere ---------------------------------------------------------------------------------


def test_views_readings_guides_and_graph_hold_the_new_steps():
    graph.load.cache_clear()
    assert graph.validate() == []
    assert reading.check() == []
    for tool_id in ("mixed_model", "fold_change"):
        assert views.FAMILY[tool_id] == tool_id and views.DEFAULTS[tool_id]
        assert reading.load(tool_id).get("line", "").startswith("Could mean")
    from plexora.plugins.scimap.server import advanced, guide, modes, workflow

    assert {"mixed_model", "fold_change"} <= set(guide.load().modules)
    assert {"mixed_model", "fold_change"} <= set(modes.TEXT) and {"mixed_model", "fold_change"} <= set(modes.ANALYSIS)
    assert {"mixed_model", "fold_change"} <= set(workflow.FINAL_ORDER)
    # The Advanced box takes what the form leaves open (random slopes, a crossed batch), never the form's own.
    ok = advanced.check("mixed_model", "tl.mixedModel", 'randomSlopes = "visit"\ncrossedBy = "batch"')
    assert ok["ok"], ok["errors"]
    refused = advanced.check("mixed_model", "tl.mixedModel", "minGroups = 2")
    assert not refused["ok"]
