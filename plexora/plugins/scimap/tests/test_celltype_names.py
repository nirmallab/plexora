"""Cell-type rules keep every marker they name (WP23, 2026-11-30).

A marker name written otherwise than the panel spells it ("cd3", "PD-1", "Ki-67", "CD3E") is read as the one
channel it names, through SCIMAP Pro's marker graph, and the step says so; a name that reads as no channel or
as two refuses its rule with the closest channels. No route runs a rule on fewer markers than written
(QA-R5-02). An older SCIMAP Pro gets a plain "Needs SCIMAP Pro 0.1.35 or newer" from the builder's routes, not an
AttributeError (QA-R5-10). A rule's marker with no gate is a warning on its row (BEGINNER-R5-04).
"""

from __future__ import annotations

import sys
import types

import pytest

from plexora.plugins.scimap.server import gates, install, phenostep, tools

# The tonsil panel (tonsil_LSP1).
TONSIL = ["DNA1", "CD3", "CD4", "CD8", "CD20", "CD45", "CD68", "CD163", "FOXP3", "KI67", "PANCK", "SMA", "CD31",
          "PD1"]
WORK = {"markers": TONSIL, "image_column": "imageid", "images": ["a"], "columns": [], "raw": True,
        "x_logged": False}
QA_RULES = [{"name": "Tfh", "pos": ["cd3", "PD-1"]}, {"name": "Prolif B", "pos": ["CD20", "Ki-67"]},
            {"name": "T (CD3E)", "pos": ["CD3E"]}]

sm = pytest.importorskip("scimappro")
needs = pytest.mark.skipif(not hasattr(sm.catalog.dataset, "matchMarkers"),
                           reason="needs SCIMAP Pro 0.1.48 (catalog.dataset.matchMarkers)")


def _doc(monkeypatch, gated=TONSIL):
    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": m} for m in gated], True, "r"))
    return {"context": {"projects": ["a"]}, "cells": []}


# -- names read as channels ---------------------------------------------------------------------------------------


@needs
def test_qa_r5_02_tonsil_names_are_read_as_their_channels_and_none_is_dropped():
    names = phenostep.Names(WORK)
    rows = phenostep.clean_rows(QA_RULES, WORK, names=names)
    assert [r["pos"] for r in rows] == [["CD3", "PD1"], ["CD20", "KI67"], ["CD3"]]
    assert phenostep.read_as(names) == ["cd3 as CD3", "PD-1 as PD1", "Ki-67 as KI67", "CD3E as CD3"]
    # Every name written is in the row: never fewer markers than written.
    assert all(len(r["pos"]) == len(q["pos"]) for r, q in zip(rows, QA_RULES))


@needs
def test_qa_r5_02_the_legacy_engine_runs_prolif_b_on_both_markers(monkeypatch):
    doc = _doc(monkeypatch)
    eff = tools.effective("celltypes", {"rules": QA_RULES, "label": "qa_ambig"}, WORK, doc, "c1")
    assert eff["key"] == "sc.phenotype"
    assert eff["kwargs"]["method"] == "classic"
    frame = eff["kwargs"]["workflow"]["__frame__"]
    header, rows = frame["columns"], {r[1]: dict(zip(frame["columns"], r)) for r in frame["rows"]}
    assert "KI67" in header and rows["Prolif B"]["KI67"] == "allpos" and rows["Prolif B"]["CD20"] == "allpos"
    assert rows["Tfh"]["PD1"] == "allpos" and rows["T (CD3E)"]["CD3"] == "pos"
    assert eff["read_as"] == ["cd3 as CD3", "PD-1 as PD1", "Ki-67 as KI67", "CD3E as CD3"]
    assert tools.chips("celltypes", eff, WORK)[-1] == "Read cd3 as CD3, PD-1 as PD1, Ki-67 as KI67 and 1 more"


@needs
def test_qa_r5_02_a_strict_step_says_which_names_it_read_and_exact_names_add_nothing(monkeypatch):
    doc = _doc(monkeypatch)
    eff = tools.effective("celltypes", {"engine": "strict", "rules": [{"name": "T", "pos": ["cd3"]},
                                                                      {"name": "B", "pos": ["CD20"]}]},
                          WORK, doc, "c1")
    assert eff["key"] == "sc.phenotype"
    assert eff["kwargs"]["workflow"]["types"][0]["parts"]["has"] == ["CD3"]
    assert tools.chips("celltypes", eff, WORK)[-1] == "Read cd3 as CD3"
    exact = tools.effective("celltypes", {"engine": "strict", "rules": [{"name": "T", "pos": ["CD3"]}]},
                            WORK, doc, "c1")
    assert "read_as" not in exact                      # an existing step's effective is unchanged


