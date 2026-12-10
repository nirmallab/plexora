"""The notebook opens fast: the working file is described from the parts the page needs, a column's colours
come from its distinct values, and both answer exactly what the slow way answered.

Each comparison runs the code as it was before (kept here, verbatim, as `_old_*`) beside the code as it is.
"""

from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import palette, working  # noqa: E402
from plexora.plugins.scimap.tests.test_guide_flow import guides  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_scimap_flow import client  # noqa: E402,F401

# -- the code as it was ------------------------------------------------------------------------------------------


def _old_describe(path, image_column="imageid") -> dict:
    """`working._describe` before the open-speed work: a backed read_h5ad, every column's colours from every
    cell, every label turned into text before it is counted."""
    import os

    import anndata as ad

    backed = ad.read_h5ad(path, backed="r")
    try:
        obs = backed.obs
        markers = [str(v) for v in backed.var_names]
        columns = []
        for name in obs.columns:
            series = obs[name]
            if isinstance(series.dtype, pd.CategoricalDtype) or series.dtype == object or \
                    pd.api.types.is_bool_dtype(series):
                cats = series.dropna().astype(str)
                counts = cats.value_counts()
                if working._grouping(counts):  # the rule describe follows (a column of many groups, 2026-12-09)
                    stored = backed.uns.get(f"{name}_colors") if f"{name}_colors" in backed.uns else None
                    columns.append({"name": str(name), "kind": "category", "n": int(len(counts)),
                                    "categories": [str(c) for c in working._natural(counts.index)],
                                    "colors": palette.assign(series, None if stored is None
                                                             else [str(v) for v in list(stored)])})
                else:
                    columns.append({"name": str(name), "kind": "id", "n": int(len(counts))})
            else:
                columns.append({"name": str(name), "kind": "number"})
        image_counts = {}
        if image_column in obs.columns:
            image_counts = {str(k): int(v) for k, v in obs[image_column].astype(str).value_counts().items()}
        images = sorted(image_counts)
        info = {"exists": True, "n_cells": int(backed.n_obs), "markers": markers,
                "images": images, "image_counts": image_counts, "columns": columns,
                "obsm": [str(k) for k in backed.obsm.keys()], "obsp": [str(k) for k in backed.obsp.keys()],
                "uns": [str(k) for k in backed.uns.keys()], "mtime": os.stat(path).st_mtime_ns,
                "size": os.path.getsize(path), **_old_matrix_facts(backed)}
    finally:
        backed.file.close()
    return info


def _old_matrix_facts(backed) -> dict:
    has_raw = backed.raw is not None or "raw" in (backed.layers.keys() if backed.layers is not None else [])
    logged = None
    try:
        record = next((backed.uns.get(k) for k in working.RECORD_KEYS if isinstance(backed.uns.get(k), str)),
                      None) or backed.uns.get("plexora")
        if isinstance(record, str):
            record = json.loads(record)
        if isinstance(record, dict):
            logged = record.get("x_logged")
            if logged is None:
                reads = [c for c in record.get("calls") or () if c.get("function") == "io.readIntensityTable"]
                if reads and all((c.get("kwargs") or {}).get("log") for c in reads):
                    logged = True
    except Exception:  # noqa: BLE001
        logged = None
    if logged is None:
        try:
            sample = backed.X[: min(int(backed.n_obs), 2000)]
            sample = sample.toarray() if hasattr(sample, "toarray") else np.asarray(sample)
            finite = sample[np.isfinite(sample)]
            logged = bool(finite.size) and float(finite.min()) >= 0 and float(finite.max()) <= 30
        except Exception:  # noqa: BLE001
            logged = False
    named = [str(k) for k in (backed.layers.keys() if backed.layers is not None else [])
             if k is not None and str(k) != "raw"]
    layers = (["raw"] if has_raw else []) + ["X"] + named
    return {"raw": bool(has_raw), "x_logged": bool(logged), "layers": layers}


