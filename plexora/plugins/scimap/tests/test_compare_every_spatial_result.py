"""Every spatial step's result can be compared between groups of patients (user, 2026-12-26).

SCIMAP Pro writes one value per image for each of them (`uns[label_samples]`). Compare groups, Association, Survival
and Mixed model read them all, each in its own words: a share in points, a trend with distance, Moran's I.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import adapter, figures, install, resultpairs, results, tools, views

IMAGES = [f"{arm}{i}" for arm in ("ctrl", "trt") for i in range(5)]
#: One spatial step per tool: SCIMAP Pro's call, its arguments, the value that was planted higher in the treated
#: images as SCIMAP Pro names it (lower for the shared zone: one patch of T cells meets the tumor in fewer places), the
#: same on the page, and what the headline must say of it.
STEPS = {
    "hotspots": ("sp.spatialHotspots", {"feature": "ct", "values": ["T cell", "Stroma"], "radius": 60},
                 "T cell::hot", "T cell: hot", "points more in trt vs ctrl"),
    "boundary": ("sp.boundaryAnalysis", {"region": "zone", "phenotype": "ct", "radius": 60},
                 "left::right", "left, edge facing right", "points more in trt vs ctrl"),
    "proximity": ("sp.spatialProximityScore", {"proximity": ["T cell", "Tumor"], "phenotype": "ct", "radius": 60,
                                               "scoreBy": "imageid"},
                  "Proximity Volume", "All cells in the zone", "points less in trt vs ctrl"),
    "gradients": ("sp.spatialGradients", {"reference": "ct", "referenceValue": "Tumor", "features": ["m", "n"]},
                  "m", "m", "trend with distance"),
    "svg": ("sp.spatiallyVariableFeatures", {"radius": 60}, "m", "m", "Moran's I"),
}
if install.has_param("sp.spatialAggregate", "minPatch"):      # after SCIMAP Pro 0.1.47: the crowd at the tumor's edge
    STEPS["aggregates"] = ("sp.spatialAggregate", {"phenotype": "ct", "radius": 60, "purity": 50, "minPatch": 10},
                           "T cell", "T cell", "points more in trt vs ctrl")


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Ten images, tumor on the left. In the treated ones twice the T cells sit in one patch at the tumor's edge, marker
    `m` rises with distance from the tumor, and the two zones interleave; `n` is noise everywhere."""
    rng = np.random.default_rng(1)
    frames, values = [], []
    for img in IMAGES:
        trt = img.startswith("trt")
        tumor = rng.uniform([0, 0], [300, 1000], (300, 2))
        stroma = rng.uniform([300, 0], [1000, 1000], (500, 2))
        n_t = int(rng.integers(75, 95)) * (2 if trt else 1)
        t_cells = rng.uniform([280, 300], [400, 500], (n_t, 2)) if trt else rng.uniform([0, 0], [1000, 1000], (n_t, 2))
        xy = np.concatenate([tumor, stroma, t_cells])
        zone = np.where((xy[:, 0] // (125 if trt else 500)) % 2 == 0, "left", "right")
        frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "zone": zone, "imageid": img,
                                    "ct": ["Tumor"] * 300 + ["Stroma"] * 500 + ["T cell"] * n_t}))
        m = (xy[:, 0] / 400 if trt else 0) + rng.normal(0, 0.5, len(xy))
        values.append(np.column_stack([m, rng.normal(0, 1, len(xy))]))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["condition"] = obs["imageid"].str[:-1]
    for c in ("ct", "zone", "imageid", "condition"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("every") / "t.h5ad"
    ad.AnnData(np.concatenate(values).astype("float32"), obs=obs, var=pd.DataFrame(index=["m", "n"])).write_h5ad(path)
    for tool, (key, kwargs, *_rest) in STEPS.items():
        adapter.execute(path, key, {**kwargs, "imageId": "imageid", "label": f"{tool}_1"}, label=f"{tool}_1")
    return path


@pytest.fixture
def world(tissue, monkeypatch):
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {i: {"condition": i[:-1]} for i in IMAGES})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["condition"])
    work = {"exists": True, "path": str(tissue), "images": IMAGES, "image_column": "imageid", "markers": ["m", "n"],
            "uns": list(ad.read_h5ad(tissue, backed="r").uns),
            "columns": [{"name": "ct", "n": 3, "kind": "category", "categories": ["Stroma", "T cell", "Tumor"]},
                        {"name": "zone", "n": 2, "kind": "category", "categories": ["left", "right"]},
                        {"name": "condition", "n": 2, "kind": "category", "categories": ["ctrl", "trt"]}]}
    document = {"cells": [{"id": f"c_{tool}", "tool": tool, "run": {"status": "done", "effective": {
        "label": f"{tool}_1", "kwargs": kwargs, "inputs": {"source": "ct"}}}}
        for tool, (_key, kwargs, *_rest) in STEPS.items()]}
    return document, work


