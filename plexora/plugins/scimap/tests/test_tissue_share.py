"""In how much of the tissue (2026-12-28): `server/tissueshare.py`.

- Cell-cell interaction's Areas: the share of the tissue where two types meet more than by chance, always beside how
  much could be tested, tested across patients, on a map, and in Compare groups.
- Boundaries' Stretches: the same along one region's edge.
- Hotspots, Proximity score, Cell aggregates: the share of the tissue their places cover, beside the share of cells.
- Cell polarization: the share of cells pointing toward, less away, in Compare groups.
- A SCIMAP Pro without these runs every step as before.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import (adapter, advanced, figures, install, notebooks, reading, resultpairs, results,
                                           tissueshare, tools, views)

HAS = install.has_param("sp.spatialCooccurrence", "areaSize") and install.has_param("tl.cellDensity", "tissueShare")
needs = pytest.mark.skipif(not HAS, reason="the installed SCIMAP Pro finds no places in the tissue")
IMAGES = [f"{arm}{i}" for arm in ("ctrl", "trt") for i in range(6)]
SIDE = 2000


def _image(rng, name, meet):
    """T and M placed at random, and in a strip `meet` of the image wide each M on a T; a Tumor disk with T cells packed
    along a third of its edge in the treated."""
    n = 8000
    xy = rng.uniform(0, SIDE, (n, 2))
    ct = rng.choice(["T", "M", "Other"], n, p=[0.15, 0.15, 0.7]).astype(object)
    strip = xy[:, 0] < meet * SIDE
    t, m = np.flatnonzero(strip & (ct == "T")), np.flatnonzero(strip & (ct == "M"))
    k = min(len(t), len(m))
    xy[m[:k]] = xy[t[:k]] + rng.normal(0, 5, (k, 2))
    off = xy - [1400, 1000]
    away, angle = np.hypot(*off.T) - 350, np.arctan2(off[:, 1], off[:, 0])
    if meet > 0.1:
        ring = (away > 0) & (away < 30) & (np.abs(angle) < np.pi / 3)
        ct[ring] = "T"
        extra = np.linspace(-np.pi / 3, np.pi / 3, 60)
        xy = np.vstack([xy, np.c_[1400 + 362 * np.cos(extra), 1000 + 362 * np.sin(extra)]])
        ct, away = np.r_[ct, ["T"] * 60], np.r_[away, np.full(60, 12.0)]
    ct[away < 0] = "Tumor cell"
    if meet > 0.1:  # one crowded place, hot for both
        xy = np.vstack([xy, rng.normal([400, 1600], 40, (300, 2))])
        ct, away = np.r_[ct, ["T", "M"] * 150], np.r_[away, np.full(300, 900.0)]
    return pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "ct": ct,
                         "zone": np.where(away < 0, "Tumor", "Stroma"), "imageid": name, "condition": name[:-1]})


def _work(path, **more):
    data = ad.read_h5ad(path, backed="r")
    columns = [{"name": c, "n": data.obs[c].nunique(), "kind": "category", "categories": sorted(map(str, data.obs[c].unique()))}
               for c in data.obs if str(data.obs[c].dtype) == "category"]
    return {"exists": True, "path": str(path), "images": IMAGES, "image_column": "imageid", "markers": ["m"],
            "uns": list(data.uns), "columns": columns, "microns_per_unit": 0.5, **more}


def _run(path, tool, params, document=None):
    eff = tools.effective(tool, params, _work(path), document or {"cells": []}, "c1")
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff["label"])
    for call in eff.get("after") or ():
        adapter.execute(path, call["key"], dict(call["kwargs"]), label=call["label"])
    cell = {"id": "c1", "tool": tool, "run": {"status": "done", "effective": eff}}
    return eff, {"cells": [cell]}, _work(path)


STEPS = {"interaction": {"source": "ct", "radius": 20, "permutations": 50, "area": 200, "fixed": ["Tumor cell"], "label": "meet"},
         "boundary": {"source": "zone", "focus": "Tumor", "labels": "ct", "radius": 30, "stretch": 200, "label": "edge"},
         "aggregates": {"source": "ct", "radius": 60, "purity": 60, "label": "patch"},
         "hotspots": {"source": "ct", "what": "celltype", "celltype": ["T", "M"], "radius": 60, "label": "hot"},
         "proximity": {"source": "ct", "types": ["T", "M"], "radius": 30, "label": "zoned"}}


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Each step run once on twelve images: T and M meet in 30% of the treated tissue and in none of the controls'."""
    if not HAS:
        pytest.skip("the installed SCIMAP Pro finds no places in the tissue")
    patch = pytest.MonkeyPatch()
    patch.setattr(tools, "_sample_rows", lambda document: {i: {"condition": i[:-1]} for i in IMAGES})
    patch.setattr(tools, "sample_columns", lambda document: ["condition"])
    rng = np.random.default_rng(4)
    obs = pd.concat([_image(rng, i, 0.3 if i.startswith("trt") else 0.0) for i in IMAGES], ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "zone", "imageid", "condition"):
        obs[c] = obs[c].astype("category")
    made = {}
    for tool, params in STEPS.items():
        path = tmp_path_factory.mktemp(tool) / "t.h5ad"
        ad.AnnData(np.ones((len(obs), 1), "float32"), obs=obs.copy(), var=pd.DataFrame(index=["m"])).write_h5ad(path)
        made[tool] = (path, *_run(path, tool, params))
    yield made
    patch.undo()


