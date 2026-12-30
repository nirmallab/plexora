"""Advanced, batch 1: Proximity score, Cell aggregates and Hotspots, the first steps of the folded category.

- Proximity score (`sp.spatialProximityScore`): two or more cell types of one label column, scored per image;
  a name that is not a label of the column is refused before the run (SCIMAP Pro drops it without a word).
  No p-value, said in the headline, with Cell-cell interaction named for a test.
- Cell aggregates (`sp.spatialAggregate`): a purity and a radius; its column has the `aggregates` role, so
  later steps offer it as labels to group by (never the default labels), as they do neighborhoods.
- Hotspots (`sp.spatialHotspots`, Getis-Ord): one cell type, every cell type, or one marker's logged values;
  hot and cold cells per image, the false discovery rate within each image.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import (adapter, figures, graph, headlines, install, reading, results, tools,
                                           views)

pytest.importorskip("scimappro")

OK = {"installed": True, "compatible": True}
TYPES = ["B", "T", "Tumor"]


def _all(made) -> str:
    """The headline and the notes under it: what a step says, wherever it says it."""
    return " ".join([headlines.text(made["headline"])] + [n["text"] for n in made.get("notes") or ()])


#: Whether the installed SCIMAP Pro compares a zone with chance (newer than 0.1.47): `test_proximity_chance.py`.
ZONE = install.has_param("sp.spatialProximityScore", "fixed")


def _work(path=None, **extra):
    return {"exists": True, "path": path, "images": ["img0", "img1", "img2"], "image_column": "imageid",
            "uns": [], "layers": ["X"], "raw": False, "markers": ["DNA1", "CD3", "KRT"], "data_mode": "imaging",
            "x_logged": False,
            "columns": [{"name": "ct", "kind": "category", "n": 3, "categories": TYPES},
                        {"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}],
            **extra}


@pytest.fixture
def world(monkeypatch):
    now = {"ct": "labels"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Three images: a tumor block on the left, T cells along its edge, B cells on the right."""
    import anndata as ad

    rng = np.random.default_rng(5)
    frames = []
    for img in ("img0", "img1", "img2"):
        n = 900
        x, y = rng.uniform(0, 500, n), rng.uniform(0, 500, n)
        ct = np.where(x < 200, "Tumor", np.where(x < 260, "T", "B"))
        flip = rng.random(n) < 0.1
        ct[flip] = rng.choice(TYPES, int(flip.sum()))
        frames.append(pd.DataFrame({"imageid": img, "ct": ct, "X_centroid": x, "Y_centroid": y}))
    obs = pd.concat(frames).reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ct"):
        obs[c] = obs[c].astype("category")
    krt = np.where(obs["ct"] == "Tumor", 5.0, 0.5) + rng.normal(0, 0.3, len(obs))
    X = np.column_stack([rng.lognormal(0, 0.2, len(obs)), rng.lognormal(0, 1, len(obs)), np.exp(krt)])
    path = tmp_path_factory.mktemp("advanced") / "tissue.h5ad"
    ad.AnnData(X=X.astype("float32"), obs=obs, var=pd.DataFrame(index=["DNA1", "CD3", "KRT"])).write_h5ad(path)
    return str(path)


