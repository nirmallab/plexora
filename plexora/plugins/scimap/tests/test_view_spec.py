"""WP11 (proposal A8): one view spec for every panel, the page's figure and the
download; views.primary; the gated dot plot (D3); the top of each group (D4).

Each test names the finding it covers. The first half builds view specs and
restyles figures by hand; the second draws through the worktree's SCIMAP Pro on a
small file.
"""

from __future__ import annotations

import numpy as np
import pytest

from plexora.plugins.scimap.server import figures, palette, views

GROUPS = [str(i) for i in range(12)]


def _work(markers, *, mode=None, layers=None, x_logged=False, unit=None, colors=None, extra_columns=()):
    columns = [{"name": "imageid", "kind": "category", "n": 1, "categories": ["a"]},
               {"name": "kmeans", "kind": "category", "n": len(GROUPS),
                "categories": list(GROUPS), "colors": colors or {}}]
    columns += list(extra_columns)
    out = {"image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid", "images": ["a"],
           "markers": list(markers), "raw": True, "x_logged": x_logged, "columns": columns,
           "layers": layers or ["raw", "X"], "data_mode": mode}
    if unit:
        out["coordinate_unit"] = unit
    return out


def _ctx(tool, work, label=None, source="kmeans", display=None):
    return views.context(tool, {"label": label, "inputs": {"source": source}}, work, display)


def _spec(tool, view, c, opts=None):
    return views.spec(tool, views.find(tool, view, c), c, opts or {})


# -- the resolver ----------------------------------------------------------------


def test_principles_13_every_expression_panel_reads_one_layer_and_the_same_markers():
    work = _work(["DNA1", "CD3", "CD20", "CD68"], mode="st-cell", layers=["raw", "X"])
    c = _ctx("expression", work)
    heat, dots, violin = (_spec("expression", v, c) for v in ("heatmap", "dotplot", "violin"))
    # The heatmap and the dot plot read one marker list. A stain is read on imaging only, by its whole name
    # (BEGINNER-R5-07, WP29): on counts data a "DNA1" feature is a gene and stays.
    assert heat["kwargs"]["subsetMarkers"] == dots["kwargs"]["markers"] == ["DNA1", "CD3", "CD20", "CD68"]
    imaging = views._view_markers({**work, "data_mode": "imaging"})
    assert imaging == ["CD3", "CD20", "CD68"]
    # One layer and one log for all three, named on the plot.
    assert heat["kwargs"]["layer"] == dots["kwargs"]["layer"] == violin["kwargs"]["layer"] == "raw"
    assert heat["kwargs"]["_log"] is True and dots["kwargs"]["log"] is True and violin["kwargs"]["log"] is True
    assert heat["resolved"]["reads"] == dots["resolved"]["reads"] == "log1p of raw counts"


def test_principles_13_a_logged_main_matrix_or_log_layer_is_read_as_it_is():
    c = _ctx("cluster", _work(["CD3", "CD20"], x_logged=True), label="kmeans", source=None)
    heat, violin = _spec("cluster", "heatmap", c), _spec("cluster", "violin", c)
    assert heat["kwargs"]["layer"] is None and heat["kwargs"]["_log"] is None
    assert violin["kwargs"]["layer"] == "X" and violin["kwargs"]["log"] is False
    assert heat["resolved"]["reads"] == "the main matrix (log1p values)"
    st = _ctx("expression", _work(["A", "B"], mode="st-cell", layers=["raw", "X", "log"]))
    assert _spec("expression", "dotplot", st)["kwargs"]["layer"] == "log"
    assert _spec("expression", "dotplot", st)["kwargs"]["log"] is False
    # A layer chosen without a word on log: log1p follows what it holds.
    assert _spec("expression", "dotplot", st, {"layer": "raw"})["kwargs"]["log"] is True


