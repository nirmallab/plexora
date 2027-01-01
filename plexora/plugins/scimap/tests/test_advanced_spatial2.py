"""Advanced, batch 2: Distance gradients and Boundaries.

- Distance gradients (`sp.spatialGradients`): each cell's distance to the nearest cell of a structure (one value
  of a label, ROI, neighborhood or aggregate column) in its own image, and a Spearman trend of each marker's logged
  values against it, per image. SCIMAP Pro reads markers or number columns only, so cell types are a view of the
  distances (SCIMAP Pro's violin), never a trend. The profile (`uns[label_profile]`) has no `pl` function and is
  drawn as lines from the stored table.
- Boundaries (`sp.boundaryAnalysis`, `pl.boundary`): the cells on the interface between regions (ROIs,
  neighborhoods or aggregates) and, with cell labels, what each interface holds. No test. Refused with a plain
  reason when the notebook has no regions. Its interface / interior column has the `regions` role.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (adapter, figures, graph, headlines, reading, results, tools,
                                           views)

pytest.importorskip("scimappro")

OK = {"installed": True, "compatible": True}
TYPES = ["B", "T", "Tumor"]
ZONES = ["Stroma", "Tumor zone"]


def _all(made) -> str:
    """The headline and the notes under it: what a step says, wherever it says it."""
    return " ".join([headlines.text(made["headline"])] + [n["text"] for n in made.get("notes") or ()])


def _work(path=None, **extra):
    return {"exists": True, "path": path, "images": ["img0", "img1", "img2"], "image_column": "imageid",
            "uns": [], "layers": ["X"], "raw": False, "markers": ["DNA1", "CD3", "KRT"], "data_mode": "imaging",
            "x_logged": False,
            "columns": [{"name": "ct", "kind": "category", "n": 3, "categories": TYPES},
                        {"name": "zone", "kind": "category", "n": 2, "categories": ZONES},
                        {"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}],
            **extra}


@pytest.fixture
def world(monkeypatch):
    now = {"ct": "labels", "zone": "regions"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Three images: a tumor block on the left with KRT high in it and CD3 falling away from it, T cells along its
    edge, B cells on the right; img2 has no tumor at all."""
    import anndata as ad

    rng = np.random.default_rng(7)
    frames = []
    for img in ("img0", "img1", "img2"):
        n = 900
        x, y = rng.uniform(0, 500, n), rng.uniform(0, 500, n)
        ct = np.where(x < 200, "Tumor", np.where(x < 260, "T", "B"))
        if img == "img2":
            ct[ct == "Tumor"] = "B"
        zone = np.where(x < 230, "Tumor zone", "Stroma")
        frames.append(pd.DataFrame({"imageid": img, "ct": ct, "zone": zone, "X_centroid": x, "Y_centroid": y}))
    obs = pd.concat(frames).reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ct", "zone"):
        obs[c] = obs[c].astype("category")
    cd3 = 4.0 - obs["X_centroid"].to_numpy() / 125 + rng.normal(0, 0.3, len(obs))
    krt = np.where(obs["ct"] == "Tumor", 5.0, 0.5) + rng.normal(0, 0.3, len(obs))
    X = np.column_stack([rng.lognormal(0, 0.2, len(obs)), np.exp(cd3), np.exp(krt)])
    path = tmp_path_factory.mktemp("advanced2") / "tissue.h5ad"
    ad.AnnData(X=X.astype("float32"), obs=obs, var=pd.DataFrame(index=["DNA1", "CD3", "KRT"])).write_h5ad(path)
    return str(path)


def _run(path, eff):
    for step in eff.get("before") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    out = adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    eff["experimental_unit"] = adapter.evidence(path, eff["label"])["experimental_unit"]
    return out


def _work_after(path):
    """The working record as Prepare reads it after a run: every category column, its categories."""
    import anndata as ad

    adata = ad.read_h5ad(path, backed="r")
    obs = adata.obs
    columns = [{"name": str(c), "kind": "category", "n": int(obs[c].nunique()),
                "categories": [str(v) for v in obs[c].cat.categories]}
               for c in obs.columns if isinstance(obs[c].dtype, pd.CategoricalDtype) and c != "imageid"]
    columns += [{"name": str(c), "kind": "number"} for c in obs.columns if obs[c].dtype.kind == "f"]
    return _work(path, columns=columns, n_cells=int(len(obs)), layers=["X", *adata.layers.keys()])


