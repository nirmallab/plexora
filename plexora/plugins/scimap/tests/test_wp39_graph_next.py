"""WP39: Custom mode's "Suggested next" row comes from the graph (plan 4.3).

The server sends each finished step's `graph.recommend` `next` edges (and, on
counts data, SCIMAP Pro's recipe order) as `view.next_by_cell`; the page shows
them with each edge's `why` as the button's title. The client's hand-written
`NEXT` map is gone. Each test names what it covers (PLAN-4.3 / WP39).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import graph, install, modes, notebooks, tools

STATIC = Path(__file__).resolve().parents[1] / "static"
STATUS = {"installed": True, "compatible": True}
BASE = {"exists": True, "markers": ["CD3", "CD8"], "images": ["a"], "layers": ["raw", "X"], "obsm": [],
        "columns": [{"name": "condition", "n": 2}, {"name": "leiden_r1", "n": 4}], "uns": []}
COUNTS = {**BASE, "data_mode": "st-cell", "layers": ["raw", "X", "log"], "obsm": ["X_pca"]}

#: A recipe shaped as `catalog.datafacts.recipe` returns it for cell-resolved spatial transcriptomics (as test_modes.ST_CELL).
RECIPE = {"facts": {"mode": "st-cell"}, "states": {}, "recipe": {"plans": {"baseline": [
    {"id": "normalize", "function": "pp.normalizeTotal"},
    {"id": "log", "function": "pp.transform"},
    {"id": "pca", "function": "pp.pca"},
    {"id": "neighbors", "function": "pp.neighbors"},
    {"id": "cluster", "function": "tl.cluster"},
    {"id": "rank-markers", "function": "sc.rankFeatures"}],
    "space": [{"id": "svg", "function": "sp.spatiallyVariableFeatures"}]}}}


def _world(monkeypatch, *, gates_set=True, roles=None):
    from plexora.plugins.scimap.server import gates, validate

    monkeypatch.setattr(install, "has_function", lambda key: True)
    monkeypatch.setattr(install, "supports", lambda feature: True)
    monkeypatch.setattr(install, "why_not", lambda feature: "")
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: "")
    monkeypatch.setattr(gates, "any_set", lambda document: gates_set)
    monkeypatch.setattr(tools, "too_few_samples", lambda document, columns: "")
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles or {}))


def _on(off=()):
    """The sidebar's availability: every tool on but `off`."""
    return {tid: {"enabled": tid not in off, "reason": "", "link": None} for tid in tools.TOOLS}


def _doc(*steps):
    return {"cells": [{"id": f"c{i}", "tool": tool, "run": {"status": status}, "created_at": i}
                      for i, (tool, status) in enumerate(steps, 1)], "context": {}}


def test_wp39_plan_4_3_after_clustering_the_row_offers_the_graphs_next_tools_with_their_whys(monkeypatch):
    _world(monkeypatch, roles={"leiden_r1": "clusters"})
    document = _doc(("prepare", "done"), ("cluster", "done"), ("markers", "running"))
    rows = notebooks._next_by_cell(document, BASE, STATUS, _on(), {})
    expected = [{"tool": e["tool"], "why": e["why"], "ask": e.get("ask") or graph.tool(e["tool"])["ask"]}
                for e in graph.tool("cluster")["next"]]
    assert rows["c2"] == expected and [r["tool"] for r in expected] == ["markers", "umap"]
    assert all(r["why"] for r in rows["c2"])
    # A step that has not finished gets no row.
    assert "c3" not in rows
    # Prepare on imaging: Check quality, then Clustering (the `rna: false` edge), not Normalize.
    assert [r["tool"] for r in rows["c1"]][:2] == ["quality", "cluster"]
    assert "normalize" not in [r["tool"] for r in rows["c1"]]


