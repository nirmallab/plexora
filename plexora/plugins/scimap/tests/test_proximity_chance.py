"""Proximity score against chance (user, 2026-12-26): how large the zone is follows how many of the cells there are, so
a step also says whether the types share the same spots more than that, across patients.

Chance: each type reaches as many cells of the image as it does here, wherever the others are.
"""
import inspect
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import (adapter, embedding, figures, headlines, install, notebooks, palette, reading,
                                           resultpairs, results, tools, views)

CHANCE = install.has_param("sp.spatialProximityScore", "fixed")
needs = pytest.mark.skipif(not CHANCE, reason="this SCIMAP Pro has no chance for a zone")
MEET = ["Macrophage", "T cell", "Treg"]
#: Patient -> arm, and one of three stages. The first two patients have two images.
PATIENTS = {f"P{i:02d}": ("yes" if i % 2 else "no", ("I", "II", "III")[i % 3]) for i in range(12)}
IMAGES = {f"{p}_{k}": p for i, p in enumerate(PATIENTS) for k in range(2 if i < 2 else 1)}
EDGE, STEP = 64, 20.0


def _image(rng, together):
    """One image: cells side by side, as in tissue, and sixteen places in it. Each immune type is at five of them,
    `together` of which it shares with the other two. Stroma, tumor and vessels are anywhere."""
    grid = np.stack(np.meshgrid(np.arange(EDGE), np.arange(EDGE)), -1).reshape(-1, 2)
    xy = grid * STEP + rng.uniform(-6, 6, grid.shape)
    types = rng.choice(["Stroma", "Tumor", "Vessel", *MEET], len(xy), p=[.5, .35, .09, .02, .02, .02]).astype(object)
    place, alone = rng.permutation(16), 5 - together
    for i, name in enumerate(MEET):
        for j in [*range(together), *range(together + i * alone, together + (i + 1) * alone)]:
            center = (np.array([place[j] % 4, place[j] // 4]) + 0.5) * EDGE * STEP / 4
            near = np.flatnonzero(np.hypot(*(xy - center).T) < 90)
            types[rng.choice(near, 14, replace=False)] = name
    return pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "ct": types})


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    """The three immune types share places in every patient, more of them with arm yes."""
    rng = np.random.default_rng(5)
    frames = [_image(rng, 4 if PATIENTS[p][0] == "yes" else 2).assign(imageid=i, patient=p) for i, p in IMAGES.items()]
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["arm"] = obs["patient"].map(lambda p: PATIENTS[p][0])
    obs["stage"] = obs["patient"].map(lambda p: PATIENTS[p][1])
    for c in ("ct", "imageid", "patient", "arm", "stage"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("zone") / "t.h5ad"
    ad.AnnData(rng.random((len(obs), 2)).astype("float32"), obs=obs, var=pd.DataFrame(index=["CD3", "CD68"])).write_h5ad(path)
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
    return {"exists": True, "path": path, "images": [str(i) for i in obs["imageid"].cat.categories],
            "image_column": "imageid", "n_cells": len(obs), "markers": list(data.var_names), "layers": list(data.layers),
            "uns": list(data.uns), "columns": columns, "obsm": [], "x_column": "X_centroid", "y_column": "Y_centroid",
            "coordinates": True}


def _run(path, eff):
    for step in [*(eff.get("before") or ()), eff, *(eff.get("after") or ())]:
        adapter.execute(path, step["key"], dict(step["kwargs"]), label=step.get("label"))
    return eff


def _step(tissue, **params):
    return tools.effective("proximity", {"source": "ct", "types": MEET, "radius": 60, **params}, _work(tissue),
                           {"cells": []}, "c1")


@pytest.fixture
def ran(world, tissue):
    eff = _step(tissue, replicate="patient", label="zone3")
    if "zone3" not in _work(tissue)["uns"]:
        _run(tissue, eff)
    return eff, _work(tissue)


def _shown(drawn):
    return json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str)


# -- the form and the call ----------------------------------------------------------------------------------


@needs
def test_a_step_compares_with_chance_at_four_radii_and_counts_patients(world, tissue):
    eff = _step(tissue, fixed=["Tumor"], replicate="patient")
    k = eff["kwargs"]
    assert k["proximity"] == MEET and k["fixed"] == ["Tumor"] and k["radii"] == [30, 60, 90, 120]
    after = [a for a in eff["after"] if a.get("role") != "cover"]
    assert [a["key"] for a in after] == ["tl.summarizeSamples"] * 2
    assert [a["kwargs"]["values"] for a in after] == [eff["label"] + "_overlap", eff["label"] + "_radii"]
    assert all(a["kwargs"]["replicateBy"] == "patient" and a["kwargs"]["nullValue"] == 0.0 for a in after)
    chips = tools.chips("proximity", eff, _work(tissue))
    assert "Against chance, Tumor held in place" in chips and "No test" not in chips


@needs
def test_all_of_them_held_in_place_is_refused(world, tissue):
    with pytest.raises(ValueError, match="Leave at least one"):
        _step(tissue, fixed=MEET)
    with pytest.raises(ValueError, match="Nobody"):
        _step(tissue, fixed=["Nobody"])
    # Two of three may be: the third is compared with where they are.
    assert _step(tissue, fixed=MEET[:2])["kwargs"]["fixed"] == MEET[:2]


def test_a_scimap_pro_without_it_shows_the_shares_alone(world, tissue, monkeypatch):
    """SCIMAP Pro 0.1.47: the score as before, and none of the new settings or views."""
    has = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: False if key == "sp.spatialProximityScore" and name in (
        "overlap", "fixed", "radii", "minCells") else has(key, name))
    monkeypatch.setattr(install, "has_kind", lambda key, kind: False)
    eff = _step(tissue, fixed=["Tumor"], label="old")
    assert not {"fixed", "radii", "overlap"} & set(eff["kwargs"]) and not eff.get("after")
    assert "No test" in tools.chips("proximity", eff, _work(tissue))
    fields = {f["name"] for f in tools.TOOLS["proximity"]["fields"] if tools._taken(f)}  # noqa: SLF001
    assert not {"fixed", "replicate"} & fields and {"source", "types", "radius"} <= fields
    _run(tissue, {**eff, "kwargs": {**eff["kwargs"], **({"overlap": False} if CHANCE else {})}})
    work = _work(tissue)
    body = results.summarize("proximity", eff, tissue, work)
    assert body["shared"] is None and "chance" in " ".join(n["text"] for n in body["notes"])
    assert "Times chance" not in [c["label"] for c in body["table"]["columns"]]
    c = views.context("proximity", eff, work)
    assert [v.id for v in views.offered("proximity", c)] == ["scores", "tissue", "table"]
    assert "tests nothing" in json.dumps(reading.in_result("proximity", "scores", body, mode="imaging"))