def _compare(world, tissue, tool, **params):
    document, work = world
    eff = tools.effective("compare", {"by": "condition", "what": "result", "reference": "ctrl", "result": f"{tool}_1",
                                      **params}, work, document, "c1")
    for call in [*eff.get("before", ()), eff]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return eff, results.summarize("compare", eff, tissue, work)


def test_every_spatial_step_is_offered(world):
    document, work = world
    roles = tools.column_roles(document, work) if hasattr(tools, "column_roles") else None
    if roles is not None:
        assert {f"{tool}_1" for tool in STEPS} <= set(tools.columns_for("result", roles, work))
    # markers: its numbers need real clusters, so test_markers_across.py compares them; composition and expression
    # between two regions: test_regions_compared.py
    assert set(STEPS) | {"aggregates", "distance", "interaction", "polarization", "markers", "composition",
                         "expression", "function"} == set(resultpairs.COMPARED)    # function: test_forgiving_calls.py


@pytest.mark.parametrize("tool", list(STEPS))
def test_the_planted_difference_is_found_and_said_in_words(world, tissue, tool):
    own, said, phrase = STEPS[tool][2:]
    eff, body = _compare(world, tissue, tool)
    assert eff["display"]["result"]["tool"] == tool
    keys = [c["key"] for c in body["table"]["columns"]]
    row = next(dict(zip(keys, r)) for r in body["table"]["rows"] if r[0] == said)
    assert (row["effect"] < 0) == (tool == "proximity") and row["p"] < 0.05, row
    strong = body["headline"]["strong"]
    assert phrase in strong or phrase in json.dumps(body, default=str), strong
    assert "::" not in json.dumps(body, default=str) and "shifted" not in strong and "pairs" not in body["headline"]["rest"]
    if resultpairs.is_share({"tool": tool}):
        assert " points" in body["headline"]["rest"].split("; then ")[-1], body["headline"]
    work = world[1]
    c = views.context("compare", eff, work)
    for view, opts in (("forest", {}), ("samples", {"feature": said})):
        drawn = figures.draw("compare", eff, tissue, work, view, opts)
        shown = json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str)
        assert said in shown and "::" not in shown and "Proximity Volume" not in shown, view
    picked = views.spec("compare", views.find("compare", "samples", c), c, {"feature": said})
    assert picked["kwargs"]["feature"] == own


@pytest.mark.parametrize("tool", list(STEPS))
def test_naming_the_values_asks_only_about_those(world, tissue, tool):
    document, work = world
    own, said = STEPS[tool][2:4]
    held = tools.pair_kinds(document, f"{tool}_1", {}, work)["which"]
    assert said in held and not any("::" in v for v in held)
    if not tools.install_has("tl.compareGroups", "features"):
        pytest.skip("this SCIMAP Pro tests every value")
    eff, body = _compare(world, tissue, tool, which=[said])
    assert eff["kwargs"]["features"] == [own] and len(body["table"]["rows"]) == 1
    with pytest.raises(ValueError, match="not in this spatial step"):
        tools.chosen_pairs({"which": ["Nobody"]}, f"{tool}_1", work, tool, document)


