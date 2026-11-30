"""The Cell Type Builder's side of the Cell types step (2026-11-30).

The builder writes each cell type as rule text (`(CD68+ or CD163+), CD3-`), which goes to SCIMAP Pro as written;
its Automatic route runs SCIMAP Pro's automatic mode with no workflow; the person's marker matches reach
`tl.autoPhenotype(markers=)`; and everything it reads (the matches, the knowledge base's tree, what the panel
cannot call) comes from SCIMAP Pro through one call (phenostep.builder_data, POST /celltypes/tree).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from plexora.plugins.scimap import PLUGIN
from plexora.plugins.scimap.server import gates, phenostep, tools

WORK = {"markers": ["CD45", "CD3", "CD4", "CD8", "CD68", "CD163", "FOXP3", "KI67", "PD-1", "DNA1"],
        "image_column": "imageid", "images": ["a"], "columns": [], "raw": True, "x_logged": False}
STATIC = Path(__file__).resolve().parent.parent / "static"


def test_a_rules_markers_are_read_with_their_signs():
    panel = set(WORK["markers"])
    found = phenostep.rule_markers("(CD68+ or CD163+), CD3-; CD45±, PD-1+, CD4-?, NOPE+", panel)
    assert found == [("CD68", "+"), ("CD163", "+"), ("CD3", "-"), ("CD45", "±"), ("PD-1", "+"), ("CD4", "-")]
    assert phenostep.rule_markers("", panel) == [] and phenostep.rule_markers(None, panel) == []


def test_a_written_rule_is_kept_and_goes_to_scimap_pro_as_written():
    rows = phenostep.clean_rows([{"name": "Immune", "rule": "CD45+"},
                                 {"name": "Mac", "parent": "Immune", "rule": "(CD68+ or CD163+), CD3-; CD4+"},
                                 {"name": "T cell", "parent": "Immune", "pos": ["CD3"]},
                                 {"name": "Dendritic cells", "parent": "Immune", "rule": None, "kb": True}], WORK)
    by = {r["name"]: r for r in rows}
    assert by["Mac"]["rule"] == "(CD68+ or CD163+), CD3-; CD4+" and by["Mac"]["kb"] is False
    assert "rule" not in by["T cell"] and by["Dendritic cells"]["kb"] is True
    states = phenostep.clean_states([{"name": "Exhausted", "rule": "PD-1+", "on": ["T cell"]}], WORK, set(by))
    assert states == [{"name": "Exhausted", "pos": ["PD-1"], "neg": [], "on": ["T cell"], "rule": "PD-1+"}]
    t = phenostep.tree(rows, states)
    mac = t["types"][0]["children"][0]
    assert mac["rule"] == "(CD68+ or CD163+), CD3-; CD4+" and "parts" not in mac        # alternatives travel as text
    assert t["types"][0]["children"][1]["parts"]["has"] == ["CD3"]                       # a row of chip groups still works
    assert t["states"] == [{"name": "Exhausted", "on": ["T cell"], "rule": "PD-1+"}]
    # Gates: a written rule's markers need them too.
    assert phenostep.used(rows, states, WORK["markers"]) == ["CD163", "CD3", "CD4", "CD45", "CD68", "PD-1"]


def test_the_automatic_route_runs_scimap_pros_automatic_mode_with_the_matches():
    p = {"engine": "strict", "route": "auto", "tissue": "Tonsil", "disease": "Lymphoma", "mode": "balanced",
         "matches": {"CD3": "CD3", "KI67": "Ki-67", "DNA1": "not", "CD8": "", "GONE": "X"}, "kb_states": False,
         "uncertainty": True}
    kw = phenostep.plan_kwargs(p, WORK, [], [], "celltypes", "imageid", "gated")
    assert "workflow" not in kw
    assert kw["tissue"] == "Lymphoma"                                    # the disease when set, else the tissue
    assert kw["markers"] == {"CD3": {"target": "CD3"}, "KI67": {"target": "Ki-67"}}   # set aside and off-panel left out
    assert kw["mode"] == "balanced" and kw["states"] is False and kw["uncertainty"] is True
    custom = phenostep.plan_kwargs({"tissue": "Tonsil"}, WORK, phenostep.clean_rows([{"name": "T", "rule": "CD3+"}], WORK),
                                   [], "celltypes", "imageid", "gated")
    assert custom["workflow"]["types"][0]["rule"] == "CD3+" and custom["tissue"] == "Tonsil" and "markers" not in custom


def _gated(monkeypatch, markers):
    from plexora.plugins.scimap.server import install

    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": m} for m in markers], True, "r"))
    return {"context": {"projects": ["a"]}, "cells": []}


def test_the_step_runs_the_route_it_was_left_on(monkeypatch):
    doc = _gated(monkeypatch, WORK["markers"])
    auto = tools.effective("celltypes", {"engine": "strict", "route": "auto", "tissue": "Tonsil"}, WORK, doc, "c1")
    assert auto["key"] == "tl.autoPhenotype" and "workflow" not in auto["kwargs"]
    assert tools.chips("celltypes", auto, WORK)[:1] == ["Automatic · Tonsil"]
    custom = tools.effective("celltypes", {"engine": "strict", "route": "custom",
                                           "rules": [{"name": "Mac", "rule": "CD68+ or CD163+"}]}, WORK, doc, "c1")
    assert custom["kwargs"]["workflow"]["types"][0]["rule"] == "CD68+ or CD163+"
    assert tools.chips("celltypes", custom, WORK)[:1] == ["1 cell type"]


def test_a_written_rule_with_a_marker_without_a_gate_is_refused(monkeypatch):
    doc = _gated(monkeypatch, ["CD45", "CD3"])
    with pytest.raises(ValueError, match="KI67 has no gate"):
        tools.effective("celltypes", {"engine": "strict", "route": "custom",
                                      "rules": [{"name": "Cycling T", "rule": "CD3+, KI67+"}]}, WORK, doc, "c1")


def test_the_builder_is_loaded_and_the_step_draws_it():
    assert "scimapBuilder.js" in PLUGIN.scripts and "scimapBuilder.css" in PLUGIN.styles
    assert PLUGIN.scripts.index("scimapSheet.js") < PLUGIN.scripts.index("scimapBuilder.js")
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert "window.ScimapBuilder.step(cell, ctx, values)" in cells
    js = (STATIC / "scimapBuilder.js").read_text(encoding="utf-8")
    # Run lives in the step card, not in the builder (owner, 2026-11-29); the sheet is the shared one.
    assert 'id="ctb-bRun"' not in js and "ScimapSheet.open(WS" in js
    css = (STATIC / "scimapBuilder.css").read_text(encoding="utf-8")
    # Every rule is scoped under .sm-ctb, so nothing reaches the rest of the notebook.
    import re

    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors = [s.strip() for block in re.findall(r"([^{}]+)\{[^{}]*\}", body) for s in block.split(",")]
    loose = [s for s in selectors if s and not s.startswith((".sm-ctb", "@", "from", "to", "0%", "100%")) and not re.match(r"^\d", s)]
    assert loose == []


# -- with SCIMAP Pro ----------------------------------------------------------------------------------------------

sm = pytest.importorskip("scimappro")
needs = pytest.mark.skipif(not hasattr(getattr(sm, "ai", None), "matchMarkers")
                           or not hasattr(getattr(getattr(sm, "hl", None), "markerGraph", None), "checkWorkflow"),
                           reason="needs SCIMAP Pro with ai.matchMarkers and hl.markerGraph.checkWorkflow")


@needs
def test_the_builder_reads_matches_tree_and_coverage_from_scimap_pro(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "lab"))
    work = {"markers": ["CD45", "CD3e", "CD20L", "Ecad", "CD4", "CD8a", "CD68", "DNA1", "XYZ12"]}
    found = phenostep.builder_data(work, tissue="Skin", disease="Melanoma")
    rows = {r["ch"]: r for r in found["match"]}
    assert rows["CD45"]["st"] == "matched" and rows["CD3e"]["to"] == "CD3" and rows["CD3e"]["by"] == "alias"
    assert rows["CD20L"]["st"] == "check" and rows["CD20L"]["opts"][0][0] == "CD20"
    assert rows["DNA1"]["st"] == "not_a_marker" and rows["DNA1"]["why"] == "nuclear stain"
    assert rows["XYZ12"]["st"] == "unmatched"
    # Before any choice the closest match stands in, so its types are in the tree (the builder hides them until
    # the match is confirmed); a channel set aside takes them out.
    assert found["text"].startswith("@tissue") and "B cell: CD20L+" in found["text"]
    assert "B cell" not in phenostep.builder_data(work, tissue="Skin", disease="Melanoma",
                                                  matches={"CD20L": ""})["text"]
    assert found["unresolvable"] and all(isinstance(v, str) for v in found["unresolvable"].values())


@needs
def test_the_marker_search_and_a_read_workflow_keep_what_was_written(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "lab"))
    assert phenostep.markers("foxp")[0][0] == "FOXP3"
    assert [m[0] for m in phenostep.markers("granzyme")][:2] == ["Granzyme B", "Granzyme K"]
    assert phenostep.markers("") == []
    # "(A, B) or (C, D)" is SCIMAP Pro's either-of-two; it comes back as written, not as chip groups.
    text = "Immune: CD45+\n    T cell: CD3+\n        Odd T: (CD4+, CD8+) or (FOXP3+, CD45+)\nstates:\n    Cycling: KI67+ on T cell\n"
    found = phenostep.read(WORK, text)
    odd = next(r for r in found["rules"] if r["name"] == "Odd T")
    assert odd["rule"] == "(CD4+, CD8+) or (FOXP3+, CD45+)" and not odd["pos"]
    assert found["states"][0]["name"] == "Cycling" and found["states"][0]["rule"] == "KI67+"
    # ";" is AND (after "or") in SCIMAP Pro's grammar, never whole options.
    assert phenostep.text(WORK, {"rules": [{"name": "X", "rule": "CD3+ or CD4+; CD8-"}]}).splitlines()[-1].endswith(
        "X: (CD3+ or CD4+), CD8-")
