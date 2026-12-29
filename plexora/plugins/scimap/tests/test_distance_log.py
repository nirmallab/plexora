"""A distance on a log scale, easy to find and read in real units (owner, 2026-12-06).

1. Every distance view (Matrix, Distribution, By image, Tissue map, and Distance gradients' Against distance)
   offers Linear / Log on the plot's own bar (`quick`) as well as under the sidebar's Display.
2. The Matrix and Distribution pass SCIMAP Pro's `log=`; the Tissue map colours the page's scatter by log1p
   (`scatter.scale`, a view option the embed honours) and leaves SCIMAP Pro's call as it was.
3. Ticks are in real units: SCIMAP Pro's log matrix holds log1p distances ticked in logs, so its colour bar
   (page and download) is ticked at round distances; the spread's log axis is written out in full; the
   download of a distribution, which SCIMAP Pro draws on a linear axis, is put on a log axis.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from plexora.plugins.scimap.server import figures, views

STATIC = Path(__file__).resolve().parents[1] / "static"
WORK = {
    "image_column": "imageid", "x_column": "X_centroid", "y_column": "Y_centroid",
    "images": ["a", "b"], "markers": ["CD3", "CD20"], "raw": True, "layers": ["raw", "X"],
    "columns": [
        {"name": "imageid", "kind": "category", "n": 2, "categories": ["a", "b"]},
        {"name": "kmeans", "kind": "category", "n": 3, "categories": ["0", "1", "2"]},
    ],
}


def _ctx(tool="distance", label="dist", source="kmeans", extra=None):
    return views.context(tool, {"label": label, "inputs": {"source": source, **(extra or {})}}, WORK)


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


# -- 1. the control, on every distance view -----------------------------------------------------------------------


def test_every_distance_view_offers_linear_log_on_its_own_bar():
    c = _ctx()
    cat = views.catalogue("distance", c)
    by_id = {v["id"]: v for v in cat["views"]}
    for vid in ("matrix", "distribution", "byimage", "tissue"):
        assert "scale" in by_id[vid]["controls"], vid
        assert "scale" in by_id[vid]["quick"], vid
    scale = cat["controls"]["scale"]
    assert scale["type"] == "segment" and [x["label"] for x in scale["choices"]] == ["Linear", "Log"]
    assert scale["section"] == "statistic", "under the sidebar's Display"
    # Linear stays the default on the heatmaps and the distribution; the pair map opens on Log (owner's review of
    # the pair mock-ups, 2026-12-11: the closest cells, the darkest colour, vanish on a linear scale).
    for vid in ("matrix", "distribution", "byimage"):
        assert "scale" not in (by_id[vid].get("defaults") or {}), vid
    assert by_id["tissue"]["defaults"]["scale"] == "log"
    # Gradients: its Against distance view, on distance along x.
    g = _ctx("gradients", "grad", "kmeans", {"reference": "0"})
    g.features = ["CD3", "CD20"]
    profile = views.find("gradients", "profile", g)
    assert profile is not None and "scale" in profile.controls and "scale" in profile.quick


def test_only_a_segment_quick_control_reaches_the_plot_bar():
    js = _js("scimapViews.js")
    body = js[js.index("function quickSegments(s, p, keep) {"):js.index("function tools(s, p, reg)")]
    assert 'c.type !== "segment"' in body and "setOpt(s.cell.id, p.id, k, v)" in body
    assert "...chips(s, p), ...quickSegments(s, p)" in js, "beside the chips, at full strength"
    # The tissue map's switch sits under its colour legend (the bar is full there).
    # What the map is colored by is asked above it instead, with the rest of what it is of.
    assert "legendExtras: quickSegments(s, p, (k) => !(k in MODES))" in js
    embed = _js("scimapEmbed.js")
    assert "setLegendExtras(nodes) {" in embed and "embed.setLegendExtras(options.legendExtras)" in embed
    # The sidebar: a tissue map's Scale under Display, as on the other distance views.
    insp = _js("scimapInspector.js")
    assert '(c.section === "statistic" || c.section === "style" ? display : data).push(' in insp
    css = _js("scimap.css")
    assert ".sm-ui-seg.sm-view-quick {" in css and ".sm-emb-tick {" in css


# -- 2. what each view passes --------------------------------------------------------------------------------------


def test_matrix_distribution_and_by_image_pass_scimap_pros_log():
    c = _ctx()
    for vid in ("matrix", "distribution", "byimage"):
        view = views.find("distance", vid, c)
        assert views.spec("distance", view, c, {"scale": "log"})["kwargs"]["log"] is True, vid
        assert views.spec("distance", view, c, {"scale": "linear"})["kwargs"]["log"] is False, vid
        assert views.spec("distance", view, c, {})["kwargs"]["log"] is False, vid


def test_the_tissue_map_colours_by_log1p_on_the_page_and_scimap_pros_call_is_unchanged():
    c = _ctx()
    tissue = views.find("distance", "tissue", c)
    log = views.spec("distance", tissue, c, {"scale": "log", "target": "1"})
    assert log["kwargs"]["_scale"] == "log" and log["scatter"]["scale"] == "log"
    assert log["scatter"]["color"] == "dist:1"
    line = figures.call_text(log)
    assert "_scale" not in line.split("#")[0] and line.endswith("# colours on a log scale (log1p)")
    plain = views.spec("distance", tissue, c, {"target": "1", "scale": "linear"})
    assert "_scale" not in plain["kwargs"] and "scale" not in plain["scatter"]
    # Every other tissue map is as it was.
    other = views.context("cluster", {"label": "kmeans", "inputs": {}}, WORK)
    cmap = views.spec("cluster", views.find("cluster", "tissue", other), other, {"color": "CD3", "scale": "log"})
    assert "_scale" not in cmap["kwargs"] and "scale" not in cmap["scatter"]


def test_the_gradient_profile_takes_the_log_axis():
    g = _ctx("gradients", "grad", "kmeans", {"reference": "0"})
    g.features = ["CD3", "CD20"]
    profile = views.find("gradients", "profile", g)
    assert views.spec("gradients", profile, g, {"scale": "log"})["kwargs"]["log"] is True
    assert views.spec("gradients", profile, g, {})["kwargs"]["log"] is False


# -- 3. ticks in real units -----------------------------------------------------------------------------------------


def test_log_ticks_are_round_distances():
    assert figures.log_ticks(19, 564) == [20, 50, 100, 200, 500]
    assert figures.log_ticks(93, 295) == [100, 150, 200], "finer over a narrow span"
    assert figures.log_ticks(0, 50) == [0, 1, 2, 5, 10, 20, 50], "a log1p scale starts at 0"
    wide = figures.log_ticks(0.2, 1324)
    assert len(wide) <= 8 and 1000 in wide and 10 in wide
    assert [figures.tick_text(t) for t in (0, 0.5, 5, 1000)] == ["0", "0.5", "5", "1,000"]


def _b64(arr, dtype="f4"):
    arr = np.asarray(arr, dtype=dtype)
    out = {"dtype": dtype, "bdata": base64.b64encode(arr.tobytes()).decode()}
    if arr.ndim > 1:
        out["shape"] = ", ".join(str(n) for n in arr.shape)
    return out


def test_the_log_matrixs_colour_bar_and_hover_read_in_real_units():
    real = np.array([[20.0, 80.0], [150.0, 400.0]])
    z = np.log1p(real)
    custom = np.stack([z, np.full_like(z, 30.0)], axis=-1)
    fig = {"data": [{"type": "heatmap", "x": ["0", "1"], "y": ["0", "1"], "z": _b64(z), "zmin": float(z.min()),
                     "zmax": float(z.max()), "customdata": _b64(custom),
                     "hovertemplate": "value: %{customdata[0]:.4g}<br>cells: %{customdata[1]:.4g}<extra></extra>",
                     "colorbar": {"title": {"text": "log distance (px)", "side": "right"}}}],
           "layout": {"xaxis": {}, "yaxis": {}}}
    spec = {"fn": "spatialDistance", "kwargs": {"kind": "heatmap", "log": True}}
    lin = json.loads(json.dumps(fig))
    out, _ = figures.restyle(fig, spec)
    bar = out["data"][0]["colorbar"]
    assert bar["ticktext"] == ["20", "50", "100", "200"]
    assert np.allclose(bar["tickvals"], np.log1p([20, 50, 100, 200]))
    assert bar["title"]["text"] == "distance (px), log scale"
    hover = figures._decode(out["data"][0]["customdata"])  # noqa: SLF001
    assert np.allclose(hover[..., 0], real, rtol=1e-5) and np.allclose(hover[..., 1], 30.0)
    assert np.allclose(figures._decode(out["data"][0]["z"]), z), "the colours are untouched"  # noqa: SLF001
    # Linear: nothing relabelled.
    lin["data"][0]["colorbar"]["title"]["text"] = "distance (px)"
    plain, _ = figures.restyle(lin, {"fn": "spatialDistance", "kwargs": {"kind": "heatmap", "log": False}})
    assert "ticktext" not in plain["data"][0]["colorbar"]


def test_the_log_spread_is_ticked_in_full():
    y = np.array([3.0, 12.0, 40.0, 90.0, 300.0, 700.0])
    fig = {"data": [{"type": "violin", "x": ["0"] * 6, "y": _b64(y, "f8")}],
           "layout": {"yaxis": {"type": "log", "title": {"text": "Distance"}}, "xaxis": {}}}
    out, _ = figures.restyle(fig, {"fn": "spatialDistance", "kwargs": {"kind": "distribution", "log": True}})
    axis = out["layout"]["yaxis"]
    # Every tick written out (plotly alone writes "2" and "5" between the powers of ten).
    assert axis["type"] == "log" and axis["tickmode"] == "array"
    assert axis["ticktext"] == ["5", "10", "20", "50", "100", "200", "500"]
    assert axis["tickvals"] == [5, 10, 20, 50, 100, 200, 500]


def test_the_gradient_profile_on_a_log_axis(monkeypatch):
    import pandas as pd

    from plexora.plugins.scimap.server import gradientfigs

    # A run made before the profile had steps (its own quantiles in each image), read at common distances.
    frame = pd.DataFrame({"image": ["a"] * 4, "distance": [8.0, 30.0, 120.0, 450.0], "nCells": [10, 10, 10, 10],
                          "CD3": [1.0, 0.8, 0.5, 0.2], "group": "all"})
    monkeypatch.setattr(gradientfigs, "profile", lambda path, label: frame)
    monkeypatch.setattr(gradientfigs, "samples", lambda path, label: pd.DataFrame({"CD3": [-0.4]}, index=["a"]))
    monkeypatch.setattr(gradientfigs, "_structure_mean", lambda *a: None)
    g = _ctx("gradients", "grad", "kmeans", {"reference": "0"})
    g.features = ["CD3"]
    view = views.find("gradients", "profile", g)
    spec = views.spec("gradients", view, g, {"scale": "log", "feature": "CD3"})
    axis = gradientfigs.entry(spec, "none.h5ad", g, {})["figure"]["layout"]["xaxis"]
    assert axis["type"] == "log" and "100" in axis["ticktext"] and "0" not in axis["ticktext"]
    lin = gradientfigs.entry(views.spec("gradients", view, g, {"feature": "CD3"}), "none.h5ad", g, {})
    assert lin["figure"]["layout"]["xaxis"].get("type") != "log"
    assert gradientfigs.export(spec, "none.h5ad", g, {}, "png")[:8] == b"\x89PNG\r\n\x1a\n"


# -- the downloads, through SCIMAP Pro --------------------------------------------------------------------------------


@pytest.fixture()
def distance_file(tmp_path):
    ad = pytest.importorskip("anndata")
    sm = pytest.importorskip("scimappro")
    import pandas as pd

    rng = np.random.default_rng(0)
    n = 240
    obs = pd.DataFrame({"kmeans": pd.Categorical([str(i % 3) for i in range(n)]),
                        "imageid": ["a" if i < n // 2 else "b" for i in range(n)],
                        "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n)},
                       index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=rng.gamma(2.0, 1.0, (n, 2)).astype("float32"), obs=obs,
                       var=pd.DataFrame(index=["CD3", "CD20"]))
    sm.sp.spatialDistance(adata, phenotype="kmeans", label="dist", imageId="imageid", verbose=False)
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    return path


def _export_figure(monkeypatch, path, view, opts):
    """The download's matplotlib figure after the page's words were put on it."""
    seen = {}
    real = figures.download_words

    def keep(figure, spec):
        changed = real(figure, spec)
        seen["figure"], seen["spec"] = figure, spec
        return changed

    monkeypatch.setattr(figures, "download_words", keep)
    eff = {"label": "dist", "inputs": {"source": "kmeans"}, "kwargs": {"phenotype": "kmeans"}}
    data, _name = figures.export("distance", eff, str(path), WORK, view, "png", view=view, opts=opts)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return seen["figure"]


def test_the_log_matrix_download_is_ticked_at_round_distances(distance_file, monkeypatch):
    fig = _export_figure(monkeypatch, distance_file, "matrix", {"scale": "log"})
    bars = [a for a in fig.axes if a.get_ylabel().endswith("(px), log scale")]
    assert bars and bars[0].get_ylabel().endswith("(px), log scale") and "distance" in bars[0].get_ylabel()
    labels = [t.get_text() for t in bars[0].get_yticklabels()]
    assert labels and all(t.replace(",", "").replace(".", "").isdigit() for t in labels), labels
    values = [float(t.replace(",", "")) for t in labels]
    assert np.allclose(bars[0].get_yticks(), np.log1p(values))


def test_the_log_distribution_download_has_a_log_axis(distance_file, monkeypatch):
    fig = _export_figure(monkeypatch, distance_file, "distribution", {"scale": "log"})
    axes = [a for a in fig.axes if a.get_ylabel().lower().startswith("distance")]
    assert axes and all(a.get_yscale() == "log" for a in axes)
    labels = [t.get_text() for t in axes[0].get_yticklabels() if t.get_text()]
    assert labels and not any("^" in t or "$" in t for t in labels), labels
    lin = _export_figure(monkeypatch, distance_file, "distribution", {})
    assert all(a.get_yscale() == "linear" for a in lin.axes)


def test_the_log_tissue_map_download_colours_by_log1p(distance_file, monkeypatch):
    from matplotlib.colors import FuncNorm

    fig = _export_figure(monkeypatch, distance_file, "tissue", {"scale": "log", "target": "1"})
    mapped = [c for a in fig.axes for c in a.collections if getattr(c, "colorbar", None) is not None]
    assert mapped and isinstance(mapped[0].norm, FuncNorm)
    bar = mapped[0].colorbar
    assert bar.ax.get_ylabel().endswith(", log scale")
    labels = [t.get_text() for t in bar.ax.get_yticklabels() if t.get_text()]
    assert labels and all(t.replace(",", "").replace(".", "").isdigit() for t in labels), labels
    plain = _export_figure(monkeypatch, distance_file, "tissue", {"target": "1", "scale": "linear"})
    assert not any(isinstance(c.norm, FuncNorm) for a in plain.axes for c in a.collections)


# -- the embed's option, in Node ---------------------------------------------------------------------------------------


def node(script: str):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    from plexora.plugins.scimap.tests.test_embed_view_data import DOM

    source = _js("scimapEmbed.js")
    program = ("const window = globalThis;\n" + DOM + source + "\nconst E = window.ScimapEmbed;\n"
               "const P = E.Embed.prototype;\n(async () => {\n" + script +
               "\n})().catch((e) => { console.error(e); process.exit(1); });")
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_embed_colours_by_log1p_only_when_the_spec_asks():
    got = node("""
        const paint = (scale, meta) => {
            let rgba = null;
            const view = { gl: { n: 4, setShown() {}, setStyle() {}, setColors(c) { rgba = c; } }, glass: false,
                colorMeta: meta, colorValues: meta.kind === "category" ? new Uint16Array([0, 1, 0, 1]) : new Float32Array([0, 9, 99, 999]),
                scatter: scale ? { scale } : {}, chosenOpacity: () => null, hiddenSet: () => new Set(),
                isContinuous: P.isContinuous, logScale: P.logScale, rampLut: P.rampLut, colorRange: (r) => r };
            P.paintColors.call(view);
            return [0, 1, 2, 3].map((i) => rgba[i * 4]);
        };
        const number = { kind: "number", column: "dist:1", range: [0, 999] };
        const category = { kind: "category", column: "kmeans", colors: ["#ff0000", "#00ff00"], categories: ["0", "1"] };
        console.log(JSON.stringify({ linear: paint(null, number), log: paint("log", number),
            catLog: paint("log", category), catPlain: paint(null, category) }));
    """)
    # The grey ramp's index is the colour: linear puts 9 and 99 near the bottom, log1p spreads them out.
    assert got["linear"] == [0, 2, 25, 255]
    assert got["log"][0] == 0 and got["log"][3] == 255
    expect = [round(np.log1p(v) / np.log1p(999) * 255) for v in (9, 99)]
    assert got["log"][1:3] == expect
    assert got["catLog"] == got["catPlain"], "a category colour is never logged"


def test_the_log_legend_reads_in_real_units():
    got = node("""
        const legendOf = (scale) => {
            const legend = new Node("div");
            const view = { colorMeta: { kind: "number", column: "dist:1", range: [5, 500] }, legend, legendCol: null,
                settings: {}, gl: { n: 4 }, scatter: scale ? { scale } : {}, selVersion: 0,
                isContinuous: P.isContinuous, logScale: P.logScale, pairLegendTitle: P.pairLegendTitle, colorRange: (r) => r, scaleAdjust: () => null, hasPair: () => false, selectionMeans: () => null,
                state: {}, colorScale: P.colorScale, lengths: P.lengths,
                cmapName: () => "viridis", rampStops: () => ["#000000", "#ffffff"] };
            P.paintLegend.call(view);
            return { ticks: find(legend, "sm-emb-tick").map((t) => ({ text: t.textContent, left: t.style.left })),
                     ends: find(legend, "sm-emb-scale-end").map((t) => t.textContent), tip: legend.attrs["data-tip"] };
        };
        console.log(JSON.stringify({ log: legendOf("log"), linear: legendOf(null) }));
    """)
    log = got["log"]
    # 5 to 500: 10, 30, 100 inside the ramp (300 is too near the end label), placed by log1p.
    assert [t["text"] for t in log["ticks"]] == ["10", "30", "100"]
    lefts = [float(t["left"].rstrip("%")) for t in log["ticks"]]
    expect = [(np.log1p(v) - np.log1p(5)) / (np.log1p(500) - np.log1p(5)) * 100 for v in (10, 30, 100)]
    assert np.allclose(lefts, expect, atol=0.1)
    assert log["ends"] == ["5.0", "500.0"] and log["tip"].endswith(", log scale")
    assert got["linear"]["ticks"] == [] and not got["linear"]["tip"].endswith("log scale")


def test_a_pair_density_keeps_its_total():
    """The density surface is a count spread out: its bins add up to the partner counts it was made of, so the
    key's "neighbor pairs per 100 × 100 µm" is a real number (the blur's kernel is not normalised)."""
    got = node("""
        const n = 400, xy = new Float32Array(2 * n), counts = new Uint16Array(n);
        for (let i = 0; i < n; i += 1) { xy[2 * i] = 300 + (i % 20) * 20; xy[2 * i + 1] = 300 + Math.floor(i / 20) * 20; counts[i] = i % 4; }
        const s = E.densitySurface(xy, n, [0, 1000, 0, 1000], counts);
        let total = 0; for (const v of s.grid) total += v;
        let want = 0; for (const c of counts) want += c;
        console.log(JSON.stringify({ total, want }));
    """)
    assert got["want"] == 600
    assert abs(got["total"] - got["want"]) / got["want"] < 0.01
