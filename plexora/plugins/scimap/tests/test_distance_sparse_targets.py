"""Spatial distance: a pair is read in an image only when the image holds at least
20 cells of the target kind (SCIMAP Pro `pl.spatialDistance(minCells=)`).

A nearest distance to three cells in one corner of a slide is ~10,000 px from
everything: it measures how sparse the kind is, not how close. The views pass
`minCells` (a Fewest cells to measure to control), the headline and "In your
result" leave such an image out of the pair and say how many pairs lost one,
and a pixel distance past 1,000 says it is in pixels.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import headlines, reading, results, views


def _work(path=None, images=("a", "b"), **extra):
    return {"exists": True, "path": path, "images": list(images), "image_column": "imageid", "uns": [],
            "layers": ["X"], "markers": ["m1"], "data_mode": "imaging",
            "columns": [{"name": "ct", "kind": "category", "n": 3, "categories": ["B", "R", "T"]}], **extra}


def _eff(n_perms=0):
    kwargs = {"phenotype": "ct", "summary": "median", "imageId": "imageid"}
    if n_perms:
        kwargs["nPerms"] = n_perms
    return {"label": "spatialDistance", "inputs": {"source": "ct"}, "kwargs": kwargs}


@pytest.fixture(scope="module")
def sparse(tmp_path_factory):
    """Two images of 600 cells over 20,000 px; R has 3 cells in one corner of image a, 60 spread over b."""
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(11)
    frames = []
    for image, rare in (("a", 3), ("b", 60)):
        xy = rng.uniform(0, 20000, (600, 2))
        kind = np.array(["T"] * 300 + ["B"] * (300 - rare) + ["R"] * rare, dtype=object)
        if image == "a":
            xy[-rare:] = rng.uniform(0, 300, (rare, 2))
        frames.append(pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1], "imageid": image,
                                    "ct": kind}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    obs["ct"] = obs["ct"].astype("category")
    obs["imageid"] = obs["imageid"].astype("category")
    path = tmp_path_factory.mktemp("sparse") / "sparse.h5ad"
    ad.AnnData(X=np.zeros((len(obs), 1), dtype="float32"), obs=obs,
               var=pd.DataFrame(index=["m1"])).write_h5ad(path)
    adapter.execute(str(path), "sp.spatialDistance",
                    {"phenotype": "ct", "summary": "median", "imageId": "imageid", "label": "spatialDistance"},
                    label="spatialDistance")
    return str(path)


def test_one_floor_everywhere():
    assert headlines.DISTANCE_MIN_CELLS == views.DISTANCE_MIN_CELLS == 20
    pytest.importorskip("scimappro")
    from scimappro.pl.spatialDistance import MIN_CELLS

    assert MIN_CELLS == headlines.DISTANCE_MIN_CELLS


def test_every_distance_view_passes_min_cells_and_offers_the_control():
    c = views.context("distance", _eff(10), _work())
    for view_id in ("chance", "matrix", "distribution", "byimage"):
        view = views.find("distance", view_id, c)
        assert "target_cells" in view.controls, view_id
        assert views.spec("distance", view, c, {})["kwargs"]["minCells"] == 20, view_id
        assert views.spec("distance", view, c, {"target_cells": 5})["kwargs"]["minCells"] == 5, view_id
    control = views.controls(c)["target_cells"]
    assert control["type"] == "range" and control["min"] == 0
    assert views.min_cells({"target_cells": "junk"}) == 20 and views.min_cells({"target_cells": -3}) == 0
    # Kept with the notebook (clean_opts keeps only known keys), and read back as a whole number.
    kept = views.clean_opts({"target_cells": 35})
    assert kept == {"target_cells": 35.0}
    assert views.spec("distance", views.find("distance", "matrix", c), c, kept)["kwargs"]["minCells"] == 35


def test_headline_leaves_sparse_images_out_and_says_so(sparse):
    body = results.distance(sparse, "spatialDistance", "ct", _work(sparse))
    assert body["min_cells"] == 20
    assert body["target_counts"]["a"]["R"] == 3 and body["target_counts"]["b"]["R"] == 60
    # Every pair to R lost image a; nothing else did.
    assert sorted(tuple(p) for p in body["left_out"]) == [("B", "R"), ("R", "R"), ("T", "R")]
    notes = [n["text"] for n in body["notes"]]
    assert "3 pairs left out: under 20 cells of the target type in an image." in notes
    # Three cells in a corner put image a's T -> R far beyond image b's.
    samples = results._uns_frame(sparse, "spatialDistance_samples")
    assert samples.loc["a", "T::R"] > 5 * samples.loc["b", "T::R"]
    every = results.distance(sparse, "spatialDistance", "ct", _work(sparse), min_cells=0)
    assert every["left_out"] == []
    assert not any("left out: under" in n["text"] for n in every["notes"])


def test_older_run_without_the_counts_table_counts_obs(sparse, tmp_path):
    import shutil

    import h5py

    old = tmp_path / "old.h5ad"
    shutil.copy(sparse, old)
    with h5py.File(old, "r+") as f:
        del f["uns"]["spatialDistance_counts"]
    body = results.distance(str(old), "spatialDistance", "ct", _work(str(old)))
    assert body["target_counts"]["a"]["R"] == 3
    assert sorted(tuple(p) for p in body["left_out"]) == [("B", "R"), ("R", "R"), ("T", "R")]


def test_headline_never_names_a_pair_built_on_three_cells():
    kinds = {k: {"cells": 600, "large": True} for k in ("B", "T", "R")}
    # results.distance has already dropped image a from T->R: the pooled value is image b's.
    pairs = [{"from": "T", "to": "B", "distance": 300.0}, {"from": "B", "to": "T", "distance": 320.0},
             {"from": "T", "to": "R", "distance": None}, {"from": "B", "to": "R", "distance": None}]
    made = headlines.distance(pairs, unit="px", null=False, kinds=kinds, left_out=2, min_cells=20)
    text = made["headline"]["strong"] + made["headline"]["rest"]
    assert "R" not in text.replace("Closest", "")
    assert made["notes"][0]["text"] == "2 pairs left out: under 20 cells of the target type in an image."
    assert made["contract"]["min_cells"] == 20
    one = headlines.distance(pairs, unit="px", null=False, kinds=kinds, left_out=1)
    assert one["notes"][0]["text"].startswith("1 pair left out:")


def test_large_pixel_distances_are_written_out_with_their_unit():
    pairs = [{"from": "A", "to": "B", "distance": 32.1}, {"from": "B", "to": "A", "distance": 8783.0}]
    made = headlines.distance(pairs, unit="px", null=False)
    assert made["headline"]["strong"].endswith("32.1 px")
    assert "8,780 px (medians)" in made["headline"]["rest"] and "e+03" not in made["headline"]["rest"]
    assert headlines._distance_words(15134.8) == "15,100" and headlines._distance_words(12.0) == "12"


def test_chance_headline_drops_images_under_the_floor(sparse, tmp_path):
    pytest.importorskip("scimappro")
    import shutil

    from plexora.plugins.scimap.server import adapter

    path = tmp_path / "shuffled.h5ad"
    shutil.copy(sparse, path)
    adapter.execute(str(path), "sp.spatialDistance",
                    {"phenotype": "ct", "summary": "median", "imageId": "imageid", "nPerms": 3,
                     "label": "spatialDistance", "recompute": True}, label="spatialDistance")
    null = results._distance_null(str(path), "spatialDistance", 20)
    t_to_r = next(p for p in null if p["from"] == "T" and p["to"] == "R")
    assert t_to_r["n_images"] == 1 and t_to_r["left_out"] is True
    t_to_b = next(p for p in null if p["from"] == "T" and p["to"] == "B")
    assert t_to_b["n_images"] == 2 and t_to_b["left_out"] is False
    body = results.distance(str(path), "spatialDistance", "ct", _work(str(path)))
    assert any(n["text"].startswith("3 pairs left out") for n in body["notes"])


def test_in_your_result_skips_sparse_targets_and_follows_the_view(sparse):
    body = results.distance(sparse, "spatialDistance", "ct", _work(sparse))
    body["kinds"] = {}  # every kind read, so only the target floor decides

    def said(opts, view="byimage"):
        return " ".join(f.get("text") or "" for f in reading._distance("distance", view, body, opts, {}, None))

    one = said({"image": "a"})
    assert "nearest R" not in one
    assert "3 pairs left out: under 20 cells of the target type in an image." in one
    assert "left out" not in said({"image": "a", "target_cells": 0})
    assert "left out" not in said({"image": "b"})
