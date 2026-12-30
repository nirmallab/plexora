"""The guided analysis reaches its optional steps and ends on Finish analysis (owner, 2026-12-10).

UMAP comes before Name the clusters; after Recurring neighborhoods come Name
the neighborhoods and Neighborhoods by image (Cell composition on the
neighborhoods, per image), then Compare groups. The Next after a step is the
next one in order, optional or not, with Skip. Two stages that share a tool
tell their steps apart by the role of the column a step reads. A notebook's
progress is kept by stage id, and one from before is read in the old order.
Completion is the person's: Finish analysis (the `finish` op), never the last
required step by itself.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from plexora.plugins.scimap.server import notebooks, store, workflow
from plexora.plugins.scimap.server.adapter import RunError

PLUGIN = Path(__file__).resolve().parents[1]
STATIC = PLUGIN / "static"
GUIDES = PLUGIN / "guides"

WORK = {"exists": True, "images": ["a", "b"], "n_cells": 100, "markers": ["CD3", "CD8"], "columns": [],
        "data_mode": "imaging"}
ROLES = {"leiden": "clusters", "leiden_named": "clusters", "spatial_kmeans": "neighborhoods",
         "spatial_kmeans_named": "neighborhoods"}


@pytest.fixture(autouse=True)
def _no_results(monkeypatch):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)


def _cell(cid, tool, label=None, source=None, at=1):
    run = {"status": "done", "run_id": f"r_{cid}", "effective": {"label": label} if label else {}}
    return {"id": cid, "tool": tool, "params": {"source": source} if source else {}, "run": run, "state": "done",
            "created_at": at}


#: A clustering route done through Recurring neighborhoods.
BASE = [_cell("p", "prepare"), _cell("q", "quality"), _cell("k", "cluster", "leiden"), _cell("m", "markers"),
        _cell("g", "name_groups", "leiden_named", "leiden", at=2), _cell("c", "composition", None, "leiden_named", at=3),
        _cell("d", "distance"), _cell("i", "interaction"), _cell("n", "neighborhoods", "spatial_kmeans", at=4)]


def _doc(cells=None, **wf):
    base = {"mode": "guided", "guide": "imaging-first-analysis", "status": "active",
            "choices": {"identity": "clustering"}, "skipped": [], "reached": 0, "started_at": 1}
    return {"id": "nb", "context": {"kind": "project", "id": "a", "name": "a", "projects": ["a"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": list(BASE if cells is None else cells),
            "workflow": {**base, **wf}}


def _bits(doc):
    return {"availability": {}, "roles": dict(ROLES), "data_type": {"mode": "imaging"}, "cells": doc["cells"],
            "images_missing": []}


def _stages(doc):
    return {s["id"]: s for s in workflow.stages(doc, WORK, _bits(doc))}


def _order(name):
    return [s["id"] for s in yaml.safe_load((GUIDES / name).read_text(encoding="utf-8"))["stages"]]


# -- the order ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["imaging-first-analysis.yaml", "st-cell-first-analysis.yaml",
                                  "st-spot-first-analysis.yaml"])
def test_umap_comes_before_naming_and_neighborhoods_by_image_after_naming_them(name):
    order = _order(name)
    assert order.index("markers") < order.index("umap") < order.index("name_groups")
    assert (order.index("neighborhoods") < order.index("name_neighborhoods")
            < order.index("neighborhood_composition") < order.index("compare"))


def test_umap_and_the_neighborhood_steps_stay_optional():
    raw = {s["id"]: s for s in yaml.safe_load((GUIDES / "imaging-first-analysis.yaml").read_text())["stages"]}
    assert raw["umap"]["optional"] and raw["name_neighborhoods"]["optional"]
    assert raw["neighborhood_composition"]["optional"] and raw["compare"]["optional"]
    listed = workflow.stages(_doc(), WORK, _bits(_doc()))
    titles = {s["id"]: s["title"] for s in listed}
    assert titles["neighborhood_composition"] == "Neighborhoods by image"


# -- stages that share a tool -------------------------------------------------------------------------------


def test_a_step_belongs_to_the_stage_of_the_column_it_reads():
    doc = _doc(BASE + [_cell("g2", "name_groups", "spatial_kmeans_named", "spatial_kmeans", at=5),
                       _cell("c2", "composition", None, "spatial_kmeans_named", at=6)])
    st = _stages(doc)
    assert st["name_groups"]["cells"] == ["g"] and st["name_neighborhoods"]["cells"] == ["g2"]
    assert st["composition"]["cells"] == ["c"] and st["neighborhood_composition"]["cells"] == ["c2"]
    assert st["name_neighborhoods"]["status"] == "done" and st["neighborhood_composition"]["status"] == "done"
    assert st["name_neighborhoods"]["source_role"] == "neighborhoods"
    assert st["composition"]["source_role_not"] == "neighborhoods"
    assert "prefill" not in st["name_neighborhoods"]


def test_the_clusters_names_never_count_as_the_neighborhoods_names():
    st = _stages(_doc(skipped=["quality"]))
    assert st["name_groups"]["status"] == "done"
    assert st["name_neighborhoods"]["cells"] == [] and st["name_neighborhoods"]["status"] == "available"
    assert st["neighborhood_composition"]["cells"] == [] and st["neighborhood_composition"]["status"] == "available"
    # Opening either adds its own step on the neighborhoods: to name, the column no Name groups wrote; to count,
    # the latest (the named one once there is one).
    assert st["name_neighborhoods"]["prefill"] == {"source": "spatial_kmeans"}
    assert st["neighborhood_composition"]["prefill"] == {"source": "spatial_kmeans"}
    named = _stages(_doc(BASE + [_cell("g2", "name_groups", "spatial_kmeans_named", "spatial_kmeans", at=5)]))
    assert named["neighborhood_composition"]["prefill"] == {"source": "spatial_kmeans_named"}


def test_with_the_neighborhoods_skipped_their_steps_are_not_possible_and_next_passes_them():
    doc = _doc([c for c in BASE if c["id"] != "n"], skipped=["quality", "neighborhoods"])
    bits = {**_bits(doc), "roles": {k: v for k, v in ROLES.items() if v != "neighborhoods"}}
    st = {s["id"]: s for s in workflow.stages(doc, WORK, bits)}
    assert st["name_neighborhoods"]["status"] == "blocked" and st["neighborhood_composition"]["status"] == "blocked"
    assert st["name_neighborhoods"]["reason"] == "Needs neighborhoods: run Recurring neighborhoods first."
    # Before Recurring neighborhoods is resolved, they simply open later.
    doc = _doc([c for c in BASE if c["id"] != "n"], skipped=["quality"])
    st = {s["id"]: s for s in workflow.stages(doc, WORK, bits)}
    assert st["name_neighborhoods"]["status"] == "locked"


def test_a_neighborhoods_composition_rerun_never_marks_the_cell_types_composition_out_of_date():
    stale = {**_cell("c2", "composition", None, "spatial_kmeans", at=6), "state": "outdated"}
    st = _stages(_doc(BASE + [stale]))
    assert st["composition"]["status"] == "done" and st["neighborhood_composition"]["status"] == "outdated"


# -- reached, by stage id -----------------------------------------------------------------------------------


def test_an_old_notebooks_reached_index_is_read_in_the_old_order():
    # Before 2026-12-10 the order was prepare, quality, identity, markers, name_groups (4), expression, umap ...
    cells = BASE[:4]
    doc = _doc(cells, reached=4, skipped=["quality"])
    st = _stages(doc)
    assert st["markers"]["status"] == "done" and st["name_groups"]["status"] == "current"
    assert st["umap"]["status"] == "available"  # now before Name the clusters
    assert st["composition"]["status"] == "locked"  # never opened by the move
    change = workflow.sync(doc, WORK, _bits(doc))
    assert change == {"reached": 5, "reached_stage": "name_groups"}
    # Read on as it was: an old notebook that had reached What the tissue is made of (7) keeps it.
    doc = _doc(cells, reached=7, skipped=["quality"])
    assert _stages(doc)["composition"]["status"] == "available"
    assert workflow.reached_index(doc["workflow"], workflow.stages(doc, WORK, _bits(doc))) == 7


def test_reached_is_kept_by_stage_id():
    doc = _doc(BASE[:4], reached=0, reached_stage="composition", skipped=["quality"])
    listed = workflow.stages(doc, WORK, _bits(doc))
    assert workflow.reached_index(doc["workflow"], listed) == [s["id"] for s in listed].index("composition")
    assert workflow.may_add(doc, WORK, _bits(doc), "composition")[0]
    assert workflow.sync(doc, WORK, _bits(doc)) is None  # nothing moved
    # A guide with no earlier order reads the index as stored.
    assert workflow.reached_index({"reached": 3, "guide": "spatial-analysis"}, listed) == 3


# -- finish -------------------------------------------------------------------------------------------------


def test_the_last_required_step_makes_the_analysis_ready_not_complete():
    doc = _doc(skipped=["quality"])
    shown = workflow.view(doc, WORK, _bits(doc))
    assert shown["ready"] and not shown["complete"] and shown["status"] == "active" and "final" not in shown
    assert "status" not in (workflow.sync(doc, WORK, _bits(doc)) or {})


def test_finish_completes_and_keeps_the_first_time():
    doc = _doc(skipped=["quality"])
    workflow.apply(doc, {"op": "finish"})
    first = doc["workflow"]["completed_at"]
    assert doc["workflow"]["status"] == "completed" and first
    workflow.apply(doc, {"op": "finish"})
    assert doc["workflow"]["completed_at"] == first
    shown = workflow.view(doc, WORK, _bits(doc))
    assert shown["complete"] and shown["final"]["title"] == "What this analysis found"
    custom = _doc(mode="custom")
    with pytest.raises(RunError, match="guided analysis"):
        workflow.apply(custom, {"op": "finish"})


def test_finish_is_refused_while_a_required_step_is_still_to_do(monkeypatch):
    doc = _doc(BASE[:2])
    monkeypatch.setattr(store, "load", lambda nb: doc)
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: WORK)
    monkeypatch.setattr(notebooks, "view", lambda nb, **kw: {"workflow": {
        "mode": "guided", "ready": False, "complete": False, "current": "quality",
        "stages": [{"id": "quality", "index": 2, "title": "Check quality"}]}})
    monkeypatch.setattr(store, "mutate", lambda nb, fn: pytest.fail("nothing is written"))
    with pytest.raises(RunError) as caught:
        notebooks.workflow_ops("nb", [{"op": "finish"}])
    assert caught.value.code == "precondition_missing"
    assert caught.value.message.endswith("Step 2, Check quality, is still to do.")


def test_finish_runs_once_ready(monkeypatch):
    doc = _doc(skipped=["quality"])
    monkeypatch.setattr(store, "load", lambda nb: doc)
    monkeypatch.setattr(notebooks, "work_of", lambda document, data_id=None: WORK)
    monkeypatch.setattr(notebooks, "view", lambda nb, **kw: {"workflow": workflow.view(doc, WORK, _bits(doc))})
    monkeypatch.setattr(store, "mutate", lambda nb, fn: fn(doc))
    shown = notebooks.workflow_ops("nb", [{"op": "finish"}])
    assert shown["workflow"]["complete"] and doc["workflow"]["status"] == "completed"


def test_the_page_opens_the_summary_only_on_finish():
    work = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    apply = work[work.index("        apply(view) {"):work.index("this.followDataCurrent();", work.index("        apply(view) {"))]
    assert 'w.mode === "guided" && w.status === "completed"' in apply and "w.complete" not in apply
    assert "this.analysisComplete()" in apply
    assert "(wf.ready ? \"ready\" : \"\")" in work  # the footers redraw when Finish analysis comes on


# -- the page: Next, Skip, Finish -----------------------------------------------------------------------------

node = shutil.which("node")


def _flow(script):
    if not node:
        pytest.skip("no node")
    harness = """
