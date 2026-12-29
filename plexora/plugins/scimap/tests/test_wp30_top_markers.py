"""WP30: one picker for top markers, Find markers in one statistic, the heatmap's words on the download,
the gated dot plot's size key and its per-image table.

Each test names the finding it covers. The file-backed tests draw through the worktree's SCIMAP Pro.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, headlines, notebooks, results, tools, topmarkers, views

ad = pytest.importorskip("anndata")


def _c05(tmp_path, *, log_layer=False):
    """R5/c05_top_markers.py: 6 clusters x 2,000 cells, each with its own gene; a control probe with one count
    in one cell of cluster 3, a gene with two counts in cluster 4."""
    rng = np.random.default_rng(5)
    k, n = 6, 2000
    cl = np.repeat([str(i) for i in range(k)], n)
    genes = [f"G{i}" for i in range(20)] + ["NegControlProbe_1", "rare1"]
    X = rng.poisson(2.0, (k * n, len(genes))).astype("float32")
    X[:, 20:] = 0
    for c in range(k):
        X[cl == str(c), c] = rng.poisson(6.0, n)
    X[np.where(cl == "3")[0][0], 20] = 1
    X[np.where(cl == "4")[0][:2], 21] = 1
    a = ad.AnnData(X=X, obs=pd.DataFrame({"leiden": pd.Categorical(cl), "imageid": pd.Categorical(["img1"] * (k * n))},
                                         index=[str(i) for i in range(k * n)]))
    a.var_names = genes
    if log_layer:
        a.layers["log"] = np.log1p(X)
    path = tmp_path / "c05.h5ad"
    a.write_h5ad(path)
    work = {"image_column": "imageid", "images": ["img1"], "markers": genes, "data_mode": "st-cell",
            "layers": ["X", "log"] if log_layer else ["X"]}
    return path, work


# -- one picker (INTERPRETATION-02, INTERPRETATION-R5-13) -----------------------------------------------


def test_interpretation_02_c05_top_markers_a_one_count_control_and_a_two_count_gene_never_lead(tmp_path):
    pytest.importorskip("scimappro")
    path, work = _c05(tmp_path)
    s = results.labels_summary(str(path), "leiden", work)
    tops = dict(zip([g["id"] for g in s["groups"]], s["top_markers"]))
    for c in range(6):
        assert tops[str(c)][0] == f"G{c}"
    every = {m for found in tops.values() for m in found}
    assert "NegControlProbe_1" not in every and "rare1" not in every
    # Poisson noise no longer fills the second and third chips: each group has its one gene, and says so.
    assert all(found == [f"G{c}"] for c, found in enumerate(tops[str(c)] for c in range(6)))
    assert s["top_notes"][0] == "Only 1 gene is 1.5 times higher here than in the other groups"


def test_interpretation_r5_13_the_picker_needs_an_effect_and_a_share_and_never_a_stain():
    frame = pd.DataFrame([
        # group A: CD3 3x and in 90% of cells; DNA1 higher but a stain; RARE 10x in 2% of cells.
        ("A", "CD3", 3.0, 0.9), ("A", "DNA1", 9.0, 1.0), ("A", "RARE", 1.0, 0.02), ("A", "CD20", 1.0, 0.9),
        ("B", "CD3", 1.0, 0.9), ("B", "DNA1", 2.0, 1.0), ("B", "RARE", 0.1, 0.01), ("B", "CD20", 1.05, 0.9),
    ], columns=["group", "marker", "mean", "fraction"])
    work = {"data_mode": "imaging", "markers": ["CD3", "DNA1", "RARE", "CD20"]}
    tops = topmarkers.pick(frame, n=3, work=work)
    assert tops["A"] == ["CD3"]  # not DNA1 (a stain), not RARE (2% of the group), not CD20 (1.05x)
    assert tops["B"] == []  # nothing sets B apart: an empty list, not the least-bad three
    assert topmarkers.note(tops["A"], 3, "markers") == "Only 1 marker is 1.5 times higher here than in the other groups"
    assert topmarkers.note(tops["B"], 3, "markers") == "No marker is 1.5 times higher here than in the other groups"
    # On logged values the fold is read from the difference of the means (log 1.5 is 0.405).
    logged = frame.assign(mean=[1.0, 0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0])
    assert topmarkers.pick(logged, n=3, work=work, logged=True)["A"] == ["CD3"]
    small = logged.assign(mean=[0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    assert topmarkers.pick(small, n=3, work=work, logged=True)["A"] == []


def test_computational_15_the_name_groups_summary_reads_the_log_layer_on_counts_data(tmp_path, monkeypatch):
    pytest.importorskip("scimappro")
    path, work = _c05(tmp_path, log_layer=True)
    seen = []
    real = results.scimappro_data
    monkeypatch.setattr(results, "scimappro_data", lambda fn, p, **kw: (seen.append((fn, kw.get("layer"))),
                                                                          real(fn, p, **kw))[1])
    s = results.labels_summary(str(path), "leiden", work)
    assert s["heat"]["layer"] == "log"
    assert {layer for fn, layer in seen if fn in ("heatmap", "dotplot")} == {"log"}
    a = ad.read_h5ad(path)
    expected = float(np.log1p(a.X[a.obs["leiden"] == "0", 0]).mean())
    assert s["heat"]["means"][0][0] == pytest.approx(expected, abs=1e-3)
    # Imaging reads the log layer the heatmap draws, and the main matrix only without one.
    assert results.summary_layer({"data_mode": "imaging", "layers": ["X", "log"]}) == "log"
    assert results.summary_layer({"data_mode": "imaging", "layers": ["X", "scaled"]}) is None


# -- Find markers (BIOLOGIST-R5-06, BEGINNER-R5-13, INTERPRETATION-R5-08, UX-R5-18) -----------------------


def _ranking_file(tmp_path, rows, markers, mode="st-cell"):
    frame = pd.DataFrame(rows, columns=["group", "feature", "auroc", "score", "logFC", "pctGroup"])
    groups = sorted(set(frame["group"]))
    a = ad.AnnData(X=np.zeros((len(groups), len(markers)), dtype="float32"),
                   obs=pd.DataFrame({"leiden": pd.Categorical(groups)}, index=[f"c{i}" for i in range(len(groups))]))
    a.var_names = markers
    a.uns["markers_1"] = frame
    path = tmp_path / "rank.h5ad"
    a.write_h5ad(path)
    return str(path), {"path": str(path), "markers": markers, "data_mode": mode}


def test_biologist_r5_06_one_gene_leading_five_groups_is_said_and_the_line_is_not_said_of_them(tmp_path):
    rows = []
    for g in range(7):
        lead = "MTRNR2L11" if g < 5 else f"G{g}"
        rows += [(str(g), lead, 0.91, 300.0, 2.0, 1.0), (str(g), f"K{g}", 0.7, 100.0, 1.0, 0.8)]
    path, work = _ranking_file(tmp_path, rows, ["MTRNR2L11", *[f"G{g}" for g in range(7)], *[f"K{g}" for g in range(7)]])
    body = results.markers_summary(path, "markers_1", "leiden", work, method="ttest")
    rest = body["headline"]["rest"]
    assert "MTRNR2L11 leads 5 groups: a technical gene or one population split; see Clustering." in rest
    assert body["shared_leader"] == {"feature": "MTRNR2L11", "groups": ["0", "1", "2", "3", "4"]}
    assert body["contract"]["shared_leader"] == "MTRNR2L11"
    # The hypothesis line is not said of those groups, and the offer adds a Clustering step without the gene.
    document = {"working": {"data_mode": "st-cell"},
                "cells": [{"id": "c1", "tool": "cluster", "params": {"method": "leiden", "resolution": 0.8},
                           "run": {"effective": {"label": "leiden"}}}]}
    line = {"kind": "hypothesis", "text": "Could mean: a group's top genes name its cell type."}
    said, out = notebooks._shared_leader(document, body, line)  # noqa: SLF001
    assert said["text"].endswith("Not 0, 1, 2, 3 and 4: MTRNR2L11 leads them all.")
    offer = out["notes"][-1]["offer"]
    assert offer == {"label": "Leave MTRNR2L11 out and cluster again", "tool": "cluster",
                     "params": {"method": "leiden", "resolution": 0.8, "leave_out": ["MTRNR2L11"]}}
    assert "every gene but MTRNR2L11" in out["notes"][-1]["text"]
    # Fewer than four groups: nothing said.
    assert results.shared_leader({"0": ["A"], "1": ["A"], "2": ["A"], "3": ["B"]}) is None


def test_biologist_r5_06_leaving_the_gene_out_clusters_on_every_other_feature():
    work = {"exists": True, "markers": ["MTRNR2L11", "EPCAM", "KRAS", "ACTB"], "columns": [],
            "layers": ["X", "log"], "images": ["a"], "n_cells": 600, "data_mode": "st-cell"}
    eff = tools.effective("cluster", {"leave_out": ["MTRNR2L11"]}, work, {"cells": [], "context": {}}, "c_2")
    assert eff["kwargs"]["subsetMarkers"] == ["EPCAM", "KRAS", "ACTB"]
    assert "Without MTRNR2L11" in tools.chips("cluster", eff, work)
    plain = tools.effective("cluster", {}, work, {"cells": [], "context": {}}, "c_3")
    assert "subsetMarkers" not in plain["kwargs"]


def test_beginner_r5_13_groups_no_gene_sets_apart_are_named(tmp_path):
    rows = [("0", "IGKC", 0.55, 10.0, 0.2, 0.5), ("1", "CD3", 0.9, 200.0, 2.0, 0.9),
            ("2", "LUM", 0.56, 12.0, 0.2, 0.5), ("3", "CD20", 0.88, 150.0, 2.0, 0.9)]
    path, work = _ranking_file(tmp_path, rows, ["IGKC", "CD3", "LUM", "CD20"])
    body = results.markers_summary(path, "markers_1", "leiden", work)
    assert ("No gene sets clusters 0 and 2 apart (best AUROC under 0.6): they may not be distinct cell types."
            in body["headline"]["rest"])
    assert body["weak"] == ["0", "2"]


def test_interpretation_r5_13_find_markers_never_leads_with_a_stain_a_control_or_a_rare_feature(tmp_path):
    pytest.importorskip("scimappro")  # SCIMAP Pro's own behaviour; skips without it
    rows = [("0", "DNA1", 0.95, 400.0, 1.0, 1.0), ("0", "CD31", 0.8, 100.0, 1.0, 0.9),
            ("0", "FOXP3", 0.45, -5.0, -0.2, 0.3), ("1", "CD3", 0.9, 300.0, 2.0, 0.9),
            ("1", "RARE", 0.93, 50.0, 3.0, 0.01)]
    path, work = _ranking_file(tmp_path, rows, ["DNA1", "CD31", "FOXP3", "CD3", "RARE"], mode="imaging")
    body = results.markers_summary(path, "markers_1", "leiden", work)
    assert body["tops"] == {"0": ["CD31"], "1": ["CD3"]}  # no stain, no AUROC below 0.5, no 1% feature
    st = _ranking_file(tmp_path / "..", [("0", "NegControlProbe_00017", 0.99, 9.0, 1.0, 0.9),
                                          ("0", "EPCAM", 0.8, 5.0, 1.0, 0.9)],
                       ["NegControlProbe_00017", "EPCAM"])
    assert results.markers_summary(st[0], "markers_1", "leiden", st[1])["tops"] == {"0": ["EPCAM"]}


def test_interpretation_r5_08_ux_r5_18_one_statistic_in_the_headline_and_the_bars():
    made = headlines.markers({"0": ["CD3"]}, {("0", "CD3"): 0.91}, 1, "leiden_r1", measure="AUROC",
                             method="t-test", word="gene")
    assert made["headline"]["strong"] == "Top markers of 1 cluster by AUROC"
    assert "Ranked by AUROC; the t-test only made the scores." in [n["text"] for n in made["notes"]]
    # The Top markers panels rank by AUROC by default, and name it on their axis, from 0.5.
    work = {"markers": ["CD3", "DNA1"], "columns": [{"name": "leiden", "kind": "category", "n": 2,
                                                     "categories": ["0", "1"]}], "data_mode": "imaging",
            "images": ["a"], "image_column": "imageid"}
    c = views.context("markers", {"label": "markers_1", "inputs": {"source": "leiden"}}, work)
    spec = views.spec("markers", views.find("markers", "ranked", c), c, {})
    assert spec["kwargs"]["sortBy"] == "auroc" and spec["resolved"]["hide"] == ["DNA1"]
    bars = [{"type": "bar", "name": g, "orientation": "h", "x": x, "y": y}
            for g, x, y in (("0", [0.9, 0.7, 0.45], ["CD3", "DNA1", "FOXP3"]),
                            ("1", [0.8, 0.6], ["NegControlCodeword_0531_long_name", "CD20"]))]
    fig, _ = figures.restyle({"data": bars, "layout": {}}, spec)
    kept = {t["name"]: list(t["y"]) for t in fig["data"] if t.get("type") == "bar"}
    assert kept == {"0": ["CD3"], "1": ["NegControlCodeword_0531_long_name", "CD20"]}
    layout = fig["layout"]
    assert layout["xaxis"]["range"] == [0.5, 1.0]
    assert layout["xaxis"]["title"]["text"] == "AUROC (0.5 = no difference)"
    assert layout["yaxis2"]["ticktext"][0].endswith("…") and len(layout["yaxis2"]["ticktext"][0]) == 18


def test_ux_r5_18_a_ranking_without_auroc_falls_back_to_its_score(tmp_path):
    path, _work = _ranking_file(tmp_path, [("0", "CD3", 0.9, 1.0, 1.0, 1.0)], ["CD3"])
    spec = {"fn": "rankFeatures", "kwargs": {"label": "markers_1", "sortBy": "auroc"}, "resolved": {}}
    assert figures.prepare(spec, path)["kwargs"]["sortBy"] == "auroc"
    assert figures.prepare({**spec, "kwargs": {"label": "nothing", "sortBy": "auroc"}}, path)["kwargs"]["sortBy"] \
        == "score"


# -- the heatmap and the download (INTERPRETATION-08, INTERPRETATION-R5-17) ---------------------------------


def _groups_work(markers, layers=("raw", "X")):
    return {"image_column": "imageid", "images": ["a", "b"], "markers": list(markers), "raw": True,
            "columns": [{"name": "imageid", "kind": "category", "n": 2, "categories": ["a", "b"]},
                        {"name": "kmeans", "kind": "category", "n": 3, "categories": ["0", "1", "2"]}],
            "layers": list(layers), "data_mode": "imaging", "x_column": "X_centroid", "y_column": "Y_centroid"}


def _groups_file(tmp_path, gated=False):
    rng = np.random.default_rng(1)
    n = 600
    groups = np.array([str(i % 3) for i in range(n)])
    images = np.array(["a" if i < n // 2 else "b" for i in range(n)])
    X = rng.uniform(1.0, 2.0, (n, 3)).astype("float32")
    obs = pd.DataFrame({"kmeans": pd.Categorical(groups), "imageid": pd.Categorical(images),
                        "X_centroid": rng.uniform(0, 100, n), "Y_centroid": rng.uniform(0, 100, n)},
                       index=[f"c{i}" for i in range(n)])
    a = ad.AnnData(X=X.copy(), obs=obs, var=pd.DataFrame(index=["CD3", "CD20", "KI67"]))
    a.raw = a.copy()
    if gated:
        g = np.full((n, 3), 0.2, dtype="float32")
        # Group 0: 100% CD3+ in image a, 50% in b; 25% KI67+ everywhere; CD20 nowhere.
        for i in range(n):
            if groups[i] == "0":
                g[i, 0] = 0.9 if images[i] == "a" or (i // 3) % 2 == 0 else 0.2
                g[i, 2] = 0.9 if (i // 3) % 4 == 0 else 0.2
        a.layers["gated"] = g
    path = tmp_path / "g.h5ad"
    a.write_h5ad(path)
    return path


def test_interpretation_08_the_heatmap_title_says_z_score_on_the_page():
    c = views.context("cluster", {"label": "kmeans"}, _groups_work(["CD3", "CD20"]))
    heat = views.spec("cluster", views.find("cluster", "heatmap", c), c, {})
    assert heat["title"] == "z-score of the group mean, by clusters"
    plain = views.spec("cluster", views.find("cluster", "heatmap", c), c, {"standard": "none"})
    assert plain["title"] == "Mean expression by clusters"


def test_interpretation_r5_17_the_download_has_the_pages_words(tmp_path):
    sm = pytest.importorskip("scimappro")
    path = _groups_file(tmp_path)
    c = views.context("cluster", {"label": "kmeans"}, _groups_work(["CD3", "CD20", "KI67"]))
    spec = figures.prepare(views.spec("cluster", views.find("cluster", "heatmap", c), c, {}), str(path))
    fig, _ax = figures._call(spec, str(path), returnFig=True)  # noqa: SLF001
    assert figures.download_words(fig, spec)
    labels = {a.get_xlabel() for a in fig.axes} | {a.get_ylabel() for a in fig.axes}
    assert "z-score of the group mean (each marker)" in labels and "Clusters" in labels
    assert "kmeans" not in labels and "Mean expression in group" not in labels and "Categories" not in labels
    assert any(a.get_title(loc="left") == "z-score of the group mean, by clusters" for a in fig.axes)
    # A stacked share in percent, as on the page.
    fig, _ax = sm.pl.barplot(str(path), xAxis="imageid", yAxis="kmeans", method="percent", show=False,
                             returnFig=True, verbose=False)
    assert figures.download_words(fig, {"fn": "barplot", "kwargs": {}})
    axis = next(a for a in fig.axes if "Share of its cells" in a.get_ylabel())
    assert axis.get_ylabel() == "Share of its cells (%)"
    assert axis.yaxis.get_major_formatter()(0.5, 0) == "50"
    # A violin's group axis is named, in the page's words.
    fig, _ax = sm.pl.violin(str(path), keys=["CD3"], groupBy="kmeans", show=False, returnFig=True, verbose=False)
    assert figures.download_words(fig, {"fn": "violin", "kwargs": {"groupBy": "kmeans"}})
    assert any(a.get_xlabel() == figures._column_words("kmeans") for a in fig.axes)


# -- the gated dot plot (BIOLOGIST-R5-05, INTERPRETATION-03) and its table (BIOLOGIST-09) ------------------


def test_biologist_r5_05_the_size_key_uses_the_plots_own_sizes(tmp_path):
    pytest.importorskip("scimappro")
    from scimappro.pl._interactive._render import MAX_DOT, dotDiameters

    path = _groups_file(tmp_path, gated=True)
    work = _groups_work(["CD3", "CD20", "KI67"], layers=["raw", "X", "gated"])
    entry = figures.draw("cluster", {"label": "kmeans"}, str(path), work, "dotplot", {})
    assert entry.get("figure"), entry
    data = entry["figure"]["data"]
    key = [t for t in data if t.get("meta") == figures.SIZE_KEY]
    assert len(key) == 1 and key[0]["text"] == ["25%", "50%", "100%"]
    dots = next(t for t in data if t.get("type") == "scatter" and t.get("meta") != figures.SIZE_KEY
                and t.get("visible", True) is not False)
    plotted = figures._decode(dots["marker"]["size"]).ravel()  # noqa: SLF001
    # One scale for the key and the dots: group 0 is 75% CD3+ pooled (100% in a, 50% in b), drawn at the
    # diameter the key's scale gives 75%, between its 50% and 100% dots.
    assert key[0]["marker"]["size"] == pytest.approx(list(dotDiameters([0.25, 0.5, 1.0], MAX_DOT)), abs=0.01)
    assert plotted.max() == pytest.approx(float(dotDiameters([0.75], MAX_DOT)[0]), abs=0.3)
    assert key[0]["marker"]["size"][1] < plotted.max() < key[0]["marker"]["size"][2]
    assert not any(t.get("x") == [None] for t in data)  # no plotly legend symbols, which cap at 16 px
    layout = entry["figure"]["layout"]
    assert layout["xaxis"]["tickangle"] == -45
    assert any(a.get("text") == "above the gate" for a in layout.get("annotations") or [])
    # The Layer field reads the gated values, and Log is not offered: it changes nothing here.
    c = views.context("cluster", {"label": "kmeans"}, work)
    cat = views.catalogue("cluster", c)
    dot = next(v for v in cat["views"] if v["id"] == "dotplot")
    assert "gate_layer" in dot["controls"] and "layer" not in dot["controls"] and "log" not in dot["controls"]
    assert cat["controls"]["gate_layer"]["labels"]["gated"] == "gated (0.5 = gate)"
    assert dot["defaults"]["gate_layer"] == "gated"


def test_biologist_09_a_per_image_table_of_each_group_above_each_gate(tmp_path):
    pytest.importorskip("scimappro")
    path = _groups_file(tmp_path, gated=True)
    work = _groups_work(["CD3", "CD20", "KI67"], layers=["raw", "X", "gated"])
    c = views.context("cluster", {"label": "kmeans"}, work)
    assert "above_gate" in [v["id"] for v in views.catalogue("cluster", c)["views"]]
    entry = figures.draw("cluster", {"label": "kmeans"}, str(path), work, "above_gate", {})
    assert not entry.get("error"), entry
    table = entry["table"]
    assert [col["label"] for col in table["columns"]] == ["Image", "Clusters", "% CD3+", "% CD20+", "% KI67+"]
    rows = {(r[0], r[1]): r[2:] for r in table["rows"]}
    assert set(rows) == {(i, g) for i in ("a", "b") for g in ("0", "1", "2")}
    assert rows[("a", "0")][0] == pytest.approx(100.0)
    assert rows[("b", "0")][0] == pytest.approx(50.0, abs=2)
    assert rows[("a", "1")] == [0.0, 0.0, 0.0]
    # Not offered without gates.
    plain = views.context("cluster", {"label": "kmeans"}, _groups_work(["CD3", "CD20"]))
    assert "above_gate" not in [v["id"] for v in views.catalogue("cluster", plain)["views"]]
