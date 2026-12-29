"""Compare groups on the share of cells near another type (Spatial distance's Count within, 2026-12-28).

- The step keeps, per image and pair, the share of one type's cells with the other that near (SCIMAP Pro
  `sp.spatialDistance(within=)`), beside the same share above what shuffled labels give.
- It is offered as a result of its own, "distance: share within 20 px", and read above chance unless asked.
- More cells of the type measured to raise the raw share alone, not the share above chance.
"""
import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import (adapter, comparefigs, figures, headlines, install, notebooks, resultpairs, results,
                                           tools, views)

needs = pytest.mark.skipif(not install.has_param("sp.spatialDistance", "within"),
                           reason="the installed SCIMAP Pro has no sp.spatialDistance(within=)")
IMAGES = [f"{arm}{i}" for arm in ("ctrl", "trt") for i in range(6)]
PARAMS = {"source": "ct", "shuffles": 20, "reach": 20}


def _base_work(path=None, uns=()):
    return {"exists": True, "path": path and str(path), "images": IMAGES, "image_column": "imageid", "uns": list(uns),
            "columns": [{"name": "ct", "n": 3, "kind": "category", "categories": ["B", "M", "Other", "T"]},
                        {"name": "condition", "n": 2, "kind": "category", "categories": ["ctrl", "trt"]},
                        {"name": "os_months", "n": 12, "kind": "number"},
                        {"name": "dead", "n": 2, "kind": "number"}]}


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Twelve images. The treated hold about four times the B cells, placed as randomly; half their T cells have an M
    cell on them, which the controls' M cells never do more than by chance."""
    if not install.has_param("sp.spatialDistance", "within"):
        pytest.skip("the installed SCIMAP Pro has no sp.spatialDistance(within=)")
    rng, frames = np.random.default_rng(2), []
    for img in IMAGES:
        trt = img.startswith("trt")
        t = rng.uniform(0, 1000, (80, 2))
        m = rng.uniform(0, 1000, (40, 2))
        if trt:
            m = t[:40] + rng.normal(0, 4, (40, 2))
        nb = int(rng.integers(30, 50)) * (4 if trt else 1)
        parts = [("T", t), ("M", m), ("B", rng.uniform(0, 1000, (nb, 2))), ("Other", rng.uniform(0, 1000, (400, 2)))]
        frames.append(pd.DataFrame({"X_centroid": np.concatenate([xy[:, 0] for _n, xy in parts]),
                                    "Y_centroid": np.concatenate([xy[:, 1] for _n, xy in parts]),
                                    "ct": np.concatenate([[n] * len(xy) for n, xy in parts]), "imageid": img,
                                    "condition": img[:-1]}))
    obs = pd.concat(frames, ignore_index=True)
    order = {img: i for i, img in enumerate(IMAGES)}
    obs["os_months"] = obs["imageid"].map(lambda i: 5.0 + 3 * order[i])
    obs["dead"] = obs["imageid"].map(lambda i: int(order[i] % 3 != 0))
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "imageid", "condition"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("near") / "t.h5ad"
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"])).write_h5ad(path)
    eff = tools.effective("distance", PARAMS, _base_work(path), {"cells": []}, "c_d")
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff["label"])
    return path, eff


@pytest.fixture
def world(tissue, monkeypatch):
    path, eff = tissue
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {
        i: {"condition": i[:-1], "os_months": 5.0 + 3 * n, "dead": int(n % 3 != 0)} for n, i in enumerate(IMAGES)})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["condition", "os_months", "dead"])
    work = _base_work(path, ad.read_h5ad(path, backed="r").uns)
    document = {"cells": [{"id": "c_d", "tool": "distance", "run": {"status": "done", "effective": eff}}]}
    return document, work, path, eff["label"]


def _compare(world, tool="compare", **params):
    document, work, path, label = world
    eff = tools.effective(tool, {"by": "condition", "what": "result", "reference": "ctrl",
                                 "result": f"{label}_within", **params}, work, document, "c1")
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff.get("label"))
    return eff, results.summarize(tool, eff, path, work)


def _row(body, pair):
    keys = [c["key"] for c in body["table"]["columns"]]
    return next(dict(zip(keys, r)) for r in body["table"]["rows"] if r[0] == pair)


@needs
def test_the_step_asks_for_the_share_and_says_its_distance(tissue):
    _path, eff = tissue
    assert eff["kwargs"]["within"] == 20 and "Within 20 px" in tools.chips("distance", eff, _base_work())
    off = tools.effective("distance", {**PARAMS, "reach": 0}, _base_work(), {"cells": []}, "c_d")
    assert "within" not in off["kwargs"]


def test_an_older_scimap_pro_is_never_asked(monkeypatch):
    real = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: name != "within" and real(key, name))
    eff = tools.effective("distance", PARAMS, _base_work(), {"cells": []}, "c_d")
    assert "within" not in eff["kwargs"]


def test_a_new_step_starts_with_it_and_an_older_one_is_left_as_it_was():
    assert notebooks._new_cell("distance")["params"]["reach"] == 20
    assert tools.defaults("distance")["reach"] == 0


@needs
def test_it_is_offered_beside_the_distance_and_never_first(world):
    document, work, _path, label = world
    found = tools.columns_for("result", tools.column_roles(document, work), work)
    assert {label, f"{label}_within"} <= set(found)
    assert tools._latest(found, document) == label
    assert resultpairs.part_said(document, f"{label}_within", work) == f"{label}: share within 20 px"
    assert resultpairs.part_said(document, f"{label}_within", {**work, "microns_per_unit": 0.325}) \
        == f"{label}: share within 6.5 µm"
    assert "T near B" in tools.value_names(document, work, f"{label}_within")