def test_d3_interpretation_07_the_imaging_dot_plot_is_only_the_gated_one():
    plain = _ctx("expression", _work(["CD3", "CD20"]))
    assert "dotplot" not in [v.id for v in views.offered("expression", plain)]
    gated = _ctx("expression", _work(["CD3", "CD20"], layers=["raw", "X", "gated"]))
    assert "dotplot" in [v.id for v in views.offered("expression", gated)]
    spec = _spec("expression", "dotplot", gated)
    assert spec["kwargs"]["layer"] == "gated" and spec["kwargs"]["_gate"] is True and spec["kwargs"]["log"] is False
    assert spec["title"].startswith("% of cells above the gate")
    assert spec["resolved"]["reads"] == "values rescaled to the gates"
    # Counts data keeps the ordinary dot plot.
    st = _ctx("expression", _work(["A", "B"], mode="st-cell"))
    assert "_gate" not in _spec("expression", "dotplot", st)["kwargs"]


def test_owner_04_owner_05_a_step_opens_on_one_primary_view():
    work = _work(["CD3", "CD20"], layers=["raw", "X", "gated"])
    for tool in views.FAMILY:
        panels = views.default_panels(tool, _ctx(tool, work, label="kmeans"))
        assert len(panels) <= 1, tool
    assert views.primary("expression", _ctx("expression", work)).id == "heatmap"


def test_owner_04_top_markers_shows_every_group_and_narrows_to_one_on_request():
    c = _ctx("markers", _work(["CD3", "CD20"]), label="rankFeatures")
    every = _spec("markers", "ranked", c)
    assert every["kwargs"]["groups"] is None and every["title"] == "Top markers of each group"
    one = _spec("markers", "ranked", c, {"group": "3"})
    assert one["kwargs"]["groups"] == ["3"] and one["title"] == "Top markers of 3"
    # The page-drawn view (scimapMarkers.js) narrows with Groups (several at once) and switches its display
    # without the server; the one-group setting above still narrows the download.
    # One sidebar card per display (bars first, the one a step opens on), the same settings on each.
    cat = views.catalogue("markers", c)
    cards = [v for v in cat["views"] if v["kind"] == "markers"]
    assert [v["id"] for v in cards] == ["ranked", "ranked_dots", "ranked_heat"]
    assert [v["defaults"]["display"] for v in cards] == ["bars", "dots", "heat"]
    assert all({"top", "groups", "markers", "floor"} <= set(v["controls"]) and "display" not in v["controls"]
               for v in cards)
    assert views.default_panels("markers", c)[0]["view"] == "ranked"
    assert views.clean_opts({"floor": 0.7, "sort": "name"}) == {"floor": 0.7, "sort": "name"}


def test_top_markers_downloads_draw_what_the_card_shows(monkeypatch):
    from plexora.plugins.scimap.server import install

    c = _ctx("markers", _work(["CD3", "CD20", "DNA1"]), label="rankFeatures")
    c.hidden = ["DNA1"]
    opts = {"top": 3, "floor": 0.6, "sort": "name", "values": False, "groups": ["3"]}
    # An older SCIMAP Pro: bars only, nothing it does not take.
    monkeypatch.setattr(install, "has_param", lambda key, name: False)
    old = _spec("markers", "ranked_dots", c, opts)["kwargs"]
    assert set(old) == {"label", "groups", "nFeatures", "sortBy"} and old["groups"] == ["3"]
    # pl.rankFeatures(style=...): the card's display and the page's rule.
    monkeypatch.setattr(install, "has_param", lambda key, name: True)
    for view, style in (("ranked", "bar"), ("ranked_dots", "dots"), ("ranked_heat", "heatmap")):
        kw = _spec("markers", view, c, opts)["kwargs"]
        assert kw["style"] == style and kw["nFeatures"] == 3 and kw["minValue"] == 0.6
        assert kw["exclude"] == ["DNA1"] and kw["order"] == "name" and kw["showValues"] is False
        assert kw["minPct"] == 0.1 and kw["features"] is None