def test_wp39_plan_4_3_a_tool_whose_when_fails_or_is_unavailable_is_not_offered(monkeypatch):
    _world(monkeypatch, gates_set=False, roles={"leiden_r1": "clusters", "condition": "samples"})
    document = _doc(("quality", "done"), ("composition", "done"))
    rows = notebooks._next_by_cell(document, BASE, STATUS, _on(), {})
    # Compare's edge holds only with 2 images or more; this data has one.
    assert "compare" not in [r["tool"] for r in rows["c2"]]
    assert [r["tool"] for r in rows["c2"]] == ["distance"]
    # Cell types needs gates (graph blocked): not offered after Check quality.
    assert "celltypes" not in [r["tool"] for r in rows["c1"]]
    # A tool the sidebar has off (hidden for this data, not installed) is not offered either.
    rows = notebooks._next_by_cell(document, BASE, STATUS, _on(off={"distance"}), {})
    assert "c2" not in rows
    # With two images Compare's `when` holds.
    rows = notebooks._next_by_cell(document, {**BASE, "images": ["a", "b"]}, STATUS, _on(), {})
    assert [r["tool"] for r in rows["c2"]] == ["compare", "distance"]
    # SCIMAP Pro not installed: no row at all.
    assert notebooks._next_by_cell(document, BASE, {"installed": False}, _on(), {}) == {}


def test_wp39_plan_4_3_counts_data_keeps_scimap_pros_recipe_order(monkeypatch):
    _world(monkeypatch, roles={"leiden_r1": "clusters"})
    document = _doc(("prepare", "done"), ("normalize", "done"))
    rows = notebooks._next_by_cell(document, COUNTS, STATUS, _on(), RECIPE)
    after = [r["tool"] for r in rows["c2"]]
    # The graph's own edge first, then the recipe's steps after Normalize, in its order, at most RECIPE_NEXT.
    assert after[0] == "pca" and rows["c2"][0]["why"] == graph.tool("normalize")["next"][0]["why"]
    order = list(dict.fromkeys(modes.FUNCTIONS[s["function"]] for p in RECIPE["recipe"]["plans"].values()
                               for s in p if s["function"] in modes.FUNCTIONS))
    later = [t for t in order[order.index("normalize") + 1:] if t != "pca"]
    assert after[1:] == later[:notebooks.RECIPE_NEXT] and after[1] == "cluster"
    assert {r["why"] for r in rows["c2"][1:]} == {"The standard workflow for this data."}
    # Prepare on counts: its edges (Normalize, the `rna: true` one; not Clustering, the imaging one), then the
    # recipe's steps not yet done in its order. The page drops Normalize, already added after Prepare.
    assert [r["tool"] for r in rows["c1"]] == ["quality", "normalize", "pca", "cluster", "markers"]
    # Imaging data reads no recipe, even when one is passed.
    imaging = notebooks._next_by_cell(_doc(("cluster", "done")), BASE, STATUS, _on(), RECIPE)
    assert [r["tool"] for r in imaging["c1"]] == ["markers", "umap"]


def test_wp39_plan_4_3_one_graph_evaluation_per_view_not_per_step(monkeypatch):
    _world(monkeypatch, roles={"leiden_r1": "clusters"})
    calls = []
    real = graph.evaluate
    monkeypatch.setattr(graph, "evaluate", lambda ctx, tool_ids=None: calls.append(1) or real(ctx, tool_ids))
    document = _doc(("prepare", "done"), ("quality", "done"), ("cluster", "done"), ("umap", "done"))
    rows = notebooks._next_by_cell(document, BASE, STATUS, _on(), {})
    assert len(rows) == 4 and len(calls) == 1


def test_wp39_plan_4_3_the_old_maps_good_advice_is_in_the_graph():
    """Parity with the removed client map: the edges WP39 added (WP39.md lists every difference)."""
    added = {"prepare": {"cluster", "celltypes"}, "quality": {"celltypes"},
             "celltypes": {"distance", "neighborhoods"}, "markers": {"expression"},
             "name_groups": {"neighborhoods"}, "umap": {"markers"}, "composition": {"distance"},
             "neighborhoods": {"compare"}}
    for tool_id, wanted in added.items():
        edges = {e["tool"]: e for e in graph.tool(tool_id)["next"]}
        assert wanted <= set(edges), tool_id
        assert all(edges[t]["why"] for t in wanted)
    assert graph.validate() == []
    # Clustering straight after Prepare is imaging advice only.
    assert next(e for e in graph.tool("prepare")["next"] if e["tool"] == "cluster")["when"] == {"rna": False}