def _old_file_spacing(path, x, y, image):
    import anndata as ad

    backed = ad.read_h5ad(str(path), backed="r")
    try:
        columns = [c for c in (x, y, image) if c and c in backed.obs.columns]
        obs = backed.obs[columns]
    except Exception:  # noqa: BLE001
        return None
    finally:
        backed.file.close()
    spaced = working._obs_spacing(obs, x=x or working.X_COLUMN, y=y or working.Y_COLUMN,
                                  image=image or working.IMAGE_COLUMN)
    return {**spaced, "measured": "every position in the file"} if spaced else None


# -- columns -----------------------------------------------------------------------------------------------------

N = 30_000


def _columns():
    """Label columns of every kind the working file holds, each on many cells."""
    rng = np.random.default_rng(7)
    out = {}
    cats = [f"type_{i}" for i in range(12)]
    out["categorical, unused categories, missing"] = pd.Series(pd.Categorical(
        np.where(rng.random(N) < 0.1, None, rng.choice(cats[:9], N)), categories=cats + ["never", "Z"]))
    out["categorical, numeric-looking"] = pd.Series(pd.Categorical(rng.integers(0, 40, N).astype(str)))
    out["categorical, ordered"] = pd.Series(pd.Categorical(rng.choice(["lo", "mid", "hi"], N),
                                                           categories=["lo", "mid", "hi"], ordered=True))
    out["categorical, integer categories"] = pd.Series(pd.Categorical(rng.integers(0, 12, N)))
    out["categorical, 40 groups (past every palette)"] = pd.Series(pd.Categorical(
        rng.choice([f"g{i}" for i in range(40)], N)))
    out["categorical, all missing"] = pd.Series(pd.Categorical([None] * N, categories=["a", "b"]))
    text = rng.choice(["tumour", "stroma", "10", "9", "1.0", "01", "A", "a"], N).astype(object)
    text[rng.random(N) < 0.05] = np.nan
    text[rng.random(N) < 0.02] = None
    out["object text, NaN and None"] = pd.Series(text, dtype=object)
    out["str dtype, missing"] = pd.Series(np.where(rng.random(N) < 0.1, None, rng.choice(["x", "y", "2", "10"], N)),
                                          dtype="str")
    out["string dtype, NA"] = pd.Series(pd.array(np.where(rng.random(N) < 0.1, None,
                                                          rng.choice(["p", "q"], N)), dtype="string"))
    out["bool"] = pd.Series(rng.random(N) < 0.3)
    out["nullable boolean"] = pd.Series(pd.array(np.where(rng.random(N) < 0.1, None, rng.random(N) < 0.5),
                                                 dtype="boolean"))
    mixed = rng.choice(["a", "b"], N).astype(object)
    mixed[:3] = [1, 1.0, True]
    out["object, mixed types (kept whole)"] = pd.Series(mixed, dtype=object)
    return out


@pytest.mark.parametrize("name", list(_columns()))
def test_colours_from_distinct_values_are_the_colours_from_every_cell(name):
    series = _columns()[name]
    small = palette.distinct(series)
    assert len(small) <= len(series)
    before = palette.assign(series)
    after = palette.assign(small)
    assert list(after.items()) == list(before.items())
    # A stored palette of the right length is honoured the same way.
    stored = [f"#{i:06x}" for i in range(len(before))]
    assert list(palette.assign(small, stored).items()) == list(palette.assign(series, stored).items())


@pytest.mark.parametrize("name", list(_columns()))
def test_colours_from_distinct_values_match_without_scimappro_too(name, monkeypatch):
    """The rule by hand, when SCIMAP Pro's theme cannot be imported, sees the same names."""
    monkeypatch.setitem(sys.modules, "scimappro.pl._theme", None)
    series = _columns()[name]
    assert list(palette.assign(palette.distinct(series)).items()) == list(palette.assign(series).items())


def test_only_the_mixed_object_column_is_kept_whole():
    columns = _columns()
    kept = [name for name, series in columns.items() if palette.distinct(series) is series]
    assert kept == ["object, mixed types (kept whole)"]


