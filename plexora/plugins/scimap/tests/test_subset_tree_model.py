"""The subset tree's bookkeeping, with no SCIMAP Pro run: the stored form of a
filter, the chain a node reads from its base, the words, a tree checked
against the notebook's, a build judged against the tree now, and the page's
filter model (scimapSubsetFilter.js) saying what the server says."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import subsets

STATIC = Path(__file__).resolve().parents[1] / "static"


def doc(nodes=None, cells=None, data=None):
    return {"id": "nb_x", "working": {"path": "/tmp/w.h5ad"}, "cells": cells or [],
            "data": data or [], "subsets": {"v": 1, "nodes": nodes or []}}


EXPRS = [
    {"phenotype": ["CD8 T", "CD4 T"]},
    {"all": [{"obs": "phenotype", "in": ["Tumor"]}, {"marker": "PD1", "min": 2.5}]},
    {"any": [{"obs": "ROI", "in": ["A"]}, {"not": {"obs": "area", "min": 40, "max": 90}}]},
    {"not": {"marker": "CD3", "layer": "gated", "min": 0.5}},
    {"marker": "CD8", "layer": "gated", "min": 0.5},
    {"obs": "note", "contains": "edge"},
    {"all": [{"obs": "note", "missing": False}, {"polygon": [[0, 0], [1, 0], [0, 1]], "image": "B"}]},
    {"marker": "KI67", "layer": "log", "max": 1.5},
]


def test_the_columns_form_is_kept_where_it_can_be():
    assert subsets.flat({"all": [{"obs": "ROI", "in": ["T"]}, {"obs": "area", "min": 3}]}) == \
        {"ROI": ["T"], "area": {"min": 3}}
    # Two conditions on one column, a marker, a reserved name: an expression.
    assert subsets.is_expression(subsets.flat({"all": [{"obs": "a", "in": ["x"]}, {"obs": "a", "not": ["y"]}]}))
    assert subsets.is_expression(subsets.flat({"marker": "CD3", "min": 1}))
    assert subsets.is_expression(subsets.flat({"obs": "not", "in": ["x"]}))
    assert subsets.flat(None) is None


def test_a_node_reads_from_its_nearest_built_ancestor(monkeypatch):
    nodes = [{"id": "t", "parent": None, "name": "Tumor", "expr": {"ROI": ["T"]}, "cell": "c1"},
             {"id": "k", "parent": "t", "name": "Kept", "expr": {"marker": "PD1", "min": 2}},
             {"id": "h", "parent": "k", "name": "High", "expr": {"leiden": ["3"]}}]
    data = [{"id": "d_c1", "name": "Tumor", "kind": "subset", "path": "/tmp/t.h5ad", "source": "main", "cell_id": "c1"}]
    d = doc(nodes, cells=[{"id": "c1", "tool": "subset", "params": {"node": "t"}}], data=data)
    assert subsets.base_of(d, nodes, "h") == ("d_c1", "t")
    assert subsets.effective(d, nodes, "h") == {"all": [{"marker": "PD1", "min": 2}, {"obs": "leiden", "in": ["3"]}]}
    assert subsets.base_of(d, nodes, "t") == ("main", None)
    assert subsets.effective(d, nodes, "t") == {"ROI": ["T"]}
    assert subsets.chain_of(nodes, "h")[0] == {"obs": "ROI", "in": ["T"]}


@pytest.mark.parametrize("expr, said", [
    (EXPRS[0], "phenotype is CD8 T or CD4 T"),
    (EXPRS[1], "phenotype is Tumor, PD1 ≥ 2.5"),
    (EXPRS[2], "ROI is A or not area 40 to 90"),
    (EXPRS[3], "CD3−"),
    (EXPRS[4], "CD8+"),
    (EXPRS[5], "note contains “edge”"),
    (EXPRS[7], "KI67 (log) ≤ 1.5"),
    (None, "Every cell"),
])
def test_a_filter_is_said_in_a_few_words(expr, said):
    assert subsets.words(expr) == said


def test_the_page_cannot_make_a_cycle_or_drop_a_built_subset_in_use():
    nodes = [{"id": "a", "parent": None, "name": "A", "expr": None, "cell": "c1"}]
    d = doc(nodes, cells=[{"id": "c1", "tool": "subset", "params": {"node": "a"}},
                          {"id": "u", "tool": "umap", "data_id": "d_c1", "params": {}}],
            data=[{"id": "d_c1", "name": "A", "kind": "subset", "path": "/tmp/a.h5ad", "cell_id": "c1"}])
    with pytest.raises(ValueError, match="its own ancestor"):
        subsets.normalise(d, [{"id": "a", "parent": "b", "name": "A"}, {"id": "b", "parent": "a", "name": "B"}])
    with pytest.raises(ValueError, match="1 step work on A"):
        subsets.normalise(d, [])
    assert subsets.normalise(d, [], strict=False) == []
    # The page cannot link a step: the notebook's link stands.
    kept = subsets.normalise(d, [{"id": "a", "parent": None, "name": " A  b ", "cell": "zz"}])
    assert kept[0]["cell"] == "c1" and kept[0]["name"] == "A b"
    with pytest.raises(ValueError, match="three points"):
        subsets.normalise(d, [{"id": "a", "name": "A", "expr": {"polygon": [[0, 0], [1, 1]]}}])


def test_a_build_is_out_of_date_while_a_filter_on_its_chain_differs():
    nodes = [{"id": "t", "parent": None, "name": "Tumor", "expr": {"ROI": ["T"]}},
             {"id": "k", "parent": "t", "name": "Kept", "expr": {"marker": "PD1", "min": 2}, "cell": "c2"}]
    cell = {"id": "c2", "tool": "subset", "params": {"node": "k"}}
    shown = {"effective": {"data": {"chain": subsets.chain_of(nodes, "k")}}}
    assert subsets.changed(doc(nodes, cells=[cell]), cell, shown) is None
    edited = [dict(nodes[0], expr={"ROI": ["S"]}), nodes[1]]
    assert "The filter of Tumor, above Kept" in subsets.changed(doc(edited, cells=[cell]), cell, shown)["reason"]
    moved = [nodes[0], dict(nodes[1], parent=None)]
    assert "moved" in subsets.changed(doc(moved, cells=[cell]), cell, shown)["reason"]
    # Built before the tree: judged on its own filter only.
    legacy = {"params": {"where": {"marker": "PD1", "min": 2}}, "effective": {"data": {}}}
    assert subsets.changed(doc(edited, cells=[cell]), cell, legacy) is None


def test_subset_steps_from_before_the_tree_become_nodes():
    cells = [{"id": "c1", "tool": "subset", "params": {"where": {"ROI": ["T"]}, "name": "Tumor"}},
             {"id": "c2", "tool": "subset", "data_id": "d_c1", "params": {"where": {"area": {"min": 3}}, "name": "Big"}}]
    tree = subsets.ensure({"cells": cells, "data": [], "working": {}})
    by = {n["cell"]: n for n in tree["nodes"]}
    assert by["c1"]["parent"] is None and by["c2"]["parent"] == by["c1"]["id"]
    assert by["c2"]["expr"] == {"area": {"min": 3}}


def test_the_export_line_reads_as_python():
    from plexora.plugins.scimap.server import subsetstep

    line = subsetstep.script_line({"kwargs": {"where": {"obs": "note", "missing": False}, "label": "x"}}, "adata", "sub")
    assert line == 'sub = sm.tl.subset(adata, where={"obs": "note", "missing": False}, label=\'x\')'
    compile(line, "<export>", "exec")


# -- the page's filter model --------------------------------------------------------


NODE = shutil.which("node")


def _node(script):
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="needs node")
def test_the_page_says_a_filter_as_the_server_does_and_round_trips_it():
    script = f"""
        global.window = {{ ScimapDom: {{}} }};
        eval(require("fs").readFileSync({json.dumps(str(STATIC / "scimapSubsetFilter.js"))}, "utf8"));
        const F = window.ScimapSubsetFilter;
        const exprs = {json.dumps(EXPRS)};
        console.log(JSON.stringify(exprs.map((e) => [F.words(e), F.toExpr(F.fromExpr(e))])));
    """
    for expr, (said, back) in zip(EXPRS, _node(script)):
        assert said == subsets.words(expr), expr
        assert subsets.as_expression(back) == subsets.as_expression(expr), expr


@pytest.mark.skipif(NODE is None, reason="needs node")
def test_an_unfinished_row_is_not_sent():
    script = f"""
        global.window = {{ ScimapDom: {{}} }};
        eval(require("fs").readFileSync({json.dumps(str(STATIC / "scimapSubsetFilter.js"))}, "utf8"));
        const F = window.ScimapSubsetFilter;
        const g = (leaf) => ({{ kind: "group", op: "all", neg: false, items: [{{ kind: "row", neg: false, leaf }}] }});
        console.log(JSON.stringify([
            F.toExpr(g({{ obs: "phenotype" }})), F.toExpr(g({{ obs: "phenotype", in: [] }})),
            F.toExpr(g({{ marker: "CD3", min: null, max: null }})), F.toExpr(g({{ marker: "CD3", min: 2, max: null }})),
            F.toExpr(g({{ polygon: [] }})),
        ]));
    """
    assert _node(script) == [None, None, None, {"marker": "CD3", "min": 2}, None]


def test_the_sheet_is_loaded_and_its_css_scoped():
    from plexora.plugins.scimap import PLUGIN

    scripts = list(PLUGIN.scripts)
    for name in ("scimapSubsetFilter.js", "scimapSubsetMap.js", "scimapSubsetBrowser.js", "scimapSubsetSheet.js"):
        assert name in scripts and scripts.index(name) > scripts.index("scimapSheet.js")
    assert "scimapSubsets.css" in PLUGIN.styles
    css = (STATIC / "scimapSubsets.css").read_text(encoding="utf-8")
    import re

    for selector in re.findall(r"(?m)^([^@/{}\s][^{}]*)\{", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        for part in selector.split(","):
            part = part.strip()
            if part and not part.startswith(("from", "to", "@")):
                assert part.startswith((".sm-workspace .sb-", ".sm-workspace .sbb", ".sb-")), part


def test_the_markers_a_subset_keeps_narrow_down_the_tree():
    nodes = [{"id": "a", "parent": None, "name": "A", "expr": None, "markers": ["CD3", "CD4", "CD8", "CD45"]},
             {"id": "b", "parent": "a", "name": "B", "expr": None},
             {"id": "c", "parent": "b", "name": "C", "expr": None, "markers": ["CD8", "CD45", "PD1"]}]
    assert subsets.markers_of(nodes, "a") == ["CD3", "CD4", "CD8", "CD45"]
    assert subsets.markers_of(nodes, "b") == ["CD3", "CD4", "CD8", "CD45"]
    assert subsets.markers_of(nodes, "c") == ["CD8", "CD45"]
    assert subsets.markers_of([{"id": "x", "parent": None, "name": "X"}], "x") is None
    kept = subsets.normalise(doc(), [{"id": "a", "name": "A", "markers": ["CD3", "CD3", "CD8"]}])
    assert kept[0]["markers"] == ["CD3", "CD8"]
    with pytest.raises(ValueError, match="at least one marker"):
        subsets.normalise(doc(), [{"id": "a", "name": "A", "markers": []}])


def test_a_build_is_out_of_date_when_its_markers_change():
    nodes = [{"id": "k", "parent": None, "name": "Kept", "expr": {"ROI": ["T"]}, "cell": "c1", "markers": ["CD3", "CD8"]}]
    cell = {"id": "c1", "tool": "subset", "params": {"node": "k"}}
    shown = {"effective": {"data": {"chain": subsets.chain_of(nodes, "k"), "markers": ["CD3", "CD8"]}}}
    assert subsets.changed(doc(nodes, cells=[cell]), cell, shown) is None
    fewer = [dict(nodes[0], markers=["CD8"])]
    assert "markers Kept keeps" in subsets.changed(doc(fewer, cells=[cell]), cell, shown)["reason"]


def test_the_build_passes_the_markers_to_tl_subset(monkeypatch, tmp_path):
    from plexora.plugins.scimap.server import install, store, subsetstep

    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(store, "cache_dir", lambda notebook_id: tmp_path)
    monkeypatch.setattr(install, "supports", lambda feature: True)
    nodes = [{"id": "k", "parent": None, "name": "Kept", "expr": {"ROI": ["T"]}, "markers": ["CD8", "CD3", "GONE"]}]
    work = {"exists": True, "path": "/tmp/w.h5ad", "n_cells": 10, "markers": ["CD3", "CD8", "CD20"], "data_id": "main",
            "columns": [{"name": "ROI", "kind": "category", "n": 2}]}
    plan = subsetstep.plan(doc(nodes), work, {"node": "k"}, "c9")
    assert plan["kwargs"]["markers"] == ["CD8", "CD3"]
    assert plan["data"]["markers"] == ["CD8", "CD3", "GONE"]
