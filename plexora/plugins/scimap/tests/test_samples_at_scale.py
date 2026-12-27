"""What each sample holds, over hundreds of samples (samplefigs, 2026-12-27).

- Cells per mm² is a bar per image, or per patient with its images added up before the division; grouped by a sample
  column, in an order, one kind alone. Its table stays, as numbers.
- A bar chart's samples stand by a kind of cell or by how many cells they hold.
- By image shows each marker's mean inside one kind of cell, image by image; an image with too few is left out.
- "In your result" reads what is drawn, and says where share and density point opposite ways.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, reading, results, samplefigs, tools, views

pytest.importorskip("scimappro")

IMAGES, KINDS, MARKERS = 300, 30, 12


def _write(path, obs, X, markers):
    import anndata as ad

    obs = obs.reset_index(drop=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in obs.columns:
        if obs[c].dtype == object:
            obs[c] = obs[c].astype("category")
    ad.AnnData(X=X.astype("float32"), obs=obs, var=pd.DataFrame(index=markers)).write_h5ad(path)
    return str(path)


def _step(path, tool, obs, markers, monkeypatch, groups=("arm",), **display):
    """The step's context as the notebook makes it, without the notebook."""
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"kind": "labels", "patient": "samples", "arm": "samples"})
    work = {"exists": True, "path": path, "images": sorted(set(obs.imageid)), "image_column": "imageid", "uns": [],
            "layers": ["X"], "raw": False, "markers": markers, "data_mode": "imaging", "coordinate_unit": "um",
            "x_column": "X_centroid", "y_column": "Y_centroid",
            "columns": [{"name": n, "kind": "category", "n": obs[n].nunique()} for n in ("imageid", "patient", "arm", "kind")]}
    eff = tools.effective(tool, {"inputs": {"labels": "kind"}}, work, {"cells": []}, "c1")
    monkeypatch.setattr(views.Ctx, "categories", lambda self, name: sorted(set(obs[name].astype(str))) if name in obs else [])
    shown = {"image_groups": list(groups), "splits": ["arm", "patient"], **display}
    eff = {**eff, "display": {**(eff.get("display") or {}), "splits": ["arm", "patient"]}}
    return eff, work, shown


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """300 images of 150 patients, 30 kinds, 12 markers. Image i0000 is thin and mostly k00; i0002 is crowded, with a
    smaller share of k00 and more of it per mm²."""
    rng = np.random.default_rng(3)
    frames = []
    for i in range(IMAGES):
        n = {0: 100, 2: 600}.get(i, 160)
        kinds = {0: ["k00"] * 60 + ["k01"] * 40, 2: ["k00"] * 180 + ["k01"] * 420}.get(
            i, [f"k{k:02d}" for k in rng.integers(0, KINDS, n)])
        frames.append(pd.DataFrame({"imageid": f"i{i:04d}", "patient": f"p{i // 2:03d}", "arm": "a" if i % 4 < 2 else "b",
                                    "kind": kinds, "X_centroid": rng.uniform(0, 300, n), "Y_centroid": rng.uniform(0, 300, n)}))
    obs = pd.concat(frames, ignore_index=True)
    X = rng.gamma(2.0, 1.0, (len(obs), MARKERS))
    X[(obs.imageid == "i0002").to_numpy()] += 3.0  # one image bright in every marker
    markers = [f"m{j}" for j in range(MARKERS)]
    return _write(tmp_path_factory.mktemp("cohort") / "cohort.h5ad", obs, X, markers), obs, markers


@pytest.fixture
def mix(cohort, monkeypatch):
    path, obs, markers = cohort
    return (path, obs, *_step(path, "composition", obs, markers, monkeypatch))


