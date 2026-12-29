"""The colour map of a number colour on every page-drawn scatter, and the two Color by controls as one.

1. One set of maps (static/scimapColormaps.js) for the WebGL scatter (UMAP, tissue maps, View data's
   Spatial tab), the ROIs sheet and the plot sidebar; the same names reach SCIMAP Pro's `cmap` for the
   download (server/views.py CMAPS), and the page's stops are matplotlib's own.
2. The plot's bar and the plot sidebar change one value: ScimapEmbed owns the colour and the map, the
   sidebar asks it and follows what it draws (`sm-emb-display`), and a colour that comes back in the
   view's spec is not read twice.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from plexora.plugins.scimap import PLUGIN
from plexora.plugins.scimap.server import figures, views

STATIC = Path(__file__).resolve().parents[1] / "static"
NAMES = ["viridis", "magma", "inferno", "plasma", "cividis", "turbo", "greys", "nearness"]


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _maps():
    """The stops of each map, read out of scimapColormaps.js."""
    src = _js("scimapColormaps.js")
    body = src[src.index("const MAPS = {"):src.index("};", src.index("const MAPS = {"))]
    return {m.group(1): re.findall(r'"(#[0-9a-f]{6})"', m.group(2))
            for m in re.finditer(r"(\w+): \[([^\]]*)\]", body)}


# -- one set of maps -----------------------------------------------------------------------------------------


def test_the_maps_viridis_first_and_default():
    maps = _maps()
    assert list(maps) == NAMES
    assert all(len(stops) == 17 for stops in maps.values())
    assert 'const DEFAULT = "viridis";' in _js("scimapColormaps.js")
    # The server offers the same names, in the same order, and the first is the default.
    assert list(views.CMAPS) == NAMES


def test_the_page_stops_are_matplotlibs_so_page_and_download_agree():
    matplotlib = pytest.importorskip("matplotlib")
    from matplotlib.colors import to_hex

    views.register_cmaps()  # Plexora's own near-to-far map
    for name, stops in _maps().items():
        cmap = matplotlib.colormaps[views.CMAPS[name]]
        assert stops == [to_hex(cmap(i / 16)) for i in range(17)], name


def test_no_copy_of_a_ramp_left_in_the_scatter_or_the_rois_sheet():
    for name in ("scimapEmbed.js", "scimapRegionSheet.js"):
        src = _js(name)
        # The old violet-to-yellow ramp and its own lookup tables are gone: both read ScimapColormaps.
        assert "#2b1d55" not in src and "RAMP_LUT" not in src and "const RAMP" not in src, name
        assert "window.ScimapColormaps" in src and ".lut(" in src, name


def test_the_maps_load_before_everything_that_draws_with_them():
    for scripts in (list(PLUGIN.scripts), list(PLUGIN.viewer_scripts)):
        assert "scimapColormaps.js" in scripts
        assert scripts.index("scimapColormaps.js") < scripts.index("scimapEmbed.js")
    assert PLUGIN.scripts.index("scimapColormaps.js") < PLUGIN.scripts.index("scimapRegionSheet.js")
    assert PLUGIN.scripts.index("scimapColormaps.js") < PLUGIN.scripts.index("scimapInspector.js")


def test_the_picker_is_swatches_and_categorical_colour_is_untouched():
    cm = _js("scimapColormaps.js")
    assert 'node.className = "sm-cmap"' in cm and '"radiogroup"' in cm and "sm-cmap-swatch" in cm
    css = _js("scimapEmbed.css")
    assert ".sm-cmap-opt.is-on" in css
    rule = css[css.index(".sm-cmap-opt.is-on"):css.index("}", css.index(".sm-cmap-opt.is-on"))]
    # A neutral ink ring, never the accent blue.
    assert "--e-acc" not in rule and "#0284c7" not in rule and "blue" not in rule
    embed = _js("scimapEmbed.js")
    # Only a number colour reads the map; a category keeps its own colours.
    cat = embed[embed.index('if (meta && meta.kind === "category")'):embed.index("} else if (meta) {")]
    assert "rampLut" not in cat and "table[code]" in cat
    nums = embed[embed.index("} else if (meta) {"):embed.index("this.gl.setShown(shown)")]
    assert "this.rampLut()" in nums


def test_the_legend_and_the_menu_ramps_draw_the_chosen_map():
    embed = _js("scimapEmbed.js")
    legend = embed[embed.index("paintLegend() {"):embed.index("takeColor(detail)")]
    assert "this.rampStops()" in legend and '"data-cmap": this.cmapName()' in legend
    assert "ramp })" in embed and "ramp }))" in embed  # Color by's marker and number rows
    sheet = _js("scimapRegionSheet.js")
    assert "CM().gradient(S.cmap)" in sheet and "CM().stops(S.cmap)" in sheet and "CM().lut(S.cmap)" in sheet


def test_the_choice_is_remembered_where_the_point_size_is():
    embed = _js("scimapEmbed.js")
    set_cmap = embed[embed.index("setCmap(name) {"):embed.index("paintCmap() {")]
    # A view's spec, else its owner (onCmap), else this page's settings: as setPointScale does.
    assert "this.scatter = Object.assign({}, this.scatter, { cmap: next })" in set_cmap
    assert "this.saveSettings({ cmap: next })" in set_cmap and "this.o.onCmap(next)" in set_cmap
    assert "onCmap: options.onCmap" in embed  # a kept plot takes its new owner
    views_js = _js("scimapViews.js")
    assert 'new Set(["points", "cmap", "mask", "show", "range", "heat_range", "imagemode"])' in views_js
    assert 'onCmap: (name) => setOpt(s.cell.id, p.id, "cmap", name)' in views_js
    assert "cmap: p.opts.cmap || entry.scatter.cmap || null" in views_js  # else the view's own default
    assert "onCmap: (cmap) => save({ cmap })" in _js("scimapDataSpatial.js") and "scatter.cmap = kept.cmap" in _js(
        "scimapDataSpatial.js")
    assert 'CMAP_KEY = "plexora:scimap-regions:cmap"' in _js("scimapRegionSheet.js")
    cells = _js("scimapCells.js")
    assert "cmap: extras.cmap, onCmap: extras.onCmap" in cells and "cmap: embed.cmapName()" in cells


def test_the_picker_shows_only_for_a_number_colour():
    embed = _js("scimapEmbed.js")
    assert "this.cmapRow.hidden = !on" in embed
    assert 'this.isContinuous() ? this.cmapControl("pop") : null' in embed
    insp = _js("scimapInspector.js")
    assert "cmapRow.hidden = !continuous()" in insp
    assert ".sm-ui-row[hidden]" in _js("scimap.css")
    assert "cmapBlock.hidden = !(by && by.meta && by.meta.kind !== \"category\")" in _js("scimapRegionSheet.js")


# -- the two Color by controls, one value ---------------------------------------------------------------------


def test_the_sidebar_follows_the_plot_and_asks_it_to_change():
    insp = _js("scimapInspector.js")
    emb = insp[insp.index("embeddingSections(cur) {"):insp.index("countText(embed) {")]
    # Color by is on the plot, and only there (owner, 2026-12-28).
    assert "embed.setColumn(" not in emb and 'k !== "color"' in emb
    assert "onChange: (name) => embed.setCmap(name)" in emb
    assert 'addEventListener("sm-emb-display", follow)' in emb
    assert 'removeEventListener("sm-emb-display", follow)' in emb


def test_the_plot_announces_every_change_and_never_draws_one_colour_twice():
    embed = _js("scimapEmbed.js")
    apply = embed[embed.index("async applyColor() {"):embed.index("hiddenSet() {")]
    assert "this.drawnColor = this.colorKey()" in apply and "this.announce()" in apply
    set_column = embed[embed.index("async setColumn(column) {"):embed.index("colorLayer(column) {")]
    assert "column === this.state.column && this.drawnColor === this.colorKey()" in set_column
    set_scatter = embed[embed.index("async setScatter(spec) {"):embed.index("paintImageField() {")]
    # The view's spec read back after a pick on this plot: the colour is already drawn, so no second read.
    assert "const recolor = this.colorKey() !== this.drawnColor;" in set_scatter
    assert 'new CustomEvent("sm-emb-display"' in embed


def test_the_sidebar_takes_a_scatter_drawn_after_it():
    # A tissue map is drawn after the sidebar chose it: the sidebar rebuilds with its Color by, once.
    insp = _js("scimapInspector.js")
    assert 'cur.view.kind === "embedding" && this.embedOf(cur) !== this.shownEmbed' in insp
    assert "this.shownEmbed = embed;" in insp
    views_js = _js("scimapViews.js")
    assert "const fresh = s.embeds[p.id] !== embed;" in views_js and "if (fresh) notify();" in views_js


def test_a_umaps_tissue_map_downloads_the_marker_it_shows():
    c = views.context("umap", {"label": "X_umap", "inputs": {}}, _work())
    tissue = views.find("umap", "tissue", c)
    out = views.spec("umap", tissue, c, {"color": "CD3", "cmap": "magma"})
    assert out["kwargs"]["colorBy"] == ["CD3"] and out["scatter"]["color"] == "CD3"
    assert out["kwargs"]["cmap"] == "magma" and "colored by CD3" in out["title"]


def test_a_picker_value_set_by_code_never_fires_its_change():
    # The sidebar's setValue / strip.set on an announced change cannot loop back into the plot.
    picker = _js("scimapPicker.js")
    set_value = picker[picker.index("setValue(value) {"):picker.index("setDisabled(off)")]
    assert "onChange" not in set_value
    cm = _js("scimapColormaps.js")
    assert "set: (key) => choose(key, false)" in cm


# -- the server: SCIMAP Pro's own cmap -----------------------------------------------------------------------


def _work():
    return {"image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid", "images": ["a"],
            "markers": ["CD3", "CD20"], "raw": True, "layers": ["raw", "X"],
            "columns": [{"name": "imageid", "kind": "category", "n": 1, "categories": ["a"]},
                        {"name": "kmeans", "kind": "category", "n": 2, "categories": ["0", "1"]}]}


def _ctx(tool="cluster"):
    return views.context(tool, {"label": "kmeans", "inputs": {}}, _work())


def test_the_scatter_views_pass_the_chosen_map_as_scimap_pros_cmap():
    c = _ctx()
    tissue = views.find("cluster", "tissue", c)
    assert tissue is not None and tissue.fn == "spatialScatterPlot"
    out = views.spec("cluster", tissue, c, {"color": "CD3", "cmap": "magma"})
    assert out["kwargs"]["cmap"] == "magma" and out["scatter"]["cmap"] == "magma"
    # Greys is matplotlib's "Greys"; the page keeps its own name.
    grey = views.spec("cluster", tissue, c, {"color": "CD3", "cmap": "greys"})
    assert grey["kwargs"]["cmap"] == "Greys" and grey["scatter"]["cmap"] == "greys"
    # None chosen, or a name that is not a map: SCIMAP Pro's default (viridis), nothing passed.
    for opts in ({"color": "CD3"}, {"color": "CD3", "cmap": "jet"}):
        plain = views.spec("cluster", tissue, c, opts)
        assert "cmap" not in plain["kwargs"] and plain["scatter"]["cmap"] is None


def test_the_umap_and_pca_take_it_too_and_other_views_never():
    e = views.context("umap", {"label": "X_umap", "inputs": {}}, _work())
    umap = views.find("umap", "embedding", e)
    assert umap.fn == "umap"
    assert views.spec("umap", umap, e, {"cmap": "turbo"})["kwargs"]["cmap"] == "turbo"
    g = views.context("pca", {"label": None, "inputs": {}}, _work())
    pca = views.find("pca", "pca", g)
    assert pca.fn == "pca"
    assert views.spec("pca", pca, g, {"cmap": "plasma"})["kwargs"]["cmap"] == "plasma"
    c = _ctx()
    heat = views.find("cluster", "heatmap", c)
    assert "cmap" not in views.spec("cluster", heat, c, {"cmap": "magma"})["kwargs"]


def test_the_catalogue_names_the_control_on_every_page_drawn_scatter():
    c = _ctx()
    cat = views.catalogue("cluster", c)
    tissue = next(v for v in cat["views"] if v["id"] == "tissue")
    assert "cmap" in tissue["controls"]
    assert cat["controls"]["cmap"]["label"] == "Color map" and cat["controls"]["cmap"]["choices"] == NAMES
    heat = next(v for v in cat["views"] if v["id"] == "heatmap")
    assert "cmap" not in heat["controls"]
    # Kept with the notebook as a display setting.
    assert views.clean_opts({"cmap": "magma", "nope": 1}) == {"cmap": "magma"}
    json.dumps(cat)


def test_the_download_draws_the_chosen_map_through_scimap_pro(tmp_path, monkeypatch):
    ad = pytest.importorskip("anndata")
    pytest.importorskip("scimappro")
    import pandas as pd

    rng = np.random.default_rng(0)
    n = 300
    obs = pd.DataFrame({"kmeans": pd.Categorical([str(i % 2) for i in range(n)]), "imageid": "a",
                        "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n)},
                       index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=rng.gamma(2.0, 1.0, (n, 2)).astype("float32"), obs=obs,
                       var=pd.DataFrame(index=["CD3", "CD20"]))
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    seen = []
    real = figures._call
    monkeypatch.setattr(figures, "_call", lambda spec, data, **kw: (seen.append(spec), real(spec, data, **kw))[1])
    eff = {"label": "kmeans", "inputs": {}}
    data, name = figures.export("cluster", eff, str(path), _work(), "tissue", "png", view="tissue",
                                opts={"color": "CD3", "cmap": "inferno"})
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and name.endswith(".png")
    assert seen and seen[-1]["fn"] == "spatialScatterPlot" and seen[-1]["kwargs"]["cmap"] == "inferno"
