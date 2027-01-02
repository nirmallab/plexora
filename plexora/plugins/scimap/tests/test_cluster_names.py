"""Suggested cluster names (owner, 2026-12-06): Clustering runs Find markers' ranking and SCIMAP Pro's
tl.nameClusters after itself; the names are read from `uns["<clusters>_names"]`, shown muted beside each cluster
id, offered as chips in Name groups, and proposed by the merge offer when siblings share one."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import headlines, install, notebooks, results, tools

STATIC = Path(__file__).resolve().parents[1] / "static"


@pytest.fixture
def roles(monkeypatch):
    now = {"km": "clusters"}
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(now))
    monkeypatch.setattr(tools, "_sample_rows", lambda document: {})
    return now


@pytest.fixture
def engine(monkeypatch):
    """A SCIMAP Pro whose catalogue has tl.nameClusters (taking `rankLabel`) and sc.rankFeatures."""
    have = {"tl.nameClusters", "sc.rankFeatures", "tl.groupDistinctness", "pp.transform"}
    params = {("tl.nameClusters", "rankLabel"), ("tl.nameClusters", "imageId")}
    monkeypatch.setattr(install, "has_function", lambda key: key in have)
    monkeypatch.setattr(install, "has_param", lambda key, name: (key, name) in params)
    return have


def _work(path=None, **extra):
    return {"exists": True, "path": path, "images": ["i0", "i1"], "image_column": "imageid", "uns": [],
            "layers": ["X", "log"], "raw": False, "markers": ["CD3", "CD20", "CD68"], "data_mode": "imaging",
            "columns": [{"name": "km", "kind": "category", "n": 3, "categories": ["0", "1", "2"]}], **extra}


def _after(eff, key):
    return [s for s in eff.get("after") or () if s["key"] == key]


# -- the run ----------------------------------------------------------------------------------------------------


def test_clustering_ranks_markers_and_names_its_clusters_in_the_same_run(roles, engine):
    eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, _work(), {"cells": []}, "c1")
    keys = [s["key"] for s in eff["after"]]
    assert keys.index("sc.rankFeatures") < keys.index("tl.nameClusters")
    ranked = _after(eff, "sc.rankFeatures")[0]
    # Find markers' own call on these clusters: its settings and the result name it would give.
    assert ranked["label"] == tools.setting_name("markers", {}, _work(), "km") == "markers_km"
    assert ranked["kwargs"] == tools.markers_kwargs("km", "ttest", "markers_km", {"layer": "log"})
    assert "uns:markers_km" in ranked["writes"]
    named = _after(eff, "tl.nameClusters")[0]
    assert named["kwargs"] == {"groupBy": "km", "label": "km_names", "rankLabel": "markers_km", "imageId": "imageid"}
    assert named["writes"] == ["uns:km_names", "uns:km_names_params", "uns:km_names_markers"]
    # The names are the step's own result (`<label>_...`): kept with its versions, not another step's.
    assert tools.names_label("km") == "km_names"


def test_naming_that_fails_leaves_the_clusters_and_says_why(roles, engine, monkeypatch):
    """A panel whose channels are dye names (a HALO export) has no marker to name clusters by: tl.nameClusters
    fails, the clusters stand, and the card's warning says why."""
    from plexora.plugins.scimap.server import adapter

    eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, _work(), {"cells": []}, "c1")
    named = _after(eff, "tl.nameClusters")[0]
    assert named["optional"] is True and named["skip_note"]

    def execute(path, key, kwargs, **kw):
        if key == "tl.nameClusters":
            raise ValueError("No channel of this panel (FITC, TRITC) is a marker the marker graph knows")
        return {"outputs": [], "warnings": []}

    class Job:
        cancel_requested = False

        def say(self, _text):
            pass

    monkeypatch.setattr(adapter, "execute", execute)
    outcome, _ = notebooks._calls({"path": "x.h5ad"}, eff, {}, "r1", Job(), [])  # noqa: SLF001
    assert outcome["skipped_after"] == ["km_names"]
    (warning,) = outcome["warnings"]
    assert warning.startswith("The clusters were not named: ") and "FITC" in warning


def test_a_release_without_name_clusters_skips_it_silently(roles, monkeypatch):
    monkeypatch.setattr(install, "has_function", lambda key: key in {"sc.rankFeatures", "tl.groupDistinctness"})
    monkeypatch.setattr(install, "has_param", lambda key, name: False)
    eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, _work(), {"cells": []}, "c1")
    assert [s["key"] for s in eff["after"]] == ["tl.groupDistinctness"]
    assert tools.cluster_name_calls(_work(), "km", "imageid") == []