def test_density_is_a_bar_per_image_that_reads_at_300(mix):
    path, obs, eff, work, shown = mix
    made = figures.draw("composition", eff, path, work, "density", {}, shown)
    assert "error" not in made, made
    fig = made["figure"]
    assert made["kind"] == "lines" and len(fig["data"]) == KINDS and len(fig["data"][0]["x"]) == IMAGES
    assert fig["layout"]["xaxis"]["showticklabels"] is False, "300 names on one axis cannot be read"
    # Its numbers are tl.cellDensity's, whole.
    held = results.cell_density(path, "kind", work, eff["display"]["density"])
    at = held["images"].index("i0002")
    bar = next(t for t in fig["data"] if t["name"] == "k00")
    assert round(bar["y"][bar["x"].index("i0002")]) == held["per_mm2"][at][held["kinds"].index("k00")]
    assert made["call"].startswith("sm.tl.cellDensity(")


def test_density_adds_a_patients_images_up_before_it_divides(mix):
    path, obs, eff, work, shown = mix
    made = figures.draw("composition", eff, path, work, "density", {"sample": "patient"}, shown)
    names = made["figure"]["data"][0]["x"]
    assert len(names) == IMAGES // 2
    cells, area = results.density_counts(path, "kind", work, eff["display"]["density"])
    want = (cells.at["i0000", "k00"] + cells.at["i0001", "k00"]) / (area["i0000"] + area["i0001"])
    bar = next(t for t in made["figure"]["data"] if t["name"] == "k00")
    assert bar["y"][names.index("p000")] == pytest.approx(want, abs=0.1)
    assert "2 images" in bar["customdata"][names.index("p000")]


def test_density_stands_in_an_order_inside_each_group(mix):
    path, obs, eff, work, shown = mix
    made = figures.draw("composition", eff, path, work, "density", {"image_group": "arm", "sort_by": "k05"}, shown)
    bar = next(t for t in made["figure"]["data"] if t["name"] == "k05")
    arm = dict(zip(obs.imageid, obs.arm))
    order = [arm[i] for i in bar["x"]]
    assert order == sorted(order)
    assert made["figure"]["data"][0]["name"] == "k05", "the kind they stand by is on the axis"
    first = [v for v, g in zip(bar["y"], order) if g == "a"]
    assert first == sorted(first, reverse=True)
    assert [n["text"] for n in made["figure"]["layout"]["annotations"]] == ["a (150)", "b (150)"]
    assert made["title"] == "Cells per mm² of tissue, per image, most k05 first, by arm"


def test_the_reading_says_where_share_and_density_disagree(mix):
    path, obs, eff, work, shown = mix
    made = figures.draw("composition", eff, path, work, "density", {"images": ["i0000", "i0002"], "groups": ["k00", "k01"]}, shown)
    against = made["sampled"]["against"]
    assert against["less"][0] == "i0002" and against["more"][0] == "i0000"
    said = [f["text"] for f in reading.in_result("composition", "density", {"column": "kind"}, entry=made, mode="imaging")]
    assert any(t.startswith("K00 is a smaller share of i0002 than of i0000 (30% against 60%), with more cells per mm²")
               or t.startswith("k00 is a smaller share of i0002 than of i0000 (30% against 60%), with more cells per mm²")
               for t in said), said
    assert said[-2].endswith("Compare groups tests a difference.") or any("Compare groups tests" in t for t in said)


@pytest.mark.parametrize("sort,per", [("k00", "imageid"), (samplefigs.TOTAL, "imageid"), ("k00", "patient")])
def test_bars_stand_by_a_kind_or_by_their_cells(mix, sort, per):
    path, obs, eff, work, shown = mix
    made = figures.draw("composition", eff, path, work, "stacked", {"sort_by": sort, "sample": per}, shown)
    assert "error" not in made, made
    table = pd.crosstab(obs[per], obs.kind)
    value = table.sum(axis=1) if sort == samplefigs.TOTAL else table[sort] / table.sum(axis=1)
    ticks = made["figure"]["layout"]["xaxis"]
    assert value[made["figure"]["data"][0]["hovertext"]].is_monotonic_decreasing
    assert ticks["title"]["text"] == (f"Image ({IMAGES})" if per == "imageid" else f"Patient ({IMAGES // 2})")
    assert ticks["showticklabels"] is False
    assert made["figure"]["layout"]["yaxis"]["title"]["text"] == "Share of cells (%)"
    if sort != samplefigs.TOTAL:
        key = sorted((t for t in made["figure"]["data"]), key=lambda t: t["legendrank"])
        assert key[0]["name"] == sort == made["figure"]["data"][0]["name"], "the key lists them as they are stacked"


