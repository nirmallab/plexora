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
    # The SCIMAP Pro 0.1.38+ route, whatever version is installed (CI's lock can trail the release).
    monkeypatch.setattr(install, "feature_one_phenotype", lambda: True)
    monkeypatch.setattr(gates, "_rows_of", lambda project: ([{"channel": m} for m in markers], True, "r"))
    return {"context": {"projects": ["a"]}, "cells": []}


def test_the_step_runs_the_route_it_was_left_on(monkeypatch):
    doc = _gated(monkeypatch, WORK["markers"])
    auto = tools.effective("celltypes", {"engine": "strict", "route": "auto", "tissue": "Tonsil"}, WORK, doc, "c1")
    assert auto["key"] == "sc.phenotype" and "workflow" not in auto["kwargs"]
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


def test_settings_reach_the_run_labels_and_the_knowledge_base_switch():
    rows = phenostep.clean_rows([{"name": "Immune", "rule": "CD45+"}], WORK)
    p = {"engine": "strict", "route": "custom", "unknown": "Other", "conflict": "Conflict", "likely": " (likely)",
         "kb": False, "disease": "Lymphoma", "tissue": "Tonsil"}
    kw = phenostep.plan_kwargs(p, WORK, rows, [], "celltypes", "imageid", "gated")
    assert kw["unknown"] == "Other" and "conflict" not in kw and "likely" not in kw      # defaults are not sent
    assert kw["workflow"]["header"] == {"knowledge_base": "none"}
    assert "header" not in phenostep.plan_kwargs({**p, "kb": True}, WORK, rows, [], "c", "i", "g")["workflow"]
    assert phenostep.context_of(p) == "Lymphoma" and phenostep.context_of({"tissue": "Tonsil"}) == "Tonsil"


def test_a_strict_steps_advanced_box_is_for_the_graph_engine(monkeypatch):
    from plexora.plugins.scimap.server import advanced, install

    monkeypatch.setattr(install, "feature_one_phenotype", lambda: True)   # 0.1.38+, as in _gated
    # And 0.1.38's sc.phenotype in the catalogue (before it, sc.phenotype was the classic engine, without
    # thresholds); CI's lock can trail the release.
    real = advanced.signature
    monkeypatch.setattr(advanced, "signature", lambda key: (
        (sorted(set(real(key)[0]) | {"thresholds"}), real(key)[1]) if key == "sc.phenotype" else real(key)))

    assert advanced.functions("celltypes", {"engine": "strict"})[0]["key"] == "sc.phenotype"
    assert advanced.functions("celltypes")[0]["key"] == "sc.phenotype"
    # A line for what the builder sets is refused; anything else sc.phenotype takes goes to the run.
    refused = advanced.check("celltypes", "sc.phenotype", 'tissue = "skin"', {"tissue": "skin"})
    assert not refused["ok"] and "set by the Cell types step" in refused["errors"][0]["message"]
    assert advanced.for_step("celltypes", {"sc.phenotype": 'thresholds = "fixed"'}, {}) == {
        "sc.phenotype": {"thresholds": "fixed"}}
    # A line saved before SCIMAP Pro 0.1.38, under the graph engine's old name, still reaches the run.
    assert advanced.for_step("celltypes", {"tl.autoPhenotype": 'thresholds = "fixed"'}, {}) == {
        "sc.phenotype": {"thresholds": "fixed"}}


