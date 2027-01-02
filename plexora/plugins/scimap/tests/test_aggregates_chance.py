"""Cell aggregates against chance (user, 2026-12-26): a common type fills neighborhoods by its numbers alone, so a step
counts its patches, measures them, and says which types gather more than that, across patients.

Chance: the cell types laid out at random over each image's own cells, those held in place left where they are.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import (adapter, figures, headlines, install, reading, resultpairs, results, tools,
                                           views)

CHANCE = install.has_param("sp.spatialAggregate", "fixed")
needs = pytest.mark.skipif(not CHANCE, reason="this SCIMAP Pro counts no patches")
#: Patient -> arm, and one of three stages. The first two patients have two images.
PATIENTS = {f"P{i:02d}": ("yes" if i % 2 else "no", ("I", "II", "III")[i % 3]) for i in range(12)}
IMAGES = {f"{p}_{k}": p for i, p in enumerate(PATIENTS) for k in range(2 if i < 2 else 1)}
EDGE, STEP = 56, 20.0


def _image(rng, clumps):
    """One image: cells side by side, a tumor nest in one corner, and `clumps` places filled with lymphocytes."""
    grid = np.stack(np.meshgrid(np.arange(EDGE), np.arange(EDGE)), -1).reshape(-1, 2)
    xy = grid * STEP + rng.uniform(-6, 6, grid.shape)
    types = rng.choice(["Stroma", "Lymphocyte", "Macrophage", "Vessel"], len(xy), p=[.68, .15, .12, .05]).astype(object)
    types[np.hypot(*(xy - 300).T) < 260] = "Tumor"
    for x in rng.permutation(5)[:clumps]:
        near = np.hypot(*(xy - np.array([150 + 200 * x, 880])).T) < 75
        types[near] = np.where(rng.random(near.sum()) < 0.9, "Lymphocyte", types[near])
    return pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "ct": types})


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """Lymphocytes in clumps in every patient, more of them with arm yes."""
    rng = np.random.default_rng(5)
    frames = [_image(rng, 4 if PATIENTS[p][0] == "yes" else 1).assign(imageid=i, patient=p) for i, p in IMAGES.items()]
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["arm"] = obs["patient"].map(lambda p: PATIENTS[p][0])
    obs["stage"] = obs["patient"].map(lambda p: PATIENTS[p][1])
    for c in ("ct", "imageid", "patient", "arm", "stage"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("patches") / "t.h5ad"
    ad.AnnData(rng.random((len(obs), 2)).astype("float32"), obs=obs, var=pd.DataFrame(index=["CD3", "CD68"])).write_h5ad(path)
    return str(path)


@pytest.fixture
def world(monkeypatch):
    rows = {i: {"patient": p, "arm": PATIENTS[p][0], "stage": PATIENTS[p][1]} for i, p in IMAGES.items()}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["patient", "arm", "stage"])
    monkeypatch.setattr(tools, "replicate_for", lambda document, work, roles=None: "patient")


def _work(path, **more):
    data = ad.read_h5ad(path, backed="r")
    obs = data.obs
    columns = [{"name": str(c), "kind": "category", "n": int(obs[c].nunique()),
                "categories": [str(v) for v in obs[c].cat.categories]}
               for c in obs.columns if isinstance(obs[c].dtype, pd.CategoricalDtype)]
    columns += [{"name": str(c), "kind": "number"} for c in obs.columns if obs[c].dtype.kind in "fi"]
    return {"exists": True, "path": path, "images": [str(i) for i in obs["imageid"].cat.categories],
            "image_column": "imageid", "n_cells": len(obs), "markers": list(data.var_names), "layers": list(data.layers),
            "uns": list(data.uns), "columns": columns, "obsm": [], "x_column": "X_centroid", "y_column": "Y_centroid",
            "coordinates": True, "microns_per_unit": 0.5, **more}


def _run(path, eff):
    for step in [*(eff.get("before") or ()), eff, *(eff.get("after") or ())]:
        adapter.execute(path, step["key"], dict(step["kwargs"]), label=step.get("label"))
    return eff


def _step(path, **params):
    return tools.effective("aggregates", {"source": "ct", "purity": 60, "radius": 45, **params}, _work(path),
                           {"cells": []}, "c1")


@pytest.fixture
def ran(world, tissue):
    eff = _step(tissue, fixed=["Tumor"], replicate="patient", label="patches")
    if "patches" not in _work(tissue)["uns"]:
        _run(tissue, eff)
    return eff, _work(tissue)


def _shown(drawn):
    return json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str)


def _document(eff):
    return {"cells": [{"id": "c1", "tool": "aggregates", "run": {"status": "done", "effective": eff}}]}


# -- the form and the call ----------------------------------------------------------------------------------


@needs
def test_a_step_compares_with_chance_around_its_settings_and_counts_patients(world, tissue):
    eff = _step(tissue, fixed=["Tumor"], replicate="patient")
    k = eff["kwargs"]
    assert k["fixed"] == ["Tumor"] and k["minPatch"] == 10 and k["micronsPerUnit"] == 0.5
    assert k["purities"] == [40, 50, 60, 70, 80] and k["radii"] == [30, 45, 67.5]
    tested = [a for a in eff["after"] if a.get("role") != "cover"]  # the share of the tissue: test_tissue_share.py
    assert [a["kwargs"]["values"] for a in tested] == [eff["label"] + "_chance", eff["label"] + "_settings"]
    assert all(a["key"] == "tl.summarizeSamples" and a["kwargs"]["replicateBy"] == "patient"
               and a["kwargs"]["nullValue"] == 0.0 for a in tested)
    assert eff["label"] == "aggregates_heldTumor_p60_r45"
    chips = tools.chips("aggregates", eff, _work(tissue))
    assert "Against chance, Tumor held in place" in chips and "At least 10 cells" in chips and "No test" not in chips
    assert _step(tissue, purity=95)["kwargs"]["purities"] == [75, 85, 95]
    with pytest.raises(ValueError, match="Nobody"):
        _step(tissue, fixed=["Nobody"])
    with pytest.raises(ValueError, match="smallest patch"):
        _step(tissue, min_patch=0)


def test_a_scimap_pro_without_it_labels_the_cells_as_before(world, tissue, monkeypatch):
    """SCIMAP Pro 0.1.47: the column, the map and the table, and none of the new settings, views or comparisons."""
    new = {"minPatch", "fixed", "nPerms", "purities", "radii", "minCells", "micronsPerUnit", "randomState"}
    has = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: False if key == "sp.spatialAggregate" and name in new
                        else has(key, name))
    monkeypatch.setattr(install, "has_kind", lambda key, kind: False)
    eff = _step(tissue, fixed=["Tumor"], label="old")
    assert not new & set(eff["kwargs"]) and not eff.get("after")
    assert "No test" in tools.chips("aggregates", eff, _work(tissue))
    fields = {f["name"] for f in tools.TOOLS["aggregates"]["fields"] if tools._taken(f)}  # noqa: SLF001
    assert fields == {"source", "purity", "radius", "label"}
    _run(tissue, {**eff, "kwargs": {**eff["kwargs"], **({"nPerms": 0} if CHANCE else {})}})
    work = _work(tissue)
    work["uns"] = [u for u in work["uns"] if not u.startswith("old")]
    body = results.summarize("aggregates", eff, tissue, work)
    assert "patches" not in body and "No test" in " ".join(n["text"] for n in body["notes"])
    assert [c["key"] for c in body["table"]["columns"]] == ["image", "aggregate", "cells", "share"]
    c = views.context("aggregates", eff, work)
    assert [v.id for v in views.offered("aggregates", c)] == ["tissue", "table"]
    assert views.primary("aggregates", c).id == "tissue"
    offered = tools.columns_for("result", tools.column_roles(_document(eff), work), work)
    assert not [r for r in offered if str(r).startswith("old")]
    assert "tests nothing" in json.dumps(reading.in_result("aggregates", "tissue", body, mode="imaging"))


# -- the result -----------------------------------------------------------------------------------------------


@needs
def test_planted_clumps_are_found_across_patients(ran, tissue):
    eff, work = ran
    body = results.summarize("aggregates", eff, tissue, work)
    found = body["patches"]
    lead = found["types"][0]
    assert lead["key"] == "Lymphocyte" and lead["beyond"] > 0.05 and lead["p_adjusted"] < 0.01
    assert found["across"]["n"] == len(PATIENTS) and found["across"]["unit"] == "patient"
    held = next(r for r in found["types"] if r["key"] == "Tumor")
    assert held["held"] and held["beyond"] is None and held["patches"] == len(IMAGES)
    said = headlines.text(body["headline"])
    # Stroma too: it is kept out of the clumps.
    # What was seen, against what, and no p: patches set against chance inside an image are a lead, not a finding.
    assert said.startswith("Lymphocyte is furthest above chance") and "than chance gives" in said and "12 patients" in said
    assert " p " not in said and body["contract"]["chance_model"] == headlines.LAYOUT
    assert any(n["text"] == headlines.INSIDE_SAID for n in body["notes"])
    notes = " ".join(n["text"] for n in body["notes"])
    assert "Tumor held in place" in notes and "10 or more neighboring cells" in notes and "at least 60%" in notes
    assert "::" not in json.dumps([body["headline"], body["notes"], body["table"]], default=str)
    keys = [c["key"] for c in body["table"]["columns"]]
    rows = [dict(zip(keys, r)) for r in body["table"]["rows"]]
    one = next(r for r in rows if r["type"] == "Lymphocyte" and r["image"] == "P01_0")
    assert one["patches"] >= 3 and one["beyond"] == pytest.approx(one["share"] - one["expected"], abs=0.02)
    # 56 x 56 cells 20 px apart at 0.5 µm a pixel are 0.31 mm², counted in squares of 50 µm: a little more at the edges.
    assert 0.31 < one["patches"] / one["density"] < 0.45


@needs
def test_labels_handed_out_at_random_are_not_said_to_gather(world, tissue):
    data = ad.read_h5ad(tissue)
    rng = np.random.default_rng(1)
    for image in IMAGES:
        at = np.flatnonzero((data.obs["imageid"] == image) & (data.obs["ct"] != "Tumor"))
        data.obs.iloc[at, data.obs.columns.get_loc("ct")] = data.obs["ct"].iloc[rng.permutation(at)].to_numpy()
    path = tissue.replace("t.h5ad", "random.h5ad")
    data.write_h5ad(path)
    eff = _run(path, _step(path, fixed=["Tumor"], replicate="patient", label="none"))
    body = results.summarize("aggregates", eff, path, _work(path))
    scored = [r for r in body["patches"]["types"] if r["beyond"] is not None]
    assert scored and all(abs(r["beyond"]) < 0.04 for r in scored)
    passing = [r for r in scored if (r["p_adjusted"] or 1) < 0.05 and r["beyond"] > 0]
    assert not passing and " p " not in headlines.text(body["headline"])


@needs
def test_every_view_draws(ran, tissue):
    eff, work = ran
    groups = {"image_groups": ["arm", "stage"]}
    c = views.context("aggregates", eff, work, groups)
    assert [v.id for v in views.offered("aggregates", c)] == ["samples", "against", "byimage", "patches", "settings",
                                                              "tissue", "table"]
    assert views.primary("aggregates", c).id == "samples"
    assert c.features[0] == "Lymphocyte" and "Tumor" not in c.features
    tissue_map = figures.draw("aggregates", eff, tissue, work, "tissue")
    assert tissue_map["scatter"]["color"] == "patches"
    for view, opts, words in (("samples", {}, ("Lymphocyte", "patient")), ("against", {}, ("Lymphocyte", "chance")),
                              ("against", {"image_group": "arm", "feature": "Macrophage"}, ("yes", "Macrophage")),
                              ("against", {"image_group": "stage"}, ("III",)), ("byimage", {}, ("P00_0", "Tumor")),
                              ("byimage", {"patch_value": "beyond", "image_group": "arm"}, ("Lymphocyte",)),
                              ("byimage", {"patch_value": "patches", "image_group": "stage"}, ("Patches",)),
                              ("patches", {}, ("Lymphocyte", "each dot one patch")),
                              ("settings", {}, ("this step", "22.5 \\u00b5m", "Purity"))):
        drawn = figures.draw("aggregates", eff, tissue, work, view, opts, groups)
        shown = _shown(drawn)
        assert not drawn.get("error"), drawn.get("error")
        assert all(w in shown for w in words) and "::" not in shown, (view, opts, words)
    rows = figures.draw("aggregates", eff, tissue, work, "samples")["figure"]["layout"]["yaxis"]["ticktext"]
    assert rows[0] == "Lymphocyte" and "Tumor" not in rows  # held in place: never compared with chance


@needs
def test_how_to_read_this_says_the_test_and_what_it_cannot(ran, tissue):
    eff, work = ran
    body = results.summarize("aggregates", eff, tissue, work)
    for view, opts, words in (("samples", {}, "points above chance"), ("against", {}, "above the line"),
                              ("byimage", {}, "Above chance takes that out"), ("patches", {}, "The largest patch"),
                              ("settings", {}, "of 15 settings"), ("tissue", {"image": "P01_0"}, "in P01_0")):
        said = json.dumps(reading.in_result("aggregates", view, body, opts=opts, mode="imaging"), default=str,
                          ensure_ascii=False)
        assert words in said and "::" not in said, (view, said)


# -- between groups of patients -----------------------------------------------------------------------------


@needs
def test_the_four_results_are_offered_and_none_is_taken_for_a_distance(ran):
    eff, work = ran
    document = _document(eff)
    roles = tools.column_roles(document, work)
    # The patch numbers are for no form: neither labels nor a measure.
    assert roles["patches"] == "aggregates" and "patches_patch" not in roles
    assert "patches_patch" not in tools.number_columns(work)
    offered = [r for r in tools.columns_for("result", roles, work) if "patches" in str(r)]
    assert {"patches", "patches_chance", "patches_density", "patches_size"} == set(offered) - {"patches_area_share"}
    assert resultpairs.part_said(document, "patches_chance") == "patches: in patches, against chance"
    assert not resultpairs.has_chance(work, "patches")


def _compare(ran, tissue, result, by, **params):
    eff, work = ran
    made = tools.effective("compare", {"by": by, "what": "result", "result": result, "replicate": "patient", **params},
                           work, _document(eff), "c2")
    for call in [*made.get("before", ()), made]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return made, results.summarize("compare", made, tissue, work)


@needs
@pytest.mark.parametrize("result", ["patches", "patches_chance", "patches_density", "patches_size"])
@pytest.mark.parametrize("by, groups", [("arm", ("yes", "no")), ("stage", ("I", "II", "III"))])
def test_groups_of_patients_are_compared(ran, tissue, result, by, groups):
    made, body = _compare(ran, tissue, result, by, **({"reference": "no"} if by == "arm" else {}))
    assert made["kwargs"]["replicateBy"] == "patient"
    text = json.dumps(body, default=str)
    assert "Lymphocyte" in text and "::" not in text and all(g in text for g in groups)
    for view in ("forest", "samples"):
        c = views.context("compare", made, _work(tissue))
        if view not in [v.id for v in views.offered("compare", c)]:
            continue
        drawn = figures.draw("compare", made, tissue, _work(tissue), view, {})
        assert not drawn.get("error") and "::" not in _shown(drawn), view
        assert "where the pair was measured" not in _shown(drawn), view
    if by == "arm" and result in ("patches", "patches_chance"):
        keys = [c["key"] for c in body["table"]["columns"]]
        rows = [dict(zip(keys, r)) for r in body["table"]["rows"]]
        lead = next(r for r in rows if "Lymphocyte" in str(r))
        assert lead["effect"] > 0 and lead["p"] < 0.05, rows  # planted: 4 clumps against 1


# -- at the size of a real study ----------------------------------------------------------------------------


@needs
def test_three_hundred_images_and_forty_types(world, tmp_path, monkeypatch):
    rng = np.random.default_rng(8)
    names = [f"Cell type {i:02d}" for i in range(40)]
    n, images = 330, [f"img{i:03d}" for i in range(300)]
    xy = rng.uniform(0, 500, (n * 300, 2))
    # Three types own a corner each; the other thirty-seven are anywhere.
    corner = np.where((xy[:, 0] < 170) & (xy[:, 1] < 170), 0, np.where((xy[:, 0] > 330) & (xy[:, 1] < 170), 1, np.where(
        (xy[:, 0] < 170) & (xy[:, 1] > 330), 2, -1)))
    types = np.where((corner >= 0) & (rng.random(len(xy)) < 0.85), corner, rng.integers(0, 40, len(xy)))
    obs = pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": np.repeat(images, n),
                        "ct": np.asarray(names)[types]})
    obs["patient"] = obs["imageid"].str[3:].astype(int).floordiv(2).map("Patient {:03d}".format)
    obs["arm"] = obs["patient"].str[-1].map(lambda d: "ABC"[int(d) % 3])
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "imageid", "patient", "arm"):
        obs[c] = obs[c].astype("category")
    path = str(tmp_path / "big.h5ad")
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["CD3"])).write_h5ad(path)
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {
        i: {"patient": p, "arm": a} for i, p, a in obs.drop_duplicates("imageid")[["imageid", "patient", "arm"]].to_numpy()})
    eff = _run(path, _step(path, radius=60, replicate="patient", label="big"))
    work = _work(path)
    body = results.summarize("aggregates", eff, path, work)
    assert body["patches"]["across"]["n"] == 150
    assert {r["key"] for r in body["patches"]["types"][:3]} == set(names[:3])
    assert "3 of" not in body["headline"]["strong"] and "is furthest above chance" in body["headline"]["strong"]
    for view, opts in (("samples", {}), ("against", {"image_group": "arm"}), ("byimage", {"image_group": "arm"}),
                       ("patches", {}), ("settings", {})):
        drawn = figures.draw("aggregates", eff, path, work, view, opts, {"image_groups": ["arm"]})
        assert not drawn.get("error"), (view, drawn.get("error"))
    ticks = figures.draw("aggregates", eff, path, work, "samples")["figure"]["layout"]["yaxis"]["ticktext"]
    assert len(ticks) <= views.PATCH_ROWS


@needs
def test_no_patch_anywhere_is_said_and_the_run_stands(world, tissue):
    eff = _run(tissue, _step(tissue, purity=95, radius=45, min_patch=5000, replicate="patient", label="nothing"))
    work = _work(tissue)
    body = results.summarize("aggregates", eff, tissue, work)
    assert "No cell's neighborhood is filled" in headlines.text(body["headline"])
    c = views.context("aggregates", eff, work)
    for view in views.offered("aggregates", c):
        if view.id != "table":
            drawn = figures.draw("aggregates", eff, tissue, work, view.id)
            assert not drawn.get("error"), (view.id, drawn.get("error"))


def test_patches_of_a_named_column_take_the_colors_its_groups_have(tmp_path):
    from plexora.plugins.scimap.server import notebooks, palette

    work = {"path": str(tmp_path / "w.h5ad"), "columns": [
        {"name": "ct", "kind": "category", "categories": ["B", "T", "Tumor"],
         "colors": {"B": "#0072B2", "T": "#E69F00", "Tumor": "#009E73"}},
        {"name": "ct_named", "kind": "category", "categories": ["Lymphocyte", "Tumor"],
         "colors": {"Lymphocyte": "#111111", "Tumor": "#222222"}},
        {"name": "agg", "kind": "category", "categories": ["Lymphocyte", "Tumor", palette.NO_PATCH],
         "colors": {"Lymphocyte": "#111111", "Tumor": "#222222", palette.NO_PATCH: "#333333"}}]}
    document = {"cells": [
        {"tool": "name_groups", "run": {"status": "done", "effective": {"kwargs": {
            "fromColumn": "ct", "toColumn": "ct_named", "rename": {"Lymphocyte": ["B", "T"]}}}}},
        {"tool": "aggregates", "run": {"status": "done", "effective": {"inputs": {"source": "ct_named"}, "label": "agg"}}}]}
    colors = {c["name"]: c["colors"] for c in notebooks._inherit_colors(document, work)["columns"]}
    assert colors["agg"] == {"Lymphocyte": "#0072B2", "Tumor": "#009E73", palette.NO_PATCH: palette.KEEP_COLOR}
    assert palette.colors(work["path"], "agg")["Lymphocyte"] == "#0072B2"


def test_who_is_in_the_patches_is_a_bar_each_when_there_are_too_many_images_to_tell_apart(ran, tissue):
    eff, work = ran[0], ran[1]
    label = eff["label"]
    split = tools.effective("composition", {"source": "ct", "split_by": label}, work, _document(eff), "c2")
    assert split["kwargs"]["exclude"][-1] == "non-significant"  # the cells in no patch are no place of their own
    c = views.context("composition", split, work)
    drawn = figures.draw("composition", split, tissue, work, "stacked")
    if len(c.categories(label)) * len(c.images) > views.SPLIT_BARS:
        assert drawn["title"].endswith(", images pooled")
    text = json.dumps(drawn["figure"])
    assert "In no patch" in text and "non-significant" not in text
    one = views.spec("composition", views.find("composition", "stacked", c), c, {"images": [c.images[0]]})
    assert one["kwargs"]["groupBy"] == "imageid" and one["title"].endswith(", image by image")