@pytest.mark.parametrize("name", list(_columns()))
@pytest.mark.parametrize("dropna", [True, False])
def test_text_counts_are_value_counts_of_the_text(name, dropna):
    series = _columns()[name]
    expected = (series.dropna() if dropna else series).astype(str).value_counts()
    found = working._text_counts(series, dropna=dropna)
    assert list(found.index) == list(expected.index)
    assert [int(v) for v in found] == [int(v) for v in expected]


def test_text_counts_keep_the_first_seen_order_on_a_tie():
    """`natural` sorts "1" and "01" (or "A" and "a") as equal, so the order the counts give them stays."""
    series = pd.Series(pd.Categorical(["01", "a", "1", "A", "1.0", "a", "01", "1", "A", "1.0"],
                                      categories=["A", "a", "1.0", "1", "01", "unused"]))
    expected = series.astype(str).value_counts()
    found = working._text_counts(series)
    assert list(found.index) == list(expected.index)
    assert working._natural(found.index) == working._natural(expected.index)


# -- describe ----------------------------------------------------------------------------------------------------


def _write(path, *, sparse=False, raw=False, layers=(), record=None, colors=None, strings=False, x=True,
           n=3000):
    import anndata as ad
    import scipy.sparse as sp

    rng = np.random.default_rng(3)
    obs = pd.DataFrame(index=[f"c{i}" for i in range(n)])
    obs["imageid"] = pd.Categorical(rng.choice(["img_b", "img_a", "img_10", "img_2"], n))
    obs["X_centroid"] = rng.uniform(0, 3000, n)
    obs["Y_centroid"] = rng.uniform(0, 3000, n)
    obs["CellID"] = np.arange(n)
    obs["phenotype"] = pd.Categorical(np.where(rng.random(n) < 0.1, None, rng.choice(["T", "B", "Tumour"], n)),
                                      categories=["T", "B", "Tumour", "unused"])
    obs["leiden"] = pd.Categorical(rng.integers(0, 15, n).astype(str))
    obs["flag"] = rng.random(n) < 0.1
    obs["barcode"] = [f"bc{i}" for i in range(n)]  # one per cell: an id column
    obs["score"] = rng.normal(size=n)
    if strings:
        text = rng.choice(["x", "y", "10"], n).astype(object)
        text[:5] = np.nan
        obs["text"] = text
    values = rng.gamma(2.0, 200.0, (n, 5)).astype(np.float32)
    matrix = sp.csr_matrix(values * (rng.random((n, 5)) < 0.4)) if sparse else values
    adata = ad.AnnData(X=matrix if x else None, obs=obs, var=pd.DataFrame(index=[f"M{i}" for i in range(5)]),
                       **({} if x else {"shape": (n, 5)}))
    if raw:
        adata.raw = ad.AnnData(X=values, var=adata.var.copy())
    for name in layers:
        adata.layers[name] = values * 2
    adata.obsm["spatial"] = obs[["X_centroid", "Y_centroid"]].to_numpy()
    adata.obsp["spatial_connectivities"] = sp.random(n, n, density=0.001, format="csr", random_state=1)
    if colors:
        for column, shades in colors.items():
            adata.uns[f"{column}_colors"] = shades
    if record is not None:
        adata.uns[working.RECORD_KEY] = json.dumps(record)
    adata.uns["notes"] = {"a": 1}
    adata.write_h5ad(path, convert_strings_to_categoricals=not strings)
    return str(path)


FILES = {
    "dense": {},
    "sparse": {"sparse": True},
    "raw": {"raw": True},
    "layers": {"layers": ("scaled", "raw")},
    "record says logged": {"record": {"x_logged": True}},
    "old record, reader logged": {"record": {"calls": [{"function": "io.readIntensityTable",
                                                       "kwargs": {"log": True}}]}},
    "stored colours": {"colors": {"phenotype": ["#111111", "#222222", "#333333", "#444444"],
                                  "leiden": ["#000000"]}},
    "text columns": {"strings": True},
    "no X": {"x": False},
}