def test_each_markers_gate_threshold_and_who_set_it(monkeypatch):
    from types import SimpleNamespace

    from plexora import api
    from plexora.plugins.gating.server import model, provenance

    sets = {"a": {"CD3": (0.4, 1.0), "CD45": (0.2, 1.0)}, "b": {"CD3": (0.5, 1.0)}}
    monkeypatch.setattr(api, "project_data", lambda p: SimpleNamespace(name=p, table=SimpleNamespace(markers=["CD3", "CD45", "CD8"])))
    monkeypatch.setattr(model, "active_gates", lambda ds: sets[ds.name])
    # Stored rows exist, so gates._gates_of reads the ranges.
    monkeypatch.setattr(model, "gate_rows", lambda ds: [{"channel": "stored"}])
    monkeypatch.setattr(provenance, "read", lambda p: {"CD3": {"method": "gmm", "status": "approved"}} if p == "a" else {})
    out = gates.marker_status({"context": {"projects": ["a", "b"]}})
    assert out["CD3"] == {"gated": ["a", "b"], "missing": [], "low": 0.4, "by": "automatic", "status": "approved",
                          "auto": ["a"]}
    assert out["CD45"]["gated"] == ["a"] and out["CD45"]["missing"] == ["b"] and out["CD45"]["by"] == "set by hand"
    assert out["CD8"]["gated"] == [] and out["CD8"]["low"] is None


def test_a_new_step_starts_from_the_tissue_gating_was_given(monkeypatch):
    from plexora.plugins.gating.server.autogate import engine

    records = {
        "s1": {"biology": {"source": "inferred", "said": {}, "contexts": ["skin"]}},
        "s2": {"biology": {"source": "user", "said": {"tissue": "tonsil", "disease": "lymphoma"}}},
        "s3": {"biology": {"source": "user", "said": {"tissue": "lung"}}},
    }
    listed = [{"session_id": "s1", "created_at": "2026-11-29T10", "images": ["a"]},
              {"session_id": "s2", "created_at": "2026-11-28T10", "images": ["a"]},
              {"session_id": "s3", "created_at": "2026-11-30T10", "images": ["other"]}]
    store = type("Store", (), {"list": lambda self: listed, "load": lambda self, sid: records[sid]})()
    monkeypatch.setattr(engine, "store", lambda: store)
    # the latest session of this notebook's projects that a person (or the metadata) named; a guess is skipped
    assert gates.sample_context({"context": {"projects": ["a"]}}) == {"tissue": "Tonsil", "disease": "Lymphoma"}
    assert gates.sample_context({"context": {"projects": ["z"]}}) == {}


# -- with SCIMAP Pro ----------------------------------------------------------------------------------------------

sm = pytest.importorskip("scimappro")
needs = pytest.mark.skipif(not hasattr(sm.catalog.dataset, "matchMarkers")
                           or not hasattr(getattr(getattr(sm, "hl", None), "markerGraph", None), "checkWorkflow"),
                           reason="needs SCIMAP Pro with catalog.dataset.matchMarkers and hl.markerGraph.checkWorkflow")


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


def test_scimap_pro_refusing_a_rule_or_file_is_about_the_input_not_the_release():
    from plexora.plugins.scimap.server import routes
    from plexora.plugins.scimap.server.adapter import RunError

    def refuse(exc):
        def fn():
            raise exc
        with pytest.raises(RunError) as caught:
            routes._phenocall(fn)
        return caught.value

    bad = refuse(ValueError("line 2: KI67 is a state marker"))
    assert bad.code == "invalid_input" and bad.title == "SCIMAP Pro cannot read this"
    assert bad.message == "line 2: KI67 is a state marker"
    taken = refuse(FileExistsError("'Tonsil immune' is already saved"))
    assert taken.code == "conflict" and taken.title == "That name is already saved"


@needs
def test_the_marker_search_holds_the_text_and_the_panel_gets_its_classes(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "lab"))
    assert [m[0] for m in phenostep.markers("CD2")][:3] == ["CD2", "CD20", "CD21"]     # names that hold the text
    assert phenostep.markers("panck")[0] == ["pan-cytokeratin", "panck"]               # SCIMAP Pro's own match
    found = phenostep.builder_data({"markers": ["CD3e", "KI67", "DNA1"]}, tissue="Tonsil")
    classes = {name: cls for name, _, cls in found["kbMarkers"]}
    assert classes["CD3"] == "lineage" and classes["Ki-67"] == "state"



# -- a bin: a cell type of negative markers only (owner, 2026-12-15) -------------------------------------------------


