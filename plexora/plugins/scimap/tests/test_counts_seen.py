"""Whether Normalize and PCA & neighbors worked, seen (countfigs, 2026-12-27).

- Normalize measures the counts each cell held (`pp.qcMetrics`) before it scales them: Counts per cell draws them by image
  beside the total, and the step says when that total is far above them.
- Genes leaves the cells without a gene out of its bars and says how many there are.
- PCA & neighbors asks SCIMAP Pro whether a component follows the counts per cell, draws it, and warns.
- On SCIMAP Pro 0.1.47, whose PCA cannot tell, nothing is asked, nothing is claimed, and How many draws the variance alone.
"""

from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import scipy.sparse as sparse

from plexora.plugins.scimap.server import adapter, countfigs, figures, install, reading, results, tools, views, working

pytest.importorskip("scimappro")

IMAGES, GENES = 240, 60


def _long(i):
    return f"Patient_{i:03d}_descending_colon_biopsy_region_{i % 7}"


@pytest.fixture(scope="module")
def counted(tmp_path_factory):
    """240 images with long names, 60 genes, cells whose counts differ tenfold for reasons of no kind of cell."""
    rng = np.random.default_rng(1)
    n = IMAGES * 25
    kind = rng.integers(0, 3, n)
    share = np.full((n, GENES), 1.0)
    for k in range(3):
        share[np.ix_(kind == k, range(10 * k, 10 * k + 10))] = 4.0
    share /= share.sum(axis=1, keepdims=True)
    deep = np.exp(rng.normal(np.log(150), 0.9, n))
    X = rng.poisson(share * deep[:, None])
    X[:, GENES - 1] = 0                                  # a gene no cell holds
    path = tmp_path_factory.mktemp("counted") / "work.h5ad"
    image = np.repeat([_long(i) for i in range(IMAGES)], 25)
    ad.AnnData(X=sparse.csr_matrix(X.astype("float32")),
               obs=pd.DataFrame({"imageid": pd.Categorical(image), "arm": pd.Categorical(np.where(np.arange(n) % 50 < 25, "a", "b")),
                                 "X_centroid": rng.uniform(0, 1000, n), "Y_centroid": rng.uniform(0, 1000, n)},
                                index=[f"c{i}" for i in range(n)]),
               var=pd.DataFrame(index=[f"GENE{i}" for i in range(GENES)])).write_h5ad(path)
    held = X.sum(axis=1)
    done = {}
    for target in (10000, 150):
        for tool, params in (("normalize", {"target": target}), ("pca", {"components": 10, "variable": False})):
            work = _work(path)
            eff = tools.effective(tool, params, work, {"cells": []}, tool)
            for step in eff.get("before") or []:
                adapter.execute(str(path), step["key"], step["kwargs"], label=step.get("label"), writes=step.get("writes") or ())
            adapter.execute(str(path), eff["key"], eff["kwargs"], label=eff.get("label"))
            work = _work(path)
            opts = {"depth": {"image_group": "arm"}}
            drawn = {v: figures.draw(tool, eff, str(path), work, v, opts.get(v, {}), {"image_groups": ["arm"]})
                     for v in (("depth", "histograms") if tool == "normalize" else ("variance",))}
            files = {(v, f): figures.export(tool, eff, str(path), work, v, f, {"image_groups": ["arm"]}, view=v, opts={})[0]
                     for v in drawn for f in ("png", "pdf")} if target == 150 else {}
            done[tool, target] = (eff, work, drawn, results.summarize(tool, eff, str(path), work), files)
    return path, held, image, done


def _work(path):
    info = working.describe(str(path), refresh=True)
    return {**info, "exists": True, "path": str(path), "image_column": "imageid", "x_column": "X_centroid",
            "y_column": "Y_centroid", "data_mode": "st-cell", "coordinate_unit": "um"}


needs_covariate = pytest.mark.skipif(not install.supports("pca_covariate"), reason="pp.pca has no covariate")


