"""What filming the notebook tour found (2026-12-23), fixed.

- "Found so far" kept a Clustering step's old count (13 clusters) after its v2 (16) became current: the summary
  read the view its context was made with, not the page's view now.
- The Subsets sheet's editor kept saying "Subset 1" after the subset was renamed on its card.
- With a Subset step selected after "Use for analysis", the top bar's picker said "Data for step 07, Subset"
  and listed only an unticked All cells: the top bar names the subset the step made, so its picker is the data
  new steps start on, the subset listed and ticked.
- Cell-cell interaction's half matrix sat far from its row names: square cells stretched across a wide row.
  The half matrix stays: on a radius graph SCIMAP Pro's log ratio (what the matrix draws), observed and
  expected counts, z and p are the same for A-B and B-A (one unordered test); only the legacy row-scaled
  `score`, which the notebook does not draw, differs.
- A UMAP folded by Collapse all said "This step has no plots" in the plot sidebar.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import figures, tools

STATIC = Path(__file__).resolve().parents[1] / "static"


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


# -- 1. Found so far follows the current version -------------------------------------------------------------

_FOUND = r"""
global.window = { ScimapDom: { h() {}, icon() {} }, ScimapKit: { STATES: {}, stateOf: (s) => s, stateWord: (s) => s } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const F = window.ScimapFollow;
const cells = [{ id: "p", tool: "prepare", state: "done" }, { id: "k", tool: "cluster", state: "done" }];
const tools = { cluster: { name: "Clustering" } };
const old = { notebook: { cells }, workflow: { found: [{ kind: "computed", text: "13 clusters.", cell: "k" }] } };
const now = { notebook: { cells }, workflow: { found: [{ kind: "computed", text: "16 clusters.", cell: "k" }] } };
const ctx = { view: old, ws: { view: now }, tools, notebook: () => now.notebook, working: () => ({ exists: true }) };
const alone = { view: old, tools, notebook: () => old.notebook, working: () => ({ exists: true }) };
process.stdout.write(JSON.stringify({ live: F.summary(ctx).found.map((f) => f.text),
                                      noPage: F.summary(alone).found.map((f) => f.text) }));
"""


def test_found_so_far_reads_the_pages_view_now_not_the_one_its_context_was_made_with():
    got = _node(_FOUND, STATIC / "scimapFollow.js")
    assert got["live"] == ["16 clusters."]
    # A context without the page (a test, a static harness) still reads its own view.
    assert got["noPage"] == ["13 clusters."]


# -- 2. The subset editor's header follows a rename ---------------------------------------------------------

def test_the_subset_editors_header_follows_a_rename():
    browser = (STATIC / "scimapSubsetBrowser.js").read_text(encoding="utf-8")
    sheet = (STATIC / "scimapSubsetSheet.js").read_text(encoding="utf-8")
    api = browser[browser.index("        return {\n            close: shut"):]
    assert "setTitle(text)" in api and "title.textContent = name" in api
    assert 'panel.setAttribute("aria-label", "Edit " + name)' in api
    # Every change (a rename on the card or in the tree, an undo) names the subset the editor has open.
    after = sheet[sheet.index("function afterChange(repaintCard)"):sheet.index("function undo()")]
    assert "S.browser.setTitle(open.name)" in after and "find(S.sel)" in after
    # The editor opens on the name as it is then, not as it was when the panel was asked for.
    assert "title: (find(id) || n).name" in sheet


# -- 3. The data picker with a Subset step selected ----------------------------------------------------------

_PICK = r"""
const lists = [];
global.window = { ScimapDom: new Proxy({}, { get: () => () => ({}) }), ScimapApi: {},
    ScimapFormat: { count: (n) => (n >= 1000 ? Math.round(n / 1000) + "K" : String(n)) },
    ScimapUi: { pickList: (anchor, o) => lists.push(o) },
    ScimapFunction: { toolOf: (cell, tools) => tools[cell.tool] } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const W = window.ScimapWorkspace.Workspace.prototype;
const subsetStep = { id: "c7", tool: "subset", data_id: "main", run: { status: "done", effective: { data: { id: "d_c7" } } } };
const staged = { id: "c8", tool: "subset", data_id: "main", run: null };
const umap = { id: "c4", tool: "umap", data_id: "main" };
const ws = Object.assign(Object.create(W), {
    tools: { subset: { name: "Subset" }, umap: { name: "UMAP" } },
    view: { notebook: { cells: [{ id: "c1", tool: "prepare" }, umap, subsetStep, staged], data_current: "d_c7" },
            data: [{ id: "main", name: "All cells", kind: "main", n_cells: 18665 },
                   { id: "d_c7", name: "Immune", kind: "subset", n_cells: 10808, cell_id: "c7" }] },
    dataCurrent: "d_c7", painted: 0, ops: [] });
ws.paintHeader = function () { this.painted += 1; };
ws.op = async function (op) { this.ops.push(op); };
const out = {};
const pick = async (name, id, choose) => {
    ws.selectedId = id; lists.length = 0;
    const shown = ws.dataEntry();
    ws.pickData(null);
    const o = lists[0];
    out[name] = { shown: shown && shown.name, title: o.title, items: o.items.map((i) => i.value), value: o.value,
                  step: ws.dataPickerStep() ? ws.dataPickerStep().id : null };
    if (choose) { await o.onChange(choose); out[name].after = ws.dataEntry().name; out[name].ops = ws.ops.splice(0); }
};
(async () => {
    await pick("subset", "c7", "main");
    ws.dataPickedOver = null; ws.dataCurrent = "d_c7";
    await pick("other", "c4", "d_c7");
    await pick("staged", "c8");
    ws.selectedId = null;
    out.none = ws.dataEntry().name;
    process.stdout.write(JSON.stringify(out));
})();
"""


def test_a_selected_subset_steps_picker_names_its_subset_ticked_among_all_data():
    got = _node(_PICK, STATIC / "scimapWorkspace.js")
    sub = got["subset"]
    # The top bar names the subset the step made; its picker is the data new steps start on, Immune ticked.
    assert sub["shown"] == "Immune" and sub["title"] == "Data new steps start on"
    assert sub["items"] == ["main", "d_c7"] and sub["value"] == "d_c7" and sub["step"] is None
    # Picking All cells there moves the data new steps start on (no step's data changes), and the top bar says so.
    assert sub["after"] == "All cells" and sub["ops"] == []
    # Any other step: its own data, as before.
    other = got["other"]
    assert other["title"] == "Data for step 02, UMAP" and other["value"] == "main" and other["step"] == "c4"
    assert other["ops"] == [{"op": "set_data", "id": "c4", "data_id": "d_c7"}]
    # A Subset step that has made nothing yet picks what it is made from, never itself.
    staged = got["staged"]
    assert staged["title"] == "Data for step 04, Subset" and "d_c8" not in staged["items"] and staged["step"] == "c8"
    assert got["none"] == "Immune"


# -- 4. Cell-cell interaction: a half matrix, against its row names ------------------------------------------

def _square_fig(n=9):
    names = [f"T{i}" for i in range(n)]
    z = [[None if j < i else 0.2 * (j - i) - 0.5 for j in range(n)] for i in range(n)]
    return {"data": [{"type": "heatmap", "x": names, "y": names, "z": z,
                      "colorbar": {"title": {"text": "log2 neighbours vs chance (median over images)"}}}],
            "layout": {"height": 500, "xaxis": {"title": {"text": "neighbour phenotype"}},
                       "yaxis": {"title": {"text": "phenotype"}, "scaleanchor": "x", "autorange": "reversed"}}}


def test_a_square_matrix_sits_against_its_row_names_with_its_scale_beside_it():
    fig, _ = figures.restyle(_square_fig(), {"fn": "spatialCooccurrence", "kwargs": {"kind": "heatmap"}})
    layout = fig["layout"]
    assert layout["xaxis"]["constrain"] == "domain" and layout["xaxis"]["constraintoward"] == "left"
    assert layout["yaxis"]["scaleanchor"] == "x" and layout["meta"]["smSquare"] is True
    # A short matrix's long scale title on two lines, not run off the top.
    assert fig["data"][0]["colorbar"]["title"]["text"] == "log2 neighbors vs chance<br>(median over images)"
    # A few types take the width of their card instead: square, they were a stamp in its corner.
    few, _ = figures.restyle(_square_fig(figures.FEW_PAIRS), {"fn": "spatialCooccurrence", "kwargs": {"kind": "heatmap"}})
    assert "scaleanchor" not in few["layout"]["yaxis"] and "constrain" not in few["layout"]["xaxis"]
    assert not (few["layout"].get("meta") or {}).get("smSquare")
    # A heatmap without square cells is left as it was.
    plain = _square_fig()
    plain["layout"]["yaxis"].pop("scaleanchor")
    fig, _ = figures.restyle(plain, {"fn": "heatmap", "kwargs": {}})
    assert "constrain" not in fig["layout"]["xaxis"] and not (fig["layout"].get("meta") or {}).get("smSquare")
    assert "<br>" not in fig["data"][0]["colorbar"]["title"]["text"]
    # The page puts the colour bar beside the cells after every draw and refit.
    js = (STATIC / "scimapFigures.js").read_text(encoding="utf-8")
    assert "async function hugMatrix(div)" in js and "await hugMatrix(div)" in js and ".then(() => hugMatrix(div))" in js


@pytest.fixture(scope="module")
def cooccurrence(tmp_path_factory):
    pytest.importorskip("scimappro")
    import anndata as ad

    from plexora.plugins.scimap.server import adapter

    rng = np.random.default_rng(3)
    frames = []
    for k in range(2):
        n = 1500
        x, y = rng.uniform(0, 800, n), rng.uniform(0, 800, n)
        kind = np.where(x < 300, "A", np.where(rng.random(n) < 0.15, "R", np.where(y < 400, "B", "C")))
        frames.append(pd.DataFrame({"X_centroid": x, "Y_centroid": y, "imageid": f"i{k}", "ct": kind}))
    obs = pd.concat(frames, ignore_index=True)
    obs.index = [f"c{i}" for i in range(len(obs))]
    for c in ("imageid", "ct"):
        obs[c] = obs[c].astype("category")
    path = tmp_path_factory.mktemp("cooc") / "cooc.h5ad"
    ad.AnnData(X=rng.random((len(obs), 2)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["m1", "m2"])).write_h5ad(path)
    adapter.execute(str(path), "sp.spatialCooccurrence",
                    {"phenotype": "ct", "graphMethod": "radius", "radius": 30.0, "nPerms": 50, "randomState": 0,
                     "imageId": "imageid", "label": "co"}, label="co")
    return str(path)


def test_on_a_radius_graph_a_to_b_is_b_to_a_so_one_triangle_says_it_all(cooccurrence):
    import anndata as ad

    adata = ad.read_h5ad(cooccurrence)
    table = adata.uns["co"]
    table = table if isinstance(table, pd.DataFrame) else pd.DataFrame(table)
    forward = table.set_index(["image", "phenotype", "neighbour_phenotype"])
    backward = table.set_index(["image", "neighbour_phenotype", "phenotype"])
    backward.index.names = forward.index.names
    backward = backward.reindex(forward.index)
    # What the matrix draws (the log ratio), and the counts and test behind it, are the same either way round.
    for column in ("logRatio", "observed", "expected", "z", "pval"):
        assert np.allclose(forward[column].to_numpy(float), backward[column].to_numpy(float), equal_nan=True), column
    assert adata.uns["co_params"]["graphMethod"] == "radius"
    # The legacy score, normalised per cell of the row's kind, is not: the notebook does not draw it.
    assert not np.allclose(forward["score"].to_numpy(float), backward["score"].to_numpy(float))


# -- 5. A folded UMAP's plot sidebar ------------------------------------------------------------------------

def test_the_catalogue_says_which_tools_have_plots():
    rows = {t["id"]: t for c in tools.describe() for t in c["tools"]}
    assert rows["umap"]["plots"] and rows["cluster"]["plots"] and rows["interaction"]["plots"]
    assert not rows["subset"]["plots"] and not rows["prepare"]["plots"]


_STEPCARD = r"""
const mk = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k != null && k !== false) });
const text = (n) => (n == null ? "" : typeof n === "string" ? n : (n.kids || []).map(text).join(" "));
const STATES = { done: { action: null, word: "Done" }, running: { action: "Stop", word: "Running" } };
global.window = { ScimapDom: { h: mk, icon: (name) => ({ tag: "icon", attrs: { name }, kids: [] }) },
    ScimapKit: { STATES, stateOf: (s) => s, stateWord: (s) => STATES[s].word },
    ScimapFunction: { toolOf: (cell, tools) => tools[cell.tool] } };