const fs = require("fs");
const keep = (kids) => kids.flat(Infinity).filter((k) => k != null && k !== false);
const h = (tag, attrs, ...kids) => { const n = { tag, attrs: attrs || {}, kids: keep(kids) }; n.append = (...k) => n.kids.push(...keep(k)); return n; };
const text = (n) => n == null ? "" : typeof n === "string" ? n : (n.kids || []).map(text).join("");
const find = (n, cls) => !n || typeof n === "string" ? null : n.tag.includes(cls) ? n : (n.kids || []).map((k) => find(k, cls)).find(Boolean) || null;
const all = (n, cls, out = []) => { if (!n || typeof n === "string") return out; if (n.tag.includes(cls)) out.push(n); (n.kids || []).forEach((k) => all(k, cls, out)); return out; };
global.window = { ScimapDom: { h, icon: () => null, button: (label, o) => h("button.sm-btn" + ((o && o.kind) ? ".is-" + o.kind : ""), { onclick: o && o.onclick }, label), iconButton: () => null },
    ScimapKit: { STATES: { done: { word: "Done" }, outdated: { word: "Out of date" }, running: { word: "Running" }, failed: { word: "Needs fixing" } } },
    ScimapIntro: { markSeen: () => {} }, ScimapUi: { ring: () => ({ node: null }) }, ScimapIcons: { mark: () => null },
    ScimapApi: { workflow: async (nb, ops) => { sent.push(ops); return { view: { workflow: { mode: "guided", status: "completed" } } }; },
                 skipEffects: async () => ({ blocks: [] }) } };
