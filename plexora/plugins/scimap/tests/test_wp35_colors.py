"""WP35 (owner D11): readable colours, and one colour per category across the notebook.

INTERPRETATION-R5-06: a cell type had one colour in Cell composition, another in Neighborhoods' "What each holds"
and a third in the UMAP download, because each figure took SCIMAP Pro's palette over the categories it happened to
show. The notebook now keeps one map per label column; every `pl.*` call, the WebGL scatter, the viewer overlay and
the exports read it, and a new category takes a free colour, never one another category has.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import palette, views  # noqa: E402


def _work(columns):
    return {"exists": True, "path": "/nonexistent.h5ad", "image_column": "imageid", "images": ["img1", "img2"],
            "markers": ["CD3", "CD20"], "columns": columns, "raw": True}


def test_interpretation_r5_06_a_new_category_takes_a_free_colour_and_old_ones_never_move():
    first = palette.extend({}, [str(i) for i in range(8)], palette.assign(
        __import__("pandas").Series([str(i) for i in range(8)])))
    assert len(set(first.values())) == 8
    # Nine groups now: SCIMAP Pro's own rule would move every colour (Okabe-Ito to Vega 20).
    import pandas as pd

    nine = [str(i) for i in range(9)]
    # Whatever SCIMAP Pro's own rule proposes for nine (it may move every colour), the old ones stay.
    proposed = {c: "#000000" for c in palette.assign(pd.Series(nine))}
    grown = palette.extend(first, nine, proposed)
    assert all(grown[c] == first[c] for c in first)
    assert grown["8"].lower() not in {v.lower() for v in first.values()}


def test_interpretation_r5_06_a_proposed_colour_another_category_has_is_not_reused():
    mapping = {"B cell": "#0072B2", "T cell": "#C68800"}
    grown = palette.extend(mapping, ["B cell", "T cell", "Macrophage"], {"Macrophage": "#0072b2"})
    assert grown["Macrophage"].lower() not in ("#0072b2", "#c68800")
    assert grown["B cell"] == "#0072B2"


def test_interpretation_r5_06_the_map_is_kept_with_the_notebook(plexora_data_root):
    from plexora.plugins.scimap.server import store

    made = store.create({"title": "colours", "cells": [], "context": {"kind": "project", "id": "p", "name": "p",
                                                                       "projects": ["p"]}})
    nb = made["id"]
    cols = [{"name": "phenotype", "kind": "category", "categories": ["B", "T"], "colors": {"B": "#111111", "T": "#222222"}}]
    got = palette.settle(nb, cols)
    assert got == {"phenotype": {"B": "#111111", "T": "#222222"}}
    # The file's rule proposes other colours next time (a subset, a rerun): the kept ones win, and a new type is free.
    cols = [{"name": "phenotype", "kind": "category", "categories": ["B", "T", "NK"],
             "colors": {"B": "#333333", "T": "#111111", "NK": "#222222"}}]
    palette._stored.clear()
    got = palette.settle(nb, cols)["phenotype"]
    assert got["B"] == "#111111" and got["T"] == "#222222"
    assert got["NK"].lower() not in ("#111111", "#222222")
    assert store.get_meta(nb, palette.META_KEY)["phenotype"] == got


def _ctx(tool, eff, colors):
    columns = [{"name": "phenotype", "kind": "category", "n": 3, "categories": list(colors), "colors": colors},
               {"name": "imageid", "kind": "category", "n": 2, "categories": ["img1", "img2"],
                "colors": {"img1": "#0072B2", "img2": "#C68800"}},
               {"name": "domain", "kind": "category", "n": 2, "categories": ["0", "1"],
                "colors": {"0": "#009E73", "1": "#CC79A7"}}]
    return views.context(tool, eff, _work(columns))


@pytest.mark.parametrize("tool,eff,view,key", [
    ("composition", {"inputs": {"source": "phenotype"}}, "stacked", "color"),
    ("composition", {"inputs": {"source": "phenotype"}}, "pies", "colors"),
    ("neighborhoods", {"label": "domain", "inputs": {"source": "phenotype"}}, "holds", "color"),
])
def test_interpretation_r5_06_every_bar_and_pie_of_a_label_column_gets_the_notebook_map(tool, eff, view, key):
    colors = {"B cell": "#0072B2", "CD4 T": "#C68800", "Epithelium": "#009E73"}
    c = _ctx(tool, eff, colors)
    found = views.find(tool, view)
    assert found is not None, view
    spec = views.spec(tool, found, c, {})
    assert spec["kwargs"][key] == colors


def test_interpretation_r5_06_tissue_map_and_umap_download_get_the_notebook_map():
    colors = {"B cell": "#0072B2", "CD4 T": "#C68800", "Epithelium": "#009E73"}
    c = _ctx("composition", {"inputs": {"source": "phenotype"}}, colors)
    kw = views._scatter(c, {}, "phenotype")
    assert kw["customColors"] == colors
    c = _ctx("umap", {"label": "X_umap", "display": {"color": "phenotype"}}, colors)
    c.color = "phenotype"
    spec = views.spec("umap", views.find("umap", "embedding"), c, {})
    assert spec["kwargs"]["customColors"] == colors
    # A marker is not a label column: no map.
    assert views._custom_colors(c, "CD3") is None


def test_interpretation_r5_06_sizes_bars_colour_the_images_by_the_map():
    c = _ctx("cluster", {"label": "phenotype"}, {"0": "#0072B2", "1": "#C68800"})
    spec = views.spec("cluster", views.find("cluster", "sizes"), c, {})
    assert spec["kwargs"]["color"] == {"img1": "#0072B2", "img2": "#C68800"}


def test_interpretation_r5_06_the_scatter_legend_reads_the_notebook_map(monkeypatch):
    from plexora.plugins.scimap.server import embedding

    monkeypatch.setattr(palette, "colors", lambda path, column: {"a": "#000001", "b": "#000002"})
    work = {"columns": [{"name": "kind", "kind": "category", "colors": {"a": "#0072B2", "b": "#C68800"}}]}
    meta = embedding._category_meta("/x.h5ad", "kind", ["a", "b"], np.array([0, 1, 1], dtype=np.uint16), work)
    assert meta["colors"] == ["#0072B2", "#C68800"]


def test_interpretation_r5_06_the_heatmap_labels_lead_with_the_group_colour():
    from plexora.plugins.scimap.server import figures

    data = [{"type": "heatmap", "y": ["0", "1"], "x": ["CD3", "CD20"], "z": [[0, 1], [1, 0]]}]
    layout = {"yaxis": {}, "xaxis": {}}
    figures._heatmap_words(data, layout, {"resolved": {"colors": {"0": "#0072B2", "1": "#C68800"}, "group": "g"}})
    assert layout["yaxis"]["tickvals"] == ["0", "1"]
    assert "#C68800" in layout["yaxis"]["ticktext"][1] and layout["yaxis"]["ticktext"][1].endswith(" 1")
    assert "tickvals" not in layout["xaxis"]


def test_interpretation_r5_06_the_html_report_shows_each_group_in_its_colour():
    from plexora.plugins.scimap.server import export

    html = export._table_html(["Group", "Cells"], [["B cell", "10"]], colors={"B cell": "#0072B2"})
    assert "background:#0072B2" in html
    assert "<script" not in export._swatch({"x": "red;</style><script>"}, "x")
    assert export._swatch({"x": "red;</style><script>"}, "x") == ""


def test_interpretation_r5_06_the_overlay_draws_the_record_colours():
    from plexora.plugins.scimap.server import notebooks

    work = {"columns": [{"name": "kind", "kind": "category", "colors": {"a": "#0072B2"}},
                        {"name": "x", "kind": "number"}]}
    assert notebooks._column_colors(work, "kind") == {"a": "#0072B2"}
    assert notebooks._column_colors(work, "x") is None


def test_a_picked_colour_is_kept_and_redraws_the_plots(plexora_data_root):
    """Owner 2026-12-04: a legend's colour picker sets one group's colour for the whole notebook; the figures'
    cache key carries the picks, so a plot drawn before is drawn again."""
    from plexora.plugins.scimap.server import store
    from plexora.plugins.scimap.server.adapter import RunError

    made = store.create({"title": "picks", "cells": [], "context": {"kind": "project", "id": "p", "name": "p",
                                                                     "projects": ["p"]}})
    nb = made["id"]
    cols = [{"name": "kmeans", "kind": "category", "categories": ["0", "1"], "colors": {"0": "#111111", "1": "#222222"}}]
    palette.settle(nb, cols)
    assert palette.picked_digest(nb) is None
    got = palette.set_color(nb, "kmeans", "1", "#AA3377")
    assert got == {"0": "#111111", "1": "#aa3377"}
    first = palette.picked_digest(nb)
    assert first
    # Kept: the next settle (a rerun proposing other colours) keeps the pick.
    palette._stored.clear()
    assert palette.settle(nb, [{**cols[0], "colors": {"0": "#333333", "1": "#444444"}}])["kmeans"]["1"] == "#aa3377"
    palette.set_color(nb, "kmeans", "0", "#009e73")
    assert palette.picked_digest(nb) != first
    with pytest.raises(RunError):
        palette.set_color(nb, "kmeans", "0", "red")
    with pytest.raises(RunError):
        palette.set_color(nb, "", "0", "#000000")


def test_a_picked_colour_stands_on_a_named_group(plexora_data_root, tmp_path):
    """A group made by Name groups starts in its first cluster's colour (PRINCIPLES-11); a colour picked for it
    stands over that, and the other groups keep theirs."""
    from plexora.plugins.scimap.server import notebooks, store

    made = store.create({"title": "named", "cells": [], "context": {"kind": "project", "id": "p", "name": "p",
                                                                     "projects": ["p"]}})
    work = {"path": str(tmp_path / "w.h5ad"), "columns": [
        {"name": "kmeans", "kind": "category", "categories": ["0", "1", "2"],
         "colors": {"0": "#0072B2", "1": "#E69F00", "2": "#009E73"}},
        {"name": "kmeans_named", "kind": "category", "categories": ["B cell", "T cell"],
         "colors": {"B cell": "#111111", "T cell": "#222222"}}]}
    document = {"id": made["id"], "cells": [{"tool": "name_groups", "run": {"status": "done", "effective": {"kwargs": {
        "fromColumn": "kmeans", "toColumn": "kmeans_named", "rename": {"T cell": ["0", "2"], "B cell": ["1"]}}}}}]}

    def named():
        columns = notebooks._inherit_colors(document, work)["columns"]
        return next(c for c in columns if c["name"] == "kmeans_named")["colors"]

    assert named() == {"B cell": "#E69F00", "T cell": "#0072B2"}
    palette.set_color(made["id"], "kmeans_named", "T cell", "#AA3377")
    assert named() == {"B cell": "#E69F00", "T cell": "#aa3377"}
    assert palette.colors(work["path"], "kmeans_named")["T cell"] == "#aa3377"