def _body(tissue, tool):
    path, eff, _document, work = tissue[tool]
    return results.summarize(tool, eff, path, work)


def test_an_older_scimap_pro_is_asked_nothing_new(monkeypatch, tmp_path):
    path = tmp_path / "t.h5ad"
    obs = _image(np.random.default_rng(0), "ctrl0", 0).astype({"ct": "category", "zone": "category", "imageid": "category"})
    ad.AnnData(np.ones((len(obs), 1), "float32"), obs=obs.set_index(obs.index.astype(str)),
               var=pd.DataFrame(index=["m"])).write_h5ad(path)
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    monkeypatch.setattr(tools, "sample_columns", lambda document: [])
    real = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: name not in ("areaSize", "stretch", "tissueShare")
                        and real(key, name))
    for tool, params in STEPS.items():
        eff = tools.effective(tool, params, _work(path), {"cells": []}, "c1")
        calls = [eff, *(eff.get("after") or ())]
        assert not any(k in c["kwargs"] for c in calls for k in ("areaSize", "stretch", "tissueShare")), tool
        assert not any(c["key"] == "tl.cellDensity" for c in calls)
        if tool == "interaction":
            assert "fixed" not in eff["kwargs"]


def test_a_new_step_looks_in_squares_of_200_um():
    assert tissueshare.side_for({}, {"microns_per_unit": 0.5}, 30) == 400
    assert tissueshare.side_for({}, {"coordinate_unit": "um"}, 30) == 200
    assert tissueshare.side_for({}, {"coordinate_unit": "um"}, 100) == 300
    assert tissueshare.side_for({}, {}, 30) == 210
    assert tools.defaults("interaction")["area"] == 0 and tools.defaults("boundary")["stretch"] == 0


@needs
def test_a_radius_raised_later_raises_the_squares_with_it():
    assert tissueshare.asked("interaction", {"area": 200}, 30) == {"areaSize": 200}
    assert tissueshare.asked("interaction", {"area": 200}, 100) == {"areaSize": 300}
    assert tissueshare.asked("interaction", {"area": 0}, 30) == {}


