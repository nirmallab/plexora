"""Cell types from gates with strict rules: the table becomes SCIMAP Pro's workflow (tl.autoPhenotype(workflow=)),
and a step saved before them keeps sc.phenotype (2026-11-29)."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import gates, notebooks, phenostep, tools

WORK = {"markers": ["CD45", "CD3", "CD4", "CD8", "CD68", "CD163", "FOXP3", "Ki67", "DNA1"], "image_column": "imageid",
        "images": ["a", "b"], "columns": [], "raw": True, "x_logged": False}
ROWS = [{"name": "Immune", "pos": ["CD45"]},
        {"name": "T cell", "parent": "Immune", "pos": ["CD3"]},
        {"name": "Double positive", "parent": "T cell", "pos": ["CD4", "CD8"]},
        {"name": "Macrophage", "parent": "Immune", "any": [["CD68", "CD163"]], "neg": ["CD3"], "may": ["CD4"],
         "ifm": ["CD3"]},
        {"name": "Dendritic cells", "parent": "Immune"}]


def test_a_new_step_uses_strict_rules_and_an_old_one_keeps_its_engine():
    assert notebooks._new_cell("celltypes")["params"] == {"engine": "strict"}
    assert not phenostep.strict({"rules": ROWS})
    assert phenostep.strict({"engine": "strict"})


def test_rows_keep_their_chip_groups_and_a_row_without_markers_is_the_knowledge_bases():
    rows = phenostep.clean_rows(ROWS, WORK)
    by = {r["name"]: r for r in rows}
    assert by["Macrophage"] == {"parent": "Immune", "name": "Macrophage", "pos": [], "any": [["CD68", "CD163"]],
                                "neg": ["CD3"], "may": ["CD4"], "ifm": ["CD3"], "kb": False}
    assert by["Dendritic cells"]["kb"]
    # An off-panel marker no longer leaves a bare name: the rule is refused (QA-R5-02, test_wp23_*).
    with pytest.raises(ValueError, match="Ghost: NOPE is not on this panel"):
        phenostep.clean_rows(ROWS + [{"name": "Ghost", "pos": ["NOPE"]}], WORK)
    with pytest.raises(ValueError, match="not defined above"):
        phenostep.clean_rows([{"name": "T", "parent": "Immune", "pos": ["CD3"]}], WORK)


def test_the_table_is_sent_as_scimap_pros_workflow_tree():
    rows = phenostep.clean_rows(ROWS, WORK)
    states = phenostep.clean_states([{"name": "Cycling", "pos": ["Ki67"], "on": ["T cell", "Nobody"]}], WORK,
                                    {r["name"] for r in rows})
    t = phenostep.tree(rows, states)
    immune = t["types"][0]
    assert immune["name"] == "Immune" and immune["line"] == 1 and immune["parts"]["has"] == ["CD45"]
    mac = immune["children"][1]
    assert mac["parts"] == {"has": [], "any_of": [["CD68", "CD163"]], "lacks": ["CD3"], "may": ["CD4"],
                            "if_measured": ["CD3"]}
    assert "parts" not in immune["children"][2]                       # Dendritic cells: by reference
    assert t["states"] == [{"name": "Cycling", "parts": {"has": ["Ki67"], "lacks": []}, "on": ["T cell"]}]
    assert phenostep.used(rows, states) == ["CD163", "CD3", "CD4", "CD45", "CD68", "CD8", "Ki67"]


def test_a_strict_step_calls_autophenotype_with_the_workflow(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": m} for m in WORK["markers"]], True, "r"))
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    eff = tools.effective("celltypes", {"engine": "strict", "rules": ROWS, "states": []}, WORK, doc, "c1")
    assert [b["key"] for b in eff["before"]] == ["hl.syncFromViewer", "hl.syncFromViewer", "pp.rescale"]
    assert eff["key"] == "sc.phenotype"
    kw = eff["kwargs"]
    assert kw["layer"] == tools.GATED_LAYER and kw["mode"] == "conservative" and kw["recompute"] is True
    assert kw["workflow"]["types"][0]["name"] == "Immune"
    # The settings line counts the table's cell types (it read "0 rules" from the strict call, 2026-11-29).
    assert tools.chips("celltypes", eff, WORK)[:1] == ["5 cell types"]
    # The same rows on a step saved before strict rules: sc.phenotype on Has and Lacks.
    old = tools.effective("celltypes", {"rules": [{"name": "T", "pos": ["CD3"]}]}, WORK, doc, "c1")
    assert old["key"] == "sc.phenotype"
    # SCIMAP Pro 0.1.38 and on: the gating table is workflow= and the engine is named.
    assert old["kwargs"]["method"] == "classic" and "phenotype" not in old["kwargs"]
    assert not phenostep.is_graph(old) and phenostep.is_graph(eff)
    assert phenostep.is_graph({"key": "tl.autoPhenotype", "kwargs": {}})   # a run saved before 0.1.38
    assert tools.chips("celltypes", old, WORK)[:1] == ["1 rule"]


def test_a_strict_step_waits_for_the_scimap_pro_that_has_it(monkeypatch):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: feature != "strict_rules")
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": m} for m in WORK["markers"]], True, "r"))
    doc = {"context": {"projects": ["a", "b"]}, "cells": []}
    eff = tools.effective("celltypes", {"engine": "strict", "rules": ROWS[:2]}, WORK, doc, "c1")
    assert eff["key"] == "sc.phenotype"
    assert "strict_rules" in install.NEEDS


def test_strict_records_beside_the_label_are_not_cell_labels():
    work = {**WORK, "columns": [{"name": n, "kind": "category"} for n in
                                ("celltypes", "celltypes_reason", "celltypes_outcome", "celltypes_rationale")]}
    doc = {"cells": [{"id": "c1", "tool": "celltypes", "run": {"status": "done", "effective": {
        "key": "tl.autoPhenotype", "label": "celltypes"}}}]}
    roles = tools.column_roles(doc, work)
    assert roles["celltypes"] == "labels"
    assert {roles[c] for c in ("celltypes_reason", "celltypes_outcome", "celltypes_rationale")} == {"details"}


# -- with SCIMAP Pro: the helpers the table calls ---------------------------------------------------------------

sm = pytest.importorskip("scimappro")
needs = pytest.mark.skipif(not hasattr(getattr(sm, "hl", None), "markerGraph")
                           or not hasattr(sm.hl.markerGraph, "checkWorkflow"),
                           reason="needs SCIMAP Pro 0.1.35 (hl.markerGraph.checkWorkflow)")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "lab"))


@needs
def test_check_puts_each_problem_on_its_row(lab):
    out = phenostep.check(WORK, {"rules": ROWS})
    assert out["ok"] and out["mode"] == "hybrid"
    twice = phenostep.check(WORK, {"rules": ROWS[:2] + [{"name": "T cell", "parent": "Immune", "pos": ["CD3"]}]})
    assert not twice["ok"] and twice["problems"][0]["row"] == 2


@needs
def test_suggest_reads_the_knowledge_base_and_text_round_trips(lab):
    rows = phenostep.suggest(WORK)
    names = [r["name"] for r in rows]
    assert "Immune" in names and all(not (r["pos"] or r["any"] or r["neg"]) for r in rows)
    text = phenostep.text(WORK, {"rules": ROWS})
    assert "Macrophage: (CD68+ or CD163+), CD3-?, CD4±" in text
    back = phenostep.read(WORK, text)
    assert [r["name"] for r in back["rules"]] == [r["name"] for r in ROWS]
    mac = next(r for r in back["rules"] if r["name"] == "Macrophage")
    assert mac["any"] == [["CD68", "CD163"]] and mac["neg"] == ["CD3"] and mac["ifm"] == ["CD3"]


@needs
def test_the_library_keeps_a_table_by_name(lab):
    assert phenostep.library() == []
    phenostep.save(WORK, {"rules": ROWS}, "Immune panel")
    assert phenostep.library() == [{"name": "Immune panel", "types": 5}]
    assert [r["name"] for r in phenostep.load(WORK, "Immune panel")["rules"]] == [r["name"] for r in ROWS]


@needs
def test_deleting_from_the_library_takes_only_that_name(lab):
    """"T cells" and "T-cells" are one name to the marker package's own `remove`; here each is its own entry."""
    for name in ("T cells", "Tcells", "Myeloid"):
        phenostep.save(WORK, {"rules": ROWS}, name)
    phenostep.forget("T cells")
    assert sorted(x["name"] for x in phenostep.library()) == ["Myeloid", "Tcells"]
    with pytest.raises(KeyError):
        phenostep.forget("T cells")
    assert len(phenostep.library()) == 2