# -- the sidebar ----------------------------------------------------------------------------------------


def test_the_two_steps_follow_batch_one_in_advanced():
    cats = {c["id"]: c for c in tools.describe()}
    # Batch 3 (Mixed model, Fold change) follows.
    # Outline regions stands before Cell aggregates, with a SCIMAP Pro that has its function (outlinestep.py).
    assert [t["id"] for t in cats["advanced"]["tools"] if t["id"] != "outline"][:5] == [
        "proximity", "aggregates", "hotspots", "gradients", "boundary"]
    assert tools.TOOLS["gradients"]["call"] == "sp.spatialGradients"
    assert tools.TOOLS["boundary"]["call"] == "sp.boundaryAnalysis"
    assert tools.TOOLS["boundary"]["summary"].endswith("which cell types stand there.")
    more = {f["name"] for f in tools.TOOLS["gradients"]["fields"] if f.get("group") == "advanced"}
    assert more == {"bins", "min_distance", "max_distance", "min_cells", "label"}
    assert {f["name"] for f in tools.TOOLS["boundary"]["fields"] if f.get("group") == "advanced"} == {
        "radius", "min_foreign", "label"}


def test_availability_gradients_needs_a_label_column_and_boundaries_needs_regions(monkeypatch):
    from plexora.plugins.scimap.server import install, validate

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    roles = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles))
    assert tools.availability("gradients", {"cells": []}, _work(), OK) == {
        "enabled": False, "reason": "Requires cell labels", "link": "cluster"}
    assert tools.availability("boundary", {"cells": []}, _work(), OK) == {
        "enabled": False, "reason": "Requires ROIs or neighborhoods", "link": "neighborhoods"}
    roles["ct"] = "labels"
    assert tools.availability("gradients", {"cells": []}, _work(), OK)["enabled"]
    # Cell labels are not regions: an interface needs a partition of the tissue.
    assert not tools.availability("boundary", {"cells": []}, _work(), OK)["enabled"]
    for role in ("regions", "neighborhoods", "aggregates"):
        roles.clear()
        roles["area"] = role
        assert tools.availability("boundary", {"cells": []}, _work(), OK)["enabled"], role
        # ROIs alone also measure a gradient from a region.
        assert tools.availability("gradients", {"cells": []}, _work(), OK)["enabled"], role


# -- Distance gradients --------------------------------------------------------------------------------------