@pytest.mark.parametrize("name", list(FILES))
def test_describe_is_what_the_backed_read_said(name, tmp_path):
    path = _write(tmp_path / "w.h5ad", **FILES[name])
    expected = _old_describe(path)
    stamp = expected["mtime"]
    for found in (working._describe_parts(path, stamp, "imageid"), working._describe_backed(path, stamp, "imageid"),
                  working.describe(path, refresh=True)):
        assert json.dumps(found) == json.dumps(expected)


def test_describe_of_another_image_column_and_of_none(tmp_path):
    path = _write(tmp_path / "w.h5ad")
    for column in ("leiden", "nothing_here"):
        expected = _old_describe(path, column)
        assert json.dumps(working._describe_parts(path, expected["mtime"], column)) == json.dumps(expected)


def test_describe_reads_a_file_the_element_reader_refuses_whole(tmp_path, monkeypatch):
    path = _write(tmp_path / "w.h5ad")

    def refuse(*a, **k):
        raise KeyError("column-order")

    monkeypatch.setattr(working, "_describe_parts", refuse)
    assert json.dumps(working.describe(path, refresh=True)) == json.dumps(_old_describe(path))


def test_spacing_reads_three_columns_and_measures_the_same(tmp_path):
    path = _write(tmp_path / "w.h5ad")
    for args in (("X_centroid", "Y_centroid", "imageid"), ("X_centroid", "Y_centroid", None),
                 ("X_centroid", "missing", "imageid"), (None, None, None)):
        assert working._file_spacing(path, *args) == _old_file_spacing(path, *args)
    frame = working.obs_columns(path, ("Y_centroid", "imageid", "nope", "Y_centroid"))
    assert list(frame.columns) == ["Y_centroid", "imageid"]
    assert isinstance(frame["imageid"].dtype, pd.CategoricalDtype)


def test_the_big_file_shape_describes_the_same(tmp_path):
    """Many cells and columns: the case the speed-up is for."""
    import anndata as ad

    rng = np.random.default_rng(11)
    n = 60_000
    obs = pd.DataFrame(index=[f"c{i}" for i in range(n)])
    obs["imageid"] = pd.Categorical(rng.choice([f"img_{i}" for i in range(8)], n))
    for k in range(12):
        obs[f"cat_{k}"] = pd.Categorical(rng.choice([f"g{j}" for j in range(2 + 3 * k)], n))
        obs[f"num_{k}"] = rng.normal(size=n)
    obs["many"] = pd.Categorical(rng.choice([f"m{i}" for i in range(300)], n))
    obs["flag"] = rng.random(n) < 0.5
    adata = ad.AnnData(X=rng.random((n, 4)).astype(np.float32), obs=obs)
    path = str(tmp_path / "big.h5ad")
    adata.write_h5ad(path)
    expected = _old_describe(path)
    assert json.dumps(working._describe_parts(path, expected["mtime"], "imageid")) == json.dumps(expected)


# -- kept on disk beside the notebook (a restart does not make the next open cold) -----------------------------


def _notebook():
    from plexora.plugins.scimap.server import store

    made = store.create({"title": "open speed", "cells": [],
                         "context": {"kind": "project", "id": "p", "name": "p", "projects": ["p"]}})
    return made["id"]


def _restart():
    """What a restart forgets: every in-memory reading."""
    from plexora.plugins.scimap.server import datacard, keep, modes

    working._meta_cache.clear()
    modes._cache.clear()
    modes._last.clear()
    datacard._cache.clear()
    keep._written.clear()


def _touch(path):
    import os

    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))