def test_counts_per_cell_are_the_counts_before_scaling(counted):
    _path, held, image, done = counted
    eff, _work_, drawn, said, _files = done["normalize", 10000]
    assert [s["key"] for s in eff["before"]] == ["pp.qcMetrics", "pp.normalizeTotal"]
    made = drawn["depth"]
    assert "error" not in made, made["error"]
    assert made["title"] == "Counts per cell before scaling, by arm"
    middle = next(t for t in made["figure"]["data"] if t["name"] == "The middle cell")
    want = pd.Series(held).groupby(image).median()
    at = dict(zip(middle["x"], np.asarray(middle["base"]) / 0.98))
    assert len(at) == IMAGES and all(at[i] == pytest.approx(want[i]) for i in want.index)
    assert said["middle"] == pytest.approx(np.median(held))
    assert "The middle cell held " in said["headline"]["rest"]


def test_240_images_with_long_names_leave_no_wall_of_text(counted):
    made = counted[3]["normalize", 10000][2]["depth"]
    layout = made["figure"]["layout"]
    assert layout["xaxis"]["showticklabels"] is False
    heads = [a["text"] for a in layout["annotations"] if a.get("name") == "column group"]
    assert heads == ["a (120)", "b (120)"]


def test_the_total_is_named_on_its_line_only_where_no_box_is(counted):
    def said(target):
        fig = counted[3]["normalize", target][2]["depth"]["figure"]
        return ([a["text"] for a in fig["layout"]["annotations"] if a.get("name") == "target"],
                [t["name"] for t in fig["data"] if t["name"].startswith("Scaled")])

    assert said(10000) == (["Every cell scaled to 10,000"], [])
    assert said(150) == ([], ["Scaled to 150"])


def test_the_step_says_when_its_total_is_far_above_the_cells(counted):
    far, near = (counted[3]["normalize", t][3] for t in (10000, 150))
    text = next(n["text"] for n in far["notes"] if "times what the middle cell held" in n["text"])
    assert text.endswith(f"use about {countfigs.near(far['middle']):,}.")
    assert not any("times what" in n["text"] for n in near.get("notes") or ())


def test_genes_open_on_the_ones_with_the_most_counts_and_count_the_cells_without(counted):
    path, _held, _image, done = counted
    made = done["normalize", 10000][2]["histograms"]
    X = ad.read_h5ad(path).X.toarray()
    top = [f"GENE{i}" for i in np.argsort(-X.sum(axis=0), kind="stable")[:6]]
    assert sorted(made["shows"]["markers"]) == sorted(top)
    share = dict((g, s) for g, s in made["carried"])
    g = made["shows"]["markers"][0]
    assert share[g] == pytest.approx(100 * (X[:, int(g[4:])] > 0).mean())
    bars = next(t for t in made["figure"]["data"] if t["name"] == g)
    assert sum(bars["y"]) == int((X[:, int(g[4:])] > 0).sum()), "the cells without it are not in a bar"


def test_a_gene_no_cell_holds_draws(counted):
    path, _held, _image, done = counted
    eff, work = done["normalize", 150][:2]
    made = figures.draw("normalize", eff, str(path), work, "histograms", {"markers": [f"GENE{GENES - 1}"]}, {})
    assert "error" not in made and made["carried"] == [[f"GENE{GENES - 1}", 0.0]]


@needs_covariate
def test_a_component_that_follows_the_counts_is_amber_and_said(counted):
    eff, _w, drawn, said, _f = counted[3]["pca", 10000]
    assert eff["before"][-1]["kwargs"]["covariate"] == "total_counts"
    assert abs(said["follows"]["r"]) >= countfigs.FOLLOWS
    note = next(n for n in said["notes"] if n["kind"] == "follows")
    assert "Normalize to about" in note["text"]
    amber = next(t for t in drawn["variance"]["figure"]["data"] if t["name"] == "Follows the counts per cell")
    assert said["follows"]["component"] in amber["x"]
    facts = [f["text"] for f in reading.in_result("pca", "variance", said, entry=drawn["variance"], mode="st-cell")]
    assert any("follows the counts per cell" in t for t in facts), facts


@needs_covariate
def test_a_total_near_the_middle_cell_takes_it_out_as_far_as_it_can(counted):
    """It does here only in part: these cells differ tenfold. The step never sends one back to the total it already has."""
    before, after = (counted[3]["pca", t][3] for t in (10000, 150))
    assert abs(after["follows"]["r"]) < abs(before["follows"]["r"])
    said = next(n["text"] for n in after["notes"] if n["kind"] == "follows")
    assert "Normalize to about" not in said and "leave the cells with the fewest counts out in Check quality" in said