def test_only_the_ranking_argument_the_release_takes_is_passed(monkeypatch):
    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "has_param", lambda key, name: name == "markersLabel")
    named = tools.cluster_name_calls(_work(), "km", "imageid")[-1]
    assert named["kwargs"] == {"groupBy": "km", "label": "km_names", "markersLabel": "markers_km"}


def test_the_released_signature_reads_its_own_evidence_on_the_ranking_matrix(monkeypatch):
    """tl.nameClusters as written (groupBy, layer, imageId, label, ...): no ranking argument; it reads the matrix
    Find markers ranks."""
    params = {"data", "groupBy", "layer", "imageId", "modality", "markers", "tissue", "spatial", "qc", "siblings",
              "label", "recompute"}
    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "has_param", lambda key, name: key == "tl.nameClusters" and name in params)
    named = tools.cluster_name_calls(_work(), "km", "imageid")[-1]
    assert named["kwargs"] == {"groupBy": "km", "label": "km_names", "imageId": "imageid", "layer": "log"}


def test_a_rerun_never_rewrites_the_ranking_a_find_markers_step_holds(roles, engine):
    """Find markers took the ranking's name; Clustering run again leaves it to that step (out of date, it ranks
    again itself), so its result is never "changed by Clustering"."""
    held = {"id": "c2", "tool": "markers", "params": {},
            "run": {"status": "done", "run_id": "r2", "effective": {"key": "sc.rankFeatures", "label": "markers_km"}}}
    eff = tools.effective("cluster", {"method": "kmeans", "k": 3, "label": "km"}, _work(), {"cells": [held]}, "c1")
    assert not _after(eff, "sc.rankFeatures") and _after(eff, "tl.nameClusters")


def test_the_ranking_is_no_part_of_the_clustering_identity(roles, engine):
    """With or without the courtesy ranking (a Find markers step took its name), the same clustering is the same
    run: a kept version is put back, not computed again."""
    from plexora.plugins.scimap.server import lineage

    held = {"id": "c2", "tool": "markers", "params": {},
            "run": {"status": "done", "run_id": "r2", "effective": {"key": "sc.rankFeatures", "label": "markers_km"}}}
    p = {"method": "kmeans", "k": 3, "label": "km"}
    alone = tools.effective("cluster", p, _work(), {"cells": []}, "c1")
    beside = tools.effective("cluster", p, _work(), {"cells": [held]}, "c1")
    assert alone["after"] != beside["after"]
    same = [lineage.identity({"cells": []}, e, prepared={"run_id": "p"}, facets={}) for e in (alone, beside)]
    assert same[0] == same[1]


def test_raw_values_are_logged_once_for_the_ranking(roles, engine):
    work = _work(layers=["raw", "X"], raw=True)
    calls = tools.cluster_name_calls(work, "km", "imageid")
    assert [c["key"] for c in calls] == ["pp.transform", "sc.rankFeatures", "tl.nameClusters"]
    # Clustering's own calls made the log layer already: not made twice.
    again = tools.cluster_name_calls(work, "km", "imageid", before=[calls[0]])
    assert [c["key"] for c in again] == ["sc.rankFeatures", "tl.nameClusters"]


def _clustered(after_label="markers_km"):
    eff = {"key": "tl.cluster", "label": "km", "kwargs": {}, "inputs": {},
           "after": [{"key": "sc.rankFeatures", "label": after_label,
                      "kwargs": {"groupBy": "km", "method": "ttest", "label": after_label, "layer": "log"}}]}
    return {"id": "c1", "tool": "cluster", "params": {}, "run": {"status": "done", "run_id": "r1", "effective": eff}}


def test_find_markers_on_the_same_clusters_takes_the_same_call_and_reuses_it(roles, engine):
    document = {"cells": [_clustered(), {"id": "c2", "tool": "markers", "params": {}}]}
    # The ranking is in the file already: it is not "taken" for Find markers on these clusters.
    work = _work(uns=["markers_km", "markers_km_params", "km_names"])
    eff = tools.effective("markers", {"source": "km"}, work, document, "c2")
    after = _clustered()["run"]["effective"]["after"][0]
    assert eff["label"] == after["label"] == "markers_km"
    assert eff["kwargs"] == after["kwargs"]
    assert tools.preview_label(document, work, document["cells"][1], "km") == "markers_km"
    # Other settings are another result, under their own name.
    other = tools.effective("markers", {"source": "km", "method": "wilcoxon"}, work, document, "c2")
    assert other["label"] == "markers_km_wilcoxon"


def test_a_second_find_markers_step_never_shares_the_ranking_with_the_first(roles, engine):
    first = {"id": "c2", "tool": "markers", "params": {},
             "run": {"status": "done", "run_id": "r2", "effective": {"key": "sc.rankFeatures", "label": "markers_km",
                                                                     "inputs": {"source": "km"}}}}
    document = {"cells": [_clustered(), first, {"id": "c3", "tool": "markers", "params": {}}]}
    eff = tools.effective("markers", {"source": "km"}, _work(uns=["markers_km"]), document, "c3")
    assert eff["label"] == "markers_km_2"