@needs
def test_above_chance_is_the_default_and_abundance_alone_does_not_pass(world):
    label = world[3]
    eff, body = _compare(world)
    assert eff["kwargs"]["values"] == f"{label}_within_chance"
    assert _row(body, "T near M")["p"] < 0.05
    assert body["headline"]["strong"].startswith(("T near M", "M near T")), body["headline"]
    assert "points" in body["headline"]["strong"] + body["headline"]["rest"]
    alone = _row(body, "T near B")
    assert alone["p"] > 0.05
    # As measured, more B cells alone make a difference.
    eff, raw = _compare(world, measured="distance", which=["T near B"], label="raw")
    assert eff["kwargs"]["values"] == f"{label}_within" and eff["kwargs"]["features"] == ["T::B"]
    assert _row(raw, "T near B")["p"] < 0.05


@needs
def test_naming_a_pair_above_chance_finds_it(world):
    eff, body = _compare(world, which=["T near M"], label="named")
    assert eff["kwargs"]["features"] == ["T::M"] and len(body["table"]["rows"]) == 1


@needs
def test_the_plots_read_as_shares(world):
    document, work, path, _label = world
    eff, _body = _compare(world, label="drawn")
    c = views.context("compare", eff, work)
    said = comparefigs.describe(c, "samples")
    assert said["share"] and said["value"] == "Share within 20 px, above chance" and said["zero"] == "chance"
    for view in views.offered("compare", c)[:3]:
        entry = figures.draw("compare", eff, str(path), work, view.id)
        assert "error" not in entry, (view.id, entry.get("error"))
    entry = figures.draw("compare", eff, str(path), work, "samples")
    assert "pair was measured" in (entry.get("note") or "") and "::" not in str(entry["figure"]["layout"])


@needs
def test_within_distance_leads_to_the_comparison_of_the_same_number(world):
    document, work, path, label = world
    deff = document["cells"][0]["run"]["effective"]
    pair = {"pair_from": "T", "pair_to": "M"}
    entry = figures.draw("distance", deff, str(path), work, "nearby", pair)
    assert entry["offer"]["params"] == {"what": "result", "result": f"{label}_within", "which": ["T near M"]}
    # The plot's shares are the ones compared.
    shares = results._samples_frame(str(path), f"{label}_within")["T::M"]
    keys = [col["key"] for col in entry["table"]["columns"]]
    for row in entry["table"]["rows"]:
        assert row[keys.index("percent")] == pytest.approx(100 * shares[row[0]])
    assert "offer" not in figures.draw("distance", deff, str(path), work, "nearby", {**pair, "reach": 25})
    assert "offer" not in figures.draw("distance", deff, str(path), work, "nearby", {"pair_from": "*", "pair_to": "M"})


@needs
@pytest.mark.parametrize("tool,params", [
    ("association", {"outcome": "condition", "responder": "trt", "replicate": "imageid"}),
    ("survival", {"time": "os_months", "event": "dead", "replicate": "imageid"})])
def test_an_outcome_reads_the_same_share(world, tool, params):
    if not install.supports("outcome_inputs"):
        pytest.skip("this SCIMAP Pro takes no results against an outcome")
    document, work, path, label = world
    eff = tools.effective(tool, {**params, "what": "result", "result": f"{label}_within"}, work, document, "c1")
    assert (eff["kwargs"].get("features") or eff["kwargs"].get("feature")) == f"{label}_within_chance"
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff.get("label"))
    body = results.summarize(tool, eff, path, work)
    assert any(r[0] == "T near M" for r in body["table"]["rows"])
    assert "::" not in str(body["headline"]) and " near " in headlines.text(body["headline"])


@needs
def test_a_mixed_model_reads_it_with_two_images_per_patient(world, monkeypatch):
    document, work, path, label = world
    rows = {i: {"condition": i[:-1], "patient": f"{i[:-1]}_p{int(i[-1]) // 2}"} for i in IMAGES}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["condition", "patient"])
    work = {**work, "columns": [*work["columns"], {"name": "patient", "n": 6, "kind": "category",
                                                   "categories": sorted({r["patient"] for r in rows.values()})}]}
    eff = tools.effective("mixed_model", {"by": "condition", "patient": "patient", "what": "result",
                                          "result": f"{label}_within"}, work, document, "c1")
    assert f"{label}_within_chance" in eff["kwargs"].values(), eff["kwargs"]


def test_the_lead_says_its_own_counts_when_the_groups_are_yes_and_no():
    from plexora.plugins.scimap.server import headlines

    rows = [{"feature": "B near T", "effect": -0.5, "effectType": "hodgesLehmann", "pval": 0.03, "pval_adj": 1.0,
             "effect_reference": "no", "n_no": 4, "n_yes": 4, "test": "mannwhitney", "ci_low": -0.8, "ci_high": -0.01},
            {"feature": "T near B", "effect": -0.1, "effectType": "hodgesLehmann", "pval": 0.5, "pval_adj": 1.0,
             "effect_reference": "no", "n_no": 7, "n_yes": 6, "test": "mannwhitney", "ci_low": -0.8, "ci_high": 0.4}]
    params = {"groupBy": "Recurred", "groups": ["no", "yes"], "nPerGroup": [7, 6], "replicateBy": "patient"}
    said = headlines.text(headlines.compare(rows, params, noun="pairs")["headline"])
    assert "4 vs 4 patients" in said and "6 vs 7" not in said