@needs
def test_qa_r5_02_a_name_off_the_panel_refuses_its_rule_with_the_closest_channels(monkeypatch):
    doc = _doc(monkeypatch)
    rules = [{"name": "B", "pos": ["CD20"]}, {"name": "Checkpoint", "pos": ["CD3", "PD-L1"]},
             {"name": "Ghost", "pos": ["NOPE"]}]
    for p in ({"rules": rules}, {"engine": "strict", "rules": rules}):
        with pytest.raises(ValueError) as caught:
            tools.effective("celltypes", p, WORK, doc, "c1")
        said = str(caught.value)
        assert "Checkpoint: PD-L1 is not on this panel (closest: PD1)." in said
        assert "Ghost: NOPE is not on this panel." in said and "B:" not in said


@needs
def test_qa_r5_02_a_name_that_reads_as_two_channels_is_refused():
    work = {**WORK, "markers": ["CD3D", "CD3E", "CD20"]}
    with pytest.raises(ValueError, match="CD3 could be CD3D or CD3E; write one of them"):
        phenostep.clean_rows([{"name": "T", "pos": ["CD3"]}], work)
    folded = {**WORK, "markers": ["CD-3", "Cd_3", "CD20"]}
    with pytest.raises(ValueError, match="cd3 could be CD-3 or Cd_3; write one of them"):
        phenostep.clean_rows([{"name": "T", "pos": ["cd3"]}], folded)


def test_qa_r5_02_spelling_alone_needs_no_marker_graph(monkeypatch):
    # An older SCIMAP Pro without catalog.dataset.matchMarkers: case and dashes still read, an alias is refused.
    monkeypatch.setattr(phenostep.Names, "_match", lambda self, names: {})
    names = phenostep.Names(WORK)
    assert phenostep.clean_rows([{"name": "T", "pos": ["cd-3", "pd 1"]}], WORK, names=names)[0]["pos"] == \
        ["CD3", "PD1"]
    with pytest.raises(ValueError, match="CD3E is not on this panel"):
        phenostep.clean_rows([{"name": "T", "pos": ["CD3E"]}], WORK)


@needs
def test_qa_r5_02_only_where_measured_may_leave_out_a_marker_the_panel_lacks():
    rows = phenostep.clean_rows([{"name": "T", "pos": ["CD3"], "neg": ["CD2"], "ifm": ["CD2"]},
                                 {"name": "Mac", "rule": "CD68+, CD2-?"}], WORK)
    assert rows[0]["neg"] == [] and rows[1]["rule"] == "CD68+, CD2-?"
    with pytest.raises(ValueError, match="Mac: CD2 is not on this panel"):
        phenostep.clean_rows([{"name": "Mac", "rule": "CD68+, CD2-"}], WORK)


@needs
def test_qa_r5_02_a_written_rule_and_a_state_read_names_for_their_gates(monkeypatch):
    names = phenostep.Names(WORK)
    rows = phenostep.clean_rows([{"name": "T", "rule": "cd3+, CD20-"}], WORK, names=names)
    states = phenostep.clean_states([{"name": "Cycling", "rule": "Ki-67+"}], WORK, {"T"}, read=names)
    assert states[0]["pos"] == ["KI67"]
    assert phenostep.used(rows, states, TONSIL, names) == ["CD20", "CD3", "KI67"]
    with pytest.raises(ValueError, match="Exhausted: PD-L1 is not on this panel"):
        phenostep.clean_states([{"name": "Exhausted", "pos": ["PD-L1"]}], WORK, {"T"})
    # The run reads the gates of the written names' channels.
    doc = _doc(monkeypatch, gated=["CD3", "CD20"])
    with pytest.raises(ValueError, match="KI67 has no gate"):
        tools.effective("celltypes", {"engine": "strict", "rules": [{"name": "T", "rule": "cd3+"}],
                                      "states": [{"name": "Cycling", "rule": "Ki-67+"}]}, WORK, doc, "c1")


@needs
def test_qa_r5_02_the_persons_own_match_reads_a_name():
    # A channel the person matched to PD-1 by hand (Match markers) is the one "PD-1" names.
    work = {**WORK, "markers": ["CD3", "chan7"]}
    names = phenostep.Names(work, {"chan7": "PD-1"})
    assert phenostep.clean_rows([{"name": "Tfh", "pos": ["CD3", "PD-1"]}], work, names=names)[0]["pos"] == \
        ["CD3", "chan7"]


# -- the builder's routes: check, text, import, library -------------------------------------------------------------


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "lab"))


@needs
def test_qa_r5_02_check_puts_an_unmatched_name_on_its_row_without_asking_scimap_pro(monkeypatch):
    monkeypatch.setattr(phenostep, "_sm", lambda: pytest.fail("SCIMAP Pro's checkWorkflow is not asked"))
    out = phenostep.check(WORK, {"rules": [{"name": "B", "pos": ["CD20"]}, {"name": "X", "pos": ["PD-L1"]}],
                                 "states": [{"name": "S", "pos": ["NOPE"]}]})
    assert not out["ok"]
    assert out["problems"] == [
        {"row": 1, "severity": "error", "message": "X: PD-L1 is not on this panel (closest: PD1)."},
        {"row": None, "state": 0, "severity": "error", "message": "S: NOPE is not on this panel."}]