def test_without_the_after_call_the_name_stays_taken(roles, engine):
    document = {"cells": [{"id": "c2", "tool": "markers", "params": {}}]}
    eff = tools.effective("markers", {"source": "km"}, _work(uns=["markers_km"]), document, "c2")
    assert eff["label"] == "markers_km_2"


# -- reading the contract ------------------------------------------------------------------------------------------


CONTRACT = [
    {"cluster": "1", "nCells": 40, "name": "B cells (likely)", "tier": "likely", "type": "B cell", "clId": "CL:0000236",
     "candidates": [{"name": "B cells", "type": "B cell", "confidence": 0.62, "support": ["CD20"], "against": [],
                     "missing": ["CD19"]},
                    {"name": "T cells", "type": "T cell", "confidence": 0.2, "support": ["CD3"],
                     "against": [{"marker": "CD3", "spill": True, "why": "spillover from T cells"}], "missing": []}],
     "other": 0.18, "images": {"agree": 2, "of": 2}, "sibling": None, "notes": ["CD3 here looks like spillover."]},
    {"cluster": "0", "nCells": 60, "name": "T cells", "tier": "high", "type": "T cell", "clId": "CL:0000084",
     "candidates": [{"name": "T cells", "type": "T cell", "confidence": 0.8, "support": ["CD3"], "against": [],
                     "missing": []},
                    {"name": "B cells", "type": "B cell", "confidence": 0.1, "support": [], "against": [], "missing": []},
                    {"name": "Macrophage", "type": "macrophage", "confidence": 0.1, "support": [], "against": [],
                     "missing": []}],
     "other": 0.0, "images": {"agree": 2, "of": 2}, "sibling": {"group": "2", "name": "T cells", "by": "markers"},
     "notes": []},
    {"cluster": "2", "nCells": 30, "name": "T cells (likely)", "tier": "likely", "type": "T cell", "clId": None,
     "candidates": [{"name": "T cells", "type": "T cell", "confidence": 0.55, "support": ["CD3"], "against": [],
                     "missing": []}],
     "other": 0.45, "images": {"agree": 1, "of": 2}, "sibling": {"group": "0", "name": "T cells", "by": "markers"},
     "notes": []},
]


def _write(path, value):
    import anndata as ad

    rng = np.random.default_rng(0)
    labels = ["0"] * 60 + ["1"] * 40 + ["2"] * 30
    obs = pd.DataFrame({"imageid": pd.Categorical(["i0", "i1"] * 65), "km": pd.Categorical(labels),
                        "X_centroid": rng.uniform(0, 100, 130), "Y_centroid": rng.uniform(0, 100, 130)},
                       index=[f"c{i}" for i in range(130)])
    adata = ad.AnnData(X=rng.gamma(2.0, 1.0, (130, 3)).astype("float32"), obs=obs,
                       var=pd.DataFrame(index=["CD3", "CD20", "CD68"]))
    if value is not None:
        adata.uns["km_names"] = value
    adata.write_h5ad(path)
    return str(path)


@pytest.mark.parametrize("form", ["json", "table"])
def test_the_contract_is_read_in_natural_order(tmp_path, form):
    """The fixture writes the contract the way an h5ad can hold it: the records as JSON text, or as a table
    whose nested fields are JSON text."""
    if form == "json":
        value = {"clusters": json.dumps(CONTRACT), "_params": {"groupBy": "km"}}
    else:
        frame = pd.DataFrame(CONTRACT)
        for key in ("candidates", "images", "sibling", "notes"):
            frame[key] = [json.dumps(v) for v in frame[key]]
        frame["clId"] = frame["clId"].fillna("")
        value = {"clusters": {k: np.asarray(frame[k].astype(str) if frame[k].dtype == object else frame[k])
                              for k in frame.columns}, "_params": {"groupBy": "km"}}
    path = _write(tmp_path / "names.h5ad", value)
    names = results.cluster_names(path, "km")
    assert [r["cluster"] for r in names] == ["0", "1", "2"]
    t, b = names[0], names[1]
    assert t["name"] == "T cells" and t["tier"] == "high" and t["nCells"] == 60
    assert [(c["name"], c["confidence"]) for c in t["candidates"]] == [("T cells", 0.8), ("B cells", 0.1),
                                                                       ("Macrophage", 0.1)]
    assert t["sibling"] == {"group": "2", "name": "T cells", "by": "markers"}
    assert b["name"] == "B cells (likely)" and b["other"] == 0.18 and b["images"] == {"agree": 2, "of": 2}
    assert b["candidates"][1]["against"] == [{"marker": "CD3", "spill": True, "why": "spillover from T cells"}]
    assert b["candidates"][0]["missing"] == ["CD19"] and b["notes"] == ["CD3 here looks like spillover."]
    assert names[2]["clId"] is None


