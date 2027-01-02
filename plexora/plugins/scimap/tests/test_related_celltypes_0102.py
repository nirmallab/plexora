"""Cell types from gates has the tree Clustering has (owner, 2027-01-02): the cell types ordered by their mean
expression, grouped and merged by naming, with the "(likely)" ones and the kinds of one type merged in a click."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.server import edits, figures, related, views
from plexora.plugins.scimap.tests.test_related_clusters import _PAGE, _work, clustered  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / "static"
TYPES = ["CD8 T cell", "CD8 T cell (likely)", "CD4 T cell", "Treg (likely)", "Macrophage", "Tumor", "Unknown"]


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_what_the_types_are_kinds_of_comes_from_the_table_then_the_tree():
    got = related.families(TYPES)
    assert got["likely"] == {"CD8 T cell (likely)": "CD8 T cell", "Treg (likely)": "Treg"}
    by = {p["name"]: p["members"] for p in got["parents"]}
    assert by["CD4 T cell"] == ["CD4 T cell", "Treg (likely)"]
    assert by["T cell"] == TYPES[:4] and by["Immune"] == TYPES[:5]
    assert not any("Tumor" in m or "Unknown" in m for m in by.values())
    # A type and its likely calls are Merge likely's alone; what every type is joins nothing apart.
    assert related.families(["B cell", "B cell (likely)", "Treg"])["parents"] == []
    # The run's own table says it first, in its own words; its suffix may be another, or none.
    table = {"types": [{"name": "Lymphoid", "children": [{"name": "Zeta"}, {"name": "B cell"}]}, {"name": "Tumor"}]}
    own = related.families(["Zeta", "B cell?", "Tumor", "Other"], {"workflow": table, "likely": "?", "unknown": "Other"})
    assert own == {"likely": {"B cell?": "B cell"}, "parents": [{"name": "Lymphoid", "members": ["Zeta", "B cell?"]}],
                   "untyped": ["Other"]}
    assert related.families(["A (likely)"], {"likely": None})["likely"] == {}
    assert got["untyped"] == ["Unknown"]


def test_the_tree_is_offered_on_cell_types_and_says_so(clustered):  # noqa: F811
    path, markers = clustered[0], clustered[1]
    work = _work(path, markers)
    import anndata as ad

    column = "km"
    eff = {"label": column, "inputs": {}, "kwargs": {"label": column}}
    c = views.context("celltypes", eff, work)
    view = views.find("celltypes", "related", c)
    assert view.name == "Related cell types" and views.find("cluster", "related", views.context("cluster", eff, work)).name == "Related clusters"
    body = figures.draw("celltypes", eff, str(path), work, "related", {})["related"]
    assert body["words"]["group"] == "cell type" and body["words"]["step"] == "Name the cell types"
    assert body["tree"]["linkage"] and body["likely"] == {} and body["parents"] == []
    assert set(body["clusters"]) == set(ad.read_h5ad(path).obs[column].astype(str))


_QUICK = _PAGE[:_PAGE.index("const sug =")] + r"""
Object.assign(payload, { column: "phenotype", clusters: ["CD8 T cell", "CD8 T cell (likely)", "Treg (likely)", "Tumor"],
  words: { group: "cell type", groups: "cell types", step: "Name the cell types" },
  likely: { "CD8 T cell (likely)": "CD8 T cell", "Treg (likely)": "Treg" },
  parents: [{ name: "T cell", members: ["CD8 T cell", "CD8 T cell (likely)", "Treg (likely)"] }] });
const calls = [], nb = { cells: [] }, kept = {};
const ctx = { notebook: () => nb, run: async (id) => { calls.push("run " + id); },
  setParams: (id, params) => { calls.push(JSON.parse(JSON.stringify(params.names))); },
  op: async (op) => { calls.push(op.params); nb.cells.push({ id: "n1", tool: "name_groups", params: op.params }); return { created: ["n1"] }; } };
const node = window.ScimapRelated.render({ payload, opts: { cut: 40 }, cell: { id: "c1" }, ctx, keep: (p) => Object.assign(kept, p) });
const press = async (words) => { const b = find(node, (n) => /^button/.test(n.tag || "") && text(n) === words); if (!b) return false; await b.attrs.onclick({ currentTarget: b }); return true; };
const quick = () => text(find(node, (n) => n.tag === "div.sm-related-quick") || { kids: [] });
const names = () => JSON.parse(JSON.stringify(nb.cells[0].params.names));
(async () => {
  const out = { first: quick(), head: text(node).includes("suggestion"), cards: text(find(node, (n) => /^div\.sm-related-gcards/.test(n.tag || ""))) };
  const input = find(node, (n) => /sm-related-name-input/.test(n.tag || ""));
  out.named = input.attrs.value;
  await press("Merge likely (2)");
  out.likely = names(); out.second = quick();
  await press("T cell (3)");
  out.parent = names(); out.third = quick();
  await press("Undo");
  out.undone = names(); out.fourth = quick();
  out.added = calls[0].source;
  process.stdout.write(JSON.stringify(out));
})();
"""


def test_likely_types_and_the_kinds_of_one_type_merge_in_a_click_and_come_back():
    got = _node(_QUICK, str(STATIC / "scimapFormat.js"), str(STATIC / "scimapRelated.js"))
    assert got["first"] == "Merge likely (2)Merge intoT cell (3)" and not got["head"]
    assert got["named"] == "CD8 T cell" and "suggest" not in got["cards"].lower()
    assert got["added"] == "phenotype"
    assert got["likely"] == {"CD8 T cell": "CD8 T cell", "CD8 T cell (likely)": "CD8 T cell", "Treg (likely)": "Treg"}
    assert got["second"] == "Merge intoT cell (3)"
    assert set(got["parent"].values()) == {"T cell"} and len(got["parent"]) == 3
    assert got["third"] == ""
    assert got["undone"] == {} and got["fourth"] == got["first"]


_HELD = r"""
global.window = { ScimapDom: { h() { return {}; }, icon() {} } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const M = window.ScimapRelated.model, ids = ["Epithelial", "Unknown", "T cell"];
const root = M.tree([[0, 1, 0.2, 2], [2, 3, 1.0, 3]], 3);
const at = (s) => M.proposal(ids, root, Object.assign({ cut: 100, held: ["Unknown"] }, s)).groups;
process.stdout.write(JSON.stringify([at({}), at({ joined: { Unknown: "T cell" } }), M.changes({ held: ["Unknown"] }, null)]));
"""


def test_cells_with_no_type_join_a_group_only_by_hand():
    """The tree put Unknown beside Epithelial, so Merge would have called 2,000 untyped cells epithelial."""
    got = _node(_HELD, str(STATIC / "scimapRelated.js"))
    assert [[sorted(g) for g in groups] for groups in got[:2]] == [[["Epithelial", "T cell"]], [["Epithelial", "T cell", "Unknown"]]]
    assert got[2] == []


def test_the_step_shows_its_merged_types():
    assert "celltypes" in edits.EDITABLE and edits.STEP_WORDS["celltypes"] == "Name the cell types"
    run = {"effective": {"kwargs": {"rename": {"T cell": ["T cell", "Treg"], "B cell": ["B cell (likely)"], "X": ["Y"]}}}}
    assert [m["name"] for m in edits.merges(run)] == ["T cell", "B cell"]
