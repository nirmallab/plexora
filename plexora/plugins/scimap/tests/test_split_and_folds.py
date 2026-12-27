"""Cell composition's Split by, and the two ROI steps folded into Distribution (owner, 2026-12-05).

- Cell composition gains Split by: the image by default (today's step, exactly), or another column (ROIs,
  neighborhoods, aggregates, clusters, other labels, sample columns) whose values stand where the images stand.
- Split by ROIs, neighborhoods or aggregates, it also runs SCIMAP Pro's sp.roiEnrichment (Cell types by ROI's
  call): each value against the rest of its image, image by image, in the headline and a view of its own.
- Marker expression grouped by ROIs, neighborhoods or aggregates may compare two of its values with
  sp.roiPseudobulkDE (Expression between ROIs' call), each sample counted once, with its refusals.
- Cell types by ROI and Expression between ROIs leave the page's tool list but still open and run.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import export, figures, graph, results, tools, views

pytest.importorskip("scimappro")

ROLES = {"ROI": "regions", "ct": "labels", "condition": "samples"}
IMAGES = ["i0", "i1", "i2"]


@pytest.fixture
def roles(monkeypatch):
    now = dict(ROLES)
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


@pytest.fixture(scope="module")
def zoned(tmp_path_factory):
    """Three images, each with a Tumour and a Stroma ROI: T cells fill more of every tumour, m1 is higher in
    every tumour, and each image has its own level. Images i0 and i1 are condition a, i2 is b."""
    import anndata as ad

    rng = np.random.default_rng(7)
    rows, values = [], []
    for k, image in enumerate(IMAGES):
        level = rng.normal(0, 1.0)
        for roi, up in (("Tumour", 0.5), ("Stroma", 0.0)):
            for _ in range(200):
                ct = "T" if rng.random() < (0.75 if roi == "Tumour" else 0.25) else "B"
                rows.append({"X_centroid": rng.uniform(0, 100) + (0 if roi == "Tumour" else 200),
                             "Y_centroid": rng.uniform(0, 100), "imageid": image, "ROI": roi, "ct": ct,
                             "condition": "a" if k < 2 else "b"})
                values.append(np.exp([4.0 + level + up, 4.0 + level]) + rng.normal(0, 1.0, 2))
    obs = pd.DataFrame(rows)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ROI", "ct", "condition"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("folds") / "zoned.h5ad"
    ad.AnnData(X=np.abs(np.asarray(values, dtype="float32")), obs=obs,
               var=pd.DataFrame(index=["m1", "m2"])).write_h5ad(path)
    return str(path)


def _work(path=None, **extra):
    return {"exists": True, "path": path, "images": list(IMAGES), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m1", "m2"], "data_mode": "imaging", "x_logged": False,
            "columns": [{"name": "ct", "kind": "category", "n": 2, "categories": ["B", "T"]},
                        {"name": "ROI", "kind": "category", "n": 2, "categories": ["Stroma", "Tumour"]},
                        {"name": "condition", "kind": "category", "n": 2, "categories": ["a", "b"]},
                        {"name": "imageid", "kind": "category", "n": 3, "categories": list(IMAGES)}],
            **extra}


def _run(path, eff):
    from plexora.plugins.scimap.server import adapter

    for step in eff.get("before") or []:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff.get("after") or []:
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))


# -- Split by: the default is today's step --------------------------------------------------------------------


def test_split_by_is_a_field_named_apart_from_the_views_split_control():
    field = next(f for f in tools.TOOLS["composition"]["fields"] if f["name"] == "split_by")
    assert field["kind"] == "column" and field["role"] == "splits" and field["default"] is None
    assert "split" not in {f["name"] for f in tools.TOOLS["composition"]["fields"]}


def test_split_choices_start_with_the_image_and_never_offer_flags(roles):
    roles.update({"nbh": "neighborhoods", "leiden": "clusters", "flag": "flags"})
    work = _work()
    work["columns"] += [{"name": "nbh", "kind": "category", "n": 3}, {"name": "leiden", "kind": "category", "n": 4}]
    choices = tools.columns_for("splits", roles, work)
    assert choices[:4] == ["imageid", "ROI", "nbh", "leiden"]
    assert "condition" in choices and "flag" not in choices
    assert tools.default_choice("splits", choices, roles, {"cells": []}) == "imageid"


def test_split_default_reads_and_runs_exactly_as_before(roles, zoned):
    work = _work(zoned)
    old = tools.effective("composition", {"source": "ct"}, work, {"cells": []}, "c1")
    assert old["key"] is None and old["label"] is None
    assert old["kwargs"] == {"groupBy": "ct", "imageId": "imageid"} and "split" not in old["inputs"]
    # Split by the image, chosen: the same step.
    same = tools.effective("composition", {"source": "ct", "split_by": "imageid"}, work, {"cells": []}, "c1")
    assert same == old
    # The condition still orders and labels the images.
    assert old["inputs"].get("by") == "condition"
    assert tools.chips("composition", old, work) == ["By ct", "Per image, by condition"]
    # A stored run with no split setting reads as before: per image, no enrichment.
    body = results.summarize("composition", old, zoned, work)
    assert body["images"] == IMAGES and "split" not in body and "enrichment" not in body
    assert body["headline"]["rest"].startswith(" in 3 images, 1,200 cells.")
    c = views.context("composition", old, work)
    assert c.per is None and c.enrichment is None
    # A cohort with a condition opens on its images grouped by it, as before.
    assert [p["view"] for p in views.default_panels("composition", c)] == ["grouped"]
    spec = views.spec("composition", views.find("composition", "stacked", c), c, {})
    assert spec["kwargs"]["xAxis"] == "imageid" and "groupBy" not in spec["kwargs"]
    assert "enrichment" not in {v.id for v in views.offered("composition", c)}


# -- Split by an ROI column: shares per ROI and SCIMAP Pro's enrichment ----------------------------------------


def test_split_by_rois_gives_shares_per_roi_and_runs_roi_enrichment(roles, zoned):
    work = _work(zoned)
    eff = tools.effective("composition", {"source": "ct", "split_by": "ROI"}, work, {"cells": []}, "c1")
    assert eff["key"] == "sp.roiEnrichment" and eff["label"] == "roiEnrichment"
    assert eff["kwargs"] == {"roi": "ROI", "feature": "ct", "imageId": "imageid", "perImage": True,
                             "exclude": ["Outside", "No regions"], "minCells": 10, "label": "roiEnrichment"}
    assert eff["inputs"] == {"source": "ct", "split": "ROI", "replicate": "imageid"}
    assert eff["display"]["split_noun"] == "ROI"
    assert tools.chips("composition", eff, work) == ["By ct", "Per ROI", "Against the rest of each image",
                                                     "Each imageid once"]
    _run(zoned, eff)
    body = results.summarize("composition", eff, zoned, work)
    assert body["split"] == "ROI" and body["rows"] == ["Stroma", "Tumour"] and body["categories"] == ["B", "T"]
    shares = dict(zip(body["rows"], body["pcts"]))
    assert sum(shares["Tumour"]) == pytest.approx(100.0)
    assert shares["Tumour"][1] > 60 > shares["Stroma"][1]  # T cells fill the tumours
    # The headline leads with the largest difference across the images; three cannot show one.
    head = body["headline"]
    assert "the share in " in head["strong"] and head["strong"].endswith("vs the rest of the image")
    assert "With 3 images the smallest possible p is 0.25, so none can pass." in head["rest"]
    assert body["enrichment"]["table"]["rows"] and body["contract"]["enrichment"]["p_read"] is False
    # The views: a bar per ROI, each image apart; the enrichment beside it, tested where SCIMAP Pro draws that.
    from plexora.plugins.scimap.server import install

    new = install.has_function("pl.roiContrast")
    beside = "regions" if new else "enrichment"
    c = views.context("composition", eff, work)
    assert c.per == "ROI" and c.enrichment == "roiEnrichment"
    assert [p["view"] for p in views.default_panels("composition", c)] == ["stacked", beside]
    spec = views.spec("composition", views.find("composition", "stacked", c), c, {})
    assert spec["kwargs"]["xAxis"] == "ROI" and spec["kwargs"]["groupBy"] == "imageid"
    assert spec["title"] == "Share of cells per ROI, image by image"
    offered = {v.id for v in views.offered("composition", c)}
    assert {"stacked", "counts", "where", beside, "table"} <= offered
    assert not {"grouped", "similarity", "pies", "kinds"} & offered
    for view_id in ("stacked", beside, *(["contrast"] if new else [])):
        drawn = figures.draw("composition", eff, zoned, work, view_id)
        assert "error" not in drawn, (view_id, drawn.get("error"))
    enrich = views.spec("composition", views.find("composition", beside, c), c, {})
    assert enrich["fn"] == ("roiContrast" if new else "volcano") and enrich["kwargs"]["label"] == "roiEnrichment"


def test_split_by_a_sample_column_runs_no_enrichment(roles, zoned):
    work = _work(zoned)
    eff = tools.effective("composition", {"source": "ct", "split_by": "condition"}, work, {"cells": []}, "c1")
    assert eff["key"] is None and eff["label"] is None and eff["inputs"]["split"] == "condition"
    body = results.summarize("composition", eff, zoned, work)
    assert body["rows"] == ["a", "b"] and "enrichment" not in body
    assert "across 2 conditions (condition)" in body["headline"]["rest"]
    c = views.context("composition", eff, work)
    assert c.enrichment is None and "enrichment" not in {v.id for v in views.offered("composition", c)}
    assert "xAxis='condition'" in "\n".join(export._summary_lines("composition", eff))


def test_split_by_refuses_the_cell_labels_and_a_gone_column(roles):
    work = _work()
    with pytest.raises(ValueError, match="other than the cell labels"):
        tools.effective("composition", {"source": "ct", "split_by": "ct"}, work, {"cells": []}, "c1")
    with pytest.raises(ValueError, match="no longer in the data"):
        tools.effective("composition", {"source": "ct", "split_by": "gone"}, work, {"cells": []}, "c1")


# -- Marker expression: two values of an ROI column compared ----------------------------------------------------


def test_expression_grouped_by_rois_compares_two_with_roi_pseudobulk_de(roles, zoned):
    work = _work(zoned)
    eff = tools.effective("expression", {"source": "ROI", "target": "Tumour", "reference": "Stroma",
                                         "by_type": False}, work, {"cells": []}, "c1")
    k = eff["kwargs"]
    assert eff["key"] == "sp.roiPseudobulkDE" and eff["label"] == "roiPseudobulkDE"
    assert k["roiColumn"] == "ROI" and k["target"] == "Tumour" and k["reference"] == "Stroma"
    assert k["replicateBy"] == "imageid" and k["pairBy"] == "imageid" and k["aggregate"] == "mean"
    assert tools.chips("expression", eff, work)[:3] == ["By ROI", "Tumour against Stroma", "Each imageid once"]
    _run(zoned, eff)
    body = results.summarize("expression", eff, zoned, work)
    assert body["headline"]["strong"].startswith("m1: ") and "in Tumour vs Stroma" in body["headline"]["strong"]
    assert body["table"]["columns"][0]["key"] == "feature" and body["groups"]  # the means are still there
    assert body["unit"]["text"].startswith("3 images")
    c = views.context("expression", eff, work)
    assert c.compared["target"] == "Tumour"
    from plexora.plugins.scimap.server import install

    assert [p["view"] for p in views.default_panels("expression", c)] == (
        ["contrast", "patients"] if install.has_function("pl.roiContrast") else ["volcano", "heatmap"])
    drawn = figures.draw("expression", eff, zoned, work, "volcano")
    assert "error" not in drawn, drawn.get("error")
    assert drawn["note"].endswith("One value per imageid, each counted once")


def test_expression_comparison_refuses_one_side_or_the_same_value(roles):
    work = _work()
    base = {"source": "ROI", "by_type": False}
    with pytest.raises(ValueError, match="one on each side"):
        tools.effective("expression", {**base, "target": "Tumour"}, work, {"cells": []}, "c1")
    with pytest.raises(ValueError, match="with another value"):
        tools.effective("expression", {**base, "target": "Tumour", "reference": "Tumour"}, work, {"cells": []}, "c1")
    with pytest.raises(ValueError, match="one value of ROI on each side"):
        tools.effective("expression", {**base, "target": ["Tumour", "Stroma"], "reference": "Stroma"}, work,
                        {"cells": []}, "c1")
    with pytest.raises(ValueError, match="not a value of ROI"):
        tools.effective("expression", {**base, "target": "Edge", "reference": "Stroma"}, work, {"cells": []}, "c1")


def test_expression_without_values_or_on_cell_labels_is_the_plain_summary(roles):
    work = _work()
    plain = tools.effective("expression", {"source": "ROI"}, work, {"cells": []}, "c1")
    assert plain["key"] is None and plain["label"] is None and plain["kwargs"] == {"groupBy": "ROI", "imageId": "imageid"}
    # The comparison's fields are hidden unless Group by is region-like; a value left set is not read.
    stale = tools.effective("expression", {"source": "ct", "target": "Tumour", "reference": "Stroma"}, work,
                            {"cells": []}, "c1")
    assert stale["key"] is None and stale["label"] is None
    shown = {f["name"]: f.get("show_if_area") for f in tools.TOOLS["expression"]["fields"]}
    assert shown["target"] == shown["reference"] == shown["replicate"] == "source"
    assert shown["source"] is None and shown["markers"] is None


# -- the old steps: still run, no longer listed ----------------------------------------------------------------


def test_old_region_steps_still_run(roles, zoned):
    work = _work(zoned)
    eff = tools.effective("region_enrichment", {"roi": "ROI", "source": "ct"}, work, {"cells": []}, "c1")
    assert eff["key"] == "sp.roiEnrichment" and eff["kwargs"]["roi"] == "ROI" and eff["kwargs"]["feature"] == "ct"
    eff = {**eff, "label": "oldEnrichment", "kwargs": {**eff["kwargs"], "label": "oldEnrichment"}}
    _run(zoned, eff)
    body = results.summarize("region_enrichment", eff, zoned, work)
    assert body["headline"]["strong"].startswith(("Most over-represented", "Most under-represented"))
    assert "Set Compare by to ROI name" not in body["headline"]["rest"]  # no pooled named ROIs here
    eff = tools.effective("region_expression", {"roi": "ROI", "target": "Tumour", "reference": "Stroma",
                                                "by_type": False}, work, {"cells": []}, "c1")
    assert eff["key"] == "sp.roiPseudobulkDE" and eff["kwargs"]["roiColumn"] == "ROI"
    eff = {**eff, "label": "oldDE", "kwargs": {**eff["kwargs"], "label": "oldDE"}}
    _run(zoned, eff)
    body = results.summarize("region_expression", eff, zoned, work)
    assert body["headline"]["strong"].startswith("m1: ")
    assert tools.chips("region_expression", eff, work)[0] == "Tumour against Stroma"


def test_old_region_steps_leave_the_page_list_only():
    for tool_id in ("region_enrichment", "region_expression"):
        assert tools.TOOLS[tool_id].get("retired") is True
        # Still a tool, still in its category (agents list it), still in the graph.
        assert any(tool_id in ids for _k, _t, ids in tools.CATEGORIES)
        row = next(t for c in tools.describe() for t in c["tools"] if t["id"] == tool_id)
        assert row["retired"] is True
        assert graph.tool(tool_id)
    assert not any(tools.TOOLS[t].get("retired") for t in tools.TOOLS
                   if t not in ("region_enrichment", "region_expression"))
    page = (Path(tools.__file__).parents[1] / "static" / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert "!t.retired" in page


def test_steps_suggest_the_folded_steps_with_their_settings():
    listed = {t for t in tools.TOOLS if not tools.TOOLS[t].get("retired")}
    for tool_id, record in graph.load()["tools"].items():
        if tools.TOOLS[tool_id].get("retired"):
            continue
        for edge in record["next"] + record["alternatives"]:
            assert edge["tool"] in listed, (tool_id, edge["tool"])
    edge = next(e for e in graph.tool("regions")["next"] if e["tool"] == "composition")
    after = {"tool": "regions", "run": {"status": "done", "effective": {"label": "ROI"}}}
    assert graph._edge_params(edge, after) == {"split_by": "ROI"}  # noqa: SLF001
    # A QC-only ROIs run names no column: the plain step.
    assert graph._edge_params(edge, {"tool": "regions", "run": {"status": "done", "effective": {}}}) is None  # noqa: SLF001
    boundary = {e["tool"]: e.get("params") for e in graph.tool("boundary")["next"]}
    assert boundary["expression"] == {"source": "@label"} and boundary["composition"] == {"split_by": "@label"}