def test_a_share_among_the_kinds_shown_says_so(mix):
    path, obs, eff, work, shown = mix
    c = views.context("composition", eff, work, shown)
    title = views.spec("composition", views.find("composition", "stacked", c), c, {"groups": ["k01", "k02", "k03"]})["title"]
    assert title == "Share among the 3 cell types shown, per image"


def test_the_reading_shares_out_the_kinds_shown(mix):
    path, obs, eff, work, shown = mix
    opts = {"groups": ["k01", "k02"], "images": ["i0004", "i0006"]}
    made = figures.draw("composition", eff, path, work, "stacked", opts, shown)
    body = results.summarize("composition", eff, path, work)
    said = [f["text"] for f in reading.in_result("composition", "stacked", body, opts=opts, entry=made, mode="imaging")]
    held = obs[obs.imageid.isin(opts["images"]) & obs.kind.isin(opts["groups"])].kind.value_counts()
    big = held.index[0]
    assert f"is the largest share: {100 * held.iloc[0] / held.sum():.0f}% of the cells shown ({held.iloc[0]})." in said[0], (big, said)


def test_the_per_patient_reading_counts_patients(mix):
    path, obs, eff, work, shown = mix
    made = figures.draw("composition", eff, path, work, "stacked", {"sample": "patient"}, shown)
    body = results.summarize("composition", eff, path, work)
    said = [f["text"] for f in reading.in_result("composition", "stacked", body, opts={"sample": "patient"}, entry=made, mode="imaging")]
    assert any("150 patients" in t for t in said) and not any("images" in t for t in said), said


def test_by_image_reads_one_kind_of_cell(cohort, monkeypatch):
    path, obs, markers = cohort
    eff, work, shown = _step(path, "expression", obs, markers, monkeypatch)
    made = figures.draw("expression", eff, path, work, "by_image", {"within": "k01", "image_group": "arm", "sort_by": "m3"}, shown)
    assert "error" not in made, made
    heat = made["figure"]["data"][0]
    n = pd.crosstab(obs.imageid, obs.kind)["k01"]
    kept = set(n[n >= samplefigs.FEWEST].index)
    assert set(heat["x"]) == kept and len(kept) < IMAGES, "an image with a handful of these cells has no mean"
    assert "with fewer than 10 of these cells left out" in made["note"]
    assert heat["y"] == markers
    assert made["title"] == "Mean of each marker in k01, per image, by arm, highest m3 first"


def test_by_image_flags_an_image_bright_in_everything(cohort, monkeypatch):
    path, obs, markers = cohort
    eff, work, shown = _step(path, "expression", obs, markers, monkeypatch)
    made = figures.draw("expression", eff, path, work, "by_image", {}, shown)
    assert made["sampled"]["bright"] == ["i0002", MARKERS]
    said = [f["text"] for f in reading.in_result("expression", "by_image", {}, entry=made, mode="imaging")]
    assert any("may be stained brighter overall" in t for t in said), said


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_both_are_written_as_files(mix, cohort, monkeypatch, fmt):
    path, obs, eff, work, shown = mix
    data, name = figures.export("composition", eff, path, work, "density", fmt, shown, view="density",
                                opts={"image_group": "arm", "hidden": ["k02"]})
    assert name.endswith(f"density.{fmt}") and len(data) > 1000
    eff, work, shown = _step(path, "expression", obs, cohort[2], monkeypatch)
    data, _ = figures.export("expression", eff, path, work, "by_image", fmt, shown, view="by_image", opts={"within": "k01"})
    assert len(data) > 1000


def test_every_new_view_can_be_read():
    for family, names in (("composition", ("density", "density_table")), ("expression", ("by_image",))):
        for name in names:
            assert reading.load(family)["views"][name]["question"]
