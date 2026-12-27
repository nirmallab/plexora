"""Spatially variable genes over a cohort (2026-12-26): which patterns are strong, hold from patient to patient, and
are more than the place of a cell type.

- The strength ranks the genes. Whether a gene is past the control probes is tested across patients, each counted once.
- Within each cell type keeps the plain ranking beside it, and names the genes that lose their pattern.
- The step's per-image scores go to Compare groups, for two groups and more.
- A SCIMAP Pro without it (0.1.47) runs the step as before, with no field or view that does nothing.
- At hundreds of images and a thousand genes every view is still readable.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")
from scimappro._controls import record  # noqa: E402

from plexora.plugins.scimap.server import adapter, figures, headlines, install, reading, results, tools, views

PATIENTS, GROUPS = 15, ("A", "B", "C")
CONTROLS = "NegPrb"
cohort = pytest.mark.skipif(not install.variable_across(), reason="this SCIMAP Pro ranks genes one image at a time")


def slides(patients=PATIENTS, per=2, n=900, noise=6, probes=True, seed=0):
    """A band of epithelium in stroma. LINEAGE is the epithelium's, the same in all of it; AXIS rises along the band;
    LOST is patterned in group A alone."""
    rng = np.random.default_rng(seed)
    genes = ["LINEAGE", "AXIS", "LOST"] + [f"noise{i}" for i in range(noise)]
    counts, frames, controls = [], [], []
    for p in range(patients):
        group = GROUPS[p % 3]
        for k in range(per):
            xy = rng.uniform(0, 1000, (n, 2))
            band = np.abs(xy[:, 1] - 500) < 200
            kind = np.where(band, "Epithelial", "Stroma")
            high = xy[:, 0] / 1000
            rate = np.column_stack([np.where(band, 6.0, 0.3), np.where(band, 8.0 * high ** 2, 0.2),
                                    np.where(xy[:, 1] > 600, 4.0, 0.3) if group == "A" else np.full(n, 1.5),
                                    np.full((n, noise), 1.5)])
            counts.append(rng.poisson(rate))
            controls.append(rng.poisson(1.0, (n, 5)))
            frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "ct": kind,
                                        "imageid": f"P{p:03d}_{k}", "patient": f"P{p:03d}", "group": group}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("ct", "imageid", "patient", "group"):
        obs[c] = obs[c].astype("category")
    raw = np.vstack(counts).astype("float32")
    data = ad.AnnData(raw, obs=obs, var=pd.DataFrame(index=genes), layers={"log": np.log1p(raw)})
    if probes:
        data.obsm["controls"] = np.vstack(controls).astype("float32")
        names = [f"{CONTROLS}{i}" for i in range(5)]
        data.uns["scimappro"] = {"controls": record(names, ["negative"] * 5, "obsm")}
    return data


def world_of(path, monkeypatch):
    data = ad.read_h5ad(path, backed="r")
    seen = data.obs.drop_duplicates("imageid").set_index("imageid")
    rows = {str(i): {"patient": str(r.patient), "group": str(r.group)} for i, r in seen.iterrows()}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["patient", "group"])
    monkeypatch.setattr(tools, "replicate_for", lambda *a, **k: "patient")
    work = {"exists": True, "path": str(path), "images": list(rows), "image_column": "imageid", "data_mode": "st-cell",
            "markers": list(data.var_names), "layers": ["log", "X"], "uns": list(data.uns),
            "controls": {"n": 5} if "controls" in data.obsm else {}, "columns": [
                {"name": c, "n": data.obs[c].nunique(), "kind": "category", "categories": sorted(data.obs[c].unique())}
                for c in ("ct", "imageid", "patient", "group")]}
    return {"cells": []}, work


def run(path, monkeypatch, **params):
    document, work = world_of(path, monkeypatch)
    eff = tools.effective("svg", {"label": "svg", "graph": "knn", "knn": 6, **params}, work, document, "c1")
    for call in [*(eff.get("before") or ()), {"key": eff["key"], "kwargs": eff["kwargs"], "label": eff["label"]},
                 *(eff.get("after") or ())]:
        adapter.execute(path, call["key"], dict(call["kwargs"]), label=call["label"])
    document, work = world_of(path, monkeypatch)
    document["cells"] = [{"id": "c1", "tool": "svg", "run": {"status": "done", "effective": eff}}]
    return eff, document, work


def said_of(body):
    return body["headline"]["strong"] + body["headline"]["rest"]


@pytest.fixture(scope="module")
def tissue(tmp_path_factory):
    path = tmp_path_factory.mktemp("svg") / "t.h5ad"
    slides().write_h5ad(path)
    with pytest.MonkeyPatch.context() as patch:
        plain, _document, _work = run(path, patch)
    with pytest.MonkeyPatch.context() as patch:
        within, document, _work = run(path, patch, within=True, labels="ct", label="svg_in")
    document["cells"].insert(0, {"id": "c0", "tool": "svg", "run": {"status": "done", "effective": plain}})
    return path, plain, within, document


@cohort
def test_the_genes_past_the_control_probes_are_counted_across_patients(tissue, monkeypatch):
    path, eff, _within, _document = tissue
    after = eff["after"][0]["kwargs"]
    assert after["values"] == "svg_margin" and after["replicateBy"] == "patient" and after["nullValue"] == 0.0
    _, work = world_of(path, monkeypatch)
    body = results.summarize("svg", eff, path, work)
    said = said_of(body)
    assert said.startswith("Strongest patterns: LINEAGE (0.") and "the median of 15 patients" in said, said
    assert "more patterned than every control probe across 15 patients (adjusted p < 0.05)" in said, said
    # Noise is not counted, whatever its p over thousands of cells; LOST holds in a third of the patients.
    assert "2 of 9 genes" in said, said
    assert body["contract"]["p_read"] is True and body["unit"]["n"] == 15
    keys = [c["key"] for c in body["table"]["columns"]]
    rows = {r[0]: dict(zip(keys, r)) for r in body["table"]["rows"]}
    assert set(rows) == {"LINEAGE", "AXIS", "LOST", *(f"noise{i}" for i in range(6))}
    assert rows["LINEAGE"]["past"] == 15 and rows["LINEAGE"]["padj"] < 0.05
    assert rows["LOST"]["past"] < 15 and rows["LOST"]["high"] > 5 * abs(rows["LOST"]["low"])
    facts = json.dumps(reading.in_result("svg", "ranking", body, mode="st-cell"))
    assert "every control probe" in facts and "LINEAGE" in facts


@cohort
def test_a_gene_that_only_follows_its_cell_type_is_named(tissue, monkeypatch):
    path, _eff, eff, _document = tissue
    assert eff["kwargs"]["groupBy"] == "ct" and eff["inputs"]["against"] == "svg_in_all"
    assert "groupBy" not in eff["before"][-1]["kwargs"]
    _, work = world_of(path, monkeypatch)
    body = results.summarize("svg", eff, path, work)
    assert said_of(body).startswith("Strongest patterns within each cell type: AXIS (0.")
    assert "LINEAGE" in body["contract"]["followers"] and "AXIS" not in body["contract"]["followers"]
    notes = " ".join(n["text"] for n in body["notes"])
    assert "LINEAGE (" in notes and "draws where a cell type sits" in notes and "spill" in notes
    keys = [c["key"] for c in body["table"]["columns"]]
    row = dict(zip(keys, next(r for r in body["table"]["rows"] if r[0] == "LINEAGE")))
    assert abs(row["stat"]) < 0.1 * row["plain"]


@cohort
def test_every_view_is_drawn(tissue, monkeypatch):
    path, plain, within, _document = tissue
    _, work = world_of(path, monkeypatch)
    given = {"image_groups": ["group"], "labels": "ct"}
    c = views.context("svg", plain, work, given)
    assert [v.id for v in views.offered("svg", c)] == ["ranking", "images", "tissue", "table"]
    assert views.primary("svg", c).id == "ranking" and c.top == "LINEAGE" and c.replicate == "patient"
    inside = views.context("svg", within, work, given)
    assert [v.id for v in views.offered("svg", inside)] == ["ranking", "within", "images", "tissue", "table"]
    for eff, view, opts in ((plain, "ranking", {}), (plain, "ranking", {"gene_rank": "varied", "gene_count": 5}),
                            (plain, "images", {"image_group": "group"}), (within, "within", {}),
                            (within, "ranking", {"only_genes": ["AXIS"]})):
        drawn = figures.draw("svg", eff, path, work, view, opts)
        assert "features" not in json.dumps({"title": drawn.get("title"), "note": drawn.get("note")}), view
    tissue_map = views.find("svg", "tissue", c)
    assert views.spec("svg", tissue_map, c, {})["scatter"]["color"] == "LINEAGE"
    assert views.spec("svg", tissue_map, c, {"gene_color": "types"})["scatter"]["color"] == "ct"
    # No cell types: nothing to set the gene beside.
    bare = views.context("svg", plain, {**work, "columns": [x for x in work["columns"] if x["name"] != "ct"]}, {})
    entry = next(v for v in views.catalogue("svg", bare)["views"] if v["id"] == "tissue")
    assert "gene_color" not in json.dumps(entry)


@cohort
def test_without_control_probes_a_gene_is_held_against_chance(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=8, per=1, probes=False).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch, method="geary")
    after = eff["after"][0]["kwargs"]
    assert after["values"] == "svg" and after["nullValue"] == 1.0
    body = results.summarize("svg", eff, path, work)
    assert "than chance" in said_of(body) and "no control probes" in " ".join(n["text"] for n in body["notes"])
    assert "LINEAGE" in said_of(body)
    figures.draw("svg", eff, path, work, "ranking", {})


@cohort
def test_too_few_patients_are_not_tested(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=2, per=2).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    body = results.summarize("svg", eff, path, work)
    assert "Not tested" in said_of(body) or "none can pass" in said_of(body), said_of(body)
    assert body["contract"]["p_read"] is False
    figures.draw("svg", eff, path, work, "ranking", {})


@cohort
def test_one_image_describes_and_does_not_test(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=1, per=1).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    assert not eff.get("after")
    body = results.summarize("svg", eff, path, work)
    assert "genes are more patterned than every control probe." in said_of(body)
    c = views.context("svg", eff, work)
    assert "images" not in [v.id for v in views.offered("svg", c)]
    figures.draw("svg", eff, path, work, "ranking", {})


@cohort
@pytest.mark.parametrize("groups", [("A", "B"), GROUPS])
def test_groups_of_patients_are_compared(tissue, monkeypatch, groups):
    path, _plain, _within, document = tissue
    _, work = world_of(path, monkeypatch)
    roles = tools.column_roles(document, work)
    params = {"by": "group", "what": "result", "result": "svg", "replicate": "patient"}
    rows = tools._sample_rows(None)  # noqa: SLF001
    if len(groups) == 2:
        monkeypatch.setattr(tools, "_sample_rows", lambda d: {
            i: {**r, "group": r["group"] if r["group"] in groups else ""} for i, r in rows.items()})
        params["reference"] = "A"
    assert "svg" in tools.columns_for("result", roles, work)
    eff = tools.effective("compare", params, work, document, "c2")
    if len(groups) == 2:
        eff["kwargs"]["excludeSamples"] = sorted({r["patient"] for r in rows.values() if r["group"] not in groups})
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff["label"])
    body = results.summarize("compare", eff, path, work)
    # Noise is no pattern to compare: only what is past the control probes somewhere is tested, and the note says so.
    kept = eff["display"]["result"]["patterned"]
    assert set(eff["kwargs"]["features"]) >= {"LINEAGE", "AXIS", "LOST"} and kept["n"] < kept["of"] == 9
    assert "left out: no more patterned than the control probes" in " ".join(n["text"] for n in body["notes"])
    assert said_of(body).startswith("LOST: Moran's I") and "patterned genes pass" in said_of(body), said_of(body)
    assert body["unit"]["n"] == 5 * len(groups)
    named = tools.effective("compare", {**params, "which": ["noise1"]}, work, document, "c3")
    assert named["kwargs"]["features"] == ["noise1"] and "patterned" not in named["display"]["result"]


def test_a_comparison_nothing_passes_never_leads_with_a_difference():
    pairs, params = {"tool": "svg", "patterned": {"n": 2, "of": 9, "least": 3}}, {
        "groups": ["Healthy", "IBD"], "reference": "Healthy", "nPerGroup": [3, 6], "features": ["a", "b"],
        "replicateBy": "patient", "unitOfReplication": "patient", "canReachAlpha": True, "minP": 0.024}
    rows = [{"feature": f, "effect": e, "effectType": "hodgesLehmann", "ci_low": -0.3, "ci_high": 0.1, "group": "IBD",
             "effect_reference": "Healthy", "pval": p, "pval_adj": 1.0, "nGroup": 6, "nReference": 3}
            for f, e, p in (("IL12B", 0.004, 0.024), ("JCHAIN", -0.17, 0.024), ("AQP8", -0.2, 0.1))]
    # Ties at the lowest p a small cohort can reach: the largest difference first, not the first of the ties.
    assert [r["feature"] for r in headlines.rank_compare(rows, by_p=headlines.ranked_by(pairs))] == [
        "AQP8", "JCHAIN", "IL12B"]
    made = headlines.compare(rows, params, noun="genes", pairs=pairs)
    assert made["headline"]["strong"] == "No difference between the groups passes"
    assert "of 3 patterned genes, none has an adjusted p below 0.05. That does not show they are alike. The largest: " \
        "AQP8" in made["headline"]["rest"]
    one = headlines.compare(rows[:1], params, noun="genes", pairs=pairs)
    assert one["headline"]["strong"] == "IL12B: no difference shown between the groups"
    # Three a group cannot reach 0.05 at all: said first, too.
    few = headlines.compare(rows, {**params, "nPerGroup": [3, 3], "canReachAlpha": False, "minP": 0.1}, noun="genes",
                            pairs=pairs)["headline"]
    assert few["strong"] == "Too few patients to show a difference"
    assert few["rest"].startswith(". With 3 patients per group the test cannot reach p < 0.05") \
        and "The largest: AQP8" in few["rest"]
    # A gene that passes leads, whatever the size of the others.
    passes = headlines.rank_compare([*rows, {**rows[0], "feature": "KRT20", "pval_adj": 0.01}], by_p="passing")
    assert passes[0]["feature"] == "KRT20"


def test_a_scimappro_without_it_runs_the_step_as_before(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=4, per=1, n=400).write_h5ad(path)
    monkeypatch.setattr(install, "variable_across", lambda: False)
    held = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: False
                        if (key, name) == ("pl.spatiallyVariableFeatures", "significance") else held(key, name))
    document, work = world_of(path, monkeypatch)
    field = next(f for f in tools.TOOLS["svg"]["fields"] if f["name"] == "replicate")
    assert tools._shows(field, {}, tools.TOOLS["svg"]["fields"], work) is False  # noqa: SLF001
    eff, _document, work = run(path, monkeypatch, within=True, labels="ct")
    assert not eff.get("after") and "against" not in eff["inputs"] and "replicate" not in eff["inputs"]
    assert not any(call["key"] == "sp.spatiallyVariableFeatures" for call in eff.get("before") or ())
    body = results.summarize("svg", eff, path, work)
    assert body["headline"]["strong"]
    c = views.context("svg", eff, work, {"image_groups": ["group"], "labels": "ct"})
    assert [v.id for v in views.offered("svg", c)] == ["tissue", "table"]
    assert views.primary("svg", c).id == "table"
    figures.draw("svg", eff, path, work, "table", {})


def frame_of(rows):
    return pd.DataFrame([dict(zip(("value", "n", "passes", "pastControls", "pval_adj"), r[1:])) for r in rows],
                        index=[r[0] for r in rows])


def test_the_headline_never_leads_with_a_p():
    frame = frame_of([("IGKC", 0.47, 9, True, 9, 0.013), ("PIGR", 0.42, 9, True, 9, 0.013),
                      ("AQP8", 0.21, 9, False, 5, 0.09)])
    across = {"n": 9, "unit": "patient", "min_p": 0.0039, "can_reach_alpha": True, "n_tested": 3, "hits": 2}
    made = headlines.svg_cohort(frame, "Moran's I", {"nControls": 19}, across, n_images=9, unit="patient", n_units=9)
    said = made["headline"]["strong"] + made["headline"]["rest"]
    assert said == ("Strongest patterns: IGKC (0.47), PIGR (0.42), AQP8 (0.21) (the median of 9 patients). 2 of 3 genes "
                    "are more patterned than every control probe across 9 patients (adjusted p < 0.05).")
    quiet = headlines.svg_cohort(frame.assign(passes=False), "Moran's I", {"nControls": 19}, {**across, "hits": 0},
                                 n_images=9, unit="patient", n_units=9)
    assert quiet["headline"]["strong"] == "No gene is more patterned than every control probe"


@cohort
def test_hundreds_of_images_and_a_thousand_genes(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    slides(patients=100, per=2, n=150, noise=997).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch, within=True, labels="ct")
    body = results.summarize("svg", eff, path, work)
    assert len(said_of(body)) < 260 and sum(len(n["text"]) for n in body["notes"]) < 700
    assert len(body["table"]["rows"]) <= results.SVG_ROWS
    for view, opts in (("ranking", {}), ("within", {}), ("images", {"image_group": "group"})):
        drawn = figures.draw("svg", eff, path, work, view, opts)
        assert len(json.dumps(drawn, default=str)) < 4_000_000, view


def test_a_microscope_field_is_never_a_cell_label():
    """CosMx tables number the fields of a slide in `fov`, first in the file: colored as the cell types, and read
    first by every step that takes cell labels."""
    work = {"image_column": "imageid", "columns": [
        {"name": n, "kind": "category"} for n in ("imageid", "fov", "cell_type")]}
    roles = tools.column_roles({"cells": []}, work)
    assert "fov" not in roles and tools.columns_for("labels", roles) == ["cell_type"]


def test_a_ranking_without_counts_is_read_as_before(monkeypatch):
    monkeypatch.setattr(install, "variable_across", lambda: True)
    monkeypatch.setattr(results, "scimappro_data", lambda *a, **k: pd.DataFrame({"median": [.1]}))
    assert results._svg_cohort("x.h5ad", "svg", {}) is None
