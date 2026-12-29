"""Compare groups on a spatial result, in words a biologist reads (2026-12-24).

- A distance is compared against chance by default: a kind that is only more common sits closer to everything.
- A pair reads "Epithelial to Macrophage", never `Epithelial::Macrophage`, on the plot, the table and the download.
- The surest pair leads; the largest shift of a hundred pairs is the one resting on the fewest cells.
- The neighborhoods' shares are titled as neighborhoods, not cell types.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import adapter, figures, headlines, resultpairs, results, tools, views

IMAGES = [f"{arm}{i}" for arm in ("ctrl", "trt") for i in range(4)]


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Eight images, tumor on the left. The treated ones hold four times the T cells, placed just as randomly
    as in the controls, and macrophages pressed against the tumor instead of anywhere."""
    rng = np.random.default_rng(0)
    frames = []
    for img in IMAGES:
        trt, n_t = img.startswith("trt"), 160 if img.startswith("trt") else 40
        parts = [("Tumor", rng.uniform([0, 0], [300, 1000], (300, 2))),
                 ("Stroma", rng.uniform([300, 0], [1000, 1000], (500, 2))),
                 ("T cell", rng.uniform([0, 0], [1000, 1000], (n_t, 2))),
                 ("Macrophage", rng.uniform([0, 0], [330 if trt else 1000, 1000], (80, 2)))]
        frames.append(pd.DataFrame({"X_centroid": np.concatenate([xy[:, 0] for _n, xy in parts]),
                                    "Y_centroid": np.concatenate([xy[:, 1] for _n, xy in parts]),
                                    "ct": np.concatenate([[n] * len(xy) for n, xy in parts]), "imageid": img,
                                    "condition": img[:-1]}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "imageid", "condition"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("pairs") / "t.h5ad"
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"])).write_h5ad(path)
    adapter.execute(path, "sp.spatialDistance", {"phenotype": "ct", "imageId": "imageid", "nPerms": 10,
                                                 "label": "distance_s10"}, label="distance_s10")
    return path


@pytest.fixture
def world(tissue, monkeypatch):
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {i: {"condition": i[:-1]} for i in IMAGES})
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["condition"])
    uns = list(ad.read_h5ad(tissue, backed="r").uns)
    work = {"exists": True, "path": str(tissue), "images": IMAGES, "image_column": "imageid", "uns": uns,
            "columns": [{"name": "ct", "n": 4, "kind": "category", "categories": []},
                        {"name": "condition", "n": 2, "kind": "category", "categories": ["ctrl", "trt"]}]}
    document = {"cells": [{"id": "c_d", "tool": "distance", "run": {"status": "done", "effective": {
        "label": "distance_s10", "inputs": {"source": "ct"}}}}]}
    if "distance_s10_chance_samples" not in uns:
        pytest.skip("this SCIMAP Pro keeps no per-image distance against chance")
    return document, work


def _compare(world, tissue, **params):
    document, work = world
    eff = tools.effective("compare", {"by": "condition", "what": "result", "reference": "ctrl", **params}, work,
                          document, "c1")
    for call in [*eff.get("before", ()), eff]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return eff, results.summarize("compare", eff, tissue, work)


def _row(body, pair):
    keys = [c["key"] for c in body["table"]["columns"]]
    return next(dict(zip(keys, r)) for r in body["table"]["rows"] if r[0] == pair)


def test_against_chance_a_more_common_kind_is_no_longer_closer(world, tissue):
    eff, body = _compare(world, tissue, measured="distance")
    assert eff["kwargs"]["values"] == "distance_s10"
    plain = _row(body, "Tumor to T cell")
    assert plain["effect"] < 0 and plain["p"] < 0.05           # four times the T cells: nearer, of course
    assert "From distance_s10" in tools.chips("compare", eff, world[1])

    eff, body = _compare(world, tissue)                        # the default
    assert eff["kwargs"]["values"] == "distance_s10_chance" and eff["inputs"]["result"] == "distance_s10"
    assert eff["display"]["result"] == {"tool": "distance", "chance": True}
    assert "From distance_s10, against chance" in tools.chips("compare", eff, world[1])
    assert _row(body, "Tumor to T cell")["p"] > 0.05 and abs(_row(body, "Tumor to T cell")["effect"]) < 0.4
    # The macrophages really did move to the tumor.
    assert _row(body, "Macrophage to Tumor")["effect"] < 0 and _row(body, "Macrophage to Tumor")["p"] < 0.05


