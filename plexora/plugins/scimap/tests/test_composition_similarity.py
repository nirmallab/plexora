"""Cell composition's Similarity (owner, 2026-12-06): images, or the kinds of cells, compared by their composition
or by their marker profile, and images pooled by a sample column (donor, stage).

The first tests read server/views.py, figures.py and reading.py only; the draws at the end run the real SCIMAP Pro
on a small file, skipped where it is not installed.
"""

from __future__ import annotations

import numpy as np
import pytest

from plexora.plugins.scimap.server import figures, reading, views

IMAGES = ["a", "b", "c", "d", "e", "f"]
WORK = {
    "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid",
    "images": IMAGES, "markers": ["DNA1", "CD3", "CD20", "CD68"], "raw": False, "x_logged": True,
    "layers": ["raw", "X", "log"], "matrix": {"X": "log", "log": "log", "raw": "intensity"},
    "columns": [
        {"name": "imageid", "kind": "category", "n": 6, "categories": IMAGES},
        {"name": "kmeans_k4", "kind": "category", "n": 4, "categories": ["0", "1", "2", "3"]},
        {"name": "donor", "kind": "category", "n": 3, "categories": ["D1", "D2", "D3"]},
        {"name": "condition", "kind": "category", "n": 2, "categories": ["ctrl", "treated"]},
    ],
}
EFF = {"label": None, "inputs": {"source": "kmeans_k4", "by": "condition"},
       "display": {"splits": ["condition", "donor"]}}


def _ctx(work=WORK):
    return views.context("composition", EFF, work)


def _spec(opts):
    c = _ctx()
    return views.spec("composition", views.find("composition", "similarity", c), c, opts)


# -- the control and the call of each option ---------------------------------------------------------------------


def test_the_similarity_offers_compare_by_and_per_in_its_data_section():
    c = _ctx()
    cat = views.catalogue("composition", c)
    sim = next(v for v in cat["views"] if v["id"] == "similarity")
    assert sim["name"] == "Similarity"
    assert sim["controls"] == ["compare", "basis", "sample", "images", "order"]
    assert sim["defaults"] == {"order": "cluster", "compare": "samples", "basis": "shares", "sample": "imageid"}
    compare, basis, per = (cat["controls"][k] for k in ("compare", "basis", "sample"))
    assert compare["type"] == basis["type"] == "segment" and compare["section"] == basis["section"] == "data"
    # The step's kinds in words ("Clusters"), never the column's key.
    assert [x["label"] for x in compare["choices"]] == ["Images", "Clusters"]
    assert [x["label"] for x in basis["choices"]] == ["Composition", "Markers"]
    # Only a sample column with 3 values or more and fewer than the images pools them: donor, not condition.
    assert per["choices"] == ["imageid", "donor"] and per["labels"] == {"imageid": "Image", "donor": "Donor"}
    assert {"compare", "basis", "sample"} <= views._KEYS
    assert views.clean_opts({"compare": "kinds", "basis": "markers", "sample": "donor"}) == {
        "compare": "kinds", "basis": "markers", "sample": "donor"}


def test_per_is_left_out_where_no_sample_column_can_pool_the_images():
    work = dict(WORK, columns=[col for col in WORK["columns"] if col["name"] != "donor"])
    c = views.context("composition", {**EFF, "display": {"splits": ["condition"]}}, work)
    sim = next(v for v in views.catalogue("composition", c)["views"] if v["id"] == "similarity")
    assert "sample" not in sim["controls"] and "compare" in sim["controls"]


def test_images_by_composition_is_the_call_it_was():
    spec = _spec({})
    assert spec["fn"] == "correlation" and spec["title"] == "Images by composition"
    assert spec["kwargs"] == dict(by="group", groupBy="imageid", condition="kmeans_k4", normalize=True, layer=None,
                                  subsetGroups=None, clusterRows=True, clusterColumns=True)
    narrowed = _spec({"images": ["a", "b", "c"], "order": "name"})["kwargs"]
    assert narrowed["subsetGroups"] == ["a", "b", "c"] and narrowed["clusterRows"] is False