def test_d4_many_features_show_the_top_of_each_group_with_show_all():
    genes = [f"G{i}" for i in range(60)]
    c = _ctx("expression", _work(genes, mode="st-cell"))
    heat = _spec("expression", "heatmap", c)
    assert heat["resolved"]["top"] == {"n": 5, "of": 60}
    assert _spec("expression", "heatmap", c, {"top": 8})["resolved"]["top"]["n"] == 8
    assert _spec("expression", "heatmap", c, {"all": True})["resolved"]["top"] is None
    assert _spec("expression", "heatmap", c, {"markers": ["G1", "G2"]})["resolved"]["top"] is None
    cat = {v["id"]: v for v in views.catalogue("expression", c)["views"]}
    assert {"top", "all"} <= set(cat["heatmap"]["controls"]) and {"top", "all"} <= set(cat["dotplot"]["controls"])
    controls = views.catalogue("expression", c)["controls"]
    assert controls["all"]["label"] == "Show all genes"
    few = {v["id"]: v for v in views.catalogue("expression", _ctx("expression", _work(genes[:10], mode="st-cell")))["views"]}
    assert "top" not in few["heatmap"]["controls"] and "all" not in few["heatmap"]["controls"]
    assert views.clean_opts({"all": True}) == {"all": True}


def test_carry_over_wp09_across_radii_and_distance_titles_name_the_coordinate_unit():
    work = _work(["CD3"], unit="um")
    c = _ctx("interaction", work, label="spatialCooccurrence")
    radii = next(v for v in views.catalogue("interaction", c)["views"] if v["id"] == "radii")
    assert radii["hint"].endswith("200 µm")
    assert _spec("interaction", "radii", c)["title"].endswith("(µm)")
    assert figures.compute_call("interaction", {"inputs": {"source": "kmeans"}}, work)["unit"] == "µm"
    d = _ctx("distance", work, label="spatialDistance")
    assert _spec("distance", "matrix", d)["title"].endswith("(µm)")
    px = _ctx("interaction", _work(["CD3"]), label="spatialCooccurrence")
    assert next(v for v in views.catalogue("interaction", px)["views"] if v["id"] == "radii")["hint"].endswith("px")


def test_principles_11_named_groups_keep_the_colours_of_the_groups_they_came_from(tmp_path):
    from plexora.plugins.scimap.server import notebooks

    source = {"0": "#0072B2", "1": "#E69F00", "2": "#009E73", "3": "#CC79A7"}
    named = {"name": "kmeans_named", "kind": "category", "n": 3, "categories": ["2", "B cells", "CD4 T cells"],
             # SCIMAP Pro's rule by sorted name: a reshuffle.
             "colors": {"2": "#0072B2", "B cells": "#E69F00", "CD4 T cells": "#009E73"}}
    work = {"path": str(tmp_path / "w.h5ad"), "columns": [
        {"name": "kmeans", "kind": "category", "n": 4, "categories": ["0", "1", "2", "3"], "colors": source},
        named]}
    document = {"cells": [{"tool": "name_groups", "run": {"status": "done", "effective": {"kwargs": {
        "fromColumn": "kmeans", "toColumn": "kmeans_named",
        "rename": {"CD4 T cells": ["0"], "B cells": ["1", "3"]}}}}}]}
    out = notebooks._inherit_colors(document, work)
    got = next(col for col in out["columns"] if col["name"] == "kmeans_named")
    assert got["colors"] == {"2": "#009E73", "B cells": "#E69F00", "CD4 T cells": "#0072B2"}
    assert got["colors_from"] == "kmeans"
    assert named["colors"]["2"] == "#0072B2"  # the record passed in is not changed
    # The overlay and the embedding (palette.colors) agree with the page.
    assert palette.colors(work["path"], "kmeans_named") == got["colors"]
    # And the views pass them to SCIMAP Pro's plots.
    full = dict(_work(["CD3"]), columns=out["columns"], images=["a"])
    c = views.context("name_groups", {"label": "kmeans_named", "inputs": {"source": "kmeans"}}, full)
    assert _spec("name_groups", "violin", c)["kwargs"]["customColors"] == got["colors"]
    assert _spec("name_groups", "tissue", c)["kwargs"]["customColors"] == got["colors"]
    # A column nobody named is drawn in its colours too, the notebook's map (WP35, INTERPRETATION-R5-06), so a
    # figure showing a few of its groups does not recolour them.
    k = views.context("cluster", {"label": "kmeans"}, full)
    assert _spec("cluster", "violin", k)["kwargs"]["customColors"] == source


