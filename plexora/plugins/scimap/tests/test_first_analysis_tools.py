"""The steps of a first analysis: the regrouped sidebar, Name groups in place
of the four annotate/merge tools, and the calls Cell types from gates, Check
quality and Compare groups make. No SCIMAP Pro is needed here."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import adapter, gates, tools


def test_sidebar_runs_in_the_order_of_a_first_analysis():
    order = [t for _key, _title, ids in tools.CATEGORIES for t in ids]
    # Normalize and Spatially variable genes are listed for counts data only (modes.COUNTS_ONLY).
    # Data preparation with the checks: Normalize, PCA & neighbors (counts only) and Batch correction (owner).
    assert order == ["prepare", "quality", "normalize", "pca", "batch", "regions", "subset", "gate", "gating",
                     "celltypes",
                     "cluster", "markers", "name_groups", "umap", "composition", "density", "expression", "distance",
                     "interaction", "neighborhoods", "region_enrichment", "region_expression", "svg",
                     # Statistics, after Spatial: each tests across samples, never cells.
                     "compare", "association", "survival",
                     # The Advanced analysis library: spatial steps used less often, then a mixed model and fold change.
                     # Outline regions is there with a SCIMAP Pro that has its function (outlinestep.py).
                     "proximity", *(["outline"] if "outline" in tools.TOOLS else []), "aggregates", "hotspots", "gradients", "boundary", "polarization", "mixed_model",
                     "fold_change",
                     # Any other SCIMAP Pro function (functionstep.py), then a plot and a script (plotstep.py, pystep.py).
                     "function", "custom_plot", "python"]
    assert [title for _key, title, _ids in tools.CATEGORIES] == ["QC", "Gating", "Phenotyping", "Distribution",
                                                                  "Spatial", "Statistics",
                                                                  "Advanced analysis"]
    assert [key for key, _title, _ids in tools.CATEGORIES][-3:] == ["spatial", "statistics", "advanced"]
    # Advanced analysis is a library of cards behind a link at the sidebar's foot; no other category is.
    assert tools.LIBRARY == {"advanced"}
    assert [c["id"] for c in tools.describe() if c.get("library")] == ["advanced"]
    # Every tool once; the rest are shortcut rows, never tools.
    assert len(order) == len(set(order)) and set(order) == set(tools.TOOLS) | set(tools.SHORTCUTS)
    assert not set(tools.SHORTCUTS) & set(tools.TOOLS)
    assert not set(tools.LEGACY) & set(tools.TOOLS)


def test_cell_density_is_a_row_that_opens_cell_composition_on_cells_per_mm2():
    from plexora.plugins.scimap.server import views

    row = tools.SHORTCUTS["density"]
    assert row["opens"] == "composition" and views.find("composition", row["view"]) is not None
    # The page's catalogue has the row; the agents' does not.
    page = [t["id"] for c in tools.describe(shortcuts=True) for t in c["tools"]]
    agents = [t["id"] for c in tools.describe() for t in c["tools"]]
    assert "density" in page and "density" not in agents
    assert page.index("density") == page.index("composition") + 1


def test_cell_density_asks_for_the_pixel_size(monkeypatch):
    from plexora.plugins.scimap.server import install, units

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(units, "scale", lambda document, work: {"ask": ["tonsil"], "refuse": ""})
    off = tools.shortcut_availability("density", {"enabled": True, "reason": ""}, {}, {})
    assert off["enabled"] is False and off["reason"] == "Needs the pixel size of tonsil: set it in Prepare."
    monkeypatch.setattr(units, "scale", lambda document, work: {"microns_per_unit": 0.65})
    assert tools.shortcut_availability("density", {"enabled": True, "reason": ""}, {}, {})["enabled"] is True
    # Composition off: the row says what Composition says.
    assert tools.shortcut_availability("density", {"enabled": False, "reason": "Needs cell types"}, {}, {}) == \
        {"enabled": False, "reason": "Needs cell types"}


def test_older_annotate_and_merge_steps_open_as_name_groups():
    doc = {"cells": [
        {"id": "a", "tool": "annotate_clusters", "params": {"source": "k", "names": {"0": "T"}}, "views": [{"id": "x"}]},
        {"id": "b", "tool": "merge_neighborhoods",
         "params": {"source": "n", "groups": [{"name": "Core", "members": ["0", "2"]}]}},
        {"id": "c", "tool": "autophenotype", "params": {}},
        {"id": "d", "tool": "cluster", "params": {"k": 4}},
    ]}
    tools.migrate(doc)
    tools_now = [c["tool"] for c in doc["cells"]]
    assert tools_now == ["name_groups", "name_groups", "celltypes", "cluster"]
    assert doc["cells"][0]["params"]["names"] == {"0": "T"} and doc["cells"][0]["views"] is None
    # A merge is the same name on several groups.
    assert doc["cells"][1]["params"] == {"source": "n", "names": {"0": "Core", "2": "Core"}}
    assert doc["cells"][3]["params"] == {"k": 4}


WORK = {"markers": ["CD3", "CD4", "CD8", "CD20", "DNA1"], "image_column": "imageid",
        "images": ["a", "b"], "columns": [], "raw": True, "x_logged": False}


def test_rules_become_scimap_pros_gating_workflow():
    rules = tools.clean_rules([
        {"name": "T cells", "pos": ["CD3"]},
        {"parent": "T cells", "name": "CD4 T", "pos": ["CD4"], "neg": ["CD8"]},
        {"name": "Double", "pos": ["CD4", "CD8"]},
        {"name": "", "pos": ["CD20"]},              # no name: dropped
    ], WORK)
    assert [r["name"] for r in rules] == ["T cells", "CD4 T", "Double"]
    # A marker off the panel refuses its rule; it is never run on fewer markers (QA-R5-02).
    with pytest.raises(ValueError, match="Ghost: NOPE is not on this panel"):
        tools.clean_rules([{"name": "T cells", "pos": ["CD3"]}, {"name": "Ghost", "pos": ["NOPE"]}], WORK)
    table = tools.rules_frame(rules, ["CD3", "CD4", "CD8"])["__frame__"]
    assert table["columns"] == ["parent", "celltype", "CD3", "CD4", "CD8"]
    assert table["rows"] == [["all", "T cells", "pos", "", ""],
                             ["T cells", "CD4 T", "", "pos", "neg"],
                             ["all", "Double", "", "allpos", "allpos"]]
    with pytest.raises(ValueError, match="not defined above"):
        tools.clean_rules([{"parent": "Later", "name": "X", "pos": ["CD3"]}, {"name": "Later", "pos": ["CD4"]}], WORK)


def test_a_table_argument_reaches_scimap_pro_as_a_dataframe():
    frame = adapter.as_frame(tools.frame(["marker", "a"], [["CD3", 1.5]]))
    assert list(frame.columns) == ["marker", "a"] and frame.iloc[0, 1] == 1.5
    assert adapter.as_frame(3) == 3


def test_gates_are_read_by_scimap_pro_on_the_scale_plexora_stored_them(monkeypatch):
    stored = {"a": ([{"channel": "CD3"}, {"channel": "CD4"}], False, "ra"),
              "b": ([{"channel": "CD3"}], False, "rb")}
    monkeypatch.setattr(gates, "_rows_of", lambda project: stored[project])
    doc = {"context": {"projects": ["a", "b"]}}
    src = gates.sources(doc, {**WORK, "images": ["a", "b"]})
    assert src["projects"] == {"a": "a", "b": "b"} and src["logged"] is False and src["mixed"] is False
    assert gates.missing(src, ["CD3", "CD4"]) == [("CD4", "b")]


def test_projects_gated_on_different_scales_meet_on_log1p_of_raw(monkeypatch):
    from plexora.plugins.scimap.server import install

    # One project gated with the log switch off, one with it on.
    stored = {"a": ([{"channel": "CD3"}], False, "ra"), "b": ([{"channel": "CD3"}], True, "rb")}
    monkeypatch.setattr(gates, "_rows_of", lambda project: stored[project])
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    work = {**WORK, "images": ["a", "b"]}
    monkeypatch.setattr(install, "supports", lambda feature: True)
    src = gates.sources(doc, work)
    assert src["mixed"] is True and src["logged"] is True
    assert src["gated"] == {"a": {"CD3"}, "b": {"CD3"}} and gates.missing(src, ["CD3"]) == []
    # Each project's gates are converted to that one scale as SCIMAP Pro reads them,
    # and pp.rescale reads the same scale.
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, work, doc, "c1")
    syncs, rescale = eff["before"][:-1], eff["before"][-1]
    assert [(s["kwargs"]["project"], s["kwargs"]["layer"], s["kwargs"]["log"]) for s in syncs] == \
        [("a", "raw", True), ("b", "raw", True)]
    assert rescale["key"] == "pp.rescale" and rescale["kwargs"]["log"] is True
    # A SCIMAP Pro that cannot convert gates still refuses a mix, rather than read them wrong.
    monkeypatch.setattr(install, "supports", lambda feature: feature != "gate_scale")
    with pytest.raises(ValueError, match="different scales"):
        gates.sources(doc, work)


def test_cell_types_read_the_gates_on_the_scale_the_gate_step_saved_them(monkeypatch):
    """The viewer's projects store their gates unlogged, the Gate step saved them on log1p of raw: Cell
    types reads them back on the Gate step's scale, so uns['gates'] keeps what that step wrote and it
    stays Done (2026-12-11: they were read unlogged, and Gate on the data went Out of date)."""
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": "CD3"}], False, "r"))
    gate = {"id": "g1", "tool": "gate", "run": {"status": "done", "finished_at": 5.0, "effective": {
        "key": "tl.gateSummary", "kwargs": {"layer": "raw", "log": True}}}}
    doc = {"context": {"projects": ["a", "b"]}, "cells": [gate]}
    work = {**WORK, "images": ["a", "b"]}
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, work, doc, "c1")
    assert all((b["kwargs"]["layer"], b["kwargs"]["log"]) == ("raw", True) for b in eff["before"][:2])
    assert eff["before"][-1]["kwargs"]["log"] is True
    # A Gate step on other data, or none, leaves the viewer's own scale.
    gate["data_id"] = "d_other"
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, work, doc, "c1")
    assert all(b["kwargs"]["log"] is False for b in eff["before"][:2]) and eff["before"][-1]["kwargs"]["log"] is False


def test_cell_types_call_syncfromviewer_then_rescale_into_its_own_layer(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": "CD3"}, {"channel": "CD4"}], True, "r"))
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, {**WORK, "images": ["a", "b"]},
                          doc, "c1")
    keys = [b["key"] for b in eff["before"]]
    assert keys == ["hl.syncFromViewer", "hl.syncFromViewer", "pp.rescale"]
    assert all(b["kwargs"]["peer"] == "inprocess" for b in eff["before"][:2])
    # Every project logged: the gates are put on log1p of raw, the scale they were set on.
    assert all((b["kwargs"]["layer"], b["kwargs"]["log"]) == ("raw", True) for b in eff["before"][:2])
    rescale = eff["before"][-1]
    assert rescale["kwargs"]["targetLayer"] == tools.GATED_LAYER and rescale["kwargs"]["log"] is True
    assert "gate" not in rescale["kwargs"]  # read from uns['gates'], where syncFromViewer put them
    assert eff["key"] == "sc.phenotype" and eff["kwargs"]["layer"] == tools.GATED_LAYER


def test_automatic_asks_before_gmm_gates_the_markers_it_reads(monkeypatch):
    from plexora.plugins.scimap.server import install, phenostep

    monkeypatch.setattr(install, "supports", lambda feature: True)
    # CD3 gated everywhere; CD20 gated in image a only; CD8 and CD4 nowhere. Automatic reads CD3, CD20, CD8.
    stored = {"a": ([{"channel": "CD3"}, {"channel": "CD20"}], True, "ra"), "b": ([{"channel": "CD3"}], True, "rb")}
    monkeypatch.setattr(gates, "_rows_of", lambda project: stored[project])
    monkeypatch.setattr(phenostep, "auto_reads", lambda work, p: ["CD3", "CD20", "CD8"])
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    work = {**WORK, "images": ["a", "b"]}
    p = {"engine": "strict", "route": "auto"}
    with pytest.raises(ValueError) as said:
        tools.effective("celltypes", p, work, doc, "c1")
    assert "2 markers Automatic reads have no gate: CD20 and CD8" in str(said.value)
    assert "CD20 in some images only" in str(said.value) and "Use GMM gates" in str(said.value)
    # Chosen: the run goes ahead and keeps which gates GMM fitted, read by the calls or not.
    eff = tools.effective("celltypes", {**p, "ungated": "gmm"}, work, doc, "c1")
    assert eff["gmm_gates"] == {"read": {"CD20": ["b"], "CD8": ["a", "b"]},
                                "unread": {"CD4": ["a", "b"], "DNA1": ["a", "b"]}}
    said = tools.chips("celltypes", eff, work)
    assert "GMM gates: CD20 and CD8" in said and "2 unread markers gated by GMM" in said


def test_rules_keep_which_unread_markers_gmm_gated(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": "CD3"}], True, "r"))
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]},
                          {**WORK, "images": ["a", "b"]}, doc, "c1")
    assert eff["gmm_gates"]["read"] == {}
    assert set(eff["gmm_gates"]["unread"]) == {"CD4", "CD8", "CD20", "DNA1"}
    # Everything gated: nothing to keep.
    monkeypatch.setattr(gates, "_rows_of", lambda project: (
        [{"channel": m} for m in WORK["markers"]], True, "r"))
    eff = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]},
                          {**WORK, "images": ["a", "b"]}, doc, "c1")
    assert "gmm_gates" not in eff


def test_the_result_names_each_gmm_gate_and_its_value(monkeypatch):
    import pandas as pd

    from plexora.plugins.scimap.server import results

    table = pd.DataFrame({"a": {"CD8": 6.5, "CD3": 5.0}, "b": {"CD8": 7.5, "CD3": 5.0}})
    monkeypatch.setattr(results, "_uns_frame", lambda path, key: table)
    eff = {"gmm_gates": {"read": {"CD8": ["a", "b"]}, "unread": {"CD4": ["a"]}},
           "before": [{"key": "pp.rescale", "kwargs": {"log": True}}]}
    fitted, unread = results.gmm_gate_notes("x.h5ad", eff)
    assert fitted["kind"] == "fitted"
    assert "Gated by GMM, not by you (log scale): CD8 at 7, 2 images" in fitted["text"]
    assert "1 marker no cell type reads was gated by GMM (CD4)" in unread["text"]
    assert results.gmm_gate_notes("x.h5ad", {}) == []


def test_features_wait_for_the_scimap_pro_that_has_them(monkeypatch):
    from plexora.plugins.scimap.server import catalog, install

    monkeypatch.setattr(catalog, "load", lambda: {"functions": {
        "pp.rescale": {"params": [{"name": "data"}, {"name": "gate"}]},
        "tl.addMetadata": {"params": [{"name": "data"}, {"name": "overwrite"}]}}})
    assert not install.supports("gated_layer") and "targetLayer" in install.why_not("gated_layer")
    assert install.supports("metadata") and install.why_not("metadata") == ""
    assert not install.supports("labels")


def test_compare_needs_three_samples_in_each_group(monkeypatch):
    from plexora.plugins.scimap.server import samples

    table = {"columns": ["condition"], "rows": {"a": {"condition": "x"}, "b": {"condition": "x"},
                                                "c": {"condition": "y"}}}
    monkeypatch.setattr(samples, "get", lambda context: table)
    why = tools.too_few_samples({"context": {}}, ["condition"])
    assert "3 samples" in why and "x 2" in why and "y 1" in why
    table["rows"].update({k: {"condition": v} for k, v in [("d", "x"), ("e", "y"), ("f", "y")]})
    assert tools.too_few_samples({"context": {}}, ["condition"]) == ""


def test_rules_use_gmm_gates_when_chosen(monkeypatch):
    """Custom rules naming a marker with no gate: refused, unless the person chose Use GMM gates, as on the
    Automatic route (owner 2026-12-10); the run then keeps which gates GMM fitted for the rules."""
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": "CD3"}], True, "r"))
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    work = {**WORK, "images": ["a", "b"]}
    p = {"rules": [{"name": "T", "pos": ["CD3"]}, {"name": "CD8 T", "parent": "T", "pos": ["CD8"]}]}
    with pytest.raises(ValueError, match="CD8 has no gate in a .* use GMM gates"):
        tools.effective("celltypes", p, work, doc, "c1")
    eff = tools.effective("celltypes", {**p, "ungated": "gmm"}, work, doc, "c1")
    assert eff["gmm_gates"]["read"] == {"CD8": ["a", "b"]}
    assert "GMM gates: CD8" in tools.chips("celltypes", eff, work)
