"""Cell-cell interaction: p-values on the views (2026-12-06).

- The step's test across images (`tl.summarizeSamples` on the per-image log ratios, each image counted once) is
  recorded with the run, so the exported script reproduces it, and its uns key is what the matrix, network and
  binary views pass as `pl.spatialCooccurrence(significance=)` when Significant only is on.
- Significant only and its cut are offered only where that test exists; they open on when the test can reach
  0.05 and off when it cannot (4 images cannot give a p below 0.125).
- Each matrix cell's hover says its adjusted p and the images it rests on, on or off; one image says its own.
- A pair the test stores under its mirror ("10::2", the matrix cell row 2, column 10) greys out with the rest.
- Under 3 images the headline says there are too few to test across them.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import adapter, figures, headlines, results, tools, views

pytest.importorskip("scimappro")

N_IMAGES = 7
KINDS = [str(k) for k in range(11)]


def _tissue(n_images, seed=3):
    """Kinds 0-3 on the left, 4-7 on the right, 8-10 anywhere: the pairs among 0-7 hold in every image, the
    pairs with 8-10 do not. Eleven kinds, so "10" sorts before "2" as text and after it as a number."""
    rng = np.random.default_rng(seed)
    frames = []
    for k in range(n_images):
        n = 1600
        x, y = rng.uniform(0, 600, n), rng.uniform(0, 600, n)
        kind = np.where(x < 300, rng.integers(0, 4, n), rng.integers(4, 8, n))
        anywhere = rng.random(n) < 0.3
        kind = np.where(anywhere, rng.integers(8, 11, n), kind).astype(str)
        frames.append(pd.DataFrame({"X_centroid": x, "Y_centroid": y, "imageid": f"img{k}", "ct": kind}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ct"):
        obs[c] = obs[c].astype("category")
    return obs


def _work(path, images):
    return {"exists": True, "path": str(path), "images": images, "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": ["m1"], "data_mode": "imaging", "x_logged": False,
            "columns": [{"name": "imageid", "kind": "category", "n": len(images), "categories": images},
                        {"name": "ct", "kind": "category", "n": len(KINDS), "categories": KINDS},
                        {"name": "X_centroid", "kind": "number"}, {"name": "Y_centroid", "kind": "number"}]}


def _write(path, obs):
    import anndata as ad

    ad.AnnData(X=np.zeros((len(obs), 1), dtype="float32"), obs=obs,
               var=pd.DataFrame(index=["m1"])).write_h5ad(path)


def _effective(monkeypatch, work):
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"ct": "labels"})
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "has_function", lambda key: True)
    return tools.effective("interaction", {"source": "ct", "radius": 30, "permutations": 30}, work,
                           {"cells": []}, "c1")


def _run(path, eff):
    adapter.execute(str(path), eff["key"], eff["kwargs"], label=eff["label"])
    for step in eff.get("after") or ():
        adapter.execute(str(path), step["key"], step["kwargs"], label=step["label"])


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """Seven images, the step built as the notebook builds it and run once, its call across images included."""
    path = tmp_path_factory.mktemp("pval") / "cohort.h5ad"
    _write(path, _tissue(N_IMAGES))
    work = _work(path, [f"img{k}" for k in range(N_IMAGES)])
    with pytest.MonkeyPatch.context() as mp:
        eff = _effective(mp, work)
    _run(path, eff)
    return eff, work


def _main(entry):
    """The coloured matrix: the last heatmap (the grey one of the pairs that fail the cut lies under it)."""
    data = entry["figure"]["data"]
    return [t for t in data if t.get("type") == "heatmap" and t.get("hovertemplate")
            and t.get("customdata") is not None][-1]


def _labels(trace):
    return [figures._ROW_COUNT.sub(r"\1", str(v)) for v in trace["y"]], [str(v) for v in trace["x"]]


# -- the call across images, recorded with the run ------------------------------------------------------------


def test_the_test_across_images_is_recorded_with_the_step(ran):
    eff, _work_ = ran
    after = [s for s in eff["after"] if s["key"] == "tl.summarizeSamples"]
    assert len(after) == 1
    step = after[0]
    assert step["label"] == f"{eff['label']}_across"
    # Each image counted once: the per-image log ratios against 0, one value per image.
    assert step["kwargs"] == {"values": eff["label"], "nullValue": 0.0, "replicateBy": "imageid",
                              "label": step["label"], "recompute": True}
    assert f"uns:{step['label']}" in step["writes"]


def test_the_views_read_the_test_scimap_pro_recorded(ran):
    eff, work = ran
    test = views.across_test(eff, work)
    assert test["key"] == f"{eff['label']}_across" and test["n"] == N_IMAGES and test["unit"] == "image"
    # Seven images: the signed-rank test can reach 0.05 (smallest p 2 / 2^7).
    assert test["can_reach"] is True and test["min_p"] == pytest.approx(2 / 2 ** N_IMAGES)
    assert views.across_test({"after": []}, work) is None
    assert views.across_test(eff, {**work, "path": None}) is None


# -- the view kwargs --------------------------------------------------------------------------------------------


def test_significance_is_passed_to_matrix_network_and_binary_only_when_on(ran):
    eff, work = ran
    c = views.context("interaction", eff, work)
    key = c.significance["key"]
    for view_id in ("matrix", "network", "binary"):
        view = views.find("interaction", view_id, c)
        on = views.spec("interaction", view, c, {"significant": True, "pval": 0.01})["kwargs"]
        assert on["significance"] == key and on["pVal"] == 0.01
        off = views.spec("interaction", view, c, {"significant": False})["kwargs"]
        assert "significance" not in off and "pVal" not in off
    # Per image there is no pooled p: By image never takes it.
    byimage = views.spec("interaction", views.find("interaction", "byimage", c), c, {"significant": True})
    assert "significance" not in byimage["kwargs"]
    # The cut stays within the control's range.
    assert views.p_cut({"pval": 5}) == 0.2 and views.p_cut({"pval": 0}) == views.P_CUT
    assert views.p_cut({"pval": 0.0001}) == 0.001


def test_without_a_test_across_images_nothing_is_passed(ran):
    eff, work = ran
    plain = {**eff, "after": []}
    c = views.context("interaction", plain, work)
    assert c.significance is None
    kwargs = views.spec("interaction", views.find("interaction", "matrix", c), c, {"significant": True})["kwargs"]
    assert "significance" not in kwargs


# -- the control ------------------------------------------------------------------------------------------------


def test_significant_only_is_a_statistic_control_with_an_editable_cut(ran):
    eff, work = ran
    c = views.context("interaction", eff, work)
    cat = views.catalogue("interaction", c)
    by = {v["id"]: v for v in cat["views"]}
    for view_id in ("matrix", "network", "binary"):
        assert {"significant", "pval"} <= set(by[view_id]["controls"])
        # Seven images can reach 0.05: on from the start, at 0.05.
        assert by[view_id]["defaults"]["significant"] is True and by[view_id]["defaults"]["pval"] == 0.05
    assert "significant" not in by["byimage"]["controls"]
    toggle, cut = cat["controls"]["significant"], cat["controls"]["pval"]
    assert toggle["type"] == "toggle" and toggle["section"] == "statistic" and toggle["label"] == "Significant only"
    assert "7 images" in toggle["note"] and "each image counted once" in toggle["note"]
    assert cut["type"] == "range" and cut["min"] < 0.05 < cut["max"] and cut["requires"] == "significant"
    # Kept with the notebook's display settings.
    assert views.clean_opts({"significant": True, "pval": 0.01, "junk": 1}) == {"significant": True, "pval": 0.01}


def test_the_control_opens_off_when_the_images_cannot_reach_the_cut(ran, monkeypatch):
    eff, work = ran
    monkeypatch.setattr(views, "across_test", lambda eff, work: {"key": "co_across", "n": 4, "unit": "image",
                                                                 "min_p": 0.125, "can_reach": False})
    c = views.context("interaction", eff, work)
    cat = views.catalogue("interaction", c)
    matrix = next(v for v in cat["views"] if v["id"] == "matrix")
    assert matrix["defaults"]["significant"] is False
    assert "With 4 images the smallest possible p is 0.12." in cat["controls"]["significant"]["note"]
    note = figures._significance_note({"fn": "spatialCooccurrence", "kwargs": {"significance": "co_across",
                                                                               "pVal": 0.05}}, c, "")
    assert note == "Grey: adjusted p ≥ 0.05 across 4 images; 4 images cannot give a p below 0.12"


def test_no_control_without_the_test(ran):
    eff, work = ran
    c = views.context("interaction", {**eff, "after": []}, work)
    cat = views.catalogue("interaction", c)
    assert "significant" not in cat["controls"] and "pval" not in cat["controls"]
    assert all("significant" not in v["defaults"] for v in cat["views"])


def test_the_sidebar_writes_the_cut_as_a_p(ran):
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapInspector.js").read_text()
    assert 'c.requires && !V().effective(s, p, c.requires)' in js
    assert '(c.prefix || "") + Number(v).toFixed(Math.max(1, places))' in js


# -- the hover and the grey cells -------------------------------------------------------------------------------


def test_each_cell_says_its_adjusted_p_and_images_on_and_off(ran):
    eff, work = ran
    path = work["path"]
    evidence = results.interaction_evidence(path, eff["label"], f"{eff['label']}_across")
    for opts in ({"significant": False}, {"significant": True}):
        entry = figures.draw("interaction", eff, path, work, "matrix", opts)
        assert not entry.get("error"), entry.get("error")
        main = _main(entry)
        template = main["hovertemplate"]
        assert "Adjusted p, across images: %{customdata[" in template and "Images tested: %{customdata[" in template
        assert "<br>p: " not in template  # SCIMAP Pro's own line, named "adjusted" now
        rows, cols = _labels(main)
        width = len(main["customdata"][0][0])
        for i, a in enumerate(rows):
            for j, b in enumerate(cols):
                if j < i:
                    continue  # the mirrored half is blank
                p, n = evidence[(a, b)]
                cell = main["customdata"][i][j]
                assert cell[width - 1] == str(N_IMAGES)
                assert cell[width - 2] == (headlines.p_text(p) if p is not None else "not tested")


def test_significant_only_greys_every_pair_at_or_above_the_cut_mirrors_too(ran):
    eff, work = ran
    path = work["path"]
    evidence = results.interaction_evidence(path, eff["label"], f"{eff['label']}_across")
    # The test stores the pair once, first in text order: "10::2", never "2::10".
    table = results._uns_frame(path, f"{eff['label']}_across")
    assert "10::2" in set(map(str, table.index)) and "2::10" not in set(map(str, table.index))
    entry = figures.draw("interaction", eff, path, work, "matrix", {"significant": True, "pval": 0.05})
    assert "significance=" in entry["call"] and "pVal=0.05" in entry["call"]
    assert "Grey: adjusted p ≥ 0.05 across 7 images" in entry["note"]
    main = _main(entry)
    rows, cols = _labels(main)
    z = np.array(figures._decode(main["z"]), dtype="float64").reshape(len(rows), len(cols))
    kept = grey = 0
    for i, a in enumerate(rows):
        for j, b in enumerate(cols):
            p, _n = evidence[(a, b)]
            if j < i:
                continue
            if p is not None and p < 0.05:
                kept += 1
                assert np.isfinite(z[i, j]), (a, b, p)
            else:
                grey += 1
                assert not np.isfinite(z[i, j]), (a, b, p)
    assert kept and grey
    # Row 2, column 10 is one of the mirrored pairs and greys out like the rest.
    p_2_10 = evidence[("2", "10")][0]
    assert p_2_10 is None or p_2_10 >= 0.05
    assert not np.isfinite(z[rows.index("2"), cols.index("10")])
    # The greyed cells keep their hover, value included.
    grey_trace = next(t for t in entry["figure"]["data"] if t is not main and t.get("type") == "heatmap")
    assert grey_trace.get("hoverinfo") != "skip" and grey_trace["hovertemplate"] == main["hovertemplate"]
    assert grey_trace["customdata"][rows.index("2")][cols.index("10")][0] is not None
    # Off: every pair coloured, as before.
    off = _main(figures.draw("interaction", eff, path, work, "matrix", {"significant": False}))
    z_off = np.array(figures._decode(off["z"]), dtype="float64").reshape(len(rows), len(cols))
    assert np.isfinite(z_off[np.triu_indices(len(rows))]).all()


def test_the_network_keeps_only_the_significant_pairs(ran):
    eff, work = ran
    entry = figures.draw("interaction", eff, work["path"], work, "network", {"significant": True})
    assert not entry.get("error"), entry.get("error")
    assert "significance=" in entry["call"]
    assert "Only pairs with adjusted p < 0.05 across 7 images" in entry["note"]


def test_one_image_hover_reads_that_images_own_adjusted_p(tmp_path, monkeypatch):
    path = tmp_path / "one.h5ad"
    _write(path, _tissue(1, seed=8))
    work = _work(path, ["img0"])
    eff = _effective(monkeypatch, work)
    assert not eff.get("after")  # one image: nothing to test across
    _run(path, eff)
    c = views.context("interaction", eff, work)
    assert c.significance is None
    entry = figures.draw("interaction", eff, str(path), work, "matrix")
    assert not entry.get("error"), entry.get("error")
    main = _main(entry)
    assert "Adjusted p, this image: %{customdata[" in main["hovertemplate"]
    stored = results._uns_frame(str(path), eff["label"])
    row = stored.iloc[0]
    rows, cols = _labels(main)
    i, j = rows.index(str(row["phenotype"])), cols.index(str(row["neighbour_phenotype"]))
    if j >= i:
        width = len(main["customdata"][i][j])
        assert main["customdata"][i][j][width - 2] == headlines.p_text(float(row["pval_adj"]))


# -- honest words -----------------------------------------------------------------------------------------------


def _pair(a, b, ratio, e=40.0):
    return {"from": a, "to": b, "log_ratio": ratio, "observed": e * 2 ** ratio, "expected": e, "n_images": 2,
            "above": 2 if ratio > 0 else 0, "absent": 0, "floored": False}


def test_under_three_images_the_headline_says_the_test_is_too_weak():
    two = headlines.interaction([_pair("A", "B", 1.0)], n_images=2, symmetric=True, across=None)
    assert "With 2 images there are too few to test across them: this describes the images." in \
        two["headline"]["rest"]
    one = headlines.interaction([_pair("A", "B", 1.0)], n_images=1, symmetric=True, across=None)
    assert "too few to test" not in one["headline"]["rest"]
    assert tools.ACROSS_MIN == headlines.ACROSS_MIN == 3
