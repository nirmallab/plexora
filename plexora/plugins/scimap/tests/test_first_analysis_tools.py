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
                     # Advanced, folded: spatial steps used less often, then a mixed model and fold change.
                     "proximity", "aggregates", "hotspots", "gradients", "boundary", "mixed_model", "fold_change"]
    assert [title for _key, title, _ids in tools.CATEGORIES] == ["QC", "Gating", "Phenotyping", "Distribution",
                                                                  "Spatial", "Statistics", "Advanced"]
    assert [key for key, _title, _ids in tools.CATEGORIES][-3:] == ["spatial", "statistics", "advanced"]
    # Advanced is folded on the page until opened; no other category is.
    assert tools.FOLDED == {"advanced"}
    assert [c["id"] for c in tools.describe() if c.get("folded")] == ["advanced"]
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