@needs
def test_the_step_says_where_two_types_meet_and_how_much_could_be_tested(tissue):
    _path, eff, _document, work = tissue["interaction"]
    assert {"Areas 200 px", "Tumor cell held in place"} <= set(tools.chips("interaction", eff, work))
    body = _body(tissue, "interaction")
    row = next(r for r in body["share_of"]["rows"] if {r["a"], r["b"]} == {"T", "M"})
    assert row["tested"] > 0.3 and row["above"] >= 6
    assert "of the tissue" in body["headline"]["rest"] and "could be tested" in body["headline"]["rest"]
    assert len(json.dumps(body["share_of"])) < 20_000
    # What passes 5% FDR, square by square, is said with it and is in the table; it is never more than where they meet.
    assert 0 < row["certain"] <= row["share"]
    assert "at 5% FDR" in tissueshare.said(row, body["share_of"], "interaction")
    assert "certain" in [c["key"] for c in tissueshare.lead_table(body["share_of"], "interaction")["columns"]]


@needs
def test_a_sentence_never_leaves_out_what_could_not_be_tested():
    held = {"of": "tissue"}
    row = {"key": "CD8 T cell::Macrophage", "a": "CD8 T cell", "b": "Macrophage", "images": 12, "read_in": 12, "above": 11,
           "tested": 0.82, "share": 0.071, "expected": 0.011, "beyond": 0.06, "p_adjusted": 0.01, "n": 12}
    assert tissueshare.said(row, held, "interaction") == (
        "CD8 T cell and Macrophage meet in 6% of the tissue, beyond chance in the median image; 82% could be tested.")
    assert tissueshare.said({**row, "certain": 0.05}, held, "interaction") == (
        "CD8 T cell and Macrophage meet in 6% of the tissue, beyond chance in the median image (5% at 5% FDR); 82% could be "
        "tested.")
    assert "no more of the tissue than by chance" in tissueshare.said({**row, "beyond": 0.0}, held, "interaction")
    assert "no square held enough" in tissueshare.said({**row, "beyond": None}, held, "interaction")
    assert tissueshare.said({**row, "key": "T cell::outer edge", "b": "outer edge", "beyond": 0.3}, {"of": "edge"}, "boundary",
                            focus="Tumor").startswith("T cell just outside Tumor gather along 30% of the edge")


@needs
@pytest.mark.parametrize("tool", ["interaction", "boundary"])
def test_every_view_draws_and_reads(tissue, tool):
    path, eff, document, work = tissue[tool]
    c = views.context(tool, eff, work, {"image_groups": ["condition"]})
    offered = {v.id for v in views.offered(tool, c)}
    assert {"areas", "areas_chance", "areas_map"} <= offered
    body = _body(tissue, tool)
    for view in ("areas", "areas_chance", "areas_map"):
        entry = figures.draw(tool, eff, path, work, view, {}, {"image_groups": ["condition"]})
        assert entry.get("figure"), (view, entry.get("error"), entry.get("unavailable"))
        said = reading.in_result(tool, view, body, opts={}, entry=entry)
        assert len(said) >= 2 and "could be tested" in said[0]["text"]
        assert not reading.jargon_in(said)


@needs
@pytest.mark.parametrize("tool", ["interaction", "boundary"])
def test_the_map_lies_on_the_tissue_with_a_value_in_each_square(tissue, tool):
    path, eff, _document, work = tissue[tool]
    figure = figures.draw(tool, eff, path, work, "areas_map", {}, {"image_groups": ["condition"]})["figure"]
    unread, squares = [t for t in figure["data"] if t["type"] == "heatmap"]
    times = 2 ** np.asarray(figures._decode(squares["z"]), float)
    assert np.nanmax(times) >= 1.5 and squares["meta"]["smLog2"]
    assert (np.asarray(figures._decode(unread["z"]), float) == 1).any()  # too few cells: said on hover
    assert "1x" in squares["colorbar"]["ticktext"]
    said = [t for row in squares["text"] for t in row if "x expected" in t]
    assert said and all(len(t.split("x expected")[0]) <= 5 for t in said)  # two figures, not sixteen
    drawn = {t["name"]: len(figures._decode(t["x"])) for t in figure["data"] if t["type"] == "scattergl"}
    assert "other cells" in drawn and "T" in drawn and all(drawn.values())
    assert "µm" in " ".join(a["text"] for a in figure["layout"]["annotations"])  # the scale bar
    # The color bar is as tall as the squares: the page lays it from their foot (scimapFigures.hugMatrix).
    assert figure["layout"]["meta"]["smSquare"] and 0 < figure["layout"]["meta"]["smFoot"] < 0.2