def test_the_real_function_writes_what_the_page_reads(tmp_path):
    """With a SCIMAP Pro that has tl.nameClusters: its own output, read by the same parser (skipped before it)."""
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.tl, "nameClusters"):
        pytest.skip("this SCIMAP Pro has no tl.nameClusters")
    from plexora.plugins.scimap.server import adapter

    path = _write(tmp_path / "real.h5ad", None)
    adapter.execute(path, "tl.nameClusters", {"groupBy": "km", "label": "km_names", "imageId": "imageid",
                                              "layer": None}, label="km_names",
                    writes=("uns:km_names", "uns:km_names_params", "uns:km_names_markers"))
    names = results.cluster_names(path, "km")
    assert [r["cluster"] for r in names] == ["0", "1", "2"]
    # The same records SCIMAP Pro's own reader gives, from the file as written (the clusters a JSON string).
    import anndata as ad

    stored = ad.read_h5ad(path)
    assert isinstance(stored.uns["km_names"]["clusters"], str)
    own = sm.tl.nameClusters.records(stored, "km_names")
    assert [(r["cluster"], r["name"], r["tier"]) for r in names] == [(str(r["cluster"]), r["name"], r["tier"]) for r in own]
    for r in names:
        assert r["tier"] in results.NAME_TIERS and r["name"]
        assert len(r["candidates"]) <= 3
        assert all(0.0 <= c["confidence"] <= 1.0 for c in r["candidates"])


def test_no_names_without_the_result(tmp_path):
    assert results.cluster_names(_write(tmp_path / "none.h5ad", None), "km") == []


def test_a_record_out_of_the_contract_is_made_safe():
    rec = results._name_record({"cluster": 3, "tier": "weird", "candidates": "[{\"name\": \"X\", \"confidence\": 0.4}]"})  # noqa: SLF001
    assert rec["cluster"] == "3" and rec["tier"] == "unknown" and rec["name"] == "Unknown"
    assert rec["candidates"][0]["name"] == "X" and rec["other"] == 0.6 and rec["sibling"] is None
    assert results._name_record({"name": "no cluster id"}) is None  # noqa: SLF001


def test_the_clustering_summary_carries_the_names_and_says_they_are_inferred(tmp_path):
    pytest.importorskip("scimappro")
    path = _write(tmp_path / "sum.h5ad", {"clusters": json.dumps(CONTRACT), "_params": {"groupBy": "km"}})
    work = _work(path, images=["i0", "i1"], layers=["X"])  # the file has no log layer
    # The run asked for names (an expression clustering's after-call); one that did not is never named.
    eff = {"key": "tl.cluster", "label": "km", "kwargs": {}, "inputs": {},
           "after": [{"key": "tl.nameClusters", "label": "km_names"}]}
    assert "names" not in results.summarize("cluster", {**eff, "after": []}, path, work)
    body = results.summarize("cluster", eff, path, work)
    assert [r["name"] for r in body["names"]] == ["T cells", "B cells (likely)", "T cells (likely)"]
    assert body["names_note"] == {"kind": "interpretation", "text": headlines.NAMES_INFERRED}
    # One short sentence, never in the headline itself.
    assert headlines.NAMES_INFERRED not in body["headline"]["rest"]
    assert len(headlines.NAMES_INFERRED) < 80


def test_every_place_reads_one_lookup_per_column(monkeypatch):
    names = [results._name_record(r) for r in CONTRACT]  # noqa: SLF001
    lookup = notebooks.name_lookup(names)
    assert lookup["0"] == {"name": "T cells", "tier": "high",
                           "top": [["T cells", 0.8], ["B cells", 0.1], ["Macrophage", 0.1]], "markers": ["CD3"],
                           "other": 0.0, "note": None}
    assert lookup["1"]["note"] == "CD3 here looks like spillover."
    cells = [{"id": "k", "tool": "cluster", "run": {"status": "done", "run_id": "r_k",
                                                     "effective": {"label": "km"}}},
             {"id": "m", "tool": "markers", "run": {"status": "done", "run_id": "r_m",
                                                     "effective": {"label": "markers_km"}}}]
    from plexora.plugins.scimap.server import store

    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"names": names} if run_id == "r_k" else {})
    assert notebooks._names_view("nb", {"cells": cells}) == {"main": {"km": lookup}}  # noqa: SLF001