def test_the_words_of_each_value():
    hot, edge, trend = {"tool": "hotspots"}, {"tool": "boundary"}, {"tool": "gradients"}
    assert resultpairs.effect(0.153, hot) == "15 points more" and resultpairs.effect(-0.0042, edge) == "0.42 points less"
    assert resultpairs.interval(-0.021, 0.114, hot) == "-2.1 to +11 points"
    assert resultpairs.effect(-0.21, trend) == "trend with distance 0.21 lower"
    assert resultpairs.axis(trend, "trt").startswith("← falls more with distance in trt")
    assert resultpairs.noun(hot) == "shares" and resultpairs.noun({"tool": "svg"}, markers="genes") == "genes"
    assert resultpairs.noun({"tool": "distance"}) == "pairs" and not resultpairs.is_share(trend)
    # Geary's C runs the other way: a lower one is more patterned.
    geary = {"tool": "svg", "statistic": "geary"}
    assert resultpairs.ends(geary) == ("more patterned", "less patterned") and resultpairs.ends({"tool": "svg"}) == (
        "less patterned", "more patterned")


def test_cells_per_mm2_are_compared_without_a_step_of_their_own(world, tissue):
    """A share falls when another type grows; a density does not. Each image needs a pixel size."""
    document, work = world
    work["microns_per_unit"] = 0.5
    eff = tools.effective("compare", {"by": "condition", "what": "density", "reference": "ctrl", "source": "ct"}, work,
                          document, "c1")
    assert [c["key"] for c in eff["before"]] == ["tl.cellDensity"] and eff["inputs"]["source"] == "ct"
    for call in [*eff["before"], eff]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    body = results.summarize("compare", eff, tissue, work)
    everyone = set() if tools.install_has("tl.cellDensity", "includeTotal") else {"All cells"}  # not asked of an older SCIMAP Pro
    assert {r[0] for r in body["table"]["rows"]} == {"Stroma", "T cell", "Tumor"} | everyone
    said = json.dumps(body, default=str)
    assert "more per mm² in trt vs ctrl" in body["headline"]["strong"] and "cell types" in body["headline"]["rest"]
    assert "::" not in said and "ct per mm²" in tools.chips("compare", eff, work)
    c = views.context("compare", eff, work)
    assert views.spec("compare", views.find("compare", "forest", c), c, {})["title"] == "Difference in cells per mm²"
    assert "Cells per mm²" in json.dumps(figures.draw("compare", eff, tissue, work, "samples", {"feature": "T cell"}),
                                         default=str, ensure_ascii=False)


def test_a_density_without_a_pixel_size_is_refused(world):
    document, work = world
    with pytest.raises(ValueError, match="pixel size"):
        tools.effective("compare", {"by": "condition", "what": "density", "source": "ct"}, work, document, "c1")


def test_the_page_offers_values_only_for_a_result_without_pairs():
    script = "const field = (name, side) => ({ name, side, show_if_pairs: 'result', kind: 'categories' });\n" + """
const cell = { choice_defaults: { result: "hot" }, pair_kinds: { hot: { which: ["T: hot"] }, wide: { which: [] },
    near: ["T", "B"], polar: { marker: ["PD-1"], toward: [], in: [] } } };
const all = [field("pair_a"), field("polar_marker", "marker"), field("polar_in", "in"), field("which", "which")];
const seen = (result) => all.filter((f) => visible(f, { result }, all, cell)).map((f) => f.name);
process.stdout.write(JSON.stringify([seen("hot"), seen("wide"), seen("near"), seen("polar")]));"""
    from plexora.plugins.scimap.tests.test_interaction_at_scale import _function, _page

    assert _page(_function("visible", "scimapCells.js") + script) == [
        ["which"], [], ["pair_a"], ["polar_marker", "polar_in"]]