def _run(path, eff):
    for step in eff.get("before") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    out = adapter.execute(path, eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff.get("after") or ():
        adapter.execute(path, step["key"], step["kwargs"], label=step.get("label"))
    eff["experimental_unit"] = adapter.evidence(path, eff["label"])["experimental_unit"]
    return out


def _work_after(path):
    """The working record as Prepare reads it after a run: every category column, its categories."""
    import anndata as ad

    obs = ad.read_h5ad(path, backed="r").obs
    columns = [{"name": str(c), "kind": "category", "n": int(obs[c].nunique()),
                "categories": [str(v) for v in obs[c].cat.categories]}
               for c in obs.columns if isinstance(obs[c].dtype, pd.CategoricalDtype) and c != "imageid"]
    columns += [{"name": str(c), "kind": "number"} for c in obs.columns if obs[c].dtype.kind == "f"]
    return _work(path, columns=columns, n_cells=int(len(obs)))


# -- the sidebar ----------------------------------------------------------------------------------------


def test_the_three_steps_open_the_advanced_category():
    cats = {c["id"]: c for c in tools.describe()}
    # Outline regions stands before Cell aggregates, with a SCIMAP Pro that has its function (outlinestep.py).
    assert [t["id"] for t in cats["advanced"]["tools"] if t["id"] != "outline"][:3] == ["proximity", "aggregates", "hotspots"]
    assert cats["advanced"].get("library")
    assert tools.TOOLS["proximity"]["call"] == "sp.spatialProximityScore"
    assert tools.TOOLS["aggregates"]["call"] == "sp.spatialAggregate"
    assert tools.TOOLS["hotspots"]["call"] == "sp.spatialHotspots"
    assert "than their numbers explain" in tools.TOOLS["proximity"]["summary"]
    # Hotspots' own `not_when` (SCIMAP Pro): clumps of one cell type are Cell aggregates.
    what = next(f for f in tools.TOOLS["hotspots"]["fields"] if f["name"] == "what")
    assert "Cell aggregates" in what["help"]


def test_availability_needs_labels_for_proximity_and_aggregates_but_not_for_hotspots(monkeypatch):
    from plexora.plugins.scimap.server import install, validate

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    roles = {}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles))
    for tool_id in ("proximity", "aggregates"):
        assert tools.availability(tool_id, {"cells": []}, _work(), OK) == {
            "enabled": False, "reason": "Requires cell labels", "link": "cluster"}, tool_id
    assert tools.availability("hotspots", {"cells": []}, _work(), OK)["enabled"]
    roles["ct"] = "labels"
    for tool_id in ("proximity", "aggregates"):
        assert tools.availability(tool_id, {"cells": []}, _work(), OK)["enabled"], tool_id


# -- Proximity score ----------------------------------------------------------------------------------------


