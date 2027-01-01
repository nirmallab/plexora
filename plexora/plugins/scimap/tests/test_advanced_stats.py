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

from plexora.plugins.scimap.server import (adapter, comparefigs, figures, foldfigs, graph, headlines, reading, results, tools,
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
    assert [t["id"] for t in cats["advanced"]["tools"]][-5:] == ["mixed_model", "fold_change", "function", "custom_plot", "python"]
    assert tools.TOOLS["mixed_model"]["call"] == "tl.mixedModel"
    assert tools.TOOLS["fold_change"]["call"] == "tl.foldChange"
    assert "each patient's kept together" in tools.TOOLS["mixed_model"]["summary"]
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
    assert chips[:3] == ["By condition", "Share of ct", "Images within each patient"]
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
    assert said.value.message == "Testing needs 3 patients per group; condition has ctrl (4) and trt (2). No test was run."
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
    assert "1 to 3 images per patient, all kept" in _all(made) and "1 not fitted: fewer than 3 patients in a group." in said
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
    assert body["unit"]["text"] == "8 patients (4 ctrl, 4 trt), 15 images."
    labels = [c["label"] for c in body["table"]["columns"]]
    assert {"Difference (points)", "n patients", "n images", "Patient spread (SD)", "Adjusted p", "Fit"} <= set(labels)
    c = views.context("mixed_model", eff, work)
    assert [v.id for v in views.offered("mixed_model", c)] == ["forest", "samples", "table"]
    assert views.primary("mixed_model", c).id == "forest" and c.top in c.features
    assert views.spec("mixed_model", views.find("mixed_model", "forest", c), c, {})["title"] == \
        "Difference in the share of each cell type, each patient its own baseline"
    for view_id in ("forest", "samples"):
        drawn = figures.draw("mixed_model", eff, cohort, work, view_id)
        assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    assert figures.draw("mixed_model", eff, cohort, work, "forest")["note"].endswith("Each image within its patient")
    facts = reading.in_result("mixed_model", "forest", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)
    assert any(f["text"].startswith("It rests on the patients: 4 ctrl, 4 trt, over 15 images") for f in facts)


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
    # Nothing chosen: the groups Compare groups would propose, from the first in order; a To taken is not From too.
    eff = tools.effective("fold_change", {"source": "ct"}, work, doc, "c1")
    assert (eff["kwargs"]["imageId"], eff["kwargs"]["fromGroup"]) == ("condition", ["ctrl"])
    eff = tools.effective("fold_change", {"source": "ct", "by": "condition", "to": ["ctrl"]}, work, doc, "c1")
    assert (eff["kwargs"]["fromGroup"], eff["kwargs"]["toGroup"]) == (["trt"], ["ctrl"])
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


def test_a_fold_change_names_yes_and_no_with_their_column():
    rows = [{"sample": "yes", "feature": "T", "ratio": 2.0, "share": 0.4, "reference": 0.2}]
    made = headlines.fold_change(rows, {"fromGroup": ["no"], "imageId": "Recurred", "normalize": True}, pooled=True)
    assert made["headline"]["strong"] == "T: 2x the share in Recurred = yes vs Recurred = no"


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


# -- what a viewer of the plots sees (2026-12-27) ------------------------------------------------------------


@pytest.fixture
def modeled(world, cohort):
    work = _work(cohort)
    eff = tools.effective("mixed_model", {"by": "condition", "source": "ct"}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    return eff, work


def test_the_images_of_a_patient_stand_on_one_line_and_the_bar_is_the_mean_of_the_patients(modeled, cohort):
    eff, work = modeled
    c = views.context("mixed_model", eff, work)
    drawn = figures.draw("mixed_model", eff, cohort, work, "samples", {"feature": "T"})
    fig = drawn["figure"]
    assert drawn["note"] == "8 patients, 15 images · A line joins the images of one patient · Bar: mean of the patients"
    dots = [t for t in fig["data"] if t.get("mode") == "markers"]
    assert [len(t["x"]) for t in dots] == [7, 8]
    rows = results.nested_values(cohort, c.label, "imageid", "T", "patient", "condition")
    assert len(rows) == 15 and {r[1] for r in rows if r[0] == "trt"} == {"P1", "P3", "P5", "P7"}
    for trace in dots:
        place = {}
        for x, y, image, patient in zip(trace["x"], trace["y"], trace["text"], trace["customdata"]):
            assert image.startswith(patient + "_")
            assert next(r[3] for r in rows if r[2] == image) == pytest.approx(y)
            place.setdefault(patient, set()).add(x)
        # One place a patient, and no two patients with several images on the same one.
        assert all(len(v) == 1 for v in place.values())
        several = [next(iter(place[p])) for p in place if trace["customdata"].count(p) > 1]
        assert len(set(several)) == len(several)
    bars = sorted((s for s in fig["layout"]["shapes"] if s["line"]["color"] == comparefigs.MEDIAN), key=lambda s: s["x0"])
    frame = pd.DataFrame(rows, columns=["group", "patient", "image", "value"])
    means = frame.groupby(["group", "patient"])["value"].mean().groupby("group").mean()
    assert [b["y0"] for b in bars] == pytest.approx([means["ctrl"], means["trt"]])
    assert fig["layout"]["xaxis"]["ticktext"] == ["ctrl<br>4 patients, 7 images", "trt<br>4 patients, 8 images"]


def test_the_modeled_differences_are_read_in_percent_the_surest_first(modeled, cohort):
    eff, work = modeled
    body = results.summarize("mixed_model", eff, cohort, work)
    fig = figures.draw("mixed_model", eff, cohort, work, "forest")["figure"]
    axis = fig["layout"]["xaxis"]
    assert "Difference in share (95% CI)" in axis["title"]["text"] and "%" in axis["tickformat"]
    ranked = [r[0] for r in body["table"]["rows"]]
    names = [n for t in fig["data"] for n in t.get("y") or [] if isinstance(n, str)]
    assert set(ranked) <= set(names)
    hovers = " ".join(str(t.get("hovertemplate")) for t in fig["data"])
    assert "Difference (points):" in hovers and "Effect:" not in hovers
    # The table's difference is the hover's, in points.
    top = body["table"]["rows"][0]
    points = [row for t in fig["data"] for row in t.get("customdata") or [] if row and top[0] in map(str, row)]
    assert not points or any(f"{top[2]:.1f}" in str(v) for row in points for v in row)


def test_the_files_of_the_new_plots_hold_what_the_page_shows(modeled, world, cohort):
    eff, work = modeled
    for view in ("samples", "forest"):
        assert figures.export("mixed_model", eff, cohort, work, "a", "svg", view=view)
    fold = tools.effective("fold_change", {"source": "ct", "by": "condition", "from": ["ctrl"], "to": ["trt"]}, work,
                           {"cells": []}, "c2")
    _run(cohort, fold)
    assert figures.export("fold_change", fold, cohort, work, "b", "svg", view="heatmap")


def test_one_sample_against_its_reference_is_bars_with_the_ratio_and_both_shares(world, cohort):
    work = _work(cohort)
    eff = tools.effective("fold_change", {"source": "ct", "by": "condition", "from": ["ctrl"], "to": ["trt"]}, work,
                          {"cells": []}, "c1")
    _run(cohort, eff)
    drawn = figures.draw("fold_change", eff, cohort, work, "heatmap")
    (bar,) = [t for t in drawn["figure"]["data"] if t["type"] == "bar"]
    body = results.summarize("fold_change", eff, cohort, work)
    ratios = {r[0]: r[1] for r in body["table"]["rows"]}
    drawn_as = [row[0] for row in bar["customdata"]]
    assert drawn_as == sorted(ratios, key=lambda k: -ratios[k])
    assert bar["x"] == pytest.approx([np.log2(ratios[k]) for k in drawn_as], abs=0.01)
    assert drawn["note"] == "A ratio of two shares, not a test"
    assert all(" vs " in row[2] and row[2].endswith("%") for row in bar["customdata"])


def test_a_fold_change_of_two_images_says_it_read_two(world, cohort):
    work = _work(cohort)
    eff = tools.effective("fold_change", {"source": "ct", "from": ["P1_0"], "to": ["P1_1"]}, work, {"cells": []}, "c1")
    _run(cohort, eff)
    assert results.summarize("fold_change", eff, cohort, work)["unit"]["text"] == \
        "2 images, 1,000 cells – describes these images."
    several = tools.effective("fold_change", {"source": "ct", "from": ["P1_0"]}, work, {"cells": []}, "c2")
    _run(cohort, several)
    fig = figures.draw("fold_change", several, cohort, work, "heatmap")["figure"]
    # The other one is the gray where a type is absent, under the colors.
    heat = next(t for t in fig["data"] if t["type"] == "heatmap" and t.get("showscale") is not False)
    assert len(heat["text"]) == 14 and all(v == "" or v.endswith("x") for row in heat["text"] for v in row)
    title = (heat.get("colorbar") or fig["layout"]["coloraxis"]["colorbar"])["title"]
    assert title["text"] == "log2 ratio"


def test_a_rare_type_is_pale_and_an_absent_one_has_no_bar():
    fold = {"reference": "S1", "shares": True, "floor": 0.005, "rows": [
        {"sample": "S2", "feature": "Tumor", "ratio": 2.0, "share": 0.4, "reference": 0.2},
        {"sample": "S2", "feature": "Mast", "ratio": 0.1, "share": 0.0004, "reference": 0.004},
        {"sample": "S2", "feature": "Plasma", "ratio": float("inf"), "share": 0.03, "reference": 0.0}]}
    drawn = foldfigs.bars(fold)
    assert [r["feature"] for r in drawn] == ["Tumor", "Mast", "Plasma"] and drawn[-1]["log2"] is None
    assert [foldfigs.rare(r, fold) for r in drawn] == [False, True, True]
    assert foldfigs.beside(drawn[1], fold) == "<0.1% vs 0.4%" and foldfigs.beside(drawn[2], fold) == "3.0% vs none"
    assert "Pale: under 0.5% of the cells" in foldfigs.note(fold)
    places, said, (low, high) = foldfigs.ticks(drawn)
    assert "1x" in said and "2x" not in said[:1] and low < np.log2(0.1) and high > 1
    assert (foldfigs.times(2.58), foldfigs.times(0.697), foldfigs.times(21.3)) == ("2.6x", "0.70x", "21x")


def test_the_model_names_only_what_passes_and_says_the_rest_as_notes():
    def row(name, effect, padj, **more):
        return {"feature": name, "group": "trt", "effect": effect, "ci_low": effect - 0.1, "ci_high": effect + 0.1,
                "pval": padj / 2, "pval_adj": padj, "test": "randomIntercept", "singular": False, "converged": True, **more}
    params = {"reference": "ctrl", "nestedIn": "patient"}
    some = headlines.mixed_model([row("T", 0.1, 0.01), row("B", 0.4, 0.2, singular=True), row("NK", 0.1, 0.3, converged=False)],
                                 params, groups={"ctrl": 4, "trt": 4}, per_patient=[1, 2])
    assert some["headline"]["strong"].startswith("T: +10.0 points") and "B " not in headlines.text(some["headline"])
    notes = [n["text"] for n in some["notes"]]
    assert "B: two images of one patient are no more alike than two of different patients." in notes
    assert "The fit did not settle for NK: read it with care." in notes
    none = headlines.mixed_model([row("T", 0.1, 0.1), row("B", 0.4, 0.2)], params, groups={"ctrl": 4, "trt": 4},
                                 per_patient=[1, 2])
    said = headlines.text(none["headline"])
    assert said.startswith("No difference between the groups passes") and "does not show they are alike" in said


def test_hundreds_of_images_keep_every_patient_apart_or_overlapping_least():
    rng = np.random.default_rng(3)
    rows = [(g, f"{g}{p}", f"{g}{p}_{k}", float(v)) for g in ("a", "b", "c") for p in range(90)
            for k, v in enumerate(rng.beta(2, 12, 1 + p % 4))]
    places = comparefigs.nested_places(rows, ["a", "b", "c"])
    assert {g: len(v) for g, v in places.items()} == {"a": 90, "b": 90, "c": 90}
    assert sum(len(images) for v in places.values() for _p, _x, images in v) == len(rows)
    assert all(abs(x) <= comparefigs.NEST_HALF + 1e-9 for v in places.values() for _p, x, _i in v)
    assert 4.0 <= comparefigs.nested_dot(len(rows)) < comparefigs.SAMPLE_DOT
    # Five patients with two images each: five places, side by side.
    few = comparefigs.nested_places([("a", f"P{p}", f"P{p}_{k}", 0.05 + 0.01 * k) for p in range(5) for k in (0, 1)], ["a"])
    assert len({x for _p, x, _i in few["a"]}) == 5


def test_the_form_opens_on_the_comparison_the_run_makes(world, cohort, monkeypatch):
    """Compare opened on the first sample column in table order: the patient itself."""
    from plexora.plugins.scimap.server import notebooks

    roles = {"ct": "labels", "patient": "samples", "condition": "samples", "site": "samples"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: roles)
    step = {"id": "c", "tool": "mixed_model", "params": {}, "run": None, "stale": None}
    document, work = {"cells": [step], "context": {}}, _work(cohort)
    shown = notebooks._cell_view(step, document, work, roles)["choice_defaults"]  # noqa: SLF001
    ran = tools.effective("mixed_model", {}, work, document, "c")["kwargs"]
    assert (shown["by"], shown["patient"]) == (ran["groupBy"], ran["nestedIn"]) == ("condition", "patient")