# -- the page's figure ----------------------------------------------------------


def test_interpretation_03_a_dot_plots_size_legend_keeps_its_sizes():
    legend = [{"type": "scatter", "mode": "markers", "x": [None], "y": [None], "name": f"{p}% expressing",
               "marker": {"size": s}} for p, s in ((25, 12.0), (50, 16.56), (100, 23.0))]
    data = [{"type": "scatter", "mode": "markers", "x": ["A", "B"], "y": [0, 1], "marker": {"size": [5.0, 23.0]}}]
    fig, _ = figures.restyle({"data": data + legend, "layout": {}}, {"fn": "dotplot", "kwargs": {}})
    # WP30: one key trace of real dots (plotly bounds a legend symbol to 16 px), the sizes as SCIMAP Pro gave.
    key = [t for t in fig["data"] if t.get("meta") == figures.SIZE_KEY]
    assert [t["marker"]["size"] for t in key] == [[12.0, 16.56, 23.0]]
    # Legend-only traces keep their size on any scatter.
    fig, _ = figures.restyle({"data": [dict(legend[0])], "layout": {}}, {"fn": "umap", "kwargs": {}})
    assert fig["data"][0]["marker"]["size"] == 12.0


def test_owner_06_a_heatmap_draws_gaps_only_when_its_cells_are_large():
    wide = {"type": "heatmap", "x": [f"G{i}" for i in range(541)], "y": ["0", "1"],
            "z": [[1.0] * 541, [2.0] * 541], "xgap": 1, "ygap": 1}
    fig, _ = figures.restyle({"data": [wide], "layout": {}}, {"fn": "heatmap", "kwargs": {}})
    assert "xgap" not in fig["data"][0] and "ygap" not in fig["data"][0]
    small = {"type": "heatmap", "x": ["CD3", "CD20"], "y": ["0", "1"], "z": [[1.0, 2.0], [3.0, 4.0]]}
    fig, _ = figures.restyle({"data": [small], "layout": {}}, {"fn": "heatmap", "kwargs": {}})
    assert fig["data"][0]["xgap"] == 1


def test_interpretation_08_a_heatmap_says_its_colour_is_a_z_score_and_names_the_group_column():
    heat = {"type": "heatmap", "x": ["CD3", "CD20"], "y": ["0", "1"], "z": [[1.0, -1.0], [-1.0, 1.0]],
            "colorbar": {"title": {"text": "Mean expression in group"}},
            "hovertemplate": "Categories: %{y}<br>Markers: %{x}<br>value: %{customdata[0]:.4g}<extra></extra>"}
    layout = {"yaxis": {"title": {"text": "Categories"}}, "xaxis": {"title": {"text": "Markers"}}}
    c = _ctx("cluster", _work(["CD3", "CD20"]), label="kmeans", source=None)
    spec = _spec("cluster", "heatmap", c)
    fig, _ = figures.restyle({"data": [heat], "layout": layout}, spec)
    trace = fig["data"][0]
    assert trace["colorbar"]["title"]["text"] == "z-score of the group mean (each marker)"
    assert fig["layout"]["yaxis"]["title"]["text"] == "kmeans"
    assert "kmeans: %{y}" in trace["hovertemplate"] and "z-score:" in trace["hovertemplate"]
    plain = _spec("cluster", "heatmap", c, {"standard": "none"})
    fig, _ = figures.restyle({"data": [dict(heat, colorbar={"title": {"text": "x"}})], "layout": {}}, plain)
    assert fig["data"][0]["colorbar"]["title"]["text"] == "Mean log1p intensities"