def test_a_cell_type_may_be_negative_markers_only_a_state_may_not():
    """`Ly6G−` as its own cell type (a bin to subtype further): the builder's rule check lets it through, `Ly6G-?`
    too (a written rule is the user's, owner 2026-12-15); `or` joins a negative as its own alternative, never a ±;
    a state still needs a positive marker. The real `lex` and `checkRule`, run in node with every marker on the
    panel."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    src = (Path(__file__).resolve().parents[1] / "static" / "scimapBuilder.js").read_text(encoding="utf-8")
    code = src[src.index("function lex("):src.index("function tokensHTML(")]
    script = ("const resolveMarker = () => ({ ok: true });\n" + code +
              "\nconst cases = [['Ly6G-', {}], ['Ly6G-, CD11b-', {}], ['Ly6G-?', {}], ['Ly6G-', { state: true }],"
              " ['CD3+, Ly6G-', {}], ['CD3+ or Ly6G-', {}], ['CD3+ or CD4±', {}]];\n"
              "console.log(JSON.stringify(cases.map(([t, o]) => checkRule(t, o).probs)));")
    out = subprocess.run([node, "-"], input=script, capture_output=True, text=True, timeout=60, check=True)
    probs = json.loads(out.stdout)
    assert probs[0] == [] and probs[1] == [] and probs[2] == [] and probs[4] == [] and probs[5] == []
    assert probs[3] == ["Needs one positive marker"]
    assert probs[6] == ["“or” cannot join a ± marker"]


def test_the_box_being_written_stands_under_the_parent_it_will_get():
    """The tree's dashed box (draftAt) and submit() agree on the parent, in every state of the composer."""
    import json
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("needs node")
    js = (STATIC / "scimapBuilder.js").read_text(encoding="utf-8")
    draft = js[js.index("function draftAt()"):js.index("function draftHTML()")]
    submit = js[js.index("    const at = C.mode ===", js.index("function submit(text)")):]
    submit = submit[:submit.index("    if (v.includes(")]
    probe = """
const T = { uid: "t", name: "T cell" }, CD8 = { uid: "c", name: "CD8 T cell" };
const find = (u) => ({ t: { n: T, p: null }, c: { n: CD8, p: T } })[u] || null, multiSize = () => 0, S = {};
let C = {};
""" + draft + "function goes() {\n" + submit + """  return parent || "root"; }
const at = (c) => { C = { draft: "", at: false, target: null, ...c }; const d = draftAt(); return [d && d.p, goes()]; };
console.log(JSON.stringify([
  at({ mode: "add", target: "c" }), at({ mode: "add", draft: "B" }), at({ mode: "add", at: true }),
  at({ mode: "next", target: "c", draft: "B" }), at({ mode: "next", target: "t", draft: "B" }),
  at({ mode: "add" })[0], at({ mode: "next", target: "c" })[0], at({ mode: "edit", target: "c", draft: "x" })[0]]));
"""
    out = subprocess.run(["node", "-e", probe], capture_output=True, text=True, timeout=60, check=True)
    got = json.loads(out.stdout)
    assert got[:5] == [["c", "c"], ["root", "root"], ["root", "root"], ["t", "t"], ["root", "root"]]
    assert got[5:] == [None, None, None]                 # nothing being added: no box


def test_templates_are_in_the_composer_and_the_side_panel_is_settings():
    """2026-12-28 (owner): the library was hidden in a side panel and its name said little. A tree is kept with Save as
    template and brought back with Use a template, beside the box and where a Custom tree starts. The Markers tab
    (Match markers has it) and the Text tab (Download has it) went, so the panel is the settings alone."""
    js = (Path(__file__).resolve().parents[1] / "static" / "scimapBuilder.js").read_text(encoding="utf-8")
    assert "<span>Use a template</span>" in js and "<span>Save as template</span>" in js
    assert 'id="ctb-chTpl" hidden>Use a template' in js
    assert "sideTab" not in js and "sTabs" not in js and "gateWords" not in js
    assert "Library" not in js and "aved rules" not in js
    # Of the whole tree, so not beside one cell type being edited; a name in use is replaced only when it says so.
    assert '$("cTpl").hidden = !$("cX").hidden' in js
    assert 'taken() ? "Replace" : "Save"' in js