global.document = { createElement: () => ({ style: {}, classList: { add() {}, remove() {}, toggle() {} }, append() {},
    addEventListener() {}, setAttribute() {} }) };
const fs = require("fs"), vm = require("vm");
vm.runInThisContext(fs.readFileSync(process.argv[1], "utf8"));
vm.runInThisContext(fs.readFileSync(process.argv[2], "utf8"));
const I = window.ScimapInspector.Inspector.prototype;
const opened = [];
const me = { ctx: { tools: { umap: { name: "UMAP", plots: true, fields: [] }, subset: { name: "Subset", plots: false, fields: [] } },
                    working: () => ({}), openStep: (id) => opened.push(id) } };
const card = (cell) => text(I.stepCard.call(me, cell));
const button = (cell) => { const b = I.openStepButton.call(me, cell); if (b) b.attrs.onclick(); return b ? text(b) : null; };
process.stdout.write(JSON.stringify({
    folded: card({ id: "u", tool: "umap", state: "done", collapsed: true }),
    open: card({ id: "u", tool: "umap", state: "done", collapsed: false }),
    subset: card({ id: "s", tool: "subset", state: "done", collapsed: true }),
    button: button({ id: "u", tool: "umap", state: "done", collapsed: true }),
    noButton: [button({ id: "u", tool: "umap", state: "done", collapsed: false }), button({ id: "s", tool: "subset", state: "done", collapsed: true })],
    opened,
}));
"""


def test_a_folded_umap_says_where_its_plots_are_and_opens():
    got = _node(_STEPCARD, STATIC / "scimapFollow.js", STATIC / "scimapInspector.js")
    assert "Its plots show here when the step is open." in got["folded"] and "no plots" not in got["folded"]
    assert "Its plots show here once they are drawn." in got["open"]
    # A step without plots offers what is next instead of saying it has none.
    assert got["subset"].strip() == "Done"
    assert got["button"].strip() == "Open step" and got["opened"] == ["u"]
    assert got["noButton"] == [None, None]