# -- the result -----------------------------------------------------------------------------------------------


@needs
def test_places_they_share_are_found_across_patients(ran, tissue):
    eff, work = ran
    body = results.summarize("proximity", eff, tissue, work)
    shared = body["shared"]
    whole = shared["whole"]
    assert shared["across"]["n"] == len(PATIENTS) and shared["across"]["unit"] == "patient"
    assert whole["key"] == " + ".join(MEET) and whole["log2"] > 0.2 and whole["p_adjusted"] < 0.01
    assert whole["images"] == len(IMAGES) and len(shared["pairs"]) == 3 and len(shared["radii"]) == 4
    said = headlines.text(body["headline"])
    # What was seen, against what, and no p: a zone set against chance inside an image is a lead, not a finding.
    assert said.startswith("The zone where") and "12 patients" in said and "what chance gives" in said and " p " not in said
    assert body["contract"]["chance_model"] == headlines.REACH and "p_adjusted" not in body["contract"]
    assert "::" not in json.dumps([body["headline"], body["notes"], body["table"]], default=str)
    keys = [c["key"] for c in body["table"]["columns"]]
    row = dict(zip(keys, body["table"]["rows"][0]))
    one = shared["images"][row["image"]]
    assert row["times"] == pytest.approx(2 ** one["log2"], rel=0.01)
    assert row["expected"] == pytest.approx(100 * one["expected"] / one["cells"], abs=0.01)


