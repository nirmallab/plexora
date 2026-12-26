"""The audit's deferred items (2026-12-10): Gate's trimmed copy, the per-image grids kept on the server,
hidden groups left out of downloads, the profile download's theme, the violin's group count, dead CSS."""

from __future__ import annotations

import collections
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


# -- Gate: the copy holds what gating reads ---------------------------------------------------------------------


@pytest.fixture()
def working_file(tmp_path):
    import anndata as ad
    import scipy.sparse as sp

    rng = np.random.default_rng(0)
    n, m = 2000, 6
    raw = rng.lognormal(5, 1, (n, m)).astype("float32")
    obs = pd.DataFrame({"imageid": pd.Categorical(rng.choice(["a", "b"], n)), "phenotype": rng.choice(list("ABC"), n),
                        "X_centroid": rng.random(n)}, index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=np.log1p(raw), obs=obs, var=pd.DataFrame(index=[f"M{i}" for i in range(m)]))
    adata.layers["raw"] = raw
    adata.layers["other"] = raw * 2
    adata.obsm["spatial"] = rng.random((n, 2))
    adata.obsp["graph"] = sp.identity(n, format="csr")
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    return path


@pytest.mark.parametrize("layer", ["raw", "X"])
def test_gate_copy_holds_only_the_matrices_gating_reads_and_proposes_the_same_gates(working_file, layer):
    from plexora.plugins.scimap.server import gatestep
    from plexora.plugins.scimap.server.adapter import scimappro

    sm = scimappro()
    slim = gatestep._slim(working_file, layer, "imageid")
    assert list(slim.obs.columns) == ["imageid"]
    assert set(slim.layers.keys()) - {None} == {"raw"}     # anndata 0.13 lists X as layer None
    assert not slim.obsm and not slim.obsp
    full = sm.io.init(str(working_file), streamData=False, verbose=False)
    kw = dict(markers=["M0", "M2"], layer=None if layer == "X" else layer, log=True, imageId="imageid",
              label="g", recompute=True, verbose=False, progress=False)
    sm.tl.gmmGate(full, **kw)
    sm.tl.gmmGate(slim, **kw)
    pd.testing.assert_frame_equal(full.uns["g"], slim.uns["g"])


def test_gate_copy_falls_back_to_a_full_load_when_raw_is_dot_raw(tmp_path):
    import anndata as ad

    from plexora.plugins.scimap.server import gatestep

    adata = ad.AnnData(X=np.ones((5, 2), dtype="float32"), obs=pd.DataFrame({"imageid": ["a"] * 5}, index=list("vwxyz")))
    adata.raw = adata.copy()
    path = tmp_path / "w.h5ad"
    adata.write_h5ad(path)
    assert gatestep._slim(path, "X", "imageid") is None


# -- interaction and distance: grids on the server, CSV from there ----------------------------------------------


def test_the_page_gets_no_per_image_grids_and_the_csv_has_them():
    from plexora.plugins.scimap.server import results

    body = {"categories": ["T", "=B"], "images": ["a", "b"], "unit_scale": 0.5,
            "matrices": {"a": [[1.0, 2.0], [None, 4.0]], "b": [[5.0, 6.0], [7.0, 8.0]]}}
    page = results.for_page(body)
    assert "matrices" not in page and page["grids_csv"] and body["matrices"]
    name, text = results.grids_csv("distance", body)
    lines = text.lstrip("﻿").split("\r\n")
    assert name == "spatial_distance.csv" and lines[0] == "image,from,to,distance_px,distance_um"
    assert len(lines) == 1 + 8 and "a,T,'=B,2.0,1.0" in lines and "a,'=B,T,," in lines
    inter = {"categories": ["T"], "images": ["a"], "matrices": {"a": {"log_ratio": [[0.5]], "p": [[0.01]]}}}
    assert results.grids_csv("interaction", inter)[1].split("\r\n")[1] == "a,T,T,0.5,,,,0.01"
    assert results.for_page({"pairs": []}) == {"pairs": []}


# -- hidden groups, profile theme, violin width -----------------------------------------------------------------


def _bars():
    import anndata as ad

    from plexora.plugins.scimap.server.adapter import scimappro

    rng = np.random.default_rng(1)
    n = 900
    adata = ad.AnnData(X=np.zeros((n, 1), dtype="float32"),
                       obs=pd.DataFrame({"imageid": rng.choice(["i1", "i2"], n), "kind": rng.choice(["T", "B", "M"], n)},
                                        index=[str(i) for i in range(n)]))
    fig = scimappro().pl.barplot(adata, xAxis="imageid", yAxis="kind", show=False, returnFig=True, verbose=False)
    return fig[0] if isinstance(fig, tuple) else fig