global.requestAnimationFrame = () => 0;
const sent = [];
eval(fs.readFileSync(process.argv[1], "utf8"));
const F = window.ScimapWorkflow;
const stages = [
  { id: "prepare", index: 1, title: "Prepare the data", status: "done", cells: ["p"], requires: [], tool: "prepare" },
  { id: "markers", index: 2, title: "Find what sets each cluster apart", status: "done", cells: ["m"], tool: "markers", requires: [] },
  { id: "umap", index: 3, title: "See the labels on a UMAP", status: "available", optional: true, cells: [], tool: "umap", requires: [] },
  { id: "name_groups", index: 4, title: "Name the clusters", status: "done", cells: ["g"], tool: "name_groups", source_role: "clusters", requires: [] },
  { id: "neighborhoods", index: 5, title: "Recurring neighborhoods", status: "done", cells: ["n"], tool: "neighborhoods", requires: [] },
  { id: "name_neighborhoods", index: 6, title: "Name the neighborhoods", status: "available", optional: true, cells: ["g2"],
    tool: "name_groups", source_role: "neighborhoods", requires: [] },
  { id: "neighborhood_composition", index: 7, title: "Neighborhoods by image", status: "available", optional: true, cells: [],
    tool: "composition", source_role: "neighborhoods", prefill: { source: "spatial_kmeans" }, requires: [] },
];
const cells = [{ id: "p", tool: "prepare" }, { id: "m", tool: "markers" }, { id: "g", tool: "name_groups" }, { id: "n", tool: "neighborhoods" }, { id: "g2", tool: "name_groups" }];
const added = [];
const ws = { notebookId: "nb", view: { availability: { composition: { enabled: true }, name_groups: { enabled: true } },
    workflow: { mode: "guided", status: "active", ready: true, stages }, notebook: { cells } },
    apply: (v) => { ws.applied = v; }, toast: () => {}, refusal: (e) => { ws.refused = e; }, paintSidebar: () => {},
    addTool: async (tool, params) => { added.push([tool, params]); return "new"; }, pickTool: (t) => added.push(["pick", t]),
    select: () => {}, focusCell: () => {}, toggleSidebar: () => {}, compass: () => null };