def test_a_pair_is_named_in_words_everywhere_and_the_surest_leads(world, tissue):
    eff, body = _compare(world, tissue)
    p = [dict(zip([c["key"] for c in body["table"]["columns"]], r))["p"] for r in body["table"]["rows"]]
    assert p == sorted(p)
    strong = body["headline"]["strong"]
    assert "::" not in json.dumps(body, default=str)
    # Nothing passes: that is the claim in bold, and the largest pair stands after it.
    assert strong == "No difference between the groups passes" and "shifted" not in body["headline"]["rest"]
    assert "x the distance, against chance in trt vs ctrl" in body["headline"]["rest"]
    from plexora.plugins.scimap.server import reading

    notes = " ".join(f.get("text") or "" for f in reading.in_result("compare", "forest", body))
    assert "None of 16 passes" in notes and "shifted" not in notes
    work = world[1]
    c = views.context("compare", eff, work)
    forest = views.spec("compare", views.find("compare", "forest", c), c, {})
    assert forest["title"] == "Difference in distance against chance" and forest["kwargs"]["sortBy"] == "pval"
    assert forest["pairs"]["axis"].startswith("← closer in trt") and forest["pairs"]["axis"].endswith("farther in trt →")
    # Red is closer in By group (three groups or more), as in the distance step's own views.
    by_group = next(v for v in views.CATALOGUE["compare"] if v.id == "groups")
    assert by_group.kw(c, {})["cmap"] == views.CHANCE_CMAP
    # A hundred pairs, and still the differences with their intervals first, never the volcano.
    c.features = [str(i) for i in range(200)]
    assert [p["view"] for p in views.default_panels("compare", c)] == ["forest"]
    c = views.context("compare", eff, work)
    # The Pair picker offers the words, and hands SCIMAP Pro its own name.
    assert c.features[0] == body["table"]["rows"][0][0]
    picked = views.spec("compare", views.find("compare", "samples", c), c, {"feature": "Tumor to T cell"})
    assert picked["kwargs"]["feature"] == "Tumor::T cell" and picked["title"] == "Tumor to T cell in each sample"
    for view, opts in (("forest", {}), ("volcano", {}), ("samples", {"feature": "Tumor to T cell"})):
        drawn = figures.draw("compare", eff, tissue, work, view, opts)
        # The call shown beside the plot keeps SCIMAP Pro's own names; everything drawn is in words.
        said = json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str)
        assert "Tumor to T cell" in said or view == "volcano", view
        assert "::" not in said, view
    blob, _name = figures.export("compare", eff, tissue, work, "forest", "svg", view="forest")
    text = blob.decode("utf-8", "ignore")
    assert "::" not in text.split("</metadata>")[-1]


def test_words_and_units():
    chance, plain, near = {"tool": "distance", "chance": True}, {"tool": "distance"}, {"tool": "interaction"}
    assert resultpairs.name("A::B", plain) == "A to B" and resultpairs.name("A::B", near) == "A next to B"
    assert resultpairs.name("A::B", {}) == "A – B" and resultpairs.name("CD3", near) == "CD3"
    assert resultpairs.effect(-1.0, chance) == "0.5x the distance, against chance"
    assert resultpairs.effect(1.0, near) == "neighbors 2x as often"
    assert resultpairs.effect(-43.5, plain, "px", 0.325) == "14.1 µm shorter"
    assert resultpairs.effect(-43.5, plain, "px") == "43.5 px shorter"
    assert resultpairs.effect(12.0, plain, "µm", 0.325) == "12 µm longer"
    assert resultpairs.axis(plain, None, "µm") == "Difference in distance, µm (95% CI)"
    assert headlines.one_of("neighborhoods_r92_n8") == "neighborhood" and headlines.one_of("celltypes") == "cell type"
    assert headlines.one_of("leiden_r0p6") == "cluster" and headlines.one_of("my_labels") == "cell type"


def test_the_distance_setting_shows_only_where_both_are_held():
    field = next(f for f in tools.TOOLS["compare"]["fields"] if f["name"] == "measured")
    fields = tools.TOOLS["compare"]["fields"]
    both, old = {"uns": ["d", "d_samples", "d_chance_samples"]}, {"uns": ["d", "d_samples"]}
    assert tools._shows(field, {"what": "result", "result": "d"}, fields, both)
    assert not tools._shows(field, {"what": "result", "result": "d"}, fields, old)
    assert not tools._shows(field, {"what": "composition"}, fields, both)
    assert resultpairs.describe({"cells": []}, old, "d")["chance"] is False