def test_a_sample_column_pools_each_values_cells():
    spec = _spec({"sample": "donor", "images": ["a", "b"]})
    assert spec["title"] == "Donors by composition"
    # The image picker narrows images, not donors.
    assert spec["kwargs"]["groupBy"] == "donor" and spec["kwargs"]["subsetGroups"] is None
    # A column that cannot pool them (2 values) falls back to the image.
    assert _spec({"sample": "condition"})["kwargs"]["groupBy"] == "imageid"


def test_kinds_by_where_they_occur_correlate_each_kinds_share_across_images():
    spec = _spec({"compare": "kinds", "images": ["a", "b", "c", "d"]})
    assert spec["title"] == "Clusters by where they occur"
    kw = spec["kwargs"]
    assert kw["by"] == "marker" and kw["layer"] is None
    assert kw["_table"] == {"of": "shares", "rows": "imageid", "columns": "kmeans_k4", "subset": ["a", "b", "c", "d"]}
    text = figures.call_text(spec)
    assert text.splitlines()[0].startswith("table = sm.pl.barplot(adata, xAxis='imageid', yAxis='kmeans_k4', "
                                           "method='percent', subsetXAxis=['a', 'b', 'c', 'd'], returnData=True)")
    assert "sm.pl.correlation(ad.AnnData(table), by='marker', layer=None" in text.splitlines()[1]
    assert _spec({"compare": "kinds", "sample": "donor"})["kwargs"]["_table"]["rows"] == "donor"


def test_marker_profiles_read_the_heatmaps_layer_without_stains():
    spec = _spec({"compare": "kinds", "basis": "markers"})
    assert spec["title"] == "Clusters by marker profile"
    table = spec["kwargs"]["_table"]
    assert table == {"of": "means", "rows": "markers", "columns": "kmeans_k4", "layer": "log", "log": False,
                     "markers": ["CD3", "CD20", "CD68"], "subset": None}
    assert views.default_reading(_ctx()) == ("log", False)
    images = _spec({"basis": "markers", "images": ["a", "b", "c"]})
    assert images["title"] == "Images by marker profile"
    assert images["kwargs"]["_table"]["columns"] == "imageid" and images["kwargs"]["_table"]["subset"] == ["a", "b", "c"]
    assert "sm.pl.heatmap(adata, groupBy='kmeans_k4', standardScale=" in figures.call_text(spec)


def test_a_spatial_transcriptomics_profile_says_genes():
    work = dict(WORK, data_mode="st-cell")
    c = views.context("composition", EFF, work)
    view = views.find("composition", "similarity", c)
    assert views.spec("composition", view, c, {"basis": "markers"})["title"] == "Samples by gene profile"


# -- the note and the hover ---------------------------------------------------------------------------------------


def test_the_note_says_how_images_are_summarised_and_when_they_are_too_few():
    c = _ctx()
    view = views.find("composition", "similarity", c)
    assert figures._pooling_note(view, c, {}, {}, "6 x 6, Pearson", "") == "6 x 6, Pearson · Image by image"
    kinds = figures._pooling_note(view, c, {}, {"compare": "kinds"}, "", "")
    assert kinds == "One share per image, across 6 images"
    few = figures._pooling_note(view, c, {}, {"compare": "kinds", "images": ["a", "b", "c", "d"]}, "", "")
    assert few.endswith("4 images: too few for a stable correlation")
    assert figures._pooling_note(view, c, {}, {"sample": "donor"}, "", "") == "Each donor's cells pooled"
    profile = figures._pooling_note(view, c, {}, {"compare": "kinds", "basis": "markers"}, "", "")
    assert profile == "Reads the log layer (log1p values) · The cells of 6 images pooled"