""" + script
    done = subprocess.run([node, "-e", harness, str(STATIC / "scimapWorkflow.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_the_next_after_a_step_is_the_next_optional_step_with_skip():
    out = _flow("""
const block = F.stepFoot(ws, { id: "m", tool: "markers" });
const line = F.nextLine(ws, { id: "m", tool: "markers" });
const info = F.stepInfo(ws, { id: "g2", tool: "name_groups" });
process.stdout.write(JSON.stringify([text(find(block, "sm-wf-nextblock-lab")), text(find(block, "sm-wf-nextblock-ttl")),
    all(block, "sm-btn").map(text), line.attrs["data-next"], text(find(line, "sm-wf-nextline-ttl")), info.next]));
""")
    assert out[0] == "Next · step 3 of 7 · optional" and out[1] == "See the labels on a UMAP"
    assert out[2] == ["Skip", "Open next step"]
    assert out[3] == "umap" and out[4] == "Step 3 · See the labels on a UMAP · optional"
    assert out[5] == "Neighborhoods by image · optional"


def test_no_next_under_a_step_when_a_later_step_already_on_the_page_comes_first():
    """Prepare is done and UMAP is the next to do, but Find markers, between them, is already on the page:
    the Next belongs under it, not twice (2026-12-11: under Name the cell types it pointed past the Cell
    types step just below, to UMAP)."""
    out = _flow("""