def test_two_clusterings_on_different_data_never_share_names(monkeypatch):
    """The lookup is keyed by data object and column: a subset's `km` is not the main data's `km`."""
    from plexora.plugins.scimap.server import store

    main = [results._name_record(r) for r in CONTRACT]  # noqa: SLF001
    sub = [{**r, "name": "B cell"} for r in main]
    cells = [{"id": "k1", "tool": "cluster", "run": {"status": "done", "run_id": "r1", "effective": {"label": "km"}}},
             {"id": "k2", "tool": "cluster", "data_id": "sub_1",
              "run": {"status": "done", "run_id": "r2", "effective": {"label": "km"}}}]
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"names": main if run_id == "r1" else sub})
    document = {"id": "nb", "cells": cells, "data_list": [{"id": "sub_1"}]}
    view = notebooks._names_view("nb", document)  # noqa: SLF001
    assert view["main"]["km"]["0"]["name"] == "T cells" and view["sub_1"]["km"]["0"]["name"] == "B cell"
    work = {"columns": [{"name": "km", "kind": "category", "categories": ["0", "1", "2"]},
                        {"name": "imageid", "kind": "category"}]}
    on_main = notebooks._column_names(document, work, "main")  # noqa: SLF001
    on_sub = notebooks._column_names(document, work, "sub_1")  # noqa: SLF001
    assert on_main["columns"][0]["names"]["0"] == "T cells" and on_sub["columns"][0]["names"]["0"] == "B cell"
    assert "names" not in on_main["columns"][1]
    js = _js("scimapUi.js")
    assert 'nameStore.set((data || "main") + "|" + column, lookup);' in js


# -- figures -------------------------------------------------------------------------------------------------------


def test_a_clusters_axis_says_each_suggested_name_muted():
    from plexora.plugins.scimap.server import figures

    names = {"0": "T cell (likely)", "1": "B cell"}
    data = [{"type": "heatmap", "y": ["0", "1"], "x": ["CD3", "CD20"], "z": [[1, 0], [0, 1]]}]
    layout = {"yaxis": {"tickmode": "array", "tickvals": ["0", "1"],
                        "ticktext": ["<span style='color:#111'>■</span> 0", "<span style='color:#222'>■</span> 1"]}}
    figures._named_ticks(data, layout, names)  # noqa: SLF001
    text = layout["yaxis"]["ticktext"]
    assert text[0] == f"<span style='color:#111'>■</span> 0 <span style='color:{figures.NAME_INK}'>(T cell (likely))</span>"
    assert layout["yaxis"]["tickvals"] == ["0", "1"] and "ticktext" not in layout.get("xaxis", {})
    # A violin's group axis without ticks of its own: natural order, the values stay the ids.
    violin = [{"type": "violin", "x": ["1", "0", "1"], "y": [1, 2, 3]}]
    lay = {}
    figures._named_ticks(violin, lay, names)  # noqa: SLF001
    assert lay["xaxis"]["tickvals"] == ["0", "1"] and lay["xaxis"]["ticktext"][1].startswith("1 <span")
    # An axis that is not all clusters of the column is left as it is.
    other = {}
    figures._named_ticks([{"type": "bar", "x": ["0", "img_a"], "y": [1, 2]}], other, names)  # noqa: SLF001
    assert other == {}
    assert figures.named_label(" 1 ", names) == "1 (B cell)" and figures.named_label("CD3", names) is None
    assert figures.FIGURE_VERSION >= 41


def test_every_view_of_the_clusters_column_carries_its_names():
    from plexora.plugins.scimap.server import views

    work = {"exists": True, "images": ["i0", "i1"], "image_column": "imageid", "layers": ["X", "log"], "raw": False,
            "markers": ["CD3", "CD20"], "data_mode": "imaging",
            "columns": [{"name": "km", "kind": "category", "categories": ["0", "1"], "names": {"0": "T cell"}}]}
    eff = {"key": "tl.cluster", "label": "km", "kwargs": {}, "inputs": {}}
    c = views.context("cluster", eff, work)
    spec = views.spec("cluster", views.find("cluster", "heatmap", c), c, {})
    assert spec["names"] == {"0": "T cell"}
    plain = views.context("cluster", eff, {**work, "columns": [{**work["columns"][0], "names": None}]})
    assert "names" not in views.spec("cluster", views.find("cluster", "heatmap", plain), plain, {})


def test_a_download_names_the_clusters_on_its_axis_and_legend():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from plexora.plugins.scimap.server import figures

    fig, ax = plt.subplots()
    ax.scatter([0, 1], [0, 1], label="0")
    ax.scatter([1, 0], [0, 1], label="1")
    ax.set_yticks([0, 1], ["0", "1"])
    ax.legend()
    assert figures.download_words(fig, {"fn": "spatialScatterPlot", "names": {"0": "T cell (likely)", "1": "B cell"}})
    assert [t.get_text() for t in ax.get_yticklabels()] == ["0 (T cell (likely))", "1 (B cell)"]
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["0 (T cell (likely))", "1 (B cell)"]
    plt.close(fig)
    # A colour bar's numbers are never read as clusters, even where some are ids.
    fig, (ax, bar) = plt.subplots(1, 2)
    bar.set_yticks([-2, 0, 2], ["-2", "0", "2"])
    figures.download_words(fig, {"fn": "heatmap", "names": {"0": "Unknown", "2": "Immune"}})
    assert [t.get_text() for t in bar.get_yticklabels()] == ["-2", "0", "2"]
    plt.close(fig)