@needs
def test_types_that_do_not_seek_each_other_are_not_said_to_meet(world, tissue):
    """The same images with every label handed out at random: as many of each, nowhere in particular."""
    data = ad.read_h5ad(tissue)
    rng = np.random.default_rng(1)
    for image in IMAGES:
        at = np.flatnonzero(data.obs["imageid"] == image)
        data.obs.iloc[at, data.obs.columns.get_loc("ct")] = data.obs["ct"].iloc[rng.permutation(at)].to_numpy()
    path = tissue.replace("t.h5ad", "random.h5ad")
    data.write_h5ad(path)
    eff = _run(path, _step(path, replicate="patient", label="none"))
    body = results.summarize("proximity", eff, path, _work(path))
    whole = body["shared"]["whole"]
    # How often random labels pass is measured in SCIMAP Pro's own tests; here, that they are read as what they are.
    assert abs(whole["log2"]) < 0.1
    found = whole["p_adjusted"] < 0.05 and whole["log2"] > 0
    # Whatever the test across them gave (`found`), the line is what was seen and gives no p.
    assert found in (True, False) and body["headline"]["strong"].startswith("The zone where")
    assert " p " not in headlines.text(body["headline"])


@needs
def test_every_view_draws(ran, tissue):
    eff, work = ran
    c = views.context("proximity", eff, work, {"image_groups": ["arm", "stage"]})
    assert [v.id for v in views.offered("proximity", c)] == ["samples", "against", "byradius", "scores", "tissue", "table"]
    assert views.primary("proximity", c).id == "samples"
    tissue_map = figures.draw("proximity", eff, tissue, work, "tissue")
    assert tissue_map["scatter"]["color"] == "zone3_zone"
    for view, opts, words in (("samples", {}, ("All 3 together", "Macrophage + T cell", "patient")),
                              ("against", {}, ("chance",)), ("against", {"image_group": "arm"}, ("yes", "no")),
                              ("against", {"image_group": "stage"}, ("III",)),
                              ("byradius", {}, ("All 3 together", "Radius", "this step")), ("scores", {}, ("P00_0",))):
        drawn = figures.draw("proximity", eff, tissue, work, view, opts, {"image_groups": ["arm", "stage"]})
        shown = _shown(drawn)
        assert not drawn.get("error"), drawn.get("error")
        assert all(w in shown for w in words) and "::" not in shown, (view, opts, words)


@needs
def test_the_shares_open_with_the_largest_zone_and_say_what_they_are_of(ran, tissue):
    eff, work = ran
    figure = figures.draw("proximity", eff, tissue, work, "scores")["figure"]
    assert [t["name"] for t in figure["data"]] == ["Of all cells", "Of the chosen types' cells"]
    ticks = figure["layout"]["xaxis"].get("ticktext") or figure["data"][0]["x"]
    shares = results._uns_frame(tissue, "zone3")["Proximity Volume"]  # noqa: SLF001
    assert str(ticks[0]) == str(shares.idxmax())


def test_plots_over_images_can_stand_them_by_group():
    """The page passes the groups to every tool with such a plot; Hotspots and this one were left out."""
    assert {"hotspots", "proximity", "distance"} <= set(views.BY_IMAGE_GROUPS)
    assert "views.BY_IMAGE_GROUPS" in inspect.getsource(notebooks._figure_inputs)  # noqa: SLF001


@needs
def test_a_zone_takes_the_colors_its_types_have(ran, tissue):
    obs = ad.read_h5ad(tissue, backed="r").obs
    held = palette.settle("", [{"name": n, "categories": [str(v) for v in obs[n].cat.categories],
                                "colors": palette.colors(tissue, n)} for n in ("ct", "zone3_zone")])
    own, zone = held["ct"], held["zone3_zone"]
    assert {t: zone[t] for t in MEET} == {t: own[t] for t in MEET}
    assert set(zone) == {*MEET, "other type", "outside"} and len(set(zone.values())) == 5
    legend = embedding.legend(ran[1], "zone3_zone", next(iter(IMAGES)))
    assert legend["categories"] == [*MEET, "other type", "outside"] and legend["title"] == "Zone"