process.stdout.write(JSON.stringify([F.stepFoot(ws, { id: "p", tool: "prepare" }), F.nextLine(ws, { id: "p", tool: "prepare" }),
    find(F.stepFoot(ws, { id: "m", tool: "markers" }), "sm-wf-nextblock").attrs["data-next"]]));
""")
    assert out[0] is None and out[1] is None and out[2] == "umap"


def test_after_the_neighborhoods_the_next_is_naming_them():
    """Naming the neighborhoods is open (g2): no Next under Neighborhoods until it is done or deleted (owner
    2026-12-16). Deleted, the Next is back and points at it."""
    out = _flow("""
const open = F.stepFoot(ws, { id: "n", tool: "neighborhoods" });
const line = F.nextLine(ws, { id: "n", tool: "neighborhoods" });
const ids = [F.stageOf(ws, { id: "g2", tool: "name_groups" }).id, F.stageOf(ws, { id: "g", tool: "name_groups" }).id,
    F.stageOf(ws, { id: "x", tool: "name_groups" }).id];
stages[5].cells = []; cells.pop();
const block = F.stepFoot(ws, { id: "n", tool: "neighborhoods" });
process.stdout.write(JSON.stringify([open, line, find(block, "sm-wf-nextblock").attrs["data-next"], ...ids]));
""")
    assert out == [None, None, "name_neighborhoods", "name_neighborhoods", "name_groups", "name_groups"]


def test_the_last_step_offers_finish_analysis_and_finish_sends_the_op():
    out = _flow("""
stages[6].status = "done"; stages[6].cells = ["c2"]; cells.push({ id: "c2", tool: "composition" });
const block = F.stepFoot(ws, { id: "c2", tool: "composition" });
const line = F.nextLine(ws, { id: "c2", tool: "composition" });
const go = all(block, "sm-btn")[0];
(async () => {
    await go.attrs.onclick();
    ws.view.workflow.ready = false;
    const notReady = F.stepFoot(ws, { id: "c2", tool: "composition" });
    stages[6].status = "available";
    const last = F.stepInfo(ws, { id: "c2", tool: "composition" });
    process.stdout.write(JSON.stringify([find(block, "sm-wf-nextblock").attrs["data-next"], text(go), text(line).includes("Finish analysis"),
        sent, ws.applied.workflow.status, notReady, last.next, last.last]));
})();
""")
    assert out[0] == "finish" and out[1] == "Finish analysis" and out[2]
    assert out[3] == [[{"op": "finish"}]] and out[4] == "completed"
    assert out[5] is None  # not every required step resolved: no Finish
    assert out[6] is None and out[7] is True  # its own footer says Last step


def test_the_step_list_offers_finish_once_ready():
    out = _flow("""