def test_principles_12_interpretation_06_categories_and_legends_in_natural_order():
    names = ["0", "1", "10", "11", "2", "3", "Alpha"]
    data = [{"type": "violin", "x": [n] * 3, "y": [1.0, 2.0, 3.0], "name": n} for n in names]
    fig, _ = figures.restyle({"data": data, "layout": {"xaxis": {}, "yaxis": {}}},
                             {"fn": "violin", "kwargs": {}})
    assert fig["layout"]["xaxis"]["categoryarray"] == ["0", "1", "2", "3", "10", "11", "Alpha"]
    # A category axis, so a named group is not dropped among numeric-looking ones.
    assert fig["layout"]["xaxis"]["type"] == "category"
    # SCIMAP Pro's violins stand at their names (no x of their own): the same rule.
    named = [{"type": "violin", "x": None, "y": [1.0, 2.0], "name": n} for n in ("10", "2", "Beta")]
    fig, _ = figures.restyle({"data": named, "layout": {"xaxis": {}}}, {"fn": "violin", "kwargs": {}})
    assert fig["layout"]["xaxis"]["categoryarray"] == ["2", "10", "Beta"]
    assert fig["layout"]["xaxis"]["type"] == "category"
    ranks = {t["name"]: t["legendrank"] for t in fig["data"]}
    assert ranks["2"] < ranks["10"]
    # A heatmap in natural order puts the first group at the top; features keep the spec's order.
    heat = {"type": "heatmap", "x": ["CD68", "CD3"], "y": ["10", "2", "0"], "z": [[0, 0]] * 3}
    spec = {"fn": "heatmap", "kwargs": {"clusterRows": False, "clusterColumns": False},
            "resolved": {"markers": ["CD3", "CD68"]}}
    fig, _ = figures.restyle({"data": [heat], "layout": {}}, spec)
    assert fig["layout"]["yaxis"]["categoryarray"] == ["0", "2", "10"]
    assert fig["layout"]["yaxis"]["autorange"] == "reversed"
    assert fig["layout"]["xaxis"]["categoryarray"] == ["CD3", "CD68"]
    # A clustered heatmap keeps the tree's order.
    fig, _ = figures.restyle({"data": [dict(heat)], "layout": {}},
                             {"fn": "heatmap", "kwargs": {"clusterRows": True, "clusterColumns": True}})
    assert "categoryarray" not in fig["layout"].get("yaxis", {})


def test_owner_04_the_ranking_is_laid_out_as_one_panel_per_group():
    bars = [{"type": "bar", "orientation": "h", "name": g, "visible": g == "0",
             "x": [3.0, 2.0, 1.0], "y": [f"M{g}a", f"M{g}b", f"M{g}c"]} for g in ("0", "1", "10", "2")]
    layout = {"updatemenus": [{"buttons": []}], "xaxis": {}, "yaxis": {"autorange": "reversed"}}
    spec = {"fn": "rankFeatures", "kwargs": {}, "resolved": {"colors": {"2": "#123456"}}}
    fig, _ = figures.restyle({"data": bars, "layout": layout}, spec)
    shown = [t for t in fig["data"] if t["type"] == "bar"]
    assert [t["name"] for t in shown] == ["0", "1", "2", "10"]
    assert all(t["visible"] is True for t in shown)
    assert len({(t["xaxis"], t["yaxis"]) for t in shown}) == 4
    assert [a["text"] for a in fig["layout"]["annotations"]] == ["<b>0</b>", "<b>1</b>", "<b>2</b>", "<b>10</b>"]
    assert "updatemenus" not in fig["layout"]
    assert shown[2]["marker"]["color"] == "#123456"
    # The rank order inside a panel is kept.
    assert fig["layout"]["yaxis"]["autorange"] == "reversed" and "categoryarray" not in fig["layout"]["yaxis"]