@needs
def test_qa_r5_02_check_says_what_it_read_and_beginner_r5_04_warns_on_a_rule_without_a_gate(lab):
    seen = []

    def missing(used):
        seen.append(used)
        return [(m, "tonsil_LSP1") for m in used if m == "CD20"]

    out = phenostep.check(WORK, {"rules": [{"name": "Immune", "pos": ["cd45"]},
                                           {"name": "B", "parent": "Immune", "pos": ["CD20"]}]}, missing=missing)
    assert seen == [["CD20", "CD45"]]
    assert out["read_as"] == ["cd45 as CD45"]
    assert {"row": 1, "severity": "warning",
            "message": "B: no gate yet for CD20 in tonsil_LSP1. Set it in Gating, or use GMM gates."} in out["problems"]
    assert not any(p["row"] == 0 and p["severity"] == "warning" for p in out["problems"])


@needs
def test_qa_r5_02_text_and_library_read_names_and_import_refuses_a_marker_off_the_panel(lab):
    text = phenostep.text(WORK, {"rules": [{"name": "T", "pos": ["cd3"]}, {"name": "B", "pos": ["Cd20"]}]})
    assert "T: CD3+" in text and "B: CD20+" in text
    with pytest.raises(ValueError, match="X: PD-L1 is not on this panel"):
        phenostep.text(WORK, {"rules": [{"name": "X", "pos": ["PD-L1"]}]})
    with pytest.raises(ValueError, match="X: PD-L1 is not on this panel"):
        phenostep.save(WORK, {"rules": [{"name": "X", "pos": ["PD-L1"]}]}, "wp23 test")
    # SCIMAP Pro reads CD2 (a marker it knows) on a panel without it: the import refuses that rule.
    with pytest.raises(ValueError, match="Off: CD2 is not on this panel"):
        phenostep.read(WORK, "Off: CD2+, CD20+\n")
    found = phenostep.read(WORK, "T (CD3E): CD3E+\nB: cd20+\n")
    assert [r["pos"] for r in found["rules"]] == [["CD3"], ["CD20"]]


# -- an older SCIMAP Pro (QA-R5-10) ---------------------------------------------------------------------------------


def _stub(monkeypatch, **fns):
    module = types.ModuleType("wp23_old_markergraph")
    for name, fn in fns.items():
        setattr(module, name, fn)
    monkeypatch.setitem(sys.modules, "wp23_old_markergraph", module)
    monkeypatch.setitem(install._MODULES, "hl.markerGraph.", "wp23_old_markergraph")


def test_qa_r5_10_an_older_scimap_pro_lacks_the_builders_helpers(monkeypatch):
    def fromWorkflow(workflow, data=None, *, modality="auto"):       # before tissue=
        return {}

    _stub(monkeypatch, fromWorkflow=fromWorkflow)
    for feature in ("workflow", "workflows", "check_workflow", "workflow_tissue"):
        assert not install.supports(feature)
        assert install.why_not(feature).startswith("Needs SCIMAP Pro 0.1.35 or newer")

    def fromWorkflow(workflow, data=None, *, tissue=None, modality="auto"):
        return {}

    _stub(monkeypatch, workflow=lambda *a, **k: {}, workflows=lambda: [], checkWorkflow=lambda *a, **k: {},
          fromWorkflow=fromWorkflow)
    assert all(install.supports(f) for f in ("workflow", "workflows", "check_workflow", "workflow_tissue"))


def test_qa_r5_10_the_builder_routes_answer_needs_scimap_pro_not_an_attribute_error(monkeypatch):
    from plexora.plugins.scimap.server import routes
    from plexora.plugins.scimap.server.adapter import RunError

    _stub(monkeypatch)

    def call():
        raise AttributeError("module 'scimappro.hl.markerGraph' has no attribute 'workflow'")

    for need in ("workflow", "workflows", "check_workflow", "workflow_tissue"):
        with pytest.raises(RunError) as caught:
            routes._phenocall(call, need)
        assert caught.value.code == "not_available"
        assert caught.value.message.startswith("Needs SCIMAP Pro 0.1.35 or newer")


def test_qa_r5_10_every_builder_route_names_what_it_needs():
    from pathlib import Path

    from plexora.plugins.scimap.server import routes

    source = Path(routes.__file__).read_text(encoding="utf-8")
    for name, need in (("suggest", '"workflow"'), ("tree", '"workflow"'), ("check", '"check_workflow"'),
                       ("text", '"workflow_tissue"'), ("library", '"workflows"'), ("read", '"workflows"'),
                       ("markers", '"match_markers"')):
        body = source.split(f"def celltypes_{name}(", 1)[1].split("\n@", 1)[0]
        assert need in body, name