const side = { kids: [], append(...k) { this.kids.push(...k.filter((x) => x != null)); } };
F.sidebar(ws, side);
const ready = Boolean(find({ tag: "root", kids: side.kids }, "sm-wf-finish"));
ws.view.workflow.ready = false;
const side2 = { kids: [], append(...k) { this.kids.push(...k.filter((x) => x != null)); } };
F.sidebar(ws, side2);
process.stdout.write(JSON.stringify([ready, Boolean(find({ tag: "root", kids: side2.kids }, "sm-wf-finish"))]));
""")
    assert out == [True, False]


def test_opening_a_stage_with_no_step_adds_its_own_on_its_column():
    out = _flow("""
(async () => {
    await F.open(ws, "neighborhood_composition");
    await F.open(ws, "umap");
    process.stdout.write(JSON.stringify(added));
})();
""")
    # Neighborhoods by image: a new Cell composition step on the neighborhoods; UMAP, with nothing to prefill,
    # goes through the tool as before.
    assert out == [["composition", {"source": "spatial_kmeans"}], ["pick", "umap"]]


# -- Check quality: Review findings before Open next step (owner, 2026-12-11) ----------------------------------

def test_unreviewed_findings_replace_open_next_step_with_review_findings():
    out = _flow("""
const opened = [];
window.ScimapQc = { needsReview: (w, c) => c.id === "m", open: (w, id) => opened.push(id) };
const block = F.stepFoot(ws, { id: "m", tool: "markers" });
const line = F.nextLine(ws, { id: "m", tool: "markers" });
find(block, "sm-btn").attrs.onclick({ currentTarget: null });
window.ScimapQc.needsReview = () => false;
const after = F.stepFoot(ws, { id: "m", tool: "markers" });
process.stdout.write(JSON.stringify([all(block, "sm-btn").map(text), text(find(block, "sm-wf-nextblock-ttl")),
    line.attrs["data-next"], opened, all(after, "sm-btn").map(text)]));
""")
    assert out[0] == ["Review findings"] and out[1] == "Review the findings"
    assert out[2] == "review" and out[3] == ["m"]
    assert out[4] == ["Skip", "Open next step"]


def test_needs_review_until_this_run_s_review_is_opened():
    if not node:
        pytest.skip("no node")
    script = """
const fs = require("fs");
const store = () => { const m = {}; return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: (k) => { delete m[k]; } }; };
global.localStorage = store(); global.sessionStorage = store();
const h = () => ({ append() {}, setAttribute() {}, addEventListener() {}, dataset: {} });
global.window = { ScimapDom: { h, icon: () => null, button: () => h(), n: String } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const Q = window.ScimapQc;
const ws = { notebookId: "nb" };
const cell = (state, extra) => Object.assign({ id: "q", tool: "quality", run: { status: "done", run_id: "r1" },
    review_status: { state, flagged: 12 } }, extra || {});
const seen = () => { const all = JSON.parse(localStorage.getItem("scimap.qcSeen.nb") || "{}"); all.q = "r1"; localStorage.setItem("scimap.qcSeen.nb", JSON.stringify(all)); };
const out = [Q.needsReview(ws, cell("open")), Q.needsReview(ws, cell("stale")), Q.needsReview(ws, cell("draft")),
    Q.needsReview(ws, cell("applied")), Q.needsReview(ws, cell("open", { flags_ignored: true })),
    Q.needsReview(ws, cell("open", { review_status: { state: "open", flagged: 0 } })),
    Q.needsReview(ws, { id: "m", tool: "markers" })];
seen();
out.push(Q.needsReview(ws, cell("open")), Q.needsReview(ws, cell("open", { run: { status: "done", run_id: "r2" } })));
process.stdout.write(JSON.stringify(out));
"""
    done = subprocess.run([node, "-e", script, str(STATIC / "scimapQc.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == [True, True, False, False, False, False, False, False, True]
