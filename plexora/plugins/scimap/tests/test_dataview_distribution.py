"""The View data sheet's Distributions tab: histograms, density and box-plot
numbers of markers and number columns, split by a label column or by a
temporary selection -- read only, nothing written to the working file.

Most tests run on a small synthetic working file with the work record handed
in directly (no Prepare); the last one goes through the routes of a prepared
notebook.
"""

from __future__ import annotations

import os

import numpy as np
import pytest

from plexora.plugins.scimap.server import dataview
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.tests.test_scimap_flow import _ok, _run, client  # noqa: F401

N = 2000
MARKERS = ["CD3", "CD20", "CD45"]
PHENO_COLORS = {"B": "#0072B2", "NK": "#009E73", "T": "#C68800"}


@pytest.fixture
def work(tmp_path, monkeypatch):
    import anndata as ad
    import pandas as pd

    rng = np.random.default_rng(1)
    X = rng.normal(5, 1, size=(N, len(MARKERS))).astype(np.float32)
    pheno = np.array(["B", "T", "NK"])[np.arange(N) % 3]
    X[pheno == "T", 0] += 3  # CD3 is higher on T cells
    X[5, 1] = np.nan  # one missing CD20 value
    # 30 clusters of growing size: the cap keeps the 24 largest.
    sizes = np.arange(1, 31)
    cluster = np.repeat([f"k{i}" for i in range(30)], np.ceil(sizes / sizes.sum() * N).astype(int))[:N]
    cluster = np.concatenate([cluster, np.full(N - cluster.size, "k29")])
    obs = pd.DataFrame({
        "imageid": pd.Categorical(np.where(np.arange(N) < N // 2, "img1", "img2")),
        "phenotype": pd.Categorical(pheno),
        "cluster": pd.Categorical(cluster),
        "area": rng.uniform(50, 150, N),
    }, index=[f"c{i}" for i in range(N)])
    adata = ad.AnnData(X=X, obs=obs, var=pd.DataFrame(index=MARKERS))
    adata.layers["raw"] = np.expm1(np.nan_to_num(X)).astype(np.float32)
    path = tmp_path / "work.h5ad"
    adata.write_h5ad(path)
    record = {
        "exists": True, "path": str(path), "n_cells": N, "markers": MARKERS, "layers": ["raw", "X"],
        "image_column": "imageid",
        "columns": [
            {"name": "imageid", "kind": "category", "n": 2, "categories": ["img1", "img2"]},
            {"name": "phenotype", "kind": "category", "n": 3, "categories": ["B", "NK", "T"],
             "colors": PHENO_COLORS},
            {"name": "cluster", "kind": "category", "n": 30, "categories": sorted(set(cluster))},
            {"name": "area", "kind": "number"},
        ],
    }
    monkeypatch.setattr(dataview, "_work", lambda document, data_id: record)
    return record


DOC = {"id": "nb", "cells": []}


def _stamp(path):
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size, open(path, "rb").read()


def test_one_marker_ungrouped(work):
    out = dataview.distribution(DOC, features=["CD3"])
    assert out["n_cells"] == N and out["group_by"] is None and out["left_out"] == []
    (feature,) = out["features"]
    assert feature["kind"] == "marker" and feature["layer"] == "X"
    assert len(feature["edges"]) == 61 and feature["clip"] == [feature["edges"][0], feature["edges"][-1]]
    (group,) = feature["groups"]
    assert group["name"] == "All cells" and group["n"] == N and group["missing"] == 0
    assert group["color"] is None
    # The clip drops the outer 1%, so the histogram holds about 99% of cells.
    assert 0.98 * N <= sum(group["hist"]) <= N
    assert group["min"] <= group["whiskers"][0] <= group["q1"] <= group["median"] <= group["q3"]
    assert group["q3"] <= group["whiskers"][1] <= group["max"]
    width = feature["edges"][1] - feature["edges"][0]
    assert abs(sum(group["density"]) * width - 1) < 1e-3
    import anndata as ad

    values = np.asarray(ad.read_h5ad(work["path"]).X[:, 0], dtype=np.float64)
    assert group["mean"] == pytest.approx(values.mean(), rel=1e-4)
    assert group["median"] == pytest.approx(np.median(values), rel=1e-4)


def test_missing_values_are_counted_not_plotted(work):
    group = dataview.distribution(DOC, features=["CD20"])["features"][0]["groups"][0]
    assert group["n"] == N and group["missing"] == 1


def test_grouped_by_a_label_column_with_the_notebooks_colours(work):
    out = dataview.distribution(DOC, features=["CD3", "CD45"], group_by="phenotype")
    assert out["group_by"] == "phenotype"
    cd3, cd45 = out["features"]
    assert [g["name"] for g in cd3["groups"]] == ["B", "NK", "T"]
    assert {g["name"]: g["color"] for g in cd3["groups"]} == PHENO_COLORS
    assert sum(g["n"] for g in cd3["groups"]) == N
    by = {g["name"]: g for g in cd3["groups"]}
    assert by["T"]["median"] > by["B"]["median"] + 2
    # One set of bins per feature, shared by its groups.
    assert all(len(g["hist"]) == len(cd3["edges"]) - 1 for g in cd3["groups"])
    assert cd45["edges"] != cd3["edges"]


def test_a_number_column(work):
    feature = dataview.distribution(DOC, features=["area"], group_by="imageid")["features"][0]
    assert feature["kind"] == "obs" and feature["layer"] is None
    assert [g["name"] for g in feature["groups"]] == ["img1", "img2"]
    assert all(g["color"] for g in feature["groups"])  # images take the notebook's colours too
    assert 50 <= feature["groups"][0]["min"] < feature["groups"][0]["max"] <= 150


def test_the_layer_changes_the_values(work):
    x = dataview.distribution(DOC, features=["CD45"])["features"][0]
    raw = dataview.distribution(DOC, features=["CD45"], layer="raw")["features"][0]
    assert raw["layer"] == "raw"
    assert raw["groups"][0]["median"] == pytest.approx(np.expm1(x["groups"][0]["median"]), rel=1e-3)
    with pytest.raises(RunError) as exc:
        dataview.distribution(DOC, features=["CD45"], layer="counts")
    assert exc.value.code == "invalid_input"


def test_a_groups_filter_and_the_cap(work):
    out = dataview.distribution(DOC, features=["CD3"], group_by="phenotype", groups=["T", "B"])
    assert [g["name"] for g in out["features"][0]["groups"]] == ["B", "T"]
    assert out["left_out"] == []
    capped = dataview.distribution(DOC, features=["CD3"], group_by="cluster")
    shown = [g["name"] for g in capped["features"][0]["groups"]]
    assert len(shown) == dataview.MAX_GROUPS
    # The smallest clusters go.
    assert set(capped["left_out"]) == {f"k{i}" for i in range(6)}
    assert "6 left out" in capped["note"]
    assert capped["n_shown"] == sum(g["n"] for g in capped["features"][0]["groups"])
    # Side by side (violin, box) there is room for every one.
    side = dataview.distribution(DOC, features=["CD3"], group_by="cluster", side=True)
    assert len(side["features"][0]["groups"]) == 30 and not side["left_out"]


def test_rows_narrow_the_cells_and_the_selection_splits_them(work):
    rows = list(range(0, 300))
    out = dataview.distribution(DOC, features=["CD3"], rows=rows, group_by="phenotype")
    assert sum(g["n"] for g in out["features"][0]["groups"]) == 300
    assert out["n_shown"] == 300
    alone = dataview.distribution(DOC, features=["CD3"], rows=rows)["features"][0]["groups"]
    assert [(g["name"], g["n"]) for g in alone] == [("Selected", 300)]
    split = dataview.distribution(DOC, features=["CD3"], rows=rows, group_by=dataview.SELECTION)
    groups = split["features"][0]["groups"]
    # The selection is of one image: beside the other cells of that image, not of every image.
    assert [(g["name"], g["n"]) for g in groups] == [("Selected", 300), ("Other cells", N // 2 - 300)]
    assert "the rest of img1" in split["note"]
    both = dataview.distribution(DOC, features=["CD3"], rows=[0, 1, N - 1], group_by=dataview.SELECTION)
    assert [g["n"] for g in both["features"][0]["groups"]] == [3, N - 3]
    with pytest.raises(RunError):
        dataview.distribution(DOC, features=["CD3"], group_by=dataview.SELECTION)
    with pytest.raises(RunError):
        dataview.distribution(DOC, features=["CD3"], rows=[N + 5])


def test_refusals(work):
    for kwargs in ({"features": ["CD99"]}, {"features": []}, {"features": ["CD3"], "group_by": "area"},
                   {"features": ["CD3"], "group_by": "nope"},
                   {"features": ["CD3"], "group_by": "phenotype", "groups": ["none"]},
                   {"features": ["CD3"] + [f"m{i}" for i in range(8)]}):
        with pytest.raises(RunError) as exc:
            dataview.distribution(DOC, **kwargs)
        assert exc.value.code == "invalid_input"
    with pytest.raises(RunError) as exc:
        dataview.distribution(DOC, features=["CD99"])
    assert "CD99" in str(exc.value)


def test_features_lists_what_can_be_plotted(work):
    got = dataview.features(DOC)
    assert got["markers"] == MARKERS and got["numbers"] == ["area"]
    assert got["layers"] == ["raw", "X"] and got["default_layer"] == "X"
    cats = {c["name"]: c for c in got["categories"]}
    assert cats["phenotype"]["n"] == 3 and cats["cluster"]["n"] == 30
    assert cats["imageid"]["role"] == "image"


def test_nothing_is_written(work):
    before = _stamp(work["path"])
    dataview.features(DOC)
    dataview.distribution(DOC, features=["CD3", "area"], group_by="phenotype", layer="raw")
    dataview.distribution(DOC, features=["CD20"], rows=[1, 2, 3], group_by=dataview.SELECTION)
    dataview.column(DOC, None, "phenotype")
    dataview.column(DOC, None, "area")
    assert _stamp(work["path"]) == before
    assert sorted(os.listdir(os.path.dirname(work["path"]))) == ["work.h5ad"]


def test_a_violin_covers_the_values_its_group_has():
    """72 cells between 5.47 and 5.56 beside a group reaching 8.6 drew a spike over the whole axis."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node is not installed")
    source = (Path(dataview.__file__).resolve().parents[1] / "static" / "scimapDataDist.js").read_text(encoding="utf-8")
    done = subprocess.run(["node", "-"], capture_output=True, text=True, encoding="utf-8", timeout=60,
                          input="const window = globalThis; window.ScimapDom = { h() {}, icon() {}, n: String };\n" + source + """
        const centres = [0, 1, 2, 3, 4, 5], V = window.ScimapDataDist.violinShape;
        const tight = V({ min: 0.9, max: 1.4, density: [0, 2, 0, 0, 0, 0] }, centres, 3, 0.4);
        const wide = V({ min: 0, max: 5, density: null, hist: [1, 2, 4, 2, 1, 1] }, centres, 0, 0.4);
        console.log(JSON.stringify({ tight, wide }));""")
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    assert got["tight"]["y"] == [0, 1, 2, 2, 1, 0], "a bin past its values at each end, to close the shape"
    assert max(got["tight"]["x"]) == pytest.approx(3.4) and min(got["tight"]["x"]) == pytest.approx(2.6)
    assert len(got["wide"]["y"]) == 12 and max(got["wide"]["x"]) == pytest.approx(0.4)


def test_a_million_cells_answer_quickly(tmp_path, monkeypatch):
    """Vectorised: a million cells, three features, 24 groups in a few seconds."""
    import time

    from plexora.plugins.scimap.server import embedding

    n = 1_000_000
    rng = np.random.default_rng(2)
    codes = (rng.integers(0, 24, n)).astype(np.uint16)
    cats = [f"g{i:02d}" for i in range(24)]
    record = {"exists": True, "path": str(tmp_path / "big.h5ad"), "n_cells": n, "markers": ["A", "B", "C"],
              "layers": ["X"], "columns": [{"name": "g", "kind": "category", "n": 24}]}
    (tmp_path / "big.h5ad").write_bytes(b"")
    data = {m: rng.lognormal(1, 1, n).astype(np.float32) for m in "ABC"}
    monkeypatch.setattr(dataview, "_work", lambda document, data_id: record)
    monkeypatch.setattr(embedding, "marker_values", lambda work, name, layer=None: data[name])
    monkeypatch.setattr(embedding, "categorical_codes", lambda path, column: (cats, codes))
    monkeypatch.setattr(embedding, "_category_meta", lambda *a, **k: {"colors": ["#000000"] * 24})
    start = time.perf_counter()
    out = dataview.distribution(DOC, features=["A", "B", "C"], group_by="g")
    took = time.perf_counter() - start
    assert sum(g["n"] for g in out["features"][0]["groups"]) == n
    assert took < 10, took


# -- over the routes, on a prepared notebook --------------------------------


def test_the_routes(client):  # noqa: F811
    from plexora.plugins.scimap.server import notebooks, store

    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    url = f"/plugins/scimap/api/notebooks/{nb}/dataview"
    path = notebooks.work_of(store.load(nb))["path"]
    before = _stamp(path)

    offer = _ok(client.get(f"{url}/features"))["features"]
    assert "CD20" in offer["markers"] and offer["default_layer"] == "X"
    image = next(cat["name"] for cat in offer["categories"] if cat["role"] == "image")

    got = _ok(client.post(f"{url}/distribution", json={"features": ["CD20"], "group_by": image, "bins": 30}))
    feature = got["distribution"]["features"][0]
    assert len(feature["edges"]) == 31 and feature["groups"][0]["n"] == 3000

    bad = client.post(f"{url}/distribution", json={"features": ["NOPE"]})
    assert bad.status_code == 400 and "NOPE" in bad.get_json()["message"]
    assert _stamp(path) == before