def test_keep_round_trip_and_misses():
    from plexora.plugins.scimap.server import keep

    nb = _notebook()
    where = keep.folder(nb)
    assert where is not None and keep.folder("nb_000000000000") is None and keep.folder(None) is None
    value = {"a": [1, 2.5, None, "x"], "nan": float("nan"), "ok": True}
    assert keep.save(where, "thing:/data/a.h5ad", ["/data/a.h5ad", 1, 2], value)
    got = keep.load(where, "thing:/data/a.h5ad", ["/data/a.h5ad", 1, 2])
    assert got["a"] == value["a"] and got["ok"] is True and got["nan"] != got["nan"]
    keep._written.clear()
    assert keep.load(where, "thing:/data/a.h5ad", ["/data/a.h5ad", 1, 3]) is None  # the file moved on
    assert keep.load(where, "thing:/data/b.h5ad", ["/data/a.h5ad", 1, 2]) is None  # another reading
    # What JSON would not give back as it was is never kept.
    assert not keep.save(where, "tuple", ["k"], {"a": (1, 2)})
    assert not keep.save(where, "numpy", ["k"], {"a": np.int64(3)})
    assert keep.load(where, "tuple", ["k"]) is None and keep.load(where, "numpy", ["k"]) is None
    # A release change is a miss.
    keep.releases()
    keep._releases[0] = -1
    try:
        assert keep.load(where, "thing:/data/a.h5ad", ["/data/a.h5ad", 1, 2]) is None
    finally:
        keep._releases.clear()