def test_gradients_arguments_and_refusals(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("gradients", {"source": "ct", "reference": "Tumor", "max_distance": 200, "bins": 8},
                          work, doc, "c1")
    k = eff["kwargs"]
    assert eff["key"] == "sp.spatialGradients" and eff["label"] == "gradients_Tumor_b8_md200"
    assert (k["reference"], k["referenceValue"], k["nBins"], k["maxDistance"], k["minCells"]) == (
        "ct", "Tumor", 8, 200.0, 30)
    # Every marker but the nuclear stain, logged first (never raw intensities).
    assert k["features"] == ["CD3", "KRT"] and k["layer"] == "log"
    assert [b["key"] for b in eff["before"]] == ["pp.transform"]
    assert eff["display"] == {"names": ["CD3", "KRT"], "reference": "Tumor", "types": "ct"}
    assert eff["inputs"] == {"source": "ct", "reference": "Tumor", "labels": "ct", "replicate": "imageid"}
    chips = tools.chips("gradients", eff, work)
    assert chips[:3] == ["From Tumor of ct", "2 markers", "8 bins"] and "Within 200 px" in chips
    # No farthest distance: SCIMAP Pro's own None, every cell.
    assert "maxDistance" not in tools.effective("gradients", {"source": "ct", "reference": "Tumor"}, work, doc,
                                                "c1")["kwargs"]
    # From an ROI: the cell types for the By cell type view are the cell labels, not the ROIs.
    roi = tools.effective("gradients", {"source": "zone", "reference": "Tumor zone", "markers": ["CD3"]}, work,
                          doc, "c1")
    assert roi["kwargs"]["features"] == ["CD3"] and roi["display"]["types"] == "ct"
    with pytest.raises(ValueError, match="Choose the value of ct that is the structure, such as B"):
        tools.effective("gradients", {"source": "ct"}, work, doc, "c1")
    with pytest.raises(ValueError, match="Stroma is not a value of ct"):
        tools.effective("gradients", {"source": "ct", "reference": "Stroma"}, work, doc, "c1")
    with pytest.raises(ValueError, match="Distance bins is a whole number from 3 to 50"):
        tools.effective("gradients", {"source": "ct", "reference": "Tumor", "bins": 1}, work, doc, "c1")
    with pytest.raises(ValueError, match="farthest distance must be above 0"):
        tools.effective("gradients", {"source": "ct", "reference": "Tumor", "max_distance": -5}, work, doc, "c1")
    world.clear()
    with pytest.raises(ValueError, match="needs a column holding the structure first"):
        tools.effective("gradients", {}, work, doc, "c1")


def test_gradients_on_counts_reads_every_gene_where_it_can(world, monkeypatch):
    from plexora.plugins.scimap.server import install

    work = _work(data_mode="st-cell", layers=["X", "log"], markers=["EPCAM", "CD3E"])
    asked = {"source": "ct", "reference": "Tumor"}
    assert tools.effective("gradients", asked, work, {"cells": []}, "c1")["kwargs"]["features"] == ["EPCAM", "CD3E"]
    # A SCIMAP Pro that holds every gene at once is not given more than the computer can hold.
    monkeypatch.setattr(install, "gradients_in_batches", lambda: False)
    with pytest.raises(ValueError, match="Choose the genes to measure"):
        tools.effective("gradients", asked, {**work, "n_cells": 200_000_000}, {"cells": []}, "c1")
    eff = tools.effective("gradients", {"source": "ct", "reference": "Tumor", "markers": ["EPCAM"]}, work,
                          {"cells": []}, "c1")
    assert eff["kwargs"]["features"] == ["EPCAM"] and eff["kwargs"]["layer"] == "log"


def test_gradients_headline_names_the_marker_that_moves_and_what_a_trend_cannot_see():
    rows = [{"feature": "CD3", "image": "a", "rho": -0.6, "p": 1e-9, "cells": 500},
            {"feature": "CD3", "image": "b", "rho": -0.4, "p": 1e-5, "cells": 500},
            {"feature": "KRT", "image": "a", "rho": 0.1, "p": 0.01, "cells": 500},
            {"feature": "KRT", "image": "b", "rho": 0.02, "p": 0.6, "cells": 500},
            {"feature": "CD8", "image": "a", "rho": 0.01, "p": 0.9, "cells": 500}]
    made = headlines.gradients(rows, "Tumor", far=", cells within 200 µm", left_out=["c"], min_cells=10)
    said = _all(made)
    # Two images: the size of the trend, and no p over their cells (2027-01-01: such a line was false 22-74% of the time).
    assert said.startswith("Largest trend with distance from Tumor: CD3 (Spearman ρ -0.50, the median of 2 images; "
                           "higher near it).")
    assert "Spearman trend in each image on its own, cells within 200 µm." in said and "false discovery" not in said
    assert "Then KRT (+0.06)" in said and "Left out: c (too few Tumor cells, or fewer than 10 others)." in said
    assert "peaks partway out scores near zero" in said
    assert "No test: cells of one image are not independent, and a test across images needs 3." in said
    assert made["contract"]["lead"] == "CD3" and made["contract"]["names"][0] == "CD3"
    assert made["contract"]["p_read"] is False


# -- Boundaries -----------------------------------------------------------------------------------------------


def test_boundary_arguments_and_refusals(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("boundary", {"source": "zone", "radius": 25, "min_foreign": 30}, work, doc, "c1")
    k = eff["kwargs"]
    assert eff["key"] == "sp.boundaryAnalysis" and eff["label"] == "boundary_r25_mf30"
    assert (k["region"], k["phenotype"], k["graphMethod"], k["radius"], k["minForeign"]) == (
        "zone", "ct", "radius", 25.0, 0.3)
    assert eff["inputs"] == {"source": "zone", "labels": "ct"}
    assert tools.chips("boundary", eff, work) == ["Regions zone", "Cell types ct", "Radius 25 px", "Foreign 30%",
                                                  "Per image", "No test"]
    # Never cell labels as the regions by default: ROIs first.
    assert tools.effective("boundary", {}, work, doc, "c1")["kwargs"]["region"] == "zone"
    with pytest.raises(ValueError, match="Foreign neighbors is a percentage"):
        tools.effective("boundary", {"source": "zone", "min_foreign": 100}, work, doc, "c1")
    one = _work(columns=[{"name": "ct", "kind": "category", "n": 3, "categories": TYPES},
                         {"name": "zone", "kind": "category", "n": 1, "categories": ["Tumor zone"]}])
    with pytest.raises(ValueError, match="zone holds one region; an interface needs two"):
        tools.effective("boundary", {"source": "zone"}, one, doc, "c1")
    world.pop("zone")
    with pytest.raises(ValueError, match=r"draw ROIs \(ROIs in the top bar\) or run Neighborhood detection"):
        tools.effective("boundary", {}, work, doc, "c1")
    # No cell labels: interfaces only, no make-up.
    world.update({"ct": "regions"})
    assert "phenotype" not in tools.effective("boundary", {"source": "ct"}, work, doc, "c1")["kwargs"]


def test_a_done_boundary_step_offers_its_interface_column_as_regions_never_by_default():
    work = _work(columns=_work()["columns"] + [
        {"name": "boundaryAnalysis", "kind": "category", "n": 2, "categories": ["interface", "interior"]},
        {"name": "boundaryAnalysis_faces", "kind": "category", "n": 3, "categories": ZONES + ["none"]}])
    doc = {"cells": [{"id": "r", "tool": "regions", "run": {"status": "done", "effective": {"label": "zone"},
                                                           "outputs": ["obs:zone"]}},
                     {"id": "b", "tool": "boundary", "run": {"status": "done",
                                                              "effective": {"label": "boundaryAnalysis"}}}],
           "context": {}}
    roles = tools.column_roles(doc, work)
    assert roles["boundaryAnalysis"] == "regions" and roles["boundaryAnalysis_faces"] == "details"
    areas = tools.columns_for("areas", roles, work)
    assert set(areas) == {"zone", "boundaryAnalysis"} and "ct" not in areas
    # The latest made, but never another Boundaries step's interface column.
    assert tools.default_choice("areas", areas, roles, doc) == "zone"
    assert "boundaryAnalysis" in tools.columns_for("regions", roles, work)  # Expression between ROIs reads it
    assert tools.own_outputs(doc["cells"][1]) == {"boundaryAnalysis"}
    assert "areas" in graph.ROLE_GROUPS and graph.ROLE_GROUPS["areas"] == {"regions", "neighborhoods", "aggregates"}


def test_boundary_headline_names_the_largest_interface_and_that_nothing_is_tested():
    records = [{"image": "a", "region": "T", "faces": "Tumor", "cells": 30, "share": 0.2},
               {"image": "b", "region": "T", "faces": "Tumor", "cells": 20, "share": 0.4},
               {"image": "a", "region": "Tumor", "faces": "T", "cells": 25, "share": 0.05}]
    made = headlines.boundary(records, {"a": (60, 600), "b": (20, 400)},
                              composition=[{"region": "T", "faces": "Tumor", "phenotype": "CD8", "share": 0.7},
                                           {"region": "T", "faces": "Tumor", "phenotype": "CD4", "share": 0.3}],
                              regions="zone", reach=", within 30 px", foreign=0.25)
    said = _all(made)
    assert said.startswith("8.0% of cells sit on an interface between zone regions; the largest: T facing Tumor, "
                           "50 cells, mostly CD8 (70.0%).")
    assert "From 5.0% to 10.0% of cells by image." in said and "a median 30.0% of the cells of T" in said
    assert "at least 25% of its neighbors within 30 px in another region" in said
    assert "No test" in said and made["contract"]["p_read"] is False
    empty = headlines.boundary([], {"a": (0, 100)}, regions="zone")
    assert empty["headline"]["strong"] == "No cell sits on an interface between zone regions"


# -- real runs ---------------------------------------------------------------------------------------------------


def test_gradients_runs_with_trends_a_profile_drawn_from_the_stored_table_and_a_violin(world, tissue):
    eff = tools.effective("gradients", {"source": "ct", "reference": "Tumor", "bins": 6}, _work(tissue),
                          {"cells": []}, "c1")
    _run(tissue, eff)
    work = _work_after(tissue)
    body = results.summarize("gradients", eff, tissue, work)
    said = headlines.text(body["headline"])
    # CD3 falls away from the tumor in both images that have one; img2 has none and is left out.
    assert said.startswith("Largest trend with distance from Tumor: CD3 (Spearman ρ"), said
    assert "No test: cells of one image are not independent" in said and "p" not in {c["key"] for c in body["table"]["columns"]}
    assert "Left out: img2 (too few Tumor cells, or fewer than 30 others)." in said
    assert body["left_out"] == ["img2"] and body["images"] == ["img0", "img1"]
    assert body["names"][0] == "CD3" and {r[-3] for r in body["table"]["rows"]} == {"img0", "img1"}
    assert body["unit"]["text"].endswith("each counted separately – describes these images.")
    c = views.context("gradients", eff, work)
    assert c.top == "CD3" and c.reference == "Tumor" and c.group == "ct"
    assert [v.id for v in views.offered("gradients", c)] == [
        "trends", "profile", "samples", *(["mix"] if c.stepped else []), "images", "bytype", "table", "tissue"]
    assert views.primary("gradients", c).id == "trends"
    drawn = figures.draw("gradients", eff, tissue, work, "profile")
    assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    traces = {t["name"]: t for t in drawn["figure"]["data"]}
    middle = traces["Median image"]["y"]
    assert middle[0] > middle[-1]  # CD3 is higher near the tumor
    assert drawn["title"].startswith("CD3") and drawn["title"].endswith("against distance to the nearest Tumor")
    assert "_profile" in drawn["call"]
    one = figures.draw("gradients", eff, tissue, work, "profile", {"feature": "KRT", "within": "All cells"})
    assert one["title"].startswith("KRT")
    png, name = figures.export("gradients", eff, tissue, work, "profile", "png", view="profile")
    assert png[:4] == b"\x89PNG" and name == "gradients_Tumor_b6_profile.png"
    violin = figures.draw("gradients", eff, tissue, work, "bytype")
    assert violin.get("figure") and not violin.get("error"), violin.get("error")
    facts = reading.in_result("gradients", "profile", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)
    assert any("img2" in f["text"] for f in facts)


def test_boundary_runs_with_interfaces_a_matrix_the_make_up_and_the_tissue(world, tissue):
    eff = tools.effective("boundary", {"source": "zone", "radius": 30}, _work(tissue), {"cells": []}, "c1")
    _run(tissue, eff)
    work = _work_after(tissue)
    assert next(c for c in work["columns"] if c["name"] == "boundary")["categories"] == [
        "interface", "interior"]
    body = results.summarize("boundary", eff, tissue, work)
    said = _all(body)
    assert "of cells sit on an interface between zone regions" in said
    assert "at least 25% of its neighbors within 30 px" in said
    assert "the largest: " in said and ", mostly " in said and "No test" in said
    assert {r[0] for r in body["table"]["rows"]} == {"img0", "img1", "img2"}
    assert {(r[1], r[2]) for r in body["table"]["rows"]} == {("Stroma", "Tumor zone"), ("Tumor zone", "Stroma")}
    assert body["unit"]["text"] == "3 images, 2,700 cells – describes these images."
    c = views.context("boundary", eff, work)
    assert [v.id for v in views.offered("boundary", c)] == ["meets", "makeup", "tissue", "table"]
    assert views.primary("boundary", c).id == "meets"
    meets = figures.draw("boundary", eff, tissue, work, "meets")
    assert meets.get("figure") and not meets.get("error"), meets.get("error")
    assert "where the two meet" in meets["note"]
    makeup = figures.draw("boundary", eff, tissue, work, "makeup")
    assert makeup.get("figure") and not makeup.get("error"), makeup.get("error")
    assert figures.draw("boundary", eff, tissue, work, "tissue")["scatter"]["color"] == "boundary"
    facts = reading.in_result("boundary", "meets", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)


# -- registered everywhere --------------------------------------------------------------------------------------


def test_views_readings_guides_and_graph_hold_the_new_steps():
    graph.load.cache_clear()
    assert graph.validate() == []
    assert reading.check() == []
    for tool_id in ("gradients", "boundary"):
        assert views.FAMILY[tool_id] == tool_id and views.DEFAULTS[tool_id]
        assert reading.load(tool_id).get("line", "").startswith("Could mean")
    from plexora.plugins.scimap.server import guide

    assert {"gradients", "boundary"} <= set(guide.load().modules)
    assert guide.validate_all() == []
    from plexora.plugins.scimap.server import facets, modes, units, validate, workflow

    for tool_id in ("gradients", "boundary"):
        assert tool_id in units.SPATIAL and tool_id in validate.SPATIAL_TOOLS and tool_id in facets.SPATIAL
        assert tool_id in workflow.FINAL_ORDER and tool_id in modes.ANALYSIS
    assert "gradients" in facets.EXPRESSION
    assert graph.load()["tools"]["boundary"]["gives"][0] == {"slot": "obs:{label}", "role": "regions"}