def test_wp39_plan_4_3_no_next_map_remains_in_the_page():
    for path in STATIC.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\bconst NEXT\b|\bNEXT\[", text), path.name
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert "view.next_by_cell" in cells and "ctx.view.next ||" not in cells
    assert not hasattr(modes, "next_steps")


HARNESS = """
const fs = require("fs");
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k != null) });
global.window = { ScimapDom: { h, icon() {}, button() {}, iconButton() {}, n: String, pct() {}, seconds() {}, clock() {},
    tildePath() {} } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const C = window.ScimapCells;
const tools = { markers: { name: "Top markers" }, umap: { name: "UMAP" }, composition: { name: "Composition" } };
const view = { availability: { markers: { enabled: true }, umap: { enabled: true }, composition: { enabled: false } },
    next_by_cell: { c2: [{ tool: "markers", why: "Read what sets each group apart before naming it." },
                         { tool: "umap", why: "See the groups on a two-dimensional map." },
                         { tool: "composition", why: "off in the sidebar" }] } };
const cell = { id: "c2", tool: "cluster", created_at: 2 };
const ctx = (extra) => Object.assign({ view, tools, nb: { cells: [cell] } }, extra || {});
const ids = (c) => C.nextSteps(cell, c).map((s) => s.tool);
const row = C.nextPart(cell, ctx());
const buttons = row.kids.filter((k) => k.attrs && k.attrs["data-guide"]);
// Narrow cells fold the row into "Next ▾": its menu items carry the same whys.
let menu = [];
const folded = C.nextPart(cell, ctx({ menu: (anchor, items) => { menu = items; } }));
folded.kids[folded.kids.length - 1].attrs.onclick({ currentTarget: null });
process.stdout.write(JSON.stringify({
    menu: menu.map((m) => [m.label, m.title]),
    custom: ids(ctx()),
    guided: ids(ctx({ guidedActive: () => true })),
    guidedRow: C.nextPart(cell, ctx({ guidedActive: () => true })),
    locked: ids(ctx({ locked: (id) => id === "umap" })),
    added: ids(ctx({ nb: { cells: [cell, { id: "c3", tool: "markers", created_at: 3 }] } })),
    other: ids(ctx({ view: { availability: view.availability, next_by_cell: {} } })),
    titles: buttons.map((b) => [b.attrs["data-guide"], b.attrs.title]),
}));
"""


def test_wp39_plan_4_3_the_page_shows_the_servers_list_with_its_whys_and_guided_mode_shows_no_row():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", HARNESS, str(STATIC / "scimapCells.js")], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    out = json.loads(done.stdout)
    assert out["custom"] == ["markers", "umap"], "the sidebar's off tools are filtered"
    assert out["guided"] == [] and out["guidedRow"] is None
    assert out["locked"] == ["markers"]
    assert out["added"] == ["umap"], "a tool already added after this step is not suggested again"
    assert out["other"] == [], "no server list, no row: there is no client fallback"
    assert out["titles"] == [["next:markers", "Read what sets each group apart before naming it."],
                             ["next:umap", "See the groups on a two-dimensional map."]]
    assert out["menu"] == [["Top markers", "Read what sets each group apart before naming it."],
                           ["UMAP", "See the groups on a two-dimensional map."]]
    workspace = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    assert "title: item.title || null" in workspace, "the menu shows an item's title"


def test_every_suggested_step_reads_as_something_a_person_would_ask():
    """The message box's grey suggestion: words for every tool an edge leads to, but Subset, Prepare and gating."""
    unsaid = set()
    for record in graph.load()["tools"].values():
        for edge in record["next"]:
            words = edge.get("ask") or graph.tool(edge["tool"]).get("ask")
            if not words:
                unsaid.add(edge["tool"])
            else:
                assert len(words.split()) <= 11 and not words.endswith("."), words
    assert unsaid <= {"subset"}