def test_proximity_arguments_and_refusals(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("proximity", {"source": "ct", "types": ["T", "Tumor"], "radius": 25}, work, doc, "c1")
    k = eff["kwargs"]
    # Named by its settings: the cell types and the radius.
    assert eff["key"] == "sp.spatialProximityScore" and eff["label"] == "proximity_T_Tumor_r25"
    assert (k["proximity"], k["phenotype"], k["scoreBy"], k["imageId"]) == (["T", "Tumor"], "ct", "imageid", "imageid")
    assert (k["graphMethod"], k["radius"]) == ("radius", 25.0)
    chips = tools.chips("proximity", eff, work)
    assert chips[:2] == ["From ct", "T + Tumor"] and chips[-1] == ("Against chance" if ZONE else "No test")
    with pytest.raises(ValueError, match="Choose two or more cell types of ct"):
        tools.effective("proximity", {"source": "ct", "types": ["T"]}, work, doc, "c1")
    with pytest.raises(ValueError, match="Choose two or more"):
        tools.effective("proximity", {"source": "ct"}, work, doc, "c1")
    # A name SCIMAP Pro would drop without a word is refused, naming the column's labels.
    with pytest.raises(ValueError, match="Treg is not a cell type of ct; it has B, T, Tumor"):
        tools.effective("proximity", {"source": "ct", "types": ["T", "Treg"]}, work, doc, "c1")


def test_proximity_headline_says_there_is_no_p_value():
    rows = [{"image": "a", "volume": 0.1, "density": 0.5}, {"image": "b", "volume": 0.3, "density": 0.7},
            {"image": "c", "volume": 0.2, "density": 0.6}]
    said = _all(headlines.proximity(rows, ["T", "Tumor"], reach=", within 20 px"))
    assert said.startswith("A median 20.0% of cells sit where T and Tumor meet (10.0% to 30.0% by image)")
    assert "a median 60.0% of the T and Tumor cells are in that zone" in said
    assert headlines.NO_P in said and "Cell–cell interaction" in said
    one = headlines.proximity(rows[:1], ["T", "Tumor"])
    assert headlines.text(one["headline"]).startswith("10.0% of cells sit where T and Tumor meet")
    none = headlines.proximity([{"image": "a", "volume": 0.0, "density": 0.0}], ["T", "Tumor"])
    assert none["headline"]["strong"] == "No cell has T and Tumor all in its neighborhood"


# -- Cell aggregates ------------------------------------------------------------------------------------------


def test_aggregates_arguments_and_role(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("aggregates", {"source": "ct", "purity": 75, "radius": 40}, work, doc, "c1")
    k = eff["kwargs"]
    assert (k["phenotype"], k["purity"], k["radius"], k["graphMethod"]) == ("ct", 75, 40.0, "radius")
    assert eff["label"] == "aggregates_p75_r40" and "Purity 75%" in tools.chips("aggregates", eff, work)
    with pytest.raises(ValueError, match="Purity is a percentage"):
        tools.effective("aggregates", {"source": "ct", "purity": 0}, work, doc, "c1")
    # Grouped by later steps like neighborhoods: offered as labels, never the default labels.
    roles = {"ct": "labels", "spatialAggregate": "aggregates"}
    assert "spatialAggregate" in tools.columns_for("labels", roles)
    assert tools.default_choice("labels", tools.columns_for("labels", roles), roles, {"cells": []}) == "ct"
    assert "aggregates" in tools.COLUMN_PRODUCTS and "aggregates" in tools.LABEL_TOOLS
    assert "aggregates" in graph.ROLE_GROUPS["labels"]


def test_a_done_aggregates_step_gives_its_column_the_aggregates_role():
    work = _work(columns=_work()["columns"] + [
        {"name": "spatialAggregate", "kind": "category", "n": 2, "categories": ["Tumor", "non-significant"]},
        {"name": "spatialProximityScore", "kind": "category", "n": 2, "categories": ["T_Tumor", "other"]},
        {"name": "spatialHotspots_Tumor", "kind": "category", "n": 3, "categories": ["cold", "hot", "none"]}])
    doc = {"cells": [{"id": "a", "tool": "aggregates", "run": {"status": "done",
                                                                "effective": {"label": "spatialAggregate"}}},
                     {"id": "p", "tool": "proximity", "run": {"status": "done",
                                                               "effective": {"label": "spatialProximityScore"}}},
                     {"id": "h", "tool": "hotspots", "run": {"status": "done",
                                                              "effective": {"label": "spatialHotspots"}}}],
           "context": {}}
    roles = tools.column_roles(doc, work)
    assert roles["spatialAggregate"] == "aggregates"
    # The zone's cells and the hot / cold calls are for the tissue map, never offered as cell labels.
    assert roles["spatialProximityScore"] == "details" and roles["spatialHotspots_Tumor"] == "details"
    assert sorted(tools.columns_for("labels", roles, work)) == ["ct", "spatialAggregate"]


def test_aggregates_headline_names_the_purity_and_that_nothing_is_tested():
    made = headlines.aggregates({"a": {"Tumor": 30, "T": 10, "non-significant": 60},
                                 "b": {"Tumor": 10, "non-significant": 90}}, purity=60, reach=", within 30 px")
    said = _all(made)
    assert said.startswith("25.0% of cells are in a patch of one cell type: Tumor (20.0%) and T (5.0%)")
    assert "10.0% to 40.0% by image" in said and "No test" in said and "'non-significant'" in said
    assert "within 30 px is at least 60% one cell type" in said and "No test" not in headlines.text(made["headline"])


# -- Hotspots --------------------------------------------------------------------------------------------------


def test_hotspots_arguments_for_a_cell_type_every_type_and_a_marker(world):
    work, doc = _work(), {"cells": []}
    eff = tools.effective("hotspots", {"source": "ct", "celltype": "Tumor"}, work, doc, "c1")
    k = eff["kwargs"]
    assert (k["feature"], k["values"], k["method"], k["alpha"], k["graphMethod"]) == (
        "ct", ["Tumor"], "getisOrd", 0.05, "radius")
    assert eff["display"]["names"] == ["Tumor"] and eff["label"] == "hotspots_Tumor_r30"
    assert tools.chips("hotspots", eff, work)[:2] == ["Tumor of ct", "Getis-Ord"]
    every = tools.effective("hotspots", {"source": "ct"}, work, doc, "c1")
    assert "values" not in every["kwargs"] and every["display"]["names"] == TYPES
    marker = tools.effective("hotspots", {"what": "marker", "marker": "KRT", "alpha": 0.1}, work, doc, "c1")
    k = marker["kwargs"]
    assert (k["feature"], k["layer"], k["alpha"]) == ("KRT", "log", 0.1)
    assert [b["key"] for b in marker["before"]] == ["pp.transform"]  # logged first, never raw intensities
    assert marker["inputs"] == {"marker": "KRT"} and marker["display"] == {"what": "marker", "names": ["KRT"]}
    assert "overlap" not in k and not marker.get("after")  # one alone has nothing to meet
    # No marker chosen: asked for, never the panel's first by position (user, 2026-12-28).
    with pytest.raises(ValueError, match="Choose the markers to map, such as CD3"):
        tools.effective("hotspots", {"what": "marker"}, work, doc, "c1")
    with pytest.raises(ValueError, match="Treg is not a cell type of ct"):
        tools.effective("hotspots", {"source": "ct", "celltype": "Treg"}, work, doc, "c1")
    with pytest.raises(ValueError, match="false discovery rate"):
        tools.effective("hotspots", {"source": "ct", "alpha": 2}, work, doc, "c1")
    world.clear()
    with pytest.raises(ValueError, match="needs cell labels first: run Clustering or Cell types, or map a marker"):
        tools.effective("hotspots", {}, work, doc, "c1")
    assert tools.effective("hotspots", {"what": "marker", "marker": "CD3"}, work, doc, "c1")["kwargs"]["feature"] == "CD3"


# -- real runs ---------------------------------------------------------------------------------------------------


def test_proximity_runs_with_a_per_image_table_and_bars(world, tissue):
    eff = tools.effective("proximity", {"source": "ct", "types": ["T", "Tumor"], "radius": 30}, _work(tissue),
                          {"cells": []}, "c1")
    _run(tissue, eff)
    work = _work_after(tissue)
    body = results.summarize("proximity", eff, tissue, work)
    said = _all(body)
    assert said.startswith("A median ") and "of cells sit where T and Tumor meet" in said
    # Three images: described, not tested.
    assert ", within 30 px" in said and ("cannot reach p < 0.05" in said if ZONE else headlines.NO_P in said)
    assert [r[0] for r in body["table"]["rows"]] == ["img0", "img1", "img2"]
    assert body["unit"]["text"].startswith("3 images, each counted once in the test" if ZONE else "3 images, 2,700 cells – describes")
    c = views.context("proximity", eff, work)
    against = ["samples", "against", "byradius"] if ZONE else []
    assert [v.id for v in views.offered("proximity", c)] == [*against, "scores", "tissue", "table"]
    assert views.primary("proximity", c).id == (against or ["scores"])[0]
    drawn = figures.draw("proximity", eff, tissue, work, "scores")
    assert drawn.get("figure") and not drawn.get("error"), drawn.get("error")
    # The two shares open shown; the counts SCIMAP Pro draws on the same axis open hidden.
    shown = {t.get("name") for t in drawn["figure"]["data"] if t.get("visible") != "legendonly"}
    assert len(shown) == 2 and shown <= set(figures.PROXIMITY_SHARES)
    assert figures.draw("proximity", eff, tissue, work, "tissue")["scatter"]["color"] == \
        "proximity_T_Tumor_r30" + ("_zone" if ZONE else "")
    facts = reading.in_result("proximity", "scores", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)


def test_aggregates_run_writes_a_column_the_tissue_map_and_table_read(world, tissue):
    eff = tools.effective("aggregates", {"source": "ct", "purity": 60, "radius": 30}, _work(tissue),
                          {"cells": []}, "c1")
    _run(tissue, eff)
    work = _work_after(tissue)
    assert "Tumor" in next(c for c in work["columns"] if c["name"] == "aggregates_p60_r30")["categories"]
    body = results.summarize("aggregates", eff, tissue, work)
    said = _all(body)
    assert {r[0] for r in body["table"]["rows"]} == {"img0", "img1", "img2"}
    c = views.context("aggregates", eff, work)
    if install.has_param("sp.spatialAggregate", "fixed"):  # after 0.1.47: against chance (test_aggregates_chance.py)
        assert "Tumor is furthest above chance" in said and "With 3 images the test cannot reach p < 0.05" in said
        assert views.primary("aggregates", c).id == "samples"
    else:
        assert "of cells are in a patch of one cell type" in said and "within 30 px is at least 60% one cell type" in said
        assert body["unit"]["text"] == "3 images, 2,700 cells – describes these images."
        assert views.primary("aggregates", c).id == "tissue"
    assert figures.draw("aggregates", eff, tissue, work, "tissue")["scatter"]["color"] == "aggregates_p60_r30"
    facts = reading.in_result("aggregates", "tissue", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)


def test_hotspots_run_calls_hot_and_cold_cells_per_image(world, tissue):
    eff = tools.effective("hotspots", {"source": "ct", "celltype": "Tumor", "radius": 40}, _work(tissue),
                          {"cells": []}, "c1")
    _run(tissue, eff)
    work = _work_after(tissue)
    body = results.summarize("hotspots", eff, tissue, work)
    said = _all(body)
    assert said.startswith("Tumor: ") and " hot cells" in said and "within each image, within 40 px" in said
    assert "not independent" in said
    assert sum(r[2] for r in body["table"]["rows"]) > 0  # the tumor block is hot
    assert body["unit"]["text"].endswith("each counted separately – describes these images.")
    c = views.context("hotspots", eff, work)
    assert c.features == ["Tumor"] and views.primary("hotspots", c).id == "tissue"
    assert figures.draw("hotspots", eff, tissue, work, "tissue")["scatter"]["color"] == "hotspots_Tumor_r40_Tumor"
    # The heat surface: off by default; on, the page reads the per-cell score SCIMAP Pro wrote beside the call.
    assert "heat" not in figures.draw("hotspots", eff, tissue, work, "tissue")["scatter"]
    heat = figures.draw("hotspots", eff, tissue, work, "tissue", {"heat": True})["scatter"]["heat"]
    assert heat == {"column": "hotspots_Tumor_r40_Tumor_z"}
    assert heat["column"] in {c["name"] for c in work["columns"]}
    facts = reading.in_result("hotspots", "tissue", body, mode="imaging")
    assert facts and not reading.jargon_in(facts)
    marker = tools.effective("hotspots", {"what": "marker", "marker": "KRT", "label": "krtHot"}, _work(tissue),
                             {"cells": []}, "c2")
    _run(tissue, marker)
    body = results.summarize("hotspots", marker, tissue, _work_after(tissue))
    assert body["headline"]["strong"].startswith("KRT: ")
    assert body["table"]["columns"][0]["label"] == "Marker"


def test_proximity_inputs_hold_columns_only_so_the_run_can_start(world):
    """Audit 2026-12-06: the chosen types sat in `inputs` as a list, and the run failed before it started
    ("unhashable type: 'list'", from the stale-Regions check that reads inputs as column names)."""
    from plexora.plugins.scimap.server import lineage, notebooks

    eff = tools.effective("proximity", {"source": "ct", "types": ["T", "Tumor"]}, _work(), {"cells": []}, "c1")
    assert all(isinstance(v, str) for v in (eff.get("inputs") or {}).values())
    assert eff["kwargs"]["proximity"] == ["T", "Tumor"]
    assert notebooks._stale_regions({"cells": []}, _work(), eff, "c1") == []  # noqa: SLF001
    assert "ct" in lineage.reads({"run": {"effective": eff}})


def test_hotspots_map_opens_on_the_type_the_headline_names(world, tissue):
    """Audit 2026-12-06: with every type mapped, the map opened on the first in the list while the headline led
    with another; and hot was drawn blue, cold orange."""
    from plexora.plugins.scimap.server import palette

    eff = tools.effective("hotspots", {"source": "ct", "radius": 40, "label": "hotAll"}, _work(tissue),
                          {"cells": []}, "c3")
    _run(tissue, eff)
    work = _work_after(tissue)
    body = results.summarize("hotspots", eff, tissue, work)
    lead = body["headline"]["strong"].split(":")[0]
    assert lead == results.hotspots_top(tissue, "hotAll")
    c = views.context("hotspots", eff, work)
    assert c.features == TYPES and c.top == lead
    assert figures.draw("hotspots", eff, tissue, work, "tissue")["scatter"]["color"] == f"hotAll_{lead}"
    # A chosen type still wins.
    assert figures.draw("hotspots", eff, tissue, work, "tissue", {"feature": "B"})["scatter"]["color"] == "hotAll_B"
    shades = palette.colors(tissue, f"hotAll_{lead}")
    assert shades["hot"] == palette.SEMANTIC["hot"] and shades.get("cold", palette.SEMANTIC["cold"]) == \
        palette.SEMANTIC["cold"]


# -- registered everywhere --------------------------------------------------------------------------------------


def test_views_readings_guides_and_graph_hold_the_new_steps():
    graph.load.cache_clear()
    assert graph.validate() == []
    assert reading.check() == []
    for tool_id in ("proximity", "aggregates", "hotspots"):
        assert views.FAMILY[tool_id] == tool_id and views.DEFAULTS[tool_id]
        assert reading.load(tool_id).get("line", "").startswith("Could mean")
    from plexora.plugins.scimap.server import guide

    assert {"proximity", "aggregates", "hotspots"} <= set(guide.load().modules)
    assert guide.validate_all() == []
    from plexora.plugins.scimap.server import facets, units, validate

    for tool_id in ("proximity", "aggregates", "hotspots"):
        assert tool_id in units.SPATIAL and tool_id in validate.SPATIAL_TOOLS and tool_id in facets.SPATIAL