def test_principles_03_a_violin_of_log1p_values_is_never_on_a_log_axis():
    data = [{"type": "violin", "x": ["0"] * 3, "y": [0.0, 1.0, 2.0], "name": "0"}]
    fig, _ = figures.restyle({"data": data, "layout": {"yaxis": {"type": "log"}}},
                             {"fn": "violin", "kwargs": {"log": True}})
    assert fig["layout"]["yaxis"]["type"] == "linear"


# -- through SCIMAP Pro -----------------------------------------------------------


def _file(tmp_path, n_genes=60, gated=False):
    ad = pytest.importorskip("anndata")
    pytest.importorskip("scimappro")
    import pandas as pd

    rng = np.random.default_rng(0)
    n = 480
    groups = np.array([GROUPS[i % len(GROUPS)] for i in range(n)])
    genes = [f"G{i}" for i in range(n_genes)]
    X = rng.poisson(1.0, (n, n_genes)).astype("float32")
    for k, g in enumerate(GROUPS):
        X[groups == g, k % n_genes] += 30  # each group's own gene: G0 for 0, G1 for 1, ...
    obs = pd.DataFrame({"kmeans": pd.Categorical(groups), "imageid": "a",
                        "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n)},
                       index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=X.copy(), obs=obs, var=pd.DataFrame(index=genes))
    adata.raw = adata.copy()
    if gated:
        # Gate at 0.5: group 0 has 80% of its cells above for G0, every other group 20%.
        g = np.full((n, n_genes), 0.2, dtype="float32")
        for gi in GROUPS:
            rows = np.flatnonzero(groups == gi)
            share = 0.8 if gi == "0" else 0.2
            g[rows[: int(round(share * len(rows)))], 0] = 0.9
        adata.layers["gated"] = g
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    return path, genes


def test_d4_the_page_and_the_download_draw_the_same_top_features(tmp_path, monkeypatch):
    path, genes = _file(tmp_path)
    work = _work(genes, mode="st-cell")
    eff = {"inputs": {"source": "kmeans"}}
    entry = figures.draw("expression", eff, str(path), work, "heatmap", {"top": 3})
    assert not entry.get("error"), entry
    # WP30 (INTERPRETATION-02): only the genes that set a group apart; noise no longer fills each group to 3.
    assert entry["top"] == {"n": 3, "of": 60, "shown": 12}
    assert entry["note"].startswith("Top 3 of each group: 12 of 60 genes")
    shown = entry["figure"]["layout"]["xaxis"]["categoryarray"]
    assert len(shown) == len(set(shown)) == 12
    # Each group's planted gene leads its block, groups in natural order.
    assert shown[0] == "G0" and shown.index("G2") < shown.index("G10")
    c = views.context("expression", eff, work)
    spec = figures.prepare(views.spec("expression", views.find("expression", "heatmap", c), c, {"top": 3}),
                           str(path))
    assert spec["kwargs"]["subsetMarkers"] == shown
    assert "subsetMarkers=['G0'" in entry["call"]
    # A larger N adds nothing that does not set a group apart (WP30): the same 12 genes.
    every = figures.draw("expression", eff, str(path), work, "heatmap", {"top": 5})
    assert every["top"]["shown"] == 12
    whole = figures.draw("expression", eff, str(path), work, "heatmap", {"all": True})
    assert "top" not in whole and len(whole["figure"]["data"][0]["x"]) == 60
    # The download draws the same features in the same order (the same prepare).
    seen = []
    real = figures._call
    monkeypatch.setattr(figures, "_call", lambda spec, data, **kw: (seen.append(spec), real(spec, data, **kw))[1])
    data, name = figures.export("expression", eff, str(path), work, "heatmap", "png", view="heatmap",
                                opts={"top": 3})
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and name.endswith(".png")
    assert seen[-1]["kwargs"]["subsetMarkers"] == shown


def test_interpretation_04_06_the_page_dot_plot_scales_area_and_lists_groups_in_order(tmp_path):
    path, genes = _file(tmp_path, n_genes=6)
    work = _work(genes, mode="st-cell")
    entry = figures.draw("expression", {"inputs": {"source": "kmeans"}}, str(path), work, "dotplot", {})
    assert not entry.get("error"), entry
    layout = entry["figure"]["layout"]
    assert layout["yaxis"]["ticktext"][:4] == ["0", "1", "2", "3"]
    assert layout["yaxis"]["range"][0] > layout["yaxis"]["range"][1]  # the first group at the top
    key = [t for t in entry["figure"]["data"] if t.get("meta") == figures.SIZE_KEY]
    sizes = key[0]["marker"]["size"]
    assert sizes == sorted(sizes) and len(set(sizes)) == 3
    # Diameter goes with the square root of the share: 25% is about half 100%'s width.
    assert 0.4 < sizes[0] / sizes[-1] < 0.6
    assert "Reads log1p of raw counts" in entry["note"]


def test_d3_the_gated_dot_plot_counts_cells_above_the_gate(tmp_path):
    path, genes = _file(tmp_path, n_genes=4, gated=True)
    work = _work(genes, layers=["raw", "X", "gated"])
    eff = {"inputs": {"source": "kmeans"}}
    c = views.context("expression", eff, work)
    spec = views.spec("expression", views.find("expression", "dotplot", c), c, {})
    frame = figures._call(spec, str(path), returnData=True)
    share = frame.set_index(["group", "marker"])["fraction"]
    assert share[("0", "G0")] == pytest.approx(0.8, abs=0.03)
    assert share[("1", "G0")] == pytest.approx(0.2, abs=0.03)
    assert share[("0", "G1")] == 0.0
    entry = figures.draw("expression", eff, str(path), work, "dotplot", {})
    assert entry.get("figure") and not entry.get("unavailable"), entry
    # Every share equal: not drawn, and the page says why.
    flat = figures.draw("expression", eff, str(path), work, "dotplot", {"markers": ["G2", "G3"]})
    assert "figure" not in flat and "one size" in flat["unavailable"]


def test_principles_03_owner_04_through_scimap_pro(tmp_path):
    path, genes = _file(tmp_path, n_genes=6)
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    adata = sm.io.init(str(path), streamData=False, verbose=False)
    sm.sc.rankFeatures(adata, groupBy="kmeans", label="rankFeatures", verbose=False)
    adata.write_h5ad(path)
    work = _work(genes, mode="st-cell")
    ranked = figures.draw("markers", {"label": "rankFeatures", "inputs": {"source": "kmeans"}}, str(path),
                          work, "ranked", {})
    # Top markers is drawn by the page from the step's summary: nothing drawn here, no error.
    assert not ranked.get("error") and "figure" not in ranked, ranked
    from plexora.plugins.scimap.server import results

    body = results.markers_summary(str(path), "rankFeatures", "kmeans", work)
    groups = {r[0] for r in body["table"]["rows"]}
    # Every group, every feature: what the page's dots, bars and heatmap read.
    assert len(groups) == 12 and len(body["table"]["rows"]) == 12 * len(genes)
    assert sorted(groups, key=int)[:3] == ["0", "1", "2"] and "hidden" in body and "prevalence" in body
    violin = figures.draw("cluster", {"label": "kmeans"}, str(path), work, "violin", {"markers": ["G0"]})
    assert not violin.get("error"), violin
    assert violin["figure"]["layout"].get("yaxis", {}).get("type") != "log"
    # PRINCIPLES-12: the violins in natural group order on a category axis.
    assert violin["figure"]["layout"]["xaxis"]["categoryarray"][:4] == ["0", "1", "2", "3"]
    assert violin["figure"]["layout"]["xaxis"]["type"] == "category"