def test_the_hover_says_a_state_or_spill_note_first():
    notes = ["Panel cannot separate Gamma-delta T cell from T cell (TCRγδ not on the panel)",
             "High in KI67: a cell state, not a type", "No lineage marker above background"]
    assert results.lead_note(notes) == "High in KI67: a cell state, not a type"
    assert results.lead_note(["CD45 low: named from its own markers", "CD20 here looks like spillover."]) == \
        "CD20 here looks like spillover."
    assert results.lead_note(["Only note"]) == "Only note" and results.lead_note([]) is None
    js = _js("scimapUi.js")
    assert 'const LEAD_NOTES = ["cell state", "spill", "two populations", "named differently", "artifact"' in js
    assert results.LEAD_NOTES[:5] == ("cell state", "spill", "two populations", "named differently", "artifact")


def test_beside_a_named_type_the_hover_never_says_a_cell_state():
    """Owner, 2026-12-06: "Endothelial 0.34 / High in SOX9, NGFR, TIGIT: a cell state, not a type". An older SCIMAP
    Pro wrote the state note on every cluster; the hover says it only where no type is named."""
    notes = ["High in SOX9, NGFR, TIGIT: a cell state, not a type", "Named differently in 2 of 4 images (Unknown in A)"]
    assert results.lead_note(notes, "low") == "Named differently in 2 of 4 images (Unknown in A)"
    assert results.lead_note(notes[:1], "likely") is None
    assert results.lead_note(notes, "unknown") == notes[0] and results.lead_note(notes) == notes[0]
    assert results.lead_note(["Also high in TIGIT (a state marker)"], "high") == "Also high in TIGIT (a state marker)"
    js = _js("scimapUi.js")
    assert 'list.filter((n) => !n.toLowerCase().includes("a cell state, not a type"))' in js


def test_the_lookup_carries_the_top_candidates_supporting_markers():
    rec = {"cluster": "3", "name": "Endothelial", "tier": "likely", "other": 0.3,
           "candidates": [{"name": "Endothelial", "confidence": 0.7, "support": ["CD31", "VWF", "CD34", "LYVE1"]},
                          {"name": "Smooth muscle cell", "confidence": 0.1, "support": ["SMA"]}],
           "notes": ["High in TIGIT: a cell state, not a type"]}
    got = notebooks.name_lookup([rec])["3"]
    assert got["markers"] == ["CD31", "VWF", "CD34"] and got["note"] is None
    assert got["top"] == [["Endothelial", 0.7], ["Smooth muscle cell", 0.1]]
    assert notebooks.name_lookup([{"cluster": "0", "name": "Unknown", "tier": "unknown", "candidates": []}])["0"][
        "markers"] == []


_HOVER = r"""
const el = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false) });
global.window = { ScimapDom: { h: el, icon() {} }, matchMedia: () => ({ matches: false }) };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const N = window.ScimapUi.names;
N.take("km", [{ cluster: "3", name: "Endothelial", tier: "likely",
    candidates: [{ name: "Endothelial", confidence: 0.34, support: ["CD31", "VWF", "CD34", "LYVE1"] },
                 { name: "Smooth muscle cell", confidence: 0.12, support: ["SMA"] }],
    notes: ["High in SOX9, NGFR, TIGIT: a cell state, not a type", "Also high in TIGIT (a state marker)"] }]);
const text = (n) => typeof n === "string" ? n : (n.kids || []).map(text).join("|");
const body = N.table(N.of("km")("3"));
const rows = body.kids[0].kids[0].kids;
process.stdout.write(JSON.stringify({ rows: rows.map((r) => [r.tag, text(r)]), rest: body.kids.slice(1).map((k) => [k.tag, text(k)]) }));
"""


def test_the_hover_shows_the_candidates_the_top_ones_markers_one_note_and_the_reminder():
    got = _node(_HOVER, str(STATIC / "scimapUi.js"))
    assert got["rows"] == [["tr.is-first", "Endothelial|0.34"], ["tr.sm-name-why", "Markers: CD31, VWF, CD34"],
                           ["tr", "Smooth muscle cell|0.12"]]
    assert got["rest"] == [["p.sm-name-note", "Also high in TIGIT (a state marker)"],
                           ["p.sm-name-foot", "Inferred: name them yourself"]]


# -- merge offers ------------------------------------------------------------------------------------------------