@needs
def test_the_page_deletes_a_saved_entry_and_gets_the_rest_back(lab):
    from flask import Flask

    from plexora.plugins.scimap.server.routes import celltypes_library

    phenostep.save(WORK, {"rules": ROWS}, "Immune panel")
    phenostep.save(WORK, {"rules": ROWS}, "Myeloid")
    app = Flask(__name__)
    with app.test_request_context(method="DELETE", json={"name": "Immune panel"}):
        got = app.make_response(celltypes_library("nb_any")).get_json()
    assert got["success"] and [x["name"] for x in got["saved"]] == ["Myeloid"]
    with app.test_request_context(method="DELETE", json={}):
        got = app.make_response(celltypes_library("nb_any")).get_json()
    assert not got["success"] and [x["name"] for x in phenostep.library()] == ["Myeloid"]


@needs
def test_the_planned_call_runs_in_scimap_pro_and_holds_the_rules(lab):
    import anndata as ad
    import numpy as np
    import pandas as pd

    markers = ["CD45", "CD3", "CD4", "CD8", "CD68", "CD163", "FOXP3", "Ki67"]
    groups = {"T4": ["CD45", "CD3", "CD4"], "DP": ["CD45", "CD3", "CD4", "CD8"], "Mac": ["CD45", "CD68", "CD163"],
              "MacCD3": ["CD45", "CD3", "CD68"]}
    rng = np.random.default_rng(0)
    X, truth = [], []
    for name, on in groups.items():
        v = rng.normal(0.25, 0.05, size=(120, len(markers)))
        for m in on:
            v[:, markers.index(m)] = rng.normal(0.8, 0.05, size=120)
        X.append(v)
        truth += [name] * 120
    X = np.clip(np.vstack(X), 0.001, 0.999).astype(np.float32)
    obs = pd.DataFrame({"imageid": "a", "truth": truth}, index=[f"c{i}" for i in range(len(truth))])
    adata = ad.AnnData(X=X, obs=obs, var=pd.DataFrame(index=markers))
    adata.layers["gated"] = X.copy()
    work = {**WORK, "markers": markers}
    rows = phenostep.clean_rows(ROWS[:4], work)
    kwargs = phenostep.plan_kwargs({}, work, rows, [], "celltypes", "imageid", "gated")
    out = sm.sc.phenotype(adata, **kwargs, verbose=False, progress=False)
    got = out.obs["celltypes"].astype(str)
    assert (got[out.obs["truth"] == "DP"] == "Double positive").mean() > 0.9
    assert (got[out.obs["truth"] == "Mac"] == "Macrophage").mean() > 0.9
    assert not (got[out.obs["truth"] == "MacCD3"] == "Macrophage").any()     # Lacks CD3 holds
