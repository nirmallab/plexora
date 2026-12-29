"""What filming the Subsets tab found (2026-12-27), fixed.

- A parent edited after it was built kept its old cells in the counts below it: "T cells" without its Tregs said
  19,856 while the subset under it stayed at 25% of the 26,215 it had before.
- A subset could not be deleted once it had been used: Gate on the data, which goes where the data in use goes, and
  the Subset step of a subset below it each counted as "1 step works on it".
- Deleting the data in use left the notebook on data that was gone.
- "Add a subset" with nothing chosen went under All cells, whose cells have no cell types when those were made on
  Passed quality; the panel did not say why cell types were missing.
- All cells listed its subsets with a dash for their counts.
- A filter of four values read "CD8 T cell, CD4 T cell, Treg or 1 more".
- Over an image, the subset's cells were a blue nobody could see on a blue nuclear stain.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.server import subsets
from plexora.plugins.scimap.tests.test_regions_flow import _ok, _run, _wait, client  # noqa: F401,E402
from plexora.plugins.scimap.tests.test_subset_tree_flow import _evaluate, _patch

sm = pytest.importorskip("scimappro")
STATIC = Path(__file__).resolve().parents[1] / "static"

HI = {"id": "hi", "parent": None, "name": "CD3 high", "expr": {"marker": "CD3", "min": 4.0}}
CD8 = {"id": "cd8", "parent": "hi", "name": "CD8 too", "expr": {"marker": "CD8", "min": 4.0}}


def _built(client, *nodes):  # noqa: F811
    """A notebook with `nodes` as its tree, each one built in turn."""
    made = _ok(client.post("/plugins/scimap/api/notebooks", json={"kind": "project", "ref": "tonsil"}))
    nb = made["notebook_id"]
    _run(client, nb, made["view"]["notebook"]["cells"][0]["id"])
    _patch(client, nb, [{"op": "set_subsets", "nodes": list(nodes)}])
    for node in nodes:
        used = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/use", json={"node": node["id"]}))
        view, step = _wait(client, nb, used["cell"])
        assert step["state"] == "done", (step.get("run") or {}).get("error")
    return nb, view


def test_a_subset_is_counted_on_the_cells_its_edited_parent_keeps_now(client):  # noqa: F811
    nb, view = _built(client, HI, CD8)
    path = view["working"]["path"]
    before, _ = _evaluate(client, nb, [HI, CD8], selected="cd8")
    assert before["nodes"]["cd8"]["base"] != "main"          # counted on the parent's own file
    edited = {**HI, "expr": {"marker": "CD3", "min": 5.0}}
    after, arrays = _evaluate(client, nb, [edited, CD8], selected="cd8")
    expected = sm.tl.subset(path, where={"all": [edited["expr"], CD8["expr"]]}, countOnly=True, streamData=False,
                            verbose=False, progress=False)
    assert after["nodes"]["cd8"]["kept"] == expected < before["nodes"]["cd8"]["kept"]
    assert after["nodes"]["cd8"]["ofParent"] == after["nodes"]["hi"]["kept"]
    assert len(arrays) == 1                                  # and its cells, for the map
    # Put back: the file is what the tree says again.
    again, _ = _evaluate(client, nb, [HI, CD8])
    assert again["nodes"]["cd8"] == before["nodes"]["cd8"]


def test_what_only_the_edited_parents_file_holds_is_said_to_need_it_again(client):  # noqa: F811
    nb, _ = _built(client, HI)
    own = {"id": "row", "parent": "hi", "name": "First rows", "expr": {"obs": "source_row", "max": 100}}
    good, _ = _evaluate(client, nb, [HI, own])
    assert good["nodes"]["row"]["error"] is None and good["nodes"]["row"]["kept"] > 0
    edited = {**HI, "expr": {"marker": "CD3", "min": 5.0}}
    said, _ = _evaluate(client, nb, [edited, own])
    assert said["nodes"]["row"]["error"] == "Make CD3 high again to count this."


def test_a_used_subset_goes_with_the_ones_below_it_and_the_notebook_moves_up(client):  # noqa: F811
    nb, view = _built(client, HI, CD8)
    if not any(c["tool"] == "gate" for c in view["notebook"]["cells"]):
        view = _patch(client, nb, [{"op": "add_cell", "tool": "gate", "params": {}}])["view"]
    gate = next(c for c in view["notebook"]["cells"] if c["tool"] == "gate")
    built = {n["id"]: n for n in view["subsets"]["nodes"]}
    assert gate["data_id"] == built["cd8"]["data_id"] == view["notebook"]["data_current"]
    assert {k: n["users"] for k, n in built.items()} == {"hi": 0, "cd8": 0}

    # The one in use goes: the data in use and Gate on the data are the subset above it.
    view = _patch(client, nb, [{"op": "set_subsets", "nodes": [HI]}])["view"]
    assert view["notebook"]["data_current"] == built["hi"]["data_id"]
    assert next(c for c in view["notebook"]["cells"] if c["tool"] == "gate")["data_id"] == built["hi"]["data_id"]
    view = _patch(client, nb, [{"op": "set_subsets", "nodes": []}])["view"]
    assert view["notebook"]["data_current"] == "main" and view["subsets"]["nodes"] == []
    assert next(c for c in view["notebook"]["cells"] if c["tool"] == "gate")["data_id"] == "main"


def test_deleting_only_the_parent_moves_a_built_subset_onto_what_is_above(client):  # noqa: F811
    nb, view = _built(client, HI, CD8)
    path = view["working"]["path"]
    up = {**CD8, "parent": None}
    view = _patch(client, nb, [{"op": "set_subsets", "nodes": [up]}])["view"]
    node = view["subsets"]["nodes"][0]
    step = next(c for c in view["notebook"]["cells"] if c["id"] == node["cell"])
    assert step["data_id"] == "main" and step["state"] == "outdated"
    used = _ok(client.post(f"/plugins/scimap/api/notebooks/{nb}/subsets/use", json={"node": "cd8"}))
    view, step = _wait(client, nb, used["cell"])
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    assert view["subsets"]["nodes"][0]["n_cells"] == sm.tl.subset(path, where=CD8["expr"], countOnly=True,
                                                                  streamData=False, verbose=False, progress=False)


# -- the page ---------------------------------------------------------------------------------------------------


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_four_values_are_all_named_and_five_are_counted():
    exprs = [{"obs": "t", "in": list("abcd")}, {"obs": "t", "in": list("abcde")}]
    said = _node("""
        global.window = { ScimapDom: {} };
        eval(require("fs").readFileSync(process.argv[1], "utf8"));
        console.log(JSON.stringify(JSON.parse(process.argv[2]).map((e) => window.ScimapSubsetFilter.words(e))));
    """, STATIC / "scimapSubsetFilter.js", json.dumps(exprs))
    assert said == ["t is a, b, c or d", "t is a, b, c or 2 more"] == [subsets.words(e) for e in exprs]


_CUT = r"""
const src = require("fs").readFileSync(process.argv[1], "utf8");
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) throw new Error(from); return src.slice(a, b); };
"""


def test_a_new_subset_goes_under_the_data_in_use_and_says_where_the_cell_types_are():
    got = _node(_CUT + r"""
        const code = cut("        function startParent() {", "        function nameFor(");
        const run = (inUseId) => {
            const S = { nodes: [{ id: "valid", system: true, name: "Measured cells" }, { id: "qc", name: "Passed quality" }] };
            const ws = { view: { notebook: { cells: [{ tool: "celltypes", run: {}, data_id: "d_qc" },
                                                     { tool: "umap", run: {}, data_id: "main" }] } } };
            const facts = (id) => ({ dataId: "d_" + id }), inUse = (id) => id === inUseId;
            const baseOf = (id) => (id === "under" ? "d_qc" : "main");
            return new Function("S", "ws", "facts", "inUse", "baseOf",
                code + "return [startParent(), labeledElsewhere('top'), labeledElsewhere('under')];")(S, ws, facts, inUse, baseOf);
        };
        console.log(JSON.stringify([run("qc"), run("main")]));
    """, STATIC / "scimapSubsetSheet.js")
    assert got == [["qc", ["Passed quality"], []], ["valid", ["Passed quality"], []]]


def test_the_counts_of_the_subsets_listed_under_all_cells_arrive():
    got = _node(_CUT + r"""
        const code = cut("        function paintResult() {", "        function paintHead() {");
        const cell = () => ({ textContent: "–" });
        const total = cell(), rows = ["a", "b"].map((id) => ({ dataset: { id }, n: cell(), querySelector() { return this.n; } }));
        const card = { querySelector: () => total, querySelectorAll: () => rows };
        const S = { sel: null, counts: { total: 10, nodes: { a: { kept: 4 } } } };
        new Function("S", "card", "fmt", "startCount", "resultNode", code + "paintResult();")(S, card, (n) => (n == null ? "–" : String(n)), () => S.counts.total, null);
        console.log(JSON.stringify([total.textContent, ...rows.map((r) => r.n.textContent)]));
    """, STATIC / "scimapSubsetSheet.js")
    assert got == ["10", "4", "–"]


def test_over_an_image_the_subset_stands_out_and_the_rest_is_faint():
    got = _node(_CUT + r"""
        const inks = cut("    const REST = [", "    const MARGIN");
        const code = cut("        function paintCells() {", "            const hasMask = ");
        const paint = (tissue) => {
            let rgba = null, style = null;
            const gl = { setColors(c) { rgba = [...c]; }, setStyle(s) { style = s; } };
            new Function("gl", "n", "place", "mask", "flagsNow", "tissue", inks + code + "}\npaintCells();")(
                gl, 2, { opacity: 1 }, new Uint8Array(1), [1, 0], tissue);
            return { on: rgba.slice(0, 4), off: rgba.slice(4), sel: style.sel };
        };
        console.log(JSON.stringify({ map: paint(null), image: paint({}) }));
    """, STATIC / "scimapSubsetMap.js")
    assert got["map"]["on"] == [2, 132, 199, 255] and got["map"]["off"][3] == 255
    red, _, blue, alpha = got["image"]["on"]
    assert red > 200 and blue < 80 and alpha == 255 and got["image"]["sel"] == got["image"]["on"]
    assert got["image"]["off"][3] < 100


def test_a_renamed_subset_in_use_is_renamed_in_the_top_bar():
    """The top bar stays in view over the sheet: it named "Subset 4" until the sheet closed."""
    got = _node(_CUT + r"""
        const code = cut("        function persist() {", "        function flush() {");
        const run = async (after) => {
            let painted = 0;
            const ws = { view: { data: [{ id: "main", name: "All cells" }, { id: "d_a", name: "Subset 4" }] }, paintHeader: () => { painted++; },
                async op() { ws.view = { data: [{ id: "main", name: "All cells" }, { id: "d_a", name: after }], subsets: { nodes: [] } }; return { view: ws.view }; } };
            const S = { nodes: [], sel: null, closed: false };
            await new Function("ws", "S", "wire", "saving", "find", "draw", "paintCard", "evaluateSoon", "setTimeout",
                "let saveTimer = 0, saveRun = Promise.resolve();" + code + "return persist();")(
                ws, S, (n) => n, {}, () => null, () => {}, () => {}, () => {}, () => 0);
            return painted;
        };
        Promise.all([run("In the tumor"), run("Subset 4")]).then((r) => console.log(JSON.stringify(r)));
    """, STATIC / "scimapSubsetSheet.js")
    assert got == [1, 0]


def test_undo_takes_back_the_markers_the_open_panel_was_still_holding():
    """The panel hands over its markers as it closes. Undo closed it after taking the last state off the pile: it
    undid the change before the markers, and the next Undo brought that one back."""
    got = _node(_CUT + r"""
        const code = cut("        function undo() {", "        let saveTimer = 0");
        globalThis.window ??= {};  // the page's telemetry hook reads window
        const S = { state: "Any of", undo: ["All of"], redo: [], browser: null };
        const snapshot = () => S.state, restore = (s) => { if (S.browser) S.browser.close(); S.state = s; };
        const holding = () => ({ close() { S.browser = null; S.undo.push(S.state); S.redo = []; S.state += ", 14 markers"; } });
        const [undo, redo] = new Function("S", "snapshot", "restore", code + "return [undo, redo];")(S, snapshot, restore);
        const seen = [];
        S.browser = holding(); undo(); seen.push(S.state); undo(); seen.push(S.state); redo(); redo(); seen.push(S.state);
        console.log(JSON.stringify(seen));
    """, STATIC / "scimapSubsetSheet.js")
    assert got == ["Any of", "All of", "Any of, 14 markers"]


def test_a_marker_clicked_off_reaches_the_card_beside_the_open_panel():
    """The card said "All 16 markers" beside a panel keeping 14: the panel handed its markers over only as it closed.
    None is not a choice (a subset keeps some marker), so nothing is handed over for it."""
    got = _node(_CUT + r"""
        const code = cut("        function paintMarkersBar() {", "        // -- the panel's two parts");
        const names = ["CD3", "CD31", "SMA"], picked = new Set(names), said = [];
        const h = () => ({ isConnected: true, append() {} });
        const body = { querySelector: () => h(), prepend() {} };
        const o = { markers: { onChange: (list) => said.push(list) } };
        const paint = new Function("names", "picked", "h", "body", "o", "paintTabs", "stepMarkers", "one",
            'let pickedAtOpen = [...picked].sort().join("\\n");' + code + "return paintMarkersBar;")(
            names, picked, h, body, o, () => {}, () => {}, "marker");
        paint(); picked.delete("CD31"); paint(); picked.delete("SMA"); paint(); paint();
        picked.clear(); paint(); names.forEach((m) => picked.add(m)); paint();
        console.log(JSON.stringify(said));
    """, STATIC / "scimapSubsetBrowser.js")
    assert got == [["CD3", "SMA"], ["CD3"], None]