@needs
@pytest.mark.parametrize("tool", ["interaction", "boundary"])
def test_the_map_is_in_microns_where_the_pixel_size_is_known(tissue, tool):
    path, eff, _document, work = tissue[tool]
    work = {**work, "microns_per_unit": 0.5}

    def right(opts):
        figure = figures.draw(tool, eff, path, work, "areas_map", opts, {"image_groups": ["condition"]})["figure"]
        said = " ".join(a["text"] for a in figure["layout"]["annotations"])
        return figure["layout"]["xaxis"]["range"][1], said

    micron, pixel = right({}), right({"length_unit": "px"})
    assert micron[0] == pytest.approx(pixel[0] / 2) and "µm" in micron[1] and "px" in pixel[1]


@needs
def test_t_cells_gather_along_part_of_the_edge(tissue):
    body = _body(tissue, "boundary")
    row = next(r for r in body["share_of"]["rows"] if r["key"] == "T::outer edge")
    assert row["above"] >= 6 and body["share_of"]["of"] == "edge"
    assert "Stretches 200 px" in tools.chips("boundary", tissue["boundary"][1], tissue["boundary"][3])


@needs
@pytest.mark.parametrize("tool,part,feature", [("interaction", "_areas", "M and T"), ("boundary", "_along", "T, outer edge")])
def test_compare_groups_finds_the_planted_difference(tissue, tool, part, feature):
    path, eff, document, _ = tissue[tool]
    work = _work(path)
    name = f"{eff['label']}{part}"
    assert name in tools.columns_for("result", tools.column_roles(document, work), work)
    assert resultpairs.part_said(document, name, work)
    test = tools.effective("compare", {"by": "condition", "what": "result", "reference": "ctrl", "result": name},
                           work, document, "c2")
    adapter.execute(path, test["key"], dict(test["kwargs"]), label=test["label"])
    body = results.summarize("compare", test, path, work)
    keys = [c["key"] for c in body["table"]["columns"]]
    rows = {r[0]: dict(zip(keys, r)) for r in body["table"]["rows"]}
    row = rows.get(feature) or rows[" and ".join(reversed(feature.split(" and ")))]
    assert row["padj"] < 0.05


@needs
@pytest.mark.parametrize("tool", ["aggregates", "hotspots", "proximity"])
def test_places_say_the_share_of_the_tissue_they_cover(tissue, tool):
    path, eff, document, work = tissue[tool]
    body = _body(tissue, tool)
    assert body["cover"] and any("of the tissue" in n["text"] for n in body["notes"])
    keys = [c["key"] for c in body["table"]["columns"]]
    assert "tissue" in keys and all(len(r) == len(keys) for r in body["table"]["rows"])
    assert any(r[keys.index("tissue")] for r in body["table"]["rows"])
    name = f"{eff['label']}_area_share"
    assert name in tools.columns_for("result", tools.column_roles(document, work), work)


def test_the_share_pointing_toward_reads_as_a_polarization_pair():
    pairs = {"tool": "polarization_toward", "chance": False}
    assert resultpairs.name("PD-1::PD-L1::CD8 T cell", pairs) == "PD-1 toward PD-L1 in CD8 T cell"
    assert resultpairs.name("PD-1::PD-L1::all", pairs) == "PD-1 toward PD-L1"
    assert resultpairs.effect(0.09, pairs) == "9 points more toward"
    assert resultpairs.is_share(pairs) and resultpairs.is_paired(pairs)


def test_the_advanced_box_knows_the_new_arguments():
    assert advanced.FIELD_ARGS["interaction"]["areaSize"] == "area" and advanced.FIELD_ARGS["boundary"]["stretch"] == "stretch"
