"""Boundaries around one region (Edge of, 2026-12-26): which cell types stand at the edge of the tumor.

- Each cell type is held against its share of that side of the edge, tested across patients, each counted once.
- The step's per-image scores and the share of the region that is edge go to Compare groups, for two groups and more.
- A SCIMAP Pro without it (0.1.47) runs Boundaries as before, with no field that does nothing.
- At hundreds of images and forty cell types every view is still readable.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import (adapter, figures, headlines, install, palette, reading, resultpairs, results,
                                           tools, views)

PATIENTS, GROUPS = 15, ("A", "B", "C")
STEP = {"source": "zone", "focus": "Tumor", "labels": "ct", "radius": 30, "label": "edges"}
focused = pytest.mark.skipif(not install.has_param("sp.boundaryAnalysis", "focus"),
                             reason="this SCIMAP Pro has no edge of one region")


def slides(patients=PATIENTS, per=2, n=1500, types=0, seed=0):
    """Tumor disks. T cells keep clear of the edge everywhere; in group C they get inside it."""
    rng = np.random.default_rng(seed)
    others = ["T cell", "Macrophage", "Stroma"] + [f"type {i}" for i in range(types)]
    frames = []
    for p in range(patients):
        group = GROUPS[p % 3]
        for k in range(per):
            xy = rng.uniform(0, 1000, (n, 2))
            away = np.hypot(*(xy - 500).T) - rng.uniform(260, 330)
            kind = rng.choice(others, n, p=np.r_[[0.3, 0.3, 0.4], np.full(types, 0.3)] / (1 + 0.3 * types)).astype(object)
            near = (away >= 0) & (away < 30)
            kind[near & (kind == "T cell") & (rng.random(n) < 0.85)] = "Stroma"
            if group == "C":
                kind[(away < -40) & (rng.random(n) < 0.6)] = "T cell"
            kind[(away < 0) & (rng.random(n) < 0.7)] = "Tumor cell"
            frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "ct": kind,
                                        "zone": np.where(away < 0, "Tumor", np.where(xy[:, 0] < 500, "left", "right")),
                                        "imageid": f"P{p:03d}_{k}", "patient": f"P{p:03d}", "group": group}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "zone", "imageid", "patient", "group"):
        obs[c] = obs[c].astype("category")
    return ad.AnnData(np.zeros((len(obs), 1), "float32"), obs=obs, var=pd.DataFrame(index=["m"]))


def world_of(path, monkeypatch, step=STEP):
    data = ad.read_h5ad(path, backed="r")
    seen = data.obs.drop_duplicates("imageid").set_index("imageid")
    rows = {str(i): {"patient": str(r.patient), "group": str(r.group)} for i, r in seen.iterrows()}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["patient", "group"])
    monkeypatch.setattr(tools, "replicate_for", lambda *a, **k: "patient")
    work = {"exists": True, "path": str(path), "images": list(rows), "image_column": "imageid", "markers": ["m"],
            "uns": list(data.uns), "columns": [
                {"name": c, "n": data.obs[c].nunique(), "kind": "category", "categories": sorted(data.obs[c].unique())}
                for c in data.obs if c in ("ct", "zone", "imageid", "patient", "group", "edges", "edges_zone")]}
    return {"cells": []}, work


def run(path, monkeypatch, **params):
    document, work = world_of(path, monkeypatch)
    eff = tools.effective("boundary", {**STEP, **params}, work, document, "c1")
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff["label"])
    for call in eff.get("after") or ():
        adapter.execute(path, call["key"], dict(call["kwargs"]), label=call["label"])
    document, work = world_of(path, monkeypatch)
    document["cells"] = [{"id": "c1", "tool": "boundary", "run": {"status": "done", "effective": eff}}]
    return eff, document, work


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    path = tmp_path_factory.mktemp("edge") / "t.h5ad"
    slides().write_h5ad(path)
    with pytest.MonkeyPatch.context() as patch:
        eff, document, _work = run(path, patch)
    return path, eff, document


@focused
def test_the_step_tests_each_type_across_patients(tissue, monkeypatch):
    path, eff, _document = tissue
    assert eff["kwargs"]["focus"] == "Tumor"
    after = eff["after"][0]["kwargs"]
    assert after["values"] == "edges_edge" and after["replicateBy"] == "patient"
    _, work = world_of(path, monkeypatch)
    body = results.summarize("boundary", eff, path, work)
    said = body["headline"]["strong"] + body["headline"]["rest"]
    assert said.startswith("Fewer T cells just outside Tumor (0.") and "of 15 patients" in said, said
    assert "across 15 patients (adjusted p < 0.05)" in said
    assert body["contract"]["p_read"] is True and body["unit"]["n"] == 15
    notes = " ".join(n["text"] for n in body["notes"])
    assert "Tumor cell is left out" in notes and "does not say a cell is held there" in notes
    row = next(r for r in body["table"]["rows"] if r[:2] == ["T cell", "Outer edge"])
    assert row[2] < 0.5 and row[4] == 15 and row[6] < 0.05
    facts = json.dumps(reading._boundary("boundary", "edge", body, {}, {}, None))  # noqa: SLF001
    assert "Just outside Tumor: fewer" in facts and "::" not in facts
    assert "Edge of Tumor" in tools.chips("boundary", eff, work) if hasattr(tools, "chips") else True


@focused
def test_every_view_is_drawn(tissue, monkeypatch):
    path, eff, _document = tissue
    _, work = world_of(path, monkeypatch)
    c = views.context("boundary", eff, work)
    assert c.edge_of == "Tumor" and set(c.edge_types) == {"T cell", "Macrophage", "Stroma"}
    offered = [v.id for v in views.offered("boundary", c)]
    assert offered[:4] == ["edge", "depth", "images", "makeup"] and "meets" not in offered
    assert views.primary("boundary", c).id == "edge"
    for view, opts in (("edge", {}), ("edge", {"significant": False}), ("depth", {}),
                       ("depth", {"image_group": "group", "edge_types": ["T cell"]}), ("images", {}),
                       ("images", {"edge_place": "inside", "image_group": "group"}), ("makeup", {})):
        drawn = figures.draw("boundary", eff, path, work, view, opts)
        assert "::" not in json.dumps({k: v for k, v in drawn.items() if k != "call"}, default=str), view
    tissue_map = views.find("boundary", "tissue", c)
    assert views.spec("boundary", tissue_map, c, {})["kwargs"]["colorBy"] == ["edges_zone"]
    assert views.spec("boundary", tissue_map, c, {"edge_color": "types"})["kwargs"]["colorBy"] == ["ct"]
    assert palette.assign(pd.Series(["inside", "outside", "outer edge"])) == {
        k: palette.ZONES[k] for k in ("inside", "outside", "outer edge")}


@focused
@pytest.mark.parametrize("groups", [("A", "C"), GROUPS])
@pytest.mark.parametrize("result", ["edges_edge", "edges"])
def test_groups_of_patients_are_compared(tissue, monkeypatch, groups, result):
    path, _eff, document = tissue
    _, work = world_of(path, monkeypatch)
    roles = tools.column_roles(document, work)
    # The step's interface column is still a grouping, and both its tables are offered, the edge first.
    assert roles["edges"] == "regions" and roles["edges_zone"] == "details"
    assert tools.columns_for("result", roles, work) == ["edges_edge", "edges"]
    assert tools.default_choice("result", ["edges_edge", "edges"], roles, document) == "edges_edge"
    params = {"by": "group", "what": "result", "result": result, "replicate": "patient"}
    if len(groups) == 2:
        rows = tools._sample_rows(None)  # noqa: SLF001
        monkeypatch.setattr(tools, "_sample_rows", lambda d: {
            i: {**r, "group": r["group"] if r["group"] in groups else ""} for i, r in rows.items()})
        params["reference"] = "A"
    eff = tools.effective("compare", params, work, document, "c2")
    if len(groups) == 2:
        eff["kwargs"]["excludeSamples"] = sorted({r["patient"] for r in rows.values() if r["group"] not in groups})
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff["label"])
    body = results.summarize("compare", eff, path, work)
    shown = json.dumps(body, default=str)
    assert "::" not in shown and "pairs" not in body["headline"]["strong"]
    if result == "edges_edge":
        row = next(r for r in body["table"]["rows"] if r[0] == "T cell, inside")
        keys = [c["key"] for c in body["table"]["columns"]]
        assert dict(zip(keys, row))["padj" if "padj" in keys else "p"] < 0.05, body["table"]
        assert body["unit"]["n"] == 5 * len(groups)
        if len(groups) == 2:
            assert "the cells (against expected)" in shown
    else:
        assert "Tumor, edge facing outside" in shown


@focused
def test_too_few_patients_are_not_tested(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=2, per=2).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    body = results.summarize("boundary", eff, path, work)
    said = body["headline"]["strong"] + body["headline"]["rest"]
    assert "Not tested" in said or "none can pass" in said, said
    assert body["contract"]["p_read"] is False
    figures.draw("boundary", eff, path, work, "edge", {})


@focused
def test_one_image_describes_and_does_not_test(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=1, per=1).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    assert not eff.get("after")
    body = results.summarize("boundary", eff, path, work)
    assert "in this image. Not tested" in body["headline"]["rest"]
    c = views.context("boundary", eff, work)
    assert "images" not in [v.id for v in views.offered("boundary", c)]


@focused
def test_a_region_that_is_not_there_is_refused(tissue, monkeypatch):
    path, _eff, _document = tissue
    document, work = world_of(path, monkeypatch)
    with pytest.raises(ValueError, match="not in zone"):
        tools.effective("boundary", {**STEP, "focus": "Nowhere"}, work, document, "c1")


def test_a_scimappro_without_it_runs_boundaries_as_before(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=3, per=1, n=400).write_h5ad(path)
    document, work = world_of(path, monkeypatch)
    held = install.has_param
    monkeypatch.setattr(install, "has_param",
                        lambda key, name: False if name == "focus" else held(key, name))
    field = next(f for f in tools.TOOLS["boundary"]["fields"] if f["name"] == "focus")
    assert tools._shows(field, {}, tools.TOOLS["boundary"]["fields"], work) is False  # noqa: SLF001
    eff = tools.effective("boundary", STEP, work, document, "c1")
    assert "focus" not in eff["kwargs"] and not eff.get("after")
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label="edges")
    _, work = world_of(path, monkeypatch)
    body = results.summarize("boundary", eff, path, work)
    assert "of cells sit on an interface" in body["headline"]["strong"]
    c = views.context("boundary", eff, work)
    assert [v.id for v in views.offered("boundary", c)][0] == "meets"


def test_the_words_of_an_edge_score():
    read = resultpairs.describe({"cells": [{"tool": "boundary", "run": {"effective": {"label": "e"}}}]}, {}, "e_edge")
    assert read == {"tool": "boundary_edge", "chance": False}
    assert resultpairs.name("CD8 T cell::outer edge", read) == "CD8 T cell, outer edge"
    assert resultpairs.key("CD8 T cell, outer edge", read, ["CD8 T cell::outer edge"]) == "CD8 T cell::outer edge"
    assert resultpairs.effect(-1.0, read) == "0.5x the cells (against expected)"
    assert resultpairs.interval(-1.0, 1.0, read) == "0.5x to 2x"
    assert resultpairs.ends(read) == ("fewer", "more") and not resultpairs.is_share(read)


def test_the_headline_never_says_blocked():
    rows = [{"type": t, "place": p, "log_ratio": v, "more": 3, "fewer": 30, "n": 33, "p_adjusted": q}
            for t, p, v, q in (("Unknown", "outer edge", 0.6, 1e-9), ("CD4 T cell", "outer edge", -1.0, 1e-5),
                               ("Macrophage", "inner edge", 0.4, 1e-4), ("B cell", "inside", -2.0, 1e-9))]
    across = {"n": 33, "unit": "patient", "n_tested": 4, "hits": 4, "can_reach_alpha": True, "min_p": 1e-10}
    made = headlines.region_edge(rows, across, focus="Tumor", shares=[0.1, 0.2], foreign=0.25, reach=", within 60 px")
    said = made["headline"]["strong"] + made["headline"]["rest"]
    # A real cell type before "Unknown", the other side of the edge next; the whole region is not its edge.
    assert said == ("Fewer CD4 T cells just outside Tumor (0.5x expected), in 30 of 33 patients; more Macrophages just "
                    "inside Tumor (1.3x expected). 3 cell types differ at the edge across 33 patients "
                    "(adjusted p < 0.05).")
    assert "blocked" not in json.dumps(made) and "excluded" not in json.dumps(made)
    quiet = headlines.region_edge([{**r, "p_adjusted": 0.4} for r in rows], across, focus="Tumor")
    assert quiet["headline"]["strong"].startswith("No cell type stands at the edge of Tumor")


@focused
def test_hundreds_of_images_and_forty_types(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=100, per=2, n=500, types=37).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    body = results.summarize("boundary", eff, path, work)
    assert len(body["headline"]["strong"] + body["headline"]["rest"]) < 260
    assert sum(len(n["text"]) for n in body["notes"]) < 700
    c = views.context("boundary", eff, work)
    assert len(c.edge_types) == 40
    for view, opts in (("edge", {}), ("images", {"image_group": "group"}), ("depth", {}), ("makeup", {})):
        drawn = figures.draw("boundary", eff, path, work, view, opts)
        assert len(json.dumps(drawn, default=str)) < 4_000_000, view


def test_the_places_stand_from_inside_out():
    from plexora.plugins.scimap.server.results import natural

    assert natural(["outside", "inner edge", "outer edge", "inside"]) == ["inside", "inner edge", "outer edge",
                                                                          "outside"]
    assert natural(["b", "a"]) == ["a", "b"]


def test_a_step_on_a_subset_offers_the_labels_of_a_column_made_there(monkeypatch):
    """Edge of was empty ("Nothing to choose yet") on Passed quality: the page read the whole data's columns."""
    from plexora.plugins.scimap.server import notebooks

    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"patches": "aggregates", "ct": "labels"})
    subset = {"exists": True, "path": None, "markers": ["m"], "images": ["a"], "layers": [], "uns": [], "columns": [
        {"name": "patches", "kind": "category", "n": 3, "categories": ["Epithelial", "B cell", "non-significant"]},
        {"name": "ct", "kind": "category", "n": 2, "categories": ["Epithelial", "B cell"]}]}
    step = {"id": "c", "tool": "hotspots", "params": {}, "run": None, "stale": None}
    view = notebooks._cell_view(step, {"cells": [step], "context": {}}, subset, {"patches": "aggregates", "ct": "labels"})
    assert view["column_values"]["ct"] == ["Epithelial", "B cell"]
    step = {**step, "tool": "boundary"}
    view = notebooks._cell_view(step, {"cells": [step], "context": {}}, subset, {"patches": "aggregates", "ct": "labels"})
    assert view["column_values"]["patches"] == ["Epithelial", "B cell"]  # the cells in no patch are no region


def test_a_patch_has_the_color_of_its_cell_type():
    types = {"name": "ct", "categories": ["B cell", "Epithelial", "T cell"],
             "colors": {"B cell": "#111111", "Epithelial": "#222222", "T cell": "#333333"}}
    patches = {"name": "patches", "categories": ["B cell", "Epithelial", "non-significant"],
               "colors": {"B cell": "#0072B2", "Epithelial": "#C68800", "non-significant": "#009E73"}}
    for columns in ([types, patches], [patches, types]):
        got = palette.settle(None, columns)["patches"]
        assert got == {"B cell": "#111111", "Epithelial": "#222222", "non-significant": palette.KEEP_COLOR}
    # No column holds its types: its own colors, as before.
    assert palette.settle(None, [patches])["patches"]["Epithelial"] == "#C68800"
