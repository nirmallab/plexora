"""Related clusters and Related neighborhoods open on every marker (or cell type), with Show: All | Differing and
the list of markers beside Cut the tree into (owner, 2026-12-22): a 4-marker panel's tree had left out MHCII,
being built from the differing markers only."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from plexora.plugins.scimap.server import related, views

STATIC = Path(__file__).resolve().parents[1] / "static"


def _patched(means, share=None):
    original = related.cluster_means
    related.cluster_means = lambda *a, **k: (means, share)
    return original


def _means(n_markers, n_groups=6, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.random((n_groups, n_markers)), index=[str(i) for i in range(n_groups)],
                        columns=[f"M{i}" for i in range(n_markers)])


def test_pick_of_opens_on_all_and_caps_a_large_panel():
    assert related.pick_of(None, 4) == "all"
    assert related.pick_of("differing", 4) == "differing"
    assert related.pick_of("nonsense", 4) == "all"
    assert related.pick_of("all", related.ALL_MOST + 1) == "differing"


def test_a_small_panel_opens_on_every_marker_and_its_tree_uses_them():
    means = _means(4)
    original = _patched(means)
    try:
        out = related.payload("x", "km", list(means.columns), logged=False)
        diff = related.payload("x", "km", list(means.columns), logged=False, pick="differing")
    finally:
        related.cluster_means = original
    assert out["pick"] == "all" and out["picks"] is True
    assert out["default"] == out["shown"] == list(means.columns)
    assert out["tree"]["markers"] == list(means.columns)
    assert diff["pick"] == "differing" and diff["default"] == related.default_markers(means, None, False)


def test_a_large_panel_shows_its_differing_markers_only():
    means = _means(related.ALL_MOST + 20)
    original = _patched(means)
    try:
        out = related.payload("x", "km", list(means.columns), logged=False, pick="all")
    finally:
        related.cluster_means = original
    assert out["pick"] == "differing" and out["picks"] is False
    assert len(out["default"]) <= related.MOST_DEFAULT


def test_neighborhoods_by_cell_type_open_on_every_cell_type(monkeypatch):
    shares = _means(5, seed=1)
    shares = shares.div(shares.sum(axis=1), axis=0)
    monkeypatch.setattr(related, "kind_shares", lambda *a, **k: shares)
    out = related.kinds_payload("x", "nb", "phenotype")
    assert out["pick"] == "all" and out["default"] == list(shares.columns)
    diff = related.kinds_payload("x", "nb", "phenotype", pick="differing")
    assert diff["pick"] == "differing"


def test_show_travels_from_the_view_settings_and_is_kept(monkeypatch):
    assert "related_pick" in views._KEYS
    monkeypatch.setattr(views, "resolve", lambda c, o: {"layer": None, "log": False})
    c = views.Ctx(tool="cluster", label="km", source=None, image=None, images=[], markers=["A", "B"], columns={},
                  layer="X", log=False, x="X_centroid", y="Y_centroid", group="km")
    kw = views._related_kw(c, {"related_pick": "differing"})
    assert kw["pick"] == "differing"
    assert views._related_kw(c, {})["pick"] is None
    assert views._related_kw(c, {"related_pick": "bogus"})["pick"] is None


def test_the_plot_draws_show_and_the_list_beside_the_cut():
    js = (STATIC / "scimapRelated.js").read_text(encoding="utf-8")
    assert "function featureRow()" in js and "featureRow())" in js
    assert "args.set({ related_pick: v, [control]: null })" in js
    # A large panel's list: two columns and a search (owner, 2026-12-22).
    assert "const LARGE_PANEL = 10;" in js and "columns: large ? 2 : 1, search: large," in js
    views_js = (STATIC / "scimapViews.js").read_text(encoding="utf-8")
    assert "set: (patch) => setOpts(s.cell.id, p.id, patch)" in views_js