def test_a_hidden_group_leaves_the_download_and_the_others_keep_their_bars():
    from plexora.plugins.scimap.server import figures

    fig = _bars()
    ax = fig.axes[0]
    heights = {c.get_label(): [p.get_height() for p in c] for c in ax.containers}
    shown = [t.get_text() for t in ax.get_legend().get_texts()]
    anchor = ax.get_legend().get_bbox_to_anchor().transformed(ax.transAxes.inverted()).bounds
    assert figures.hide_groups(fig, ["B"])
    legend = ax.get_legend()
    assert [t.get_text() for t in legend.get_texts()] == [k for k in shown if k != "B"]
    assert legend.get_bbox_to_anchor().transformed(ax.transAxes.inverted()).bounds == pytest.approx(anchor)
    for c in ax.containers:
        assert all(p.get_visible() == (c.get_label() != "B") for p in c)
        assert [p.get_height() for p in c] == heights[c.get_label()]   # shares are not renormalised
    assert not figures.hide_groups(fig, ["nothing"])


def test_a_hidden_line_leaves_the_distance_profile_download(monkeypatch):
    """A legend click hides a line in the file too, and the others keep their colours."""
    import matplotlib.axes

    from plexora.plugins.scimap.server import gradientfigs

    lines = [{"type": "scatter", "mode": "lines+markers", "name": n, "x": [1, 2], "y": [1.0, 0.5],
              "line": {"color": color}} for n, color in (("a", "#111111"), ("b", "#222222"), ("c", "#333333"))]
    monkeypatch.setattr(gradientfigs, "entry", lambda spec, path, c, eff: {
        "figure": {"data": [dict(t) for t in lines], "layout": {"showlegend": True}}})
    drawn = {}
    real = matplotlib.axes.Axes.plot

    def spy(self, *args, **kwargs):
        drawn[kwargs.get("label")] = kwargs.get("color")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(matplotlib.axes.Axes, "plot", spy)
    spec = {"kwargs": {"draw": "against"}, "title": "t"}
    gradientfigs.export(spec, None, None, {}, "png")
    every = dict(drawn)
    drawn.clear()
    svg = gradientfigs.export(spec, None, None, {}, "svg", hidden=["a"])
    assert set(drawn) == {"b", "c"} and drawn["b"] == every["b"] and drawn["c"] == every["c"]
    assert b"<svg" in svg


def test_the_violin_download_is_as_wide_as_the_groups_it_draws(tmp_path):
    import anndata as ad

    from plexora.plugins.scimap.server import figures

    obs = pd.DataFrame({"imageid": ["a"] * 4 + ["b"] * 4, "g": list("pqrs") + list("pptt")}, index=[str(i) for i in range(8)])
    path = tmp_path / "v.h5ad"
    ad.AnnData(X=np.zeros((8, 1), dtype="float32"), obs=obs).write_h5ad(path)
    assert figures._violin_groups({"groupBy": "g"}, str(path)) == 5
    assert figures._violin_groups({"groupBy": "g", "subset": ["b"], "imageId": "imageid"}, str(path)) == 2
    assert figures._violin_groups({}, str(path)) == 1
    assert figures._violin_groups({"groupBy": "g", "customColors": {"x": 1}}, str(tmp_path / "gone.h5ad")) == 1


# -- CSS: no rule waits on a class nothing makes ----------------------------------------------------------------


def _sources() -> str:
    """Every file under the Plexora package that can put a class on the page (not its node_modules or builds)."""
    import os

    skip = {"node_modules", "dist", "tests", "audit", "__pycache__", ".git", "build", "coverage"}
    parts = []
    for folder, dirs, files in os.walk(ROOT.parents[1]):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        for name in files:
            if name.endswith((".js", ".ts", ".tsx", ".vue", ".py", ".html", ".yaml", ".json", ".md", ".mjs")):
                try:
                    parts.append(Path(folder, name).read_text(errors="ignore"))
                except OSError:
                    continue
    return "\n".join(parts)


def test_every_scimap_css_class_is_one_the_code_can_make():
    src = _sources()
    made = set(re.findall(r"(?<![A-Za-z0-9_-])(sm-[A-Za-z0-9_-]+)", src))
    prefixes = set(re.findall(r'(sm-[A-Za-z0-9_-]*-)["\'`]\s*\+', src)) | set(re.findall(r'(sm-[A-Za-z0-9_-]*-?)\$\{', src))
    found = collections.defaultdict(list)
    for css in (ROOT / "static").glob("*.css"):
        text = re.sub(r"/\*.*?\*/", "", css.read_text(), flags=re.S)
        # classes inside :not() / :is() / :where() do not make a rule need them
        for _ in range(3):
            text = re.sub(r":(not|is|where)\([^()]*\)", "", text)
        for name in set(re.findall(r"\.(sm-[A-Za-z0-9_-]+)", text)):
            if name in made:
                continue
            if any(name.startswith(p) for p in prefixes):
                continue
            found[css.name].append(name)
    assert not found, f"CSS for classes no code makes: {dict(found)}"