def test_siblings_sharing_a_suggested_name_are_merged_under_it():
    names = [results._name_record(r) for r in CONTRACT]  # noqa: SLF001
    document = {"working": {"data_mode": "imaging"}, "cells": []}
    body = {"column": "km", "names": names,
            "near_duplicates": [{"groups": ["0", "2"], "left_out": None, "r": 0.99, "same_without": True},
                                {"groups": ["0", "1"], "left_out": None, "r": 0.97, "same_without": True}]}
    _said, out = notebooks._near_duplicates(document, "cluster", body, None)  # noqa: SLF001
    shared, other = out["notes"]
    assert shared["offer"] == {"label": "Merge clusters 0 and 2 as T cells", "tool": "name_groups",
                               "params": {"source": "km", "names": {"0": "T cells", "2": "T cells"}}}
    assert ", T cells," in shared["text"]
    assert other["offer"]["label"] == "Merge clusters 0 and 1"
    assert other["offer"]["params"]["names"] == {"0": "0+1", "1": "0+1"}
    assert other["text"].startswith("Adds a Name groups step that names clusters 0 and 1 as one cluster, in a new column")


def test_a_sibling_set_is_merged_under_the_name_it_shares():
    """tl.nameClusters names siblings apart and keeps their shared name in `sibling` (group: the set's id)."""
    rows = [{"cluster": "13", "name": "Smooth muscle cell (SMA-high)", "tier": "high", "type": "SMC",
             "sibling": {"group": "2", "name": "Smooth muscle cell", "by": "SMA"}},
            {"cluster": "24", "name": "Smooth muscle cell (CD68-high, likely)", "tier": "likely", "type": "SMC",
             "sibling": {"group": "2", "name": "Smooth muscle cell", "by": "CD68"}},
            {"cluster": "7", "name": "T cell 1", "tier": "high", "type": "T",
             "sibling": {"group": "1", "name": "T cell", "by": ""}}]
    assert notebooks._shared_name(rows, ["13", "24"]) == "Smooth muscle cell"  # noqa: SLF001
    assert notebooks._shared_name(rows, ["13", "7"]) is None  # noqa: SLF001
    unknown = [{"cluster": "17", "name": "Unknown", "tier": "unknown", "sibling": {"group": "3", "name": "Unknown"}},
               {"cluster": "37", "name": "Unknown", "tier": "unknown", "sibling": {"group": "3", "name": "Unknown"}}]
    assert notebooks._shared_name(unknown, ["17", "37"]) is None  # noqa: SLF001


def test_the_same_type_is_named_as_the_surest_member_says_it():
    rows = [{"cluster": "a", "name": "T cells (likely)", "tier": "likely", "type": "T cell"},
            {"cluster": "b", "name": "T cells 2", "tier": "high", "type": "T cell",
             "candidates": [{"name": "T cells", "type": "T cell", "confidence": 0.8}]}]
    assert notebooks._shared_name(rows, ["a", "b"]) == "T cells"  # noqa: SLF001
    unknown = [{**rows[0]}, {"cluster": "b", "name": "Unknown", "tier": "unknown", "type": None}]
    assert notebooks._shared_name(unknown, ["a", "b"]) is None  # noqa: SLF001
    assert notebooks._shared_name(None, ["a", "b"]) is None  # noqa: SLF001


# -- the page ------------------------------------------------------------------------------------------------------


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


_LOOKUP = r"""
global.window = { ScimapDom: { h() { return {}; }, icon() {} }, matchMedia: () => ({ matches: false }) };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const N = window.ScimapUi.names;
let view = { names: {} };
N.source(() => view.names);
const before = N.has("km");
N.take("km", [{ cluster: "0", name: "T cells", tier: "high", candidates: [{ name: "T cells", confidence: 0.8 }],
                notes: ["spill"] }]);
const fromResult = N.of("km")("0");
view = { names: { main: { km: { "0": { name: "T cells (likely)", tier: "likely", top: [], note: null } } } } };
const fromView = N.of("km")("0");
process.stdout.write(JSON.stringify({ before, fromResult, fromView: fromView.name, none: N.of("km")("9"),
    other: N.has("leiden"), inferred: N.INFERRED }));
"""


def test_the_page_lookup_reads_the_view_then_each_result():
    got = _node(_LOOKUP, str(STATIC / "scimapUi.js"))
    assert got["before"] is False
    assert got["fromResult"] == {"name": "T cells", "tier": "high", "top": [["T cells", 0.8]], "markers": [],
                                 "note": "spill"}
    assert got["fromView"] == "T cells (likely)" and got["none"] is None and got["other"] is False
    assert got["inferred"] == "Inferred: name them yourself"


