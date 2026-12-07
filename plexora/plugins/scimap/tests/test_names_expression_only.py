"""Suggested cluster names and the post-clustering slide effect check run only on expression (owner, 2026-12-06):
the marker values (raw, X, log, or a layer an expression transform wrote) or a Batch correction of them. Never a
clustering of a spatial, smoothed or aggregated layer, and never one whose matrix has no provenance; no other
grouping tool (neighborhoods, aggregates, hotspots) is named either."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import install, notebooks, store, tools

WORK = {"exists": True, "images": ["a", "b", "c"], "image_column": "imageid", "uns": [], "raw": True,
        "layers": ["raw", "X", "log", "spatial_lag", "mystery", "normalized"], "markers": ["CD3", "CD20", "CD68"],
        "data_mode": "imaging", "matrix": {"raw": "intensity", "X": "log", "log": "log"}, "obsm": [],
        "columns": [{"name": "km", "kind": "category", "n": 3}]}
AFTER = ("sc.rankFeatures", "tl.nameClusters", "pp.detectBatchEffect")


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    have = {"tl.nameClusters", "sc.rankFeatures", "pp.detectBatchEffect", "pp.transform"}
    monkeypatch.setattr(install, "has_function", lambda key: key in have)
    monkeypatch.setattr(install, "has_param", lambda key, name: (key, name) == ("tl.nameClusters", "rankLabel"))
    monkeypatch.setattr(tools, "column_roles", lambda document, work: {"km": "clusters"})
    monkeypatch.setattr(tools, "compare_prefill", lambda document, work, roles: {"by": None})


def _writer(cid, tool, key, layer):
    """A done step whose run wrote `layers:<layer>` with `key`, as the run records say."""
    return {"id": cid, "tool": tool, "params": {},
            "run": {"status": "done", "run_id": f"r_{cid}",
                    "effective": {"key": key, "label": None, "before": [], "after": [],
                                  "kwargs": {}}, "outputs": [f"layers:{layer}"]}}


def _keys(layer=None, cells=()):
    doc = {"cells": [*cells, {"id": "c1", "tool": "cluster", "params": {}}]}
    params = {"method": "kmeans", "k": 3, "label": "km", **({"layer": layer} if layer else {})}
    eff = tools.effective("cluster", params, WORK, doc, "c1")
    return [s["key"] for s in eff.get("after") or ()]


def test_expression_clustering_is_named_and_checked():
    keys = _keys()  # Automatic: the logged marker values
    assert all(k in keys for k in AFTER)
    assert all(k in _keys("raw") for k in AFTER) and all(k in _keys("X") for k in AFTER)
    # A layer the reader recorded as log values, or one an expression transform wrote.
    assert all(k in _keys("log") for k in AFTER)
    normalize = _writer("n", "normalize", "pp.normalizeTotal", "normalized")
    assert all(k in _keys("normalized", [normalize]) for k in AFTER)


def test_a_clustering_of_a_spatial_or_aggregate_layer_gets_neither():
    lag = _writer("s", "aggregates", "sp.spatialAggregate", "spatial_lag")
    keys = _keys("spatial_lag", [lag])
    assert not set(AFTER) & set(keys)
    # The provenance decides, not the name: a layer named like an expression one that a spatial call wrote.
    smoothed = _writer("s2", "hotspots", "sp.spatialHotspots", "normalized")
    assert not set(AFTER) & set(_keys("normalized", [smoothed]))


def test_unknown_provenance_means_no_names():
    assert not tools.matrix_is_expression({"cells": []}, WORK, layer="mystery")
    assert not set(AFTER) & set(_keys("mystery"))
    # A graph the file came with has no provenance either.
    assert not tools.run_on_expression({"kwargs": {"useGraph": True}, "graph": {"from": "file"}}, {}, WORK)


def test_a_corrected_input_is_expression(monkeypatch):
    monkeypatch.setattr(tools, "corrected_reps", lambda document, work: ["integrate_harmony_imageid"])
    assert tools.matrix_is_expression({}, WORK, use_rep="integrate_harmony_imageid")
    assert not tools.matrix_is_expression({"cells": []}, WORK, use_rep="X_spatial")


def _cached(monkeypatch, cells):
    names = [{"cluster": "0", "name": "T cell", "tier": "high", "candidates": [], "notes": []}]
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"names": names})
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: WORK)
    return notebooks._cluster_names("nb", {"id": "nb", "cells": cells})  # noqa: SLF001


def _done(cid, tool, label, kwargs=None, after=()):
    return {"id": cid, "tool": tool, "params": {},
            "run": {"status": "done", "run_id": f"r_{cid}", "state": "done",
                    "effective": {"key": "tl.cluster", "label": label, "kwargs": dict(kwargs or {}),
                                  "after": [{"key": k} for k in after]}}}


def test_the_names_lookup_has_nothing_for_a_non_expression_or_non_cluster_column(monkeypatch):
    expression = _done("c1", "cluster", "km", {"layer": "log"}, ("tl.nameClusters",))
    assert _cached(monkeypatch, [expression]) == {"main": {"km": [{"cluster": "0", "name": "T cell", "tier": "high",
                                                                    "candidates": [], "notes": []}]}}
    unknown = _done("c2", "cluster", "km", {"layer": "mystery"}, ("tl.nameClusters",))
    assert _cached(monkeypatch, [unknown]) == {}
    # Neighborhood detection, Cell aggregates, Hotspots: never named, whatever a cache holds.
    others = [_done("n1", "neighborhoods", "neighborhoods_r42_n6"), _done("a1", "aggregates", "aggregates_p60"),
              _done("h1", "hotspots", "hotspots_r42")]
    assert _cached(monkeypatch, others) == {}


def test_no_other_grouping_tool_makes_name_or_slide_calls():
    for tool_id, spec in tools.TOOLS.items():
        if tool_id in ("cluster", "quality"):
            continue
        assert spec.get("call") not in ("tl.nameClusters", "pp.detectBatchEffect"), tool_id
    import inspect

    source = inspect.getsource(tools.effective)
    # The two places that append them: Clustering's branch, gated on expression, and Check quality's.
    assert source.count("cluster_name_calls(") == 1 and source.count("slide_call(") == 2
    assert "if on_expression:" in source


def test_a_kept_summary_of_a_non_expression_clustering_says_no_names(monkeypatch):
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: WORK)
    body = {"headline": {}, "names": [{"cluster": "0", "name": "T cell"}], "names_note": {"kind": "interpretation"}}
    doc = {"cells": []}
    spatial = _done("c2", "cluster", "km", {"layer": "mystery"})
    kept = notebooks._expression_names_only(body, spatial, spatial["run"], doc)  # noqa: SLF001
    assert "names" not in kept and "names_note" not in kept and kept["headline"] == {}
    plain = _done("c1", "cluster", "km", {"layer": "log"})
    assert notebooks._expression_names_only(body, plain, plain["run"], doc) is body  # noqa: SLF001