def test_a_component_that_does_not_follow_the_counts_is_a_quiet_note():
    from plexora.plugins.scimap.server import headlines

    note, = headlines.depth_left({"component": 2, "r": -0.63}, 190.0, {"data_mode": "st-cell"}, 200.0)
    assert note["kind"] == "caveat" and "component 2, 0.63" in note["text"]


def test_every_plot_can_be_saved(counted):
    for tool in ("normalize", "pca"):
        for (view, fmt), body in counted[3][tool, 150][4].items():
            assert body.startswith(b"\x89PNG" if fmt == "png" else b"%PDF"), (view, fmt)


def test_released_scimap_pro_is_asked_nothing_it_cannot_do(counted, monkeypatch):
    """SCIMAP Pro 0.1.47: no `covariate`. The step runs, How many draws the variance, nothing is said about the counts."""
    path, _held, _image, done = counted
    _eff, work = done["pca", 150][:2]
    monkeypatch.setattr(install, "supports", lambda key: key != "pca_covariate")
    eff = tools.effective("pca", {"components": 10, "variable": False}, work, {"cells": []}, "p")
    assert "covariate" not in eff["before"][-1]["kwargs"]
    held = results._uns_frame  # noqa: SLF001

    def without(path, key):
        if key == "X_pca_covariate":
            raise KeyError(key)
        return held(path, key)

    monkeypatch.setattr(results, "_uns_frame", without)
    monkeypatch.setattr(countfigs, "_held", lambda path, key, make: make())
    made = figures.draw("pca", eff, str(path), work, "variance", {}, {})
    assert "error" not in made, made["error"]
    assert [t["name"] for t in made["figure"]["data"]] == ["Component"]
    assert made["explained"]["follows"] is None and made["explained"]["n"] == 10
    said = results.pca_summary(eff, work, str(path))
    assert "notes" not in said and "follows" not in said


def test_a_normalize_from_before_keeps_its_genes_and_offers_no_counts(counted):
    path, _held, _image, done = counted
    eff, work = done["normalize", 150][:2]
    old = {**eff, "before": [s for s in eff["before"] if s["key"] != "pp.qcMetrics"]}
    ids = [v["id"] for v in views.catalogue("normalize", views.context("normalize", old, work, {}))["views"]]
    assert ids == ["histograms"]
    assert results.normalize_summary(old, work, str(path))["headline"]["rest"].endswith("which the next steps read.")


@pytest.mark.parametrize("value,want", [(189, 200), (340, 300), (1450, 1500), (27, 30), (9000, 10000), (0, 0), (1, 1)])
def test_a_round_total(value, want):
    assert countfigs.near(value) == want


def test_a_normalize_step_opens_on_the_counts(counted):
    eff, work = counted[3]["normalize", 150][:2]
    assert views.default_panels("normalize", views.context("normalize", eff, work, {}))[0]["view"] == "depth"


def test_a_map_colored_by_a_gene_reads_the_normalized_layer(counted):
    """X still holds counts: a gene's raw count on a map is mostly how much was read of the cell."""
    path, _held, _image, done = counted
    work = done["pca", 150][1]
    eff = tools.effective("umap", {}, work, {"cells": []}, "umap")
    c = views.context("umap", eff, work, {})

    def spec(view, color, ctx=c):
        return views.spec("umap", views.find("umap", view, ctx), ctx, {"color": color})

    for view in ("embedding", "tissue"):
        gene, column = spec(view, "GENE3"), spec(view, "imageid")
        assert gene["kwargs"]["layer"] == gene["scatter"]["layer"] == "log"
        assert not column["scatter"]["layer"]
    assert views.gene_layer_of(work) == "log" and views.gene_layer_of({**work, "layers": ["X"]}) is None
    # A matrix that is not counts, or has no logged layer: read as it was.
    for other in ({**work, "layers": ["X"]}, {**work, "data_mode": "imaging", "layers": ["X", "raw"]}):
        ctx = views.context("umap", eff, other, {})
        assert not spec("embedding", "GENE3", ctx)["scatter"]["layer"]