@needs
def test_how_to_read_this_says_the_test_and_what_it_cannot(ran, tissue):
    eff, work = ran
    body = results.summarize("proximity", eff, tissue, work)
    for view, words in (("samples", "what chance gives"), ("against", "above the line"), ("byradius", "of 4 radii"),
                        ("scores", "Against chance takes that out")):
        said = json.dumps(reading.in_result("proximity", view, body, mode="imaging"), default=str, ensure_ascii=False)
        assert words in said and "::" not in said, (view, said)


# -- between groups of patients -----------------------------------------------------------------------------


def _document(eff):
    return {"cells": [{"id": "c1", "tool": "proximity", "run": {"status": "done", "effective": eff}}]}


def _compare(ran, tissue, result, by, **params):
    eff, work = ran
    made = tools.effective("compare", {"by": by, "what": "result", "result": result, "replicate": "patient", **params},
                           work, _document(eff), "c2")
    for call in [*made.get("before", ()), made]:
        adapter.execute(tissue, call["key"], dict(call["kwargs"]), label=call.get("label"))
    return made, results.summarize("compare", made, tissue, work)


@needs
def test_the_zone_and_the_zone_against_chance_are_offered(ran):
    eff, work = ran
    document = _document(eff)
    offered = tools.columns_for("result", tools.column_roles(document, work), work)
    assert [r for r in offered if r.startswith("zone3") and r != "zone3_area_share"] == ["zone3", "zone3_overlap"]
    assert resultpairs.part_said(document, "zone3_overlap") == "zone3: the zone, against chance"


@needs
@pytest.mark.parametrize("by, groups", [("arm", ("yes", "no")), ("stage", ("I", "II", "III"))])
def test_groups_of_patients_are_compared_against_chance(ran, tissue, by, groups):
    made, body = _compare(ran, tissue, "zone3_overlap", by, **({"reference": "no"} if by == "arm" else {}))
    assert made["kwargs"]["replicateBy"] == "patient"
    text = json.dumps(body, default=str)
    assert "All 3 together" in text and "::" not in text and all(g in text for g in groups)
    for view in ("forest", "samples"):
        c = views.context("compare", made, _work(tissue))
        if view not in [v.id for v in views.offered("compare", c)]:
            continue
        drawn = figures.draw("compare", made, tissue, _work(tissue), view, {})
        assert not drawn.get("error") and "::" not in _shown(drawn), view
        assert "where the pair was measured" not in _shown(drawn), view
    if by == "arm":
        keys = [c["key"] for c in body["table"]["columns"]]
        rows = [dict(zip(keys, r)) for r in body["table"]["rows"]]
        whole = next(r for r in rows if "All 3 together" in str(r))
        assert whole["effect"] > 0 and whole["p"] < 0.05, rows  # planted: 4 shared places of 5 against 2


@needs
@pytest.mark.parametrize("by", ["arm", "stage"])
def test_the_shares_are_still_compared(ran, tissue, by):
    _made, body = _compare(ran, tissue, "zone3", by)
    assert "::" not in json.dumps(body, default=str)


# -- at the size of a real study ----------------------------------------------------------------------------


