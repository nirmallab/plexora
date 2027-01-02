"""Hotspots of several cell types or markers: each, together, and against chance (user, 2026-12-26).

A step looks for the places where the chosen are concentrated at once, says whether their hotspots meet more often than
by chance across patients, and Compare groups reads three values of it: how much of each patient is hot, how much is in
shared hotspots, and how far beyond chance they meet.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import (adapter, embedding, figures, headlines, install, palette, reading, resultpairs, results,
                                           tools, views)

SEVERAL = install.has_param("sp.spatialHotspots", "together")
needs = pytest.mark.skipif(not SEVERAL, reason="this SCIMAP Pro maps one at a time")
TYPES = ["Macrophage", "Stroma", "T cell", "Tumor", "Vessel"]
#: Patient -> arm, and one of three stages. The first two patients have two images.
PATIENTS = {f"P{i:02d}": ("yes" if i % 2 else "no", ("I", "II", "III")[i % 3]) for i in range(12)}
IMAGES = {f"{p}_{k}": p for i, p in enumerate(PATIENTS) for k in range(2 if i < 2 else 1)}
SIDE, PATCH = 2000.0, 110.0


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """T cells and macrophages gather in the same places (in most of them with arm yes, in half with no), vessels in
    places of their own."""
    rng = np.random.default_rng(3)
    frames = []
    for img, patient in IMAGES.items():
        at = rng.permutation(16)
        places = np.column_stack([at % 4, at // 4]) * 500.0 + 250 + rng.uniform(-60, 60, (16, 2))
        shared = 6 if PATIENTS[patient][0] == "yes" else 3
        held = {"T cell": places[:6], "Macrophage": np.concatenate([places[:shared], places[6:12 - shared]]),
                "Vessel": places[12:16]}
        parts = [("Stroma", rng.uniform(0, SIDE, (1500, 2))), ("Tumor", rng.uniform(0, SIDE, (700, 2)))]
        for name, centers in held.items():
            spots = [c + rng.normal(0, PATCH / 2, (45, 2)) for c in centers]
            parts.append((name, np.concatenate([*spots, rng.uniform(0, SIDE, (60, 2))])))
        xy = np.concatenate([p for _n, p in parts])
        frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": img, "patient": patient,
                                    "ct": np.concatenate([[n] * len(p) for n, p in parts])}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["arm"] = obs["patient"].map(lambda p: PATIENTS[p][0])
    obs["stage"] = obs["patient"].map(lambda p: PATIENTS[p][1])
    for c in ("ct", "imageid", "patient", "arm", "stage"):
        obs[c] = obs[c].astype("category")
    near = {m: np.where(obs["ct"] == t, 3.0, 0.2) + rng.normal(0, 0.2, len(obs))
            for m, t in (("CD3", "T cell"), ("CD68", "Macrophage"), ("CD31", "Vessel"))}
    X = np.expm1(np.clip(np.column_stack(list(near.values())), 0, None))
    path = tmp_path_factory.mktemp("several") / "t.h5ad"
    ad.AnnData(X.astype("float32"), obs=obs, var=pd.DataFrame(index=list(near))).write_h5ad(path)
    return str(path)


@pytest.fixture
def world(monkeypatch):
    rows = {i: {"patient": p, "arm": PATIENTS[p][0], "stage": PATIENTS[p][1]} for i, p in IMAGES.items()}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["patient", "arm", "stage"])
    monkeypatch.setattr(tools, "replicate_for", lambda document, work, roles=None: "patient")


def _work(path):
    data = ad.read_h5ad(path, backed="r")
    obs = data.obs
    columns = [{"name": str(c), "kind": "category", "n": int(obs[c].nunique()),
                "categories": [str(v) for v in obs[c].cat.categories]}
               for c in obs.columns if isinstance(obs[c].dtype, pd.CategoricalDtype)]
    columns += [{"name": str(c), "kind": "number"} for c in obs.columns if obs[c].dtype.kind == "f"]
    return {"exists": True, "path": path, "images": list(IMAGES), "image_column": "imageid", "n_cells": len(obs),
            "markers": list(data.var_names), "layers": list(data.layers), "uns": list(data.uns), "columns": columns,
            "obsm": [], "x_column": "X_centroid", "y_column": "Y_centroid", "coordinates": True}


def _run(path, eff):
    for step in [*(eff.get("before") or ()), eff, *(eff.get("after") or ())]:
        adapter.execute(path, step["key"], dict(step["kwargs"]), label=step.get("label"))
    return eff


def _step(tissue, **params):
    return tools.effective("hotspots", {"source": "ct", "radius": 100, **params}, _work(tissue), {"cells": []}, "c1")


@pytest.fixture
def ran(world, tissue):
    """One step for the whole file: three types, vessels last, the test counted by patient."""
    eff = _step(tissue, celltype=["T cell", "Macrophage", "Vessel"], replicate="patient", label="hot3")
    if "hot3" not in _work(tissue)["uns"]:
        _run(tissue, eff)
    return eff, _work(tissue)


@pytest.fixture
def two(world, tissue):
    """The two that share places, on their own."""
    eff = _step(tissue, celltype=["T cell", "Macrophage"], replicate="patient", label="hot2")
    if "hot2" not in _work(tissue)["uns"]:
        _run(tissue, eff)
    return eff, _work(tissue)


# -- the form and the call ----------------------------------------------------------------------------------


@needs
def test_several_are_looked_for_together_and_tested_across_patients(world, tissue):
    eff = _step(tissue, celltype=["T cell", "Macrophage", "Vessel"], fixed=["Tumor"], at_least=2, replicate="patient")
    k = eff["kwargs"]
    assert k["values"] == k["together"] == ["T cell", "Macrophage", "Vessel"] and k["overlap"] is True
    assert k["atLeast"] == 2 and k["fixed"] == ["Tumor"]
    assert eff["display"]["together"] == "2 of T cell + Macrophage + Vessel"
    across = [a for a in eff["after"] if a.get("role") != "cover"][-1]
    assert across["key"] == "tl.summarizeSamples" and across["kwargs"]["values"] == eff["label"] + "_overlap"
    assert across["kwargs"]["replicateBy"] == "patient" and across["kwargs"]["nullValue"] == 0.0
    assert eff["label"].startswith("hotspots_3types_") and eff["label"].endswith("_al2_Tumor_r100"), eff["label"]
    chips = tools.chips("hotspots", eff, _work(tissue))
    assert "At least 2 at once" in chips and "Against chance, Tumor held in place" in chips


@needs
def test_every_type_is_compared_with_every_other_when_none_is_chosen(world, tissue):
    eff = _step(tissue)
    assert "together" not in eff["kwargs"] and "values" not in eff["kwargs"] and eff["kwargs"]["overlap"] is True
    one = _step(tissue, celltype=["T cell"])
    assert "overlap" not in one["kwargs"] and not one.get("after")


@needs
@pytest.mark.parametrize("params, said", [
    ({"celltype": ["T cell", "Nobody"]}, "Nobody is not a cell type of ct"),
    ({"celltype": ["T cell", "Vessel"], "at_least": 3}, "number from 2 to 2"),
    ({"celltype": ["T cell", "Vessel"], "fixed": ["Vessel"]}, "cannot be both looked for and held in place"),
    ({"what": "marker", "marker": ["CD3", "CD99"]}, "CD99 is not a marker"),
])
def test_refusals_say_what_to_change(world, tissue, params, said):
    with pytest.raises(ValueError, match=said):
        _step(tissue, **params)


def test_a_step_made_before_kept_one_name(world, tissue):
    eff = _step(tissue, celltype="T cell")
    assert eff["kwargs"]["values"] == ["T cell"] and eff["display"]["names"] == ["T cell"]
    eff = _step(tissue, what="marker", marker="CD3")
    assert eff["kwargs"]["feature"] == "CD3"


def test_a_scimap_pro_without_it_still_maps_each_on_its_own(world, tissue, monkeypatch):
    """SCIMAP Pro 0.1.47: several cell types are mapped, none of the new settings is offered or sent."""
    has = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: False if key == "sp.spatialHotspots" and name in (
        "together", "atLeast", "overlap", "fixed") else has(key, name))
    has_function = install.has_function
    monkeypatch.setattr(install, "has_function", lambda key: key != "pl.spatialHotspots" and has_function(key))
    monkeypatch.setattr(install, "has_kind", lambda key, kind: False)
    eff = _step(tissue, celltype=["T cell", "Macrophage"], at_least=2, fixed=["Tumor"], label="old")
    assert not {"together", "atLeast", "overlap", "fixed"} & set(eff["kwargs"]) and not eff.get("after")
    assert eff["kwargs"]["values"] == ["T cell", "Macrophage"] and "together" not in eff["display"]
    fields = {f["name"] for f in tools.TOOLS["hotspots"]["fields"] if tools._taken(f)}  # noqa: SLF001
    assert not {"at_least", "fixed", "replicate"} & fields and {"celltype", "marker", "radius"} <= fields
    with pytest.raises(ValueError, match="SCIMAP Pro"):
        _step(tissue, what="marker", marker=["CD3", "CD68"])
    assert _step(tissue, what="marker", marker=["CD3"])["kwargs"]["feature"] == "CD3"
    _run(tissue, eff)
    work = _work(tissue)
    body = results.summarize("hotspots", eff, tissue, work)
    assert "hot cell" in body["headline"]["strong"] and body["shared"] is None
    c = views.context("hotspots", eff, work)
    assert [v.id for v in views.offered("hotspots", c)] == ["tissue", "table"]


# -- the result -----------------------------------------------------------------------------------------------


@needs
def test_the_planted_pair_is_found_and_the_third_is_not(ran, tissue):
    eff, work = ran
    body = results.summarize("hotspots", eff, tissue, work)
    shared = body["shared"]
    assert shared["across"]["n"] == len(PATIENTS) and shared["across"]["unit"] == "patient"
    by = {frozenset((r["a"], r["b"])): r for r in shared["pairs"]}
    both = by[frozenset(("T cell", "Macrophage"))]
    assert both["log2"] > 0.5 and both["p_adjusted"] < 0.01 and both["n"] == len(PATIENTS)
    for other in ("T cell", "Macrophage"):
        row = by[frozenset((other, "Vessel"))]
        assert row["log2"] < 0.3 or row["p_adjusted"] > 0.05, row
    said = headlines.text(body["headline"])
    assert "T cells" in said or "T cell" in said
    assert "with" in said and "as often as chance gives" in said and "12 patients" in said and " p " not in said, said
    assert "::" not in json.dumps([body["headline"], body["notes"], body["table"]], default=str)
    notes = " ".join(n["text"] for n in body["notes"])
    assert "Held in place" in notes and "one value per" in notes


@needs
def test_two_together_lead_the_line_with_where_and_how_often(two, tissue):
    eff, work = two
    body = results.summarize("hotspots", eff, tissue, work)
    strong, rest = body["headline"]["strong"], body["headline"]["rest"]
    assert "are concentrated together in" in strong and "of cells." in rest
    assert "Their hotspots meet" in rest and "across 12 patients" in rest, rest
    held = ad.read_h5ad(tissue, backed="r")
    assert body["shared"]["set"]["hot"] == int((held.obs["hot2_together"] == "hot").sum())
    # The shared hotspots are rows of the same table, first.
    assert body["table"]["rows"][0][0] == "T cell + Macrophage"


@needs
def test_every_view_draws_and_opens_on_all_of_them(ran, tissue):
    eff, work = ran
    c = views.context("hotspots", eff, work, {"image_groups": ["arm", "stage"]})
    assert [v.id for v in views.offered("hotspots", c)] == ["tissue", "samples", "byimage", "table"]
    assert views.primary("hotspots", c).id == "tissue"
    tissue_map = figures.draw("hotspots", eff, tissue, work, "tissue")
    assert tissue_map["scatter"]["color"] == "hot3_where" and "heat" not in tissue_map["scatter"]
    assert "heat" not in figures.draw("hotspots", eff, tissue, work, "tissue", {"heat": True})["scatter"]
    one = figures.draw("hotspots", eff, tissue, work, "tissue", {"feature": "together", "heat": True})["scatter"]
    assert one["color"] == "hot3_together" and one["heat"] == {"column": "hot3_together_z"}
    assert figures.draw("hotspots", eff, tissue, work, "tissue", {"feature": "Vessel"})["scatter"]["color"] == "hot3_Vessel"
    pick = views.controls(c)["feature"]
    assert pick["choices"][:2] == ["where", "together"] and pick["labels"]["where"] == "All on one map"
    for view, opts, words in (
            ("samples", {}, ("All 3 together", "T cell + Macrophage", "patient")),
            ("byimage", {"image_group": "arm"}, ("All 3 together", "T cell", "P00_0")), ("byimage", {"side": "cold"}, ("cold",))):
        drawn = figures.draw("hotspots", eff, tissue, work, view, opts)
        shown = json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str)
        assert not drawn.get("error"), drawn.get("error")
        assert all(w.lower() in shown.lower() for w in words) and "::" not in shown, (view, words)


@needs
def test_every_type_opens_on_one_and_reads_every_pair(world, tissue):
    """No type chosen: each mapped on its own, and a matrix of whose hotspots meet."""
    eff = _run(tissue, _step(tissue, replicate="patient", label="hotall"))
    work = _work(tissue)
    body = results.summarize("hotspots", eff, tissue, work)
    assert "of 10 pairs, the median across 12 patients" in body["headline"]["rest"], body["headline"]
    assert body["contract"]["chance_model"] == headlines.SLID and "adjusted p" not in body["headline"]["rest"]
    c = views.context("hotspots", eff, work)
    assert [v.id for v in views.offered("hotspots", c)] == ["tissue", "overlap", "samples", "byimage", "table"]
    assert "where" not in views.controls(c)["feature"]["choices"]
    drawn = figures.draw("hotspots", eff, tissue, work, "overlap")
    shown = json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str)
    assert "Vessel" in shown and "::" not in shown and "adjusted p <" not in shown
    assert headlines.unit_line(results.hotspots_summary(tissue, "hotall", work, eff)["experimental_unit"], work)["text"].startswith("12 patients, each counted once")


@needs
def test_a_row_of_samples_keeps_its_patients_apart_and_stands_no_p_beside_it(ran, tissue):
    eff, work = ran
    figure = figures.draw("hotspots", eff, tissue, work, "samples")["figure"]
    middle = next(t for t in figure["data"] if t.get("error_x"))
    dots = next(t for t in figure["data"] if not t.get("error_x"))
    assert middle["marker"]["size"] > dots["marker"]["size"] and len(set(dots["y"])) > len(middle["y"])
    assert "All 3 together" in figure["layout"]["yaxis"]["ticktext"][0]
    # Set against chance inside each image: no p stands beside the rows, and the hover names it for what it is.
    assert not any("sub>adj" in str(a.get("text")) for a in figure["layout"].get("annotations") or ())
    assert "adjusted p:" not in str(middle.get("hovertemplate"))


@needs
def test_cells_with_no_hotspot_are_not_without_a_value(ran, tissue):
    _eff, work = ran
    assert embedding.legend(work, "hot3_where", "P01_0")["missingLabel"] == "Not hot"
    assert embedding.legend(work, "hot3_Vessel", "P01_0")["missingLabel"] == "Neither"
    assert "missingLabel" not in embedding.legend(work, "ct", "P01_0")


@needs
def test_the_map_of_all_has_a_color_for_each_and_one_for_shared(ran, tissue):
    colors = palette.assign(ad.read_h5ad(tissue, backed="r").obs["hot3_where"])
    assert {"T cell", "Macrophage", "Vessel", "none"} <= set(colors) and len(set(colors.values())) == len(colors)
    several = [n for n in colors if " of 3" in n]
    assert several and {colors[n] for n in several} <= set(palette.SHARED)
    assert not {colors[n] for n in colors if n not in several} & set(palette.SHARED)


@needs
def test_how_to_read_this_says_the_test_and_what_it_cannot(ran, tissue):
    eff, work = ran
    body = results.summarize("hotspots", eff, tissue, work)
    for view in ("tissue", "overlap", "samples", "byimage"):
        said = json.dumps(reading.in_result("hotspots", view, body, mode="imaging"), default=str)
        assert "::" not in said, view
        assert "T cell" in said or "acrophage" in said or view == "tissue", (view, said)


# -- between groups of patients -----------------------------------------------------------------------------


def _document(eff):
    return {"cells": [{"id": "c1", "tool": "hotspots", "run": {"status": "done", "effective": eff}}]}


def _compare(ran, tissue, result, by, **params):
    eff, work = ran
    made = tools.effective("compare", {"by": by, "what": "result", "result": result, "replicate": "patient", **params},
                           work, _document(eff), "c2")
    for call in [*made.get("before", ()), made]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return made, results.summarize("compare", made, tissue, work)


@needs
def test_three_results_are_offered_and_named(ran):
    eff, work = ran
    document = _document(eff)
    offered = tools.columns_for("result", tools.column_roles(document, work), work)
    assert [r for r in offered if r.startswith("hot3") and r != "hot3_area_share"] == ["hot3", "hot3_together", "hot3_overlap"]
    assert resultpairs.part_said(document, "hot3") is None
    assert resultpairs.part_said(document, "hot3_together") == "hot3: shared hotspots"
    assert resultpairs.part_said(document, "hot3_overlap") == "hot3: shared, against chance"
    assert tools.result_kinds(document, "hot3_overlap") == "ct"


@needs
@pytest.mark.parametrize("result, tool, said", [
    ("hot3", "hotspots", "points"), ("hot2_together", "hotspots_together", "points more"),
    ("hot3_overlap", "hotspots_overlap", "against chance")])
def test_two_groups_each_patient_counted_once(ran, two, tissue, result, tool, said):
    ran = two if result.startswith("hot2") else ran
    made, body = _compare(ran, tissue, result, "arm", reference="no")
    assert made["display"]["result"]["tool"] == tool and made["kwargs"]["replicateBy"] == "patient"
    text = json.dumps(body, default=str)
    assert said in text and "::" not in text and "12" in text
    if result == "hot3_overlap":
        keys = [c["key"] for c in body["table"]["columns"]]
        rows = [dict(zip(keys, r)) for r in body["table"]["rows"]]
        pair = next(r for r in rows if "T cell" in str(r) and "Macrophage" in str(r) and "Vessel" not in str(r))
        assert pair["effect"] > 0 and pair["p"] < 0.05, rows  # planted: twice the shared places in arm yes
    c = views.context("compare", made, _work(tissue))
    for view in ("forest", "samples"):
        drawn = figures.draw("compare", made, tissue, _work(tissue), view, {})
        assert "::" not in json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str), view
        paired = "where the pair was measured" in json.dumps(drawn, default=str)
        assert paired == (result == "hot3_overlap"), view  # a share names no pair


@needs
@pytest.mark.parametrize("result", ["hot3", "hot3_overlap"])
def test_three_groups(ran, tissue, result):
    made, body = _compare(ran, tissue, result, "stage")
    text = json.dumps(body, default=str)
    assert "::" not in text and all(g in text for g in ("I", "II", "III"))
    assert not figures.draw("compare", made, tissue, _work(tissue), "samples", {}).get("error")


@needs
@pytest.mark.parametrize("by, method", [("arm", "mannwhitney"), ("stage", "kruskal")])
def test_a_share_that_is_zero_in_all_but_one_patient_stays_a_share(ran, tissue, by, method):
    """Read as a yes or no, it got an odds ratio among differences in share: "+159 points", on a log axis."""
    data = ad.read_h5ad(tissue)
    for k in ("hot3", "hot3_samples", "hot3_params"):
        data.uns[k.replace("hot3", "hotrare")] = data.uns[k]
    table = data.uns["hot3_samples"].copy()
    rare = next(c for c in table.columns if c.endswith("::cold"))
    table[rare] = 0.0
    table.loc[table.index[0], rare] = 0.1
    data.uns["hotrare_samples"] = table
    path = tissue.replace("t.h5ad", f"rare_{by}.h5ad")
    data.write_h5ad(path)
    made, body = _compare(({**ran[0], "label": "hotrare"}, _work(path)), path, "hotrare", by)
    assert made["kwargs"]["method"] == method
    found = ad.read_h5ad(path, backed="r").uns[made["label"]]
    assert set(found["test"]) == {method}, found["test"]
    if by == "arm":
        assert found["effect"].abs().max() <= 1


@needs
def test_places_no_patient_has_are_said_so(ran, tissue):
    """The three are never hot at once: nothing to compare, and no p-value to misread."""
    for by in ("arm", "stage"):
        _made, body = _compare(ran, tissue, "hot3_together", by)
        assert body["headline"]["strong"] == "No patient has a shared hotspot", body["headline"]


@needs
def test_too_few_patients_with_a_value_is_said_and_never_p_one(ran, tissue):
    """An image where neither is ever hot has no overlap to read, and a group left with one patient is not tested."""
    data = ad.read_h5ad(tissue)
    gone = [i for i, p in IMAGES.items() if PATIENTS[p][0] == "yes" and p != "P01"]
    table = data.uns["hot3_overlap_samples"].copy()
    table.loc[table.index.isin(gone), :] = np.nan
    data.uns["hotfew_overlap_samples"] = table
    for k in ("hot3_overlap", "hot3_overlap_params"):
        data.uns[k.replace("hot3", "hotfew")] = data.uns[k]
    for k in ("hot3", "hot3_samples", "hot3_params"):
        data.uns[k.replace("hot3", "hotfew")] = data.uns[k]
    path = tissue.replace("t.h5ad", "few.h5ad")
    data.write_h5ad(path)
    eff = {**ran[0], "label": "hotfew"}
    with pytest.raises(adapter.RunError, match=r"7 patients: no \(6\) and yes \(1\)\. No test was run"):
        _compare((eff, _work(path)), path, "hotfew_overlap", "arm", reference="no")


# -- markers, and at scale ----------------------------------------------------------------------------------


@needs
def test_markers_together(world, tissue):
    eff = _run(tissue, _step(tissue, what="marker", marker=["CD3", "CD68"], replicate="patient", label="hotm"))
    assert eff["kwargs"]["feature"] == ["CD3", "CD68"] and "fixed" not in eff["kwargs"]
    assert [b["key"] for b in eff["before"]] in (["pp.transform"], [])
    # One name, never a list: every run looks its inputs up by name (`unhashable type: 'list'`, 2026-12-28).
    assert eff["inputs"] == {"marker": "CD3 or CD68", "replicate": "patient"}
    work = _work(tissue)
    body = results.summarize("hotspots", eff, tissue, work)
    assert "CD3" in body["headline"]["strong"] and "CD68" in body["headline"]["strong"]
    assert "Held in place" not in json.dumps(body["notes"])
    assert figures.draw("hotspots", eff, tissue, work, "tissue")["scatter"]["color"] == "hotm_where"


@needs
def test_forty_types_and_three_hundred_images_stay_readable(world, tmp_path):
    """The tables of a large cohort (no cells are read): each view shows a bounded number of rows."""
    rng = np.random.default_rng(0)
    kinds, images = [f"Type {i:02d}" for i in range(40)], [f"img{i:03d}" for i in range(300)]
    pairs = [(a, b) for i, a in enumerate(kinds) for b in kinds[i + 1:]]
    table = pd.DataFrame([(f"{k}::{i}", k, i, "getisOrd", *rng.integers(0, 60, 2), 700) for k in kinds for i in images],
                         columns=["id", "feature", "image", "method", "nHot", "nCold", "nCells"]).set_index("id")
    data = ad.read_h5ad(_made(tmp_path))
    real = {k: data.uns[k] for k in data.uns if str(k).startswith("s")}
    frame, samples = real["s_overlap"], real["s_overlap_samples"]
    names = [f"{a}::{b}" for a, b in pairs]
    big = pd.DataFrame({c: np.resize(frame[c].to_numpy(), len(pairs)) for c in frame.columns}, index=names)
    big["a"], big["b"] = [a for a, _ in pairs], [b for _, b in pairs]
    big["log2Ratio"] = rng.normal(0, 1, len(pairs))
    wide = pd.DataFrame(rng.normal(0, 1, (300, len(pairs))), index=images, columns=names)
    held = ad.AnnData(np.zeros((300, 1), "float32"), obs=pd.DataFrame(
        {"imageid": pd.Categorical(images), "ct": pd.Categorical(np.resize(kinds, 300), categories=kinds)},
        index=[f"c{i}" for i in range(300)]))
    own = table[["feature", "image", *[c for c in real["s"].columns if c in table.columns and c not in ("feature", "image")]]]
    for c in real["s"].columns:
        if c not in own.columns:
            own = own.assign(**{c: np.resize(real["s"][c].to_numpy(), len(own))})
    held.uns.update({"big": own[list(real["s"].columns)], "big_params": real["s_params"], "big_overlap": big,
                     "big_overlap_samples": wide, "big_overlap_params": real["s_overlap_params"]})
    shares = {f"{k}::{side}": rng.random(300) * 0.1 for k in kinds for side in ("hot", "cold")}
    held.uns["big_samples"] = pd.DataFrame(shares, index=images)
    path = str(tmp_path / "big.h5ad")
    held.write_h5ad(path)
    adapter.execute(path, "tl.summarizeSamples", {"values": "big_overlap", "nullValue": 0.0, "replicateBy": "imageid",
                                                 "label": "big_across", "recompute": True}, label="big_across")
    work = {**_work(path), "images": images}
    eff = {"key": "sp.spatialHotspots", "label": "big", "kwargs": {"feature": "ct", "overlap": True, "alpha": 0.05},
           "inputs": {"source": "ct", "replicate": "imageid"}, "display": {"names": kinds, "overlap": True},
           "after": [{"key": "tl.summarizeSamples", "label": "big_across", "kwargs": {
               "values": "big_overlap", "nullValue": 0.0, "replicateBy": "imageid", "label": "big_across"}}]}
    body = results.summarize("hotspots", eff, path, work)
    said = headlines.text(body["headline"])
    assert "of 780 pairs" in said and len(said) < 420, said
    for view in ("overlap", "samples", "byimage"):
        drawn = figures.draw("hotspots", eff, path, work, view, {})
        assert not drawn.get("error"), (view, drawn.get("error"))
        assert len(json.dumps(drawn, default=str)) < 3_000_000, view


def _made(tmp_path):
    """A small real result, for the shape of SCIMAP Pro's tables."""
    rng = np.random.default_rng(1)
    obs = pd.DataFrame({"X_centroid": rng.uniform(0, 500, 1200), "Y_centroid": rng.uniform(0, 500, 1200),
                        "imageid": pd.Categorical(np.repeat(["a", "b", "c"], 400)),
                        "ct": pd.Categorical(rng.choice(["A", "B", "C"], 1200))}, index=[f"c{i}" for i in range(1200)])
    path = str(tmp_path / "small.h5ad")
    ad.AnnData(np.zeros((1200, 1), "float32"), obs=obs).write_h5ad(path)
    adapter.execute(path, "sp.spatialHotspots", {"feature": "ct", "radius": 40, "overlap": True, "imageId": "imageid",
                                                 "label": "s"}, label="s")
    return path