def test_describe_is_read_from_disk_after_a_restart_until_the_file_changes(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import keep

    path = _write(tmp_path / "w.h5ad")
    where = keep.folder(_notebook())
    first = working.describe(path, keep=where)
    assert list(where.glob("describe-*.json"))
    _restart()
    calls = []
    real = working._describe

    def counted(*a, **k):
        calls.append(a)
        return real(*a, **k)

    monkeypatch.setattr(working, "_describe", counted)
    assert working.describe(path, keep=where) == first and calls == []
    _touch(path)
    _restart()
    again = working.describe(path, keep=where)
    assert len(calls) == 1 and again["mtime"] != first["mtime"]
    _restart()
    assert working.describe(path, keep=where) == again and len(calls) == 1


def test_a_description_made_after_a_step_reaches_the_disk_on_the_next_view(tmp_path):
    """A step refreshes the description in memory as it lets go of the file (no notebook folder there);
    the next view's describe keeps it."""
    from plexora.plugins.scimap.server import keep

    path = _write(tmp_path / "w.h5ad")
    where = keep.folder(_notebook())
    working.describe(path, keep=where)
    with working.writing(path):
        _touch(path)
    fresh = working.describe(path, keep=where)
    _restart()
    assert keep.load(where, f"describe:imageid:{path}", working._kept_key(path, fresh["mtime"], "imageid")) == fresh


def test_two_readers_describe_a_file_once(tmp_path, monkeypatch):
    import threading
    import time

    path = _write(tmp_path / "w.h5ad")
    calls = []
    real = working._describe_parts

    def slow(*a, **k):
        calls.append(a)
        time.sleep(0.3)
        return real(*a, **k)

    monkeypatch.setattr(working, "_describe_parts", slow)
    _restart()
    out = []
    threads = [threading.Thread(target=lambda: out.append(working.describe(path))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1 and out[0] == out[1]


def test_scimap_pros_reading_is_kept_and_read_back_after_a_restart(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import modes

    path = _write(tmp_path / "w.h5ad")
    nb = _notebook()
    document = {"id": nb, "context": {"kind": "project", "id": "p", "projects": ["p"]}}
    work = {"exists": True, "path": path, "markers": ["M0", "M1"]}
    calls = []

    def reading(p, context, n_features):
        calls.append(p)
        return {"facts": {"mode": "imaging", "n_features": n_features}, "states": {"cluster": "ready"},
                "recipe": {"template": "imaging"}}, True

    monkeypatch.setattr(modes, "_reading", reading)
    _restart()
    first = modes.advice(document, work)
    _restart()
    assert modes.advice(document, work) == first and len(calls) == 1
    _touch(path)
    _restart()
    modes.advice(document, work)
    assert len(calls) == 2
    # A reading SCIMAP Pro could not make (the fallback) is not kept.
    monkeypatch.setattr(modes, "_reading", lambda p, c, n: (calls.append(p) or {"facts": {"mode": "imaging"},
                                                                                   "states": {}, "recipe": {}}, False))
    _touch(path)
    _restart()
    modes.advice(document, work)
    _restart()
    modes.advice(document, work)
    assert len(calls) == 4


def test_two_requests_make_one_scimap_pro_reading(tmp_path, monkeypatch):
    """The page's view and the warm-up ask together: the second waits for the first's reading and uses it,
    even when the records moved between the two (a project opened), which changes the in-memory key."""
    import threading
    import time

    from plexora.plugins.scimap.server import modes

    path = _write(tmp_path / "w.h5ad")
    nb = _notebook()
    document = {"id": nb, "context": {"kind": "project", "id": "p", "projects": ["p"]}}
    work = {"exists": True, "path": path, "markers": ["M0", "M1"]}
    calls = []

    def reading(p, context, n_features):
        calls.append(p)
        time.sleep(0.4)
        return {"facts": {"mode": "imaging"}, "states": {}, "recipe": {"template": "imaging"}}, True

    stamps = iter([f"stamp{i}" for i in range(100)])
    monkeypatch.setattr(modes, "_reading", reading)
    monkeypatch.setattr("plexora.api.records.records_stamp", lambda: next(stamps))
    _restart()
    out = []
    threads = [threading.Thread(target=lambda: out.append(modes.advice(document, work))) for _ in range(2)]
    for t in threads:
        t.start()
        time.sleep(0.05)
    for t in threads:
        t.join()
    assert len(calls) == 1 and out[0] == out[1]

def test_the_cells_spacing_is_kept_too(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import datacard, keep

    path = _write(tmp_path / "w.h5ad")
    where = keep.folder(_notebook())
    work = {"exists": True, "path": path, "x_column": "X_centroid", "y_column": "Y_centroid",
            "image_column": "imageid"}
    first = datacard._spacing(work, where)
    assert first and first["median"] > 0
    _restart()
    monkeypatch.setattr(working, "_file_spacing", lambda *a: pytest.fail("read the file again"))
    assert datacard._spacing(work, where) == first
    # Another column is another reading.
    _restart()
    with pytest.raises(pytest.fail.Exception):
        datacard._spacing({**work, "image_column": "leiden"}, where)


def test_opening_the_page_reads_the_working_file_in_the_background(tmp_path, monkeypatch):
    from plexora.plugins.scimap.server import notebooks, store

    path = _write(tmp_path / "w.h5ad")
    nb = _notebook()
    store.mutate(nb, lambda d: d.update(working={"path": path, "image_column": "imageid",
                                                 "x_column": "X_centroid", "y_column": "Y_centroid"}))
    _restart()
    assert notebooks.warm_open(nb) is None  # off in a test run unless asked for
    monkeypatch.setattr(notebooks, "WARM_OPEN", True)
    try:
        thread = notebooks.warm_open(nb)
        assert thread is not None
    finally:
        notebooks.join_warm()
    assert not thread.is_alive()
    stamp = working._meta_cache[(path, "imageid")][0]
    assert stamp == __import__("os").stat(path).st_mtime_ns
    monkeypatch.setattr(working, "_describe", lambda *a: pytest.fail("described twice"))
    assert notebooks.work_of(store.load(nb))["n_cells"] == 3000


# -- the guide catalogue comes with the opening view -------------------------------------------------------------


def test_the_opening_view_brings_the_guide_catalogue_the_guide_route_gives(client, guides):  # noqa: F811
    from plexora.plugins.scimap.tests.test_guide_flow import BASE, _ok, _run

    nb = _ok(client.post(f"{BASE}/notebooks", json={"kind": "project", "ref": "tonsil"}))["notebook_id"]
    for _ in range(2):
        view = _ok(client.get(f"{BASE}/notebooks/{nb}?check=1&guide_catalog=1"))["view"]
        route = _ok(client.get(f"{BASE}/notebooks/{nb}/guide"))
        assert view["guide_catalog"] == {"catalog": route["catalog"], "progress": route["progress"]}
        assert "guide_catalog" not in _ok(client.get(f"{BASE}/notebooks/{nb}"))["view"]
        _ok(client.put(f"{BASE}/notebooks/{nb}/guide", json={"ops": [{"op": "start", "guide": "first"}]}))
        _run(client, nb, view["notebook"]["cells"][0]["id"])