def test_the_hover_names_the_pair_and_what_is_compared():
    c = _ctx()
    c.names = {"kmeans_k4": {"1": "T cells"}}
    fig = {"data": [{"type": "heatmap", "x": ["0", "1"], "y": ["0", "1"], "z": [[1, 0.4], [0.4, 1]],
                     "customdata": [[[1], [0.4]], [[0.4], [1]]], "hovertemplate": "row: %{y}<br>column: %{x}"}],
           "layout": {}}
    figures.similarity_hover(fig, c, figures.similar_of(c, {"compare": "kinds"}))
    trace = fig["data"][0]
    assert trace["text"][0][1] == "cluster 0 and cluster 1 (T cells)"
    assert trace["hovertemplate"] == "%{text}<br>Correlation of their shares across images: %{z:.2f}<extra></extra>"
    assert "row" not in trace["hovertemplate"] and "customdata" not in trace
    fig["data"][0].update(x=["D1", "D2"], y=["D1", "D2"])
    figures.similarity_hover(fig, c, figures.similar_of(c, {"sample": "donor"}))
    assert fig["data"][0]["text"][1][0] == "D2 and D1"
    assert "Correlation of their compositions" in fig["data"][0]["hovertemplate"]
    figures.similarity_hover(fig, c, figures.similar_of(c, {"basis": "markers"}))
    assert "Correlation of their marker profiles" in fig["data"][0]["hovertemplate"]


# -- How to read this and In your result --------------------------------------------------------------------------


def test_each_option_has_its_reading_entry_and_the_sidebar_shows_them_titled():
    assert reading.check("composition") == []
    for option in ("samples", "kinds", "profile"):
        entry = reading.for_view("composition", "similarity", "imaging", option=option)
        assert entry["question"] and entry["patterns"] and "options" not in entry, option
    kinds = reading.for_view("composition", "similarity", "imaging", option="kinds")
    assert "100%" in kinds["note"]["observed"] and "4 or fewer images" in kinds["note"]["observed"]
    every = reading.for_view("composition", "similarity", "imaging")
    sees = [p["see"] for p in every["patterns"]]
    assert sees[0] == "Images by composition: images cluster by condition."
    assert any(s.startswith("Cell types by where they occur: ") for s in sees)
    assert any(s.startswith("Cell types by marker profile: ") for s in sees)
    # The caveats sit in the note every option shows.
    assert "100%" in every["note"]["observed"] and "4 or fewer images" in every["note"]["observed"]
    assert reading.SIMILARITY_OPTIONS[("kinds", "shares")] == "kinds"


def _matrix_entry(labels, z, **similar):
    return {"figure": {"data": [{"type": "heatmap", "x": labels, "y": labels, "z": z}]},
            "similar": {"compare": "kinds", "basis": "shares", "sample": "imageid", "pooled": False,
                        "unit": "image", "n": 4, "across": {"what": "image", "n": 4}, **similar}}


Z = [[1.0, 0.8, -0.6], [0.8, 1.0, -0.2], [-0.6, -0.2, 1.0]]


def test_in_your_result_reads_kinds_from_the_drawn_matrix_with_its_caveats():
    body = {"column": "kmeans_k4", "categories": ["0", "1", "2"], "images": IMAGES[:4], "pcts": [[1, 1, 1]] * 4}
    said = reading.in_result("composition", "similarity", body, entry=_matrix_entry(["0", "1", "2"], Z),
                             mode="imaging")
    texts = [s["text"] for s in said]
    assert texts[0] == "Cluster 0 and cluster 1 rise and fall together the most across images (correlation 0.80)."
    assert texts[1] == "Cluster 0 and cluster 2 go most in opposite directions (-0.60)."
    assert any("Shares add to 100%" in t for t in texts)
    assert any(t.startswith("Only 4 images:") for t in texts)
    assert said[-1]["kind"] == "hypothesis"
    assert not reading.jargon_in(said)
    many = reading.in_result("composition", "similarity", body,
                             entry=_matrix_entry(["0", "1", "2"], Z, n=12), mode="imaging")
    assert not any(s["text"].startswith("Only") for s in many)