def test_every_place_draws_the_same_names():
    ws = _js("scimapWorkspace.js")
    assert "nameOf: (column, data) => this.nameOf(column, data)" in ws
    assert "window.ScimapUi.names.take(body.column || body.label, body.names, (cell && cell.data_id) || \"main\")" in ws
    assert "N.has(meta.column, meta.data) ? N.of(meta.column, meta.data)" in _js("scimapEmbed.js")  # fillLegend
    cells = _js("scimapCells.js")
    assert "ctx.nameOf(body.column, cell.data_id || \"main\")" in cells  # Cell composition's table
    assert 'cell.tool === "markers" ? table.columns.findIndex((c) => c.key === "group")' in cells  # Find markers
    assert "N.has(by, data) ? N.of(by, data)" in _js("scimapDataDist.js")
    assert "function withNames(s, entry)" in _js("scimapViews.js")  # Find markers' panel titles
    # The hover table is the notebook's one floating layer, not a new component.
    ui = _js("scimapUi.js")
    assert "open = float(node, pop," in ui


def test_name_groups_keeps_the_suggestion_in_the_field_and_fills_nothing_without_a_click():
    cells = _js("scimapCells.js")
    table = cells[cells.index("function nameTable("):cells.index("function previewRow(")]
    # One line per row: no chips under the field; the suggestion is the field's own (placeholder + check).
    assert "sm-annot-sug" not in cells and "fitChips" not in cells
    assert 'accept: rec && rec.name ? { value: rec.name, label: "Use the suggestion" } : null' in table
    # The dropdown's Suggested section: the suggestion as shown, then the other candidates, with confidence.
    assert '({ value, aside: conf(c), section: "Suggested", icon: "wand" })' in table and "top.slice(1)" in table
    assert 'const NO_TYPE_TIERS = new Set(["unknown", "mixed", "artifact"]);' in cells
    # "Accept suggestions": the empty rows whose tier is high or likely (owner, 2026-12-06); never low or no-type.
    assert 'const ACCEPTED = ["high", "likely"];' in table and "ACCEPTED.includes(r.tier)" in table
    assert 'if (!String(names[g.id] || "").trim()) names[g.id] = offerOf(g.id).name;' in table
    # Nothing is written into the step's names except typing or choosing (the combo) and Accept suggestions.
    assert table.count("names[g.id] =") == 2
    css = _js("scimap.css")
    assert ".sm-ui-combo.has-value .sm-ui-combo-accept" in css


_COMBO = r"""
const made = [];
function h(tag, attrs, ...kids) {
    const el = { tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false),
        classList: { toggle() {}, add() {}, remove() {}, contains: () => false }, dataset: {}, listeners: {},
        addEventListener(t, f) { this.listeners[t] = f; }, setAttribute() {}, append(...k) { this.kids.push(...k); },
        set textContent(v) { this.kids = []; }, get textContent() { return ""; }, focus() {}, select() {} };
    if (attrs && attrs["data-value"]) el.dataset.value = attrs["data-value"];
    el.value = (attrs && attrs.value) || "";
    made.push(el);
    return el;
}
global.document = { querySelector: () => null, body: { append() {} }, addEventListener() {}, removeEventListener() {} };
global.window = { ScimapDom: { h, icon: () => null }, matchMedia: () => ({ matches: false }), addEventListener() {},
    removeEventListener() {}, dispatchEvent() {}, innerWidth: 1000, innerHeight: 800 };
global.Event = function () {};
global.requestAnimationFrame = (f) => f();
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const U = window.ScimapUi;
const plain = U.combo({ placeholder: "Enter a name", suggest: () => ["B"] });
const offered = U.combo({ placeholder: "Enter a name", accept: { value: "T cell (likely)", label: "Use the suggestion" } });
const has = (node, cls) => node.kids.some((k) => String(k.tag).includes(cls));
let took = null;
const third = U.combo({ accept: { value: "T cell (likely)" }, onInput: (v) => { took = v; } });
third.input.listeners.keydown({ key: "Enter", preventDefault() {}, shiftKey: false });
process.stdout.write(JSON.stringify({
    plainPlaceholder: plain.input.attrs.placeholder, plainAccept: has(plain.node, "accept"), plainDot: has(plain.node, "dot"),
    offerPlaceholder: offered.input.attrs.placeholder, offerAccept: has(offered.node, "accept"), offerDot: has(offered.node, "dot"),
    enterTakes: took }));
"""


def test_the_shared_combo_offers_a_value_only_when_asked():
    got = _node(_COMBO, str(STATIC / "scimapUi.js"))
    # Other uses are unchanged: no dot, no check, their own placeholder.
    assert (got["plainPlaceholder"], got["plainAccept"], got["plainDot"]) == ("Enter a name", False, False)
    assert (got["offerPlaceholder"], got["offerAccept"], got["offerDot"]) == ("T cell (likely)", True, True)
    assert got["enterTakes"] == "T cell (likely)"
