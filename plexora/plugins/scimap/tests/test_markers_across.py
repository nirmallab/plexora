"""Find markers over a cohort (2026-12-26): which markers hold from patient to patient, and who carries them.

- The ranking over all cells is the one it always was. Beside it each group is compared with the rest inside every
  image, and the test across patients says which markers hold.
- A group only a few patients have is said to be so, and one no marker sets apart is not said twice.
- Across samples and In and outside read one group; a marker is seen on the tissue from any view that names it.
- The per-patient values go to Compare groups, for two groups and more.
- A SCIMAP Pro without it (0.1.47) runs the step as before, with no field or view that does nothing.
"""
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")
from plexora.plugins.scimap.server import (  # noqa: E402
    adapter, figures, headlines, install, reading, resultpairs, results, tools, views)

PATIENTS, GROUPS = 15, ("A", "B", "C")
cohort = pytest.mark.skipif(not install.markers_across(), reason="this SCIMAP Pro ranks markers over all cells only")


def cells(patients=PATIENTS, per=2, n=300, noise=4, clusters=4, seed=0):
    """OWN is cluster 0's everywhere; EVERYONE is on in every cell, more in cluster 0; SOME is cluster 0's in the patients
    of group A alone. Cluster 2 is one patient's; the last cluster is like the rest."""
    rng = np.random.default_rng(seed)
    genes = ["OWN", "EVERYONE", "SOME", "T/WO", "RARE"] + [f"noise{i}" for i in range(noise)]
    counts, frames = [], []
    for p in range(patients):
        group = GROUPS[p % 3]
        for k in range(per):
            kind = rng.choice([c for c in range(clusters) if c != 2], n)
            if p == 0:
                kind[:40] = 2
            rate = np.full((n, len(genes)), 0.8)
            rate[:, 0] = np.where(kind == 0, 4.0, 0.1)
            rate[:, 1] = np.where(kind == 0, 9.0, 4.0)
            rate[:, 2] = np.where((kind == 0) & (group == "A"), 4.0, 0.2)
            rate[:, 3] = np.where(kind == 1, 4.0, 0.2)
            rate[:, 4] = np.where(kind == 2, 5.0, 0.1)
            counts.append(rng.poisson(rate))
            frames.append(pd.DataFrame({"X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n),
                                        "leiden_r1": kind.astype(str), "imageid": f"P{p:03d}_{k}",
                                        "patient": f"P{p:03d}", "group": group}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("leiden_r1", "imageid", "patient", "group"):
        obs[c] = obs[c].astype("category")
    raw = np.vstack(counts).astype("float32")
    return ad.AnnData(raw, obs=obs, var=pd.DataFrame(index=genes), layers={"log": np.log1p(raw)})


def world_of(path, monkeypatch):
    data = ad.read_h5ad(path, backed="r")
    seen = data.obs.drop_duplicates("imageid").set_index("imageid")
    rows = {str(i): {"patient": str(r.patient), "group": str(r.group)} for i, r in seen.iterrows()}
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    monkeypatch.setattr(tools, "sample_columns", lambda document: ["patient", "group"])
    monkeypatch.setattr(tools, "replicate_for", lambda *a, **k: "patient")
    work = {"exists": True, "path": str(path), "images": list(rows), "image_column": "imageid", "data_mode": "st-cell",
            "markers": list(data.var_names), "layers": ["log", "X"], "uns": list(data.uns), "columns": [
                {"name": c, "n": data.obs[c].nunique(), "kind": "category", "categories": sorted(data.obs[c].unique())}
                for c in ("leiden_r1", "imageid", "patient", "group")]}
    return {"cells": []}, work


def run(path, monkeypatch, **params):
    document, work = world_of(path, monkeypatch)
    eff = tools.effective("markers", {"source": "leiden_r1", "label": "mk", **params}, work, document, "c1")
    for call in [*(eff.get("before") or ()), {"key": eff["key"], "kwargs": eff["kwargs"], "label": eff["label"]},
                 *(eff.get("after") or ())]:
        adapter.execute(path, call["key"], dict(call["kwargs"]), label=call["label"])
    document, work = world_of(path, monkeypatch)
    document["cells"] = [{"id": "c1", "tool": "markers", "run": {"status": "done", "effective": eff}}]
    return eff, document, work


def said_of(body):
    return body["headline"]["strong"] + body["headline"]["rest"]


def rows_of(body):
    keys = [c["key"] for c in body["table"]["columns"]]
    return {(r[0], r[2]): dict(zip(keys, r)) for r in body["table"]["rows"]}


@pytest.fixture(scope="module")
def ranked(tmp_path_factory):
    path = tmp_path_factory.mktemp("markers") / "t.h5ad"
    cells().write_h5ad(path)
    with pytest.MonkeyPatch.context() as patch:
        eff, document, _work = run(path, patch)
    return path, eff, document


@cohort
def test_a_marker_is_tested_across_patients_beside_the_same_ranking(ranked, monkeypatch, tmp_path):
    path, eff, _document = ranked
    after = eff["after"][0]
    assert eff["kwargs"]["imageId"] == "imageid" and after["optional"]
    assert after["kwargs"]["values"] == "mk" and after["kwargs"]["nullValue"] == 0.5
    assert after["kwargs"]["replicateBy"] == "patient"
    assert "Across 15 patients" in tools.chips("markers", {**eff}, world_of(path, monkeypatch)[1])
    _, work = world_of(path, monkeypatch)
    body = results.summarize("markers", eff, path, work)
    rows = rows_of(body)
    own, some = rows[("0", "OWN")], rows[("0", "SOME")]
    assert own["higher"] == own["scored"] == 15 and own["padj"] < 0.05 and own["median"] > 0.8
    # One in three patients: far above no difference over all cells, not from patient to patient.
    assert some["auroc"] > 0.55 and some["padj"] > 0.05 or some["median"] < 0.55
    assert rows[("1", "T/WO")]["higher"] == 15, "a gene with a slash in its name finds its row"
    # Cluster 2 is one patient's: nothing to test, and never 0.
    assert rows[("2", "RARE")]["scored"] == 1 and rows[("2", "RARE")]["padj"] is None
    said = said_of(body)
    assert "Cluster 2 has enough cells in only 1 of 15 patients: too few to say its markers hold across patients." in said
    assert "sets cluster 3 apart" in said and "Cluster 3 has" not in said, said
    notes = " ".join(n["text"] for n in body["notes"])
    assert "The clusters were made from these same genes" in notes and "counts cells" in notes
    assert body["contract"]["p_read"] is True and body["contract"]["across"]["n"] == 15
    # The ranking itself is what it was without the images.
    plain = adapter_rank(path, tmp_path)
    kept = results._uns_frame(path, "mk")  # noqa: SLF001
    pd.testing.assert_frame_equal(plain, kept)


def adapter_rank(path, folder):
    import shutil

    copy = folder / "plain.h5ad"
    shutil.copy(path, copy)
    adapter.execute(copy, "sc.rankFeatures", {"groupBy": "leiden_r1", "method": "ttest", "label": "alone",
                                              "layer": "log"}, label="alone")
    return results._uns_frame(copy, "alone")  # noqa: SLF001


@cohort
def test_the_reading_names_the_group_shown(ranked, monkeypatch):
    path, eff, _document = ranked
    _, work = world_of(path, monkeypatch)
    body = results.summarize("markers", eff, path, work)
    every = json.dumps(reading.in_result("markers", "ranked", body, mode="st-cell"))
    # The highest AUROC is of a cluster one patient has: said beside it.
    assert "RARE sets cluster 2 apart" in every and "in only 1 of 15 patients" in every
    assert "counts once here" not in every
    first = json.dumps(reading.in_result("markers", "samples", body, mode="st-cell"))
    assert "OWN is higher in cluster 0 in 15 of 15 patients." in first, first
    one = json.dumps(reading.in_result("markers", "samples", body, opts={"marker_group": "2"}, mode="st-cell"))
    assert "could be compared in only 1 of 15 patients" in one, one


@cohort
def test_every_view_is_drawn(ranked, monkeypatch):
    path, eff, _document = ranked
    _, work = world_of(path, monkeypatch)
    c = views.context("markers", eff, work, {})
    ids = [v.id for v in views.offered("markers", c)]
    assert ids[:6] == ["ranked", "ranked_dots", "ranked_heat", "samples", "share", "tissue"]
    assert views.primary("markers", c).id == "ranked" and c.top == "OWN" and c.replicate == "patient"
    for view, opts in (("samples", {}), ("samples", {"gene_rank": "varied"}), ("samples", {"marker_group": "2"}),
                       ("share", {}), ("share", {"only_genes": ["SOME", "OWN"], "marker_group": "1"})):
        drawn = figures.draw("markers", eff, path, work, view, opts)
        text = json.dumps({"title": drawn.get("title"), "note": drawn.get("note")})
        assert "feature" not in text and "cluster" in text, text
        assert "every other feature" not in json.dumps(drawn, default=str)
    shown = views.spec("markers", views.find("markers", "samples", c), c, {"gene_rank": "varied"})
    assert shown["kwargs"]["groups"] == ["0"] and shown["title"] == "Markers that vary most in cluster 0, patient by patient"
    where = views.find("markers", "tissue", c)
    assert views.spec("markers", where, c, {})["scatter"]["color"] == "leiden_r1"
    gene = views.spec("markers", where, c, {"gene_color": "gene", "markerA": "SOME"})
    assert gene["scatter"]["color"] == "SOME" and gene["scatter"]["layer"] == "log"
    # Over an image the map is the Image overlay, as it was.
    linked = views.context("markers", eff, work, {"linked": True})
    over = [v.id for v in views.offered("markers", linked)]
    assert "overlay" in over and "tissue" not in over


@cohort
def test_the_download_draws_the_same_views(ranked, monkeypatch, tmp_path):
    path, eff, _document = ranked
    _, work = world_of(path, monkeypatch)
    for view in ("samples", "share"):
        out = figures.export("markers", eff, path, work, view, "png", view=view, opts={})
        assert out


@cohort
@pytest.mark.parametrize("groups", [("A", "B"), GROUPS])
def test_a_marker_is_compared_between_groups_of_patients(ranked, monkeypatch, groups):
    path, _eff, document = ranked
    _, work = world_of(path, monkeypatch)
    rows = tools._sample_rows(None)  # noqa: SLF001
    if len(groups) == 2:
        monkeypatch.setattr(tools, "_sample_rows", lambda d: {
            i: {**r, "group": r["group"] if r["group"] in groups else ""} for i, r in rows.items()})
    params = {"by": "group", "what": "result", "result": "mk", "replicate": "patient",
              **({"reference": "B"} if len(groups) == 2 else {})}
    assert "mk" in tools.columns_for("result", tools.column_roles(document, work), work)
    offered = tools.value_names(document, work, "mk")
    assert "SOME in cluster 0" in offered and "T/WO in cluster 1" in offered and "noise0 in cluster 0" not in offered
    eff = tools.effective("compare", params, work, document, "c2")
    if len(groups) == 2:
        eff["kwargs"]["excludeSamples"] = sorted({r["patient"] for r in rows.values() if r["group"] not in groups})
    adapter.execute(path, eff["key"], dict(eff["kwargs"]), label=eff["label"])
    body = results.summarize("compare", eff, path, work)
    said = said_of(body)
    assert said.startswith("SOME in cluster 0: AUROC"), said
    kept = eff["display"]["result"]["leading"]
    assert kept["n"] < kept["of"] and len(eff["kwargs"]["features"]) == kept["n"]
    notes = " ".join(n["text"] for n in body["notes"])
    assert "over all cells" in notes and "other cells of the same patient" in notes
    assert "::" not in json.dumps(body["table"]) + said + notes
    drawn = json.dumps(figures.draw("compare", eff, path, work, "forest", {}), default=str)
    assert "SOME in cluster 0" in drawn and "::" not in drawn
    named = tools.effective("compare", {**params, "which": ["OWN in cluster 0"]}, work, document, "c3")
    assert named["kwargs"]["features"] == ["0::OWN"] and "leading" not in named["display"]["result"]


def test_a_marker_that_differs_nowhere_never_leads():
    pairs = {"tool": "markers", "of": "leiden_r1", "leading": {"n": 2, "of": 90}}
    assert resultpairs.name("8::HLA-A|B", pairs) == "HLA-A/B in cluster 8"
    params = {"groups": ["Healthy", "IBD"], "reference": "Healthy", "nPerGroup": [3, 6], "features": ["a", "b"],
              "replicateBy": "patient", "unitOfReplication": "patient", "canReachAlpha": True, "minP": 0.024}
    rows = [{"feature": resultpairs.name(f, pairs), "effect": e, "effectType": "hodgesLehmann", "ci_low": 0.1,
             "ci_high": 0.3, "group": "IBD", "effect_reference": "Healthy", "pval": 0.024, "pval_adj": 0.3,
             "nGroup": 6, "nReference": 3} for f, e in (("8::IFI27", 0.16), ("8::OLFM4", 0.23))]
    made = headlines.compare(rows, params, noun="markers", pairs=pairs)["headline"]
    assert made["strong"] == "No difference between the groups passes"
    assert "of 2 markers, none has" in made["rest"] and "The largest: OLFM4 in cluster 8, AUROC 0.23 higher" in made["rest"]


@cohort
def test_two_images_describe_and_do_not_test(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    cells(patients=2, per=1).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    assert not eff.get("after") and "imageId" not in eff["kwargs"]
    c = views.context("markers", eff, work, {})
    assert "samples" not in [v.id for v in views.offered("markers", c)]
    body = results.summarize("markers", eff, path, work)
    assert body["contract"]["p_read"] is False and "do not test them" in " ".join(n["text"] for n in body["notes"])


def test_a_scimappro_without_it_runs_the_step_as_before(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    cells(patients=4, per=1).write_h5ad(path)
    monkeypatch.setattr(install, "markers_across", lambda: False)
    held = install.has_param
    monkeypatch.setattr(install, "has_param", lambda key, name: False if (key, name) in (
        ("sc.rankFeatures", "imageId"), ("pl.rankFeatures", "significance")) else held(key, name))
    eff, _document, work = run(path, monkeypatch)
    field = next(f for f in tools.TOOLS["markers"]["fields"] if f["name"] == "replicate")
    assert tools._shows(field, {}, tools.TOOLS["markers"]["fields"], work) is False  # noqa: SLF001
    assert not eff.get("after") and "imageId" not in eff["kwargs"] and "replicate" not in eff["inputs"]
    body = results.summarize("markers", eff, path, work)
    assert "higher" not in [c["key"] for c in body["table"]["columns"]]
    c = views.context("markers", eff, work, {})
    ids = [v.id for v in views.offered("markers", c)]
    assert "samples" not in ids and "share" not in ids and "ranked" in ids


@cohort
def test_an_intensity_has_no_share_to_draw(ranked, monkeypatch):
    path, eff, _document = ranked
    _, work = world_of(path, monkeypatch)
    c = views.context("markers", eff, {**work, "data_mode": "imaging"}, {})
    ids = [v.id for v in views.offered("markers", c)]
    assert "samples" in ids and "share" not in ids


@cohort
def test_hundreds_of_images_and_forty_clusters(tmp_path, monkeypatch):
    path = tmp_path / "t.h5ad"
    cells(patients=100, per=2, n=400, noise=95, clusters=40).write_h5ad(path)
    eff, _document, work = run(path, monkeypatch)
    body = results.summarize("markers", eff, path, work)
    assert len(said_of(body)) < 700 and sum(len(n["text"]) for n in body["notes"]) < 900
    for view, opts in (("samples", {}), ("samples", {"gene_rank": "varied", "gene_count": 60}), ("share", {})):
        assert len(json.dumps(figures.draw("markers", eff, path, work, view, opts), default=str)) < 4_000_000, view