@needs
def test_three_hundred_images_and_forty_types(world, tmp_path, monkeypatch):
    """Eight types chosen of forty in 300 images: 28 pairs and the whole set, still a page that reads."""
    rng = np.random.default_rng(8)
    names = [f"Cell type {i:02d}" for i in range(40)]
    n, images = 330, [f"img{i:03d}" for i in range(300)]
    obs = pd.DataFrame({"X_centroid": rng.uniform(0, 500, n * 300), "Y_centroid": rng.uniform(0, 500, n * 300),
                        "imageid": np.repeat(images, n), "ct": rng.choice(names[:8] * 12 + names, n * 300)})
    obs["patient"] = obs["imageid"].str[3:].astype(int).floordiv(2).map("Patient {:03d}".format)
    obs["arm"] = obs["patient"].str[-1].map(lambda d: "ABC"[int(d) % 3])
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "imageid", "patient", "arm"):
        obs[c] = obs[c].astype("category")
    path = str(tmp_path / "big.h5ad")
    ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["CD3"])).write_h5ad(path)
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {
        i: {"patient": p, "arm": a} for i, p, a in obs.drop_duplicates("imageid")[["imageid", "patient", "arm"]].to_numpy()})
    eff = _run(path, _step(path, types=names[:8], radius=120, replicate="patient", label="big"))
    work = _work(path)
    body = results.summarize("proximity", eff, path, work)
    assert body["shared"]["across"]["n"] == 150 and len(body["shared"]["pairs"]) == 28
    for view, opts in (("samples", {}), ("against", {"image_group": "arm"}), ("byradius", {}), ("scores", {})):
        drawn = figures.draw("proximity", eff, path, work, view, opts)
        assert not drawn.get("error"), (view, drawn.get("error"))
        if view in ("samples", "byradius"):
            assert "All 8 together" in _shown(drawn), view
    few = figures.draw("proximity", eff, path, work, "samples")["figure"]["layout"]["yaxis"]["ticktext"]
    assert "All 8 together" in few[0] and len(few) <= views.HOT_PAIRS


@needs
@pytest.mark.parametrize("rare_types, offered", [(["Treg"], ["samples", "scores", "tissue", "table"]),
                                                 (MEET, ["scores", "tissue", "table"])])
def test_too_few_of_a_type_everywhere_is_said_and_the_run_stands(world, tissue, rare_types, offered):
    """No image holds 20 cells of one of the types: all three have no answer, the pair that is left does. With none
    there is nothing to test, and the shares are still there."""
    data = ad.read_h5ad(tissue)
    rare = data.obs["ct"].astype(str).to_numpy()
    for image in IMAGES:
        for name in rare_types:
            at = np.flatnonzero((data.obs["imageid"] == image).to_numpy() & (rare == name))
            rare[at[10:]] = "Stroma"
    data.obs["ct"] = pd.Categorical(rare)
    for key in [k for k in data.uns if str(k).startswith("zone3")]:
        del data.uns[key]
    path = tissue.replace("t.h5ad", f"rare{len(rare_types)}.h5ad")
    data.write_h5ad(path)
    eff = _run(path, _step(path, replicate="patient", label="rare"))
    work = _work(path)
    body = results.summarize("proximity", eff, path, work)
    assert "No image holds enough of each" in headlines.text(body["headline"])
    c = views.context("proximity", eff, work)
    assert [v.id for v in views.offered("proximity", c)] == offered
    drawn = figures.draw("proximity", eff, path, work, offered[0])
    assert not drawn.get("error"), drawn.get("error")


def test_group_images_by_nothing_is_a_choice():
    """A view that starts on a group keeps "Nothing" when it is picked (it fell back to the group), and asks for it."""
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    views_js = (Path(tools.__file__).parents[1] / "static" / "scimapViews.js").read_text(encoding="utf-8")
    start = views_js.index("    const LOCAL = new Set(")
    said = views_js[start:views_js.index("    /** Find markers' panels", start)]
    ask = said + """process.stdout.write(JSON.stringify([{ image_group: "" }, { image_group: "MMR", layer: "" }, {}].map(stable)));"""
    done = subprocess.run([node, "-e", ask], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == ['{"image_group":""}', '{"image_group":"MMR"}', "{}"]
    assert 'setOpt(s.cell.id, p.id, key, v === "" && !NOTHING.has(key) ? null : v)' in views_js
    side = (Path(tools.__file__).parents[1] / "static" / "scimapInspector.js").read_text(encoding="utf-8")
    assert 'put(v === "" && !V().NOTHING.has(key) ? null : v)' in side