def test_in_your_result_reads_a_marker_profile():
    body = {"column": "kmeans_k4"}
    entry = _matrix_entry(["0", "1", "2"], Z, basis="markers", across={"what": "markers", "n": 3},
                          reads="the log layer (log1p values)")
    said = reading.in_result("composition", "similarity", body, entry=entry, mode="imaging")
    texts = [s["text"] for s in said]
    assert texts[0] == "Cluster 0 and cluster 1 have the most similar marker profile (correlation 0.80)."
    assert "Each profile is a group's mean of each of 3 markers, set against the other groups." in texts
    tip = next(s["tip"] for s in said if s["text"].startswith("Each profile"))
    assert "z-score" in tip and "log layer" in tip
    assert not reading.jargon_in(said)


# -- drawn by SCIMAP Pro ------------------------------------------------------------------------------------------


@pytest.fixture()
def similarity_file(tmp_path):
    ad = pytest.importorskip("anndata")
    pytest.importorskip("scimappro")
    import pandas as pd

    rng = np.random.default_rng(3)
    n = 600
    image = np.array(IMAGES)[np.arange(n) % 6]
    donor = np.array(["D1", "D1", "D2", "D2", "D3", "D3"])[np.arange(n) % 6]
    kind = rng.choice(["0", "1", "2", "3"], size=n, p=[0.4, 0.3, 0.2, 0.1])
    obs = pd.DataFrame({"imageid": pd.Categorical(image), "donor": pd.Categorical(donor),
                        "condition": pd.Categorical(np.where(np.arange(n) % 2, "treated", "ctrl")),
                        "kmeans_k4": pd.Categorical(kind),
                        "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n)},
                       index=[f"c{i}" for i in range(n)])
    X = rng.gamma(2.0, 1.0, (n, 4)).astype("float32")
    X[:, 1] += (kind == "1") * 3.0  # CD3 marks kind 1
    adata = ad.AnnData(X=np.log1p(X), obs=obs, var=pd.DataFrame(index=["DNA1", "CD3", "CD20", "CD68"]))
    adata.layers["log"] = adata.X.copy()
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    return path


def test_the_tables_are_scimap_pros_shares_and_z_scored_means(similarity_file):
    shares = figures.similarity_table(_spec({"compare": "kinds"})["kwargs"]["_table"], str(similarity_file))
    assert list(shares.obs_names) == IMAGES and list(shares.var_names) == ["0", "1", "2", "3"]
    assert np.allclose(np.asarray(shares.X).sum(axis=1), 1.0, atol=1e-5)
    means = figures.similarity_table(_spec({"compare": "kinds", "basis": "markers"})["kwargs"]["_table"],
                                     str(similarity_file))
    assert list(means.obs_names) == ["CD3", "CD20", "CD68"] and sorted(means.var_names) == ["0", "1", "2", "3"]
    values = np.asarray(means.X)
    assert np.allclose(values.mean(axis=1), 0.0, atol=1e-5) and np.allclose(values.std(axis=1), 1.0, atol=1e-4)


@pytest.mark.parametrize("opts, title", [
    ({}, "Images by composition"),
    ({"compare": "kinds"}, "Clusters by where they occur"),
    ({"compare": "kinds", "basis": "markers"}, "Clusters by marker profile"),
    ({"basis": "markers"}, "Images by marker profile"),
    ({"sample": "donor"}, "Donors by composition"),
])
def test_every_option_draws_and_downloads(similarity_file, opts, title):
    eff = {**EFF, "label": "comp"}
    entry = figures.draw("composition", eff, str(similarity_file), WORK, "similarity", opts)
    assert not entry.get("error"), entry.get("error")
    assert entry["title"] == title and entry["similar"]["compare"] == opts.get("compare", "samples")
    trace = next(t for t in entry["figure"]["data"] if t.get("type") == "heatmap")
    assert "Correlation of their" in trace["hovertemplate"]
    data, name = figures.export("composition", eff, str(similarity_file), WORK, "similarity", "png",
                                view="similarity", opts=opts)
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and name.endswith(".png")
