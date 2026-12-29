"""The plot sidebar follows the step in view (scimapFollow.js): the follow and pin rules, the notebook
summary's parts (Data, Needs attention, Found so far, Next), the server's `found` lines, the rail of steps
and the step heads' result-name chip that gives way when there is no room."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.server import store, workflow

STATIC = Path(__file__).resolve().parents[1] / "static"
WORK = {"exists": True, "images": ["a", "b", "c", "d"], "n_cells": 100, "markers": ["CD3", "CD4", "CD8"],
        "columns": [], "data_mode": "imaging"}


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


_PRELUDE = r"""
const STATES = { done: {action: null, word: "Done"}, failed: {action: "Retry", word: "Failed"},
    outdated: {action: "Run again", word: "Out of date"}, needs_fixing: {action: "Fix the input", word: "Needs fixing"},
    running: {action: "Stop", word: "Running"}, queued: {action: "Stop", word: "Queued"}, idle: {action: "Run", word: "Not run"},
    cancelled: {action: "Run", word: "Cancelled"} };
const stateOf = (s, c) => (s === "outdated" && c && c.stale && c.stale.derived === "needs_fixing") ? "needs_fixing" : (STATES[s] ? s : "idle");
global.window = { ScimapDom: { h() {}, icon() {} }, ScimapKit: { STATES, stateOf, stateWord: (s, c) => STATES[stateOf(s, c)].word } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const F = window.ScimapFollow;
"""


# -- which step the sidebar follows ----------------------------------------------------------------------

_DECIDE = _PRELUDE + r"""
const order = ["p", "a", "b", "c"];
const base = { order, line: new Set(), band: new Set(), visible: new Map(), current: null, atTop: false, scrollable: true, lead: null };
const d = (o) => F.decide(Object.assign({}, base, o));
process.stdout.write(JSON.stringify({
    empty: F.decide({ order: [] }),
    top: d({ atTop: true, line: new Set(["a"]) }),
    topShort: d({ atTop: true, scrollable: false, line: new Set(["a"]) }),
    line: d({ line: new Set(["b"]), band: new Set(["b"]) }),
    // Hysteresis: the step shown keeps its place while it is still within the band around the line.
    held: d({ current: "a", line: new Set(["b"]), band: new Set(["a", "b"]) }),
    moved: d({ current: "a", line: new Set(["b"]), band: new Set(["b"]) }),
    gap: d({ band: new Set(["c"]) }),
    most: d({ visible: new Map([["a", 120], ["b", 400], ["c", 90]]) }),
    none: d({}),
    lead: d({ lead: "c", line: new Set(["a"]), atTop: true }),
    leadGone: d({ lead: "zz", line: new Set(["a"]) }),
    // The pin.
    pin: F.pinNext(null, { type: "plot", cell: "a", panel: "p1" }),
    repin: F.pinNext({ cell: "a", panel: "p1" }, { type: "plot", cell: "b", panel: "p2" }),
    pressOff: F.pinNext({ cell: "a" }, { type: "press", inSidebar: false }),
    pressSide: F.pinNext({ cell: "a" }, { type: "press", inSidebar: true }),
    esc: F.pinNext({ cell: "a" }, { type: "escape" }),
    unpin: F.pinNext({ cell: "a" }, { type: "unpin" }),
    goneOther: F.pinNext({ cell: "a" }, { type: "gone", cell: "b" }),
    goneSelf: F.pinNext({ cell: "a" }, { type: "gone", cell: "a" }),
    removed: F.pinNext({ cell: "a" }, { type: "removed", cells: ["b"] }),
    kept: F.pinNext({ cell: "a" }, { type: "removed", cells: ["a", "b"] }),
}));
"""


def test_the_sidebar_follows_the_reading_line_with_hysteresis_and_the_summary_at_the_top():
    got = _node(_DECIDE, str(STATIC / "scimapFollow.js"))
    assert got["empty"] is None and got["none"] is None
    # At the top of a notebook that scrolls: the summary; one that does not scroll follows the line.
    assert got["top"] is None and got["topShort"] == "a"
    assert got["line"] == "b"
    assert got["held"] == "a" and got["moved"] == "b"
    assert got["gap"] == "c" and got["most"] == "b"
    # A step gone to from the rail or the summary holds until the person scrolls.
    assert got["lead"] == "c" and got["leadGone"] == "a"


def test_the_pin_rule():
    got = _node(_DECIDE, str(STATIC / "scimapFollow.js"))
    assert got["pin"] == {"cell": "a", "panel": "p1"} and got["repin"] == {"cell": "b", "panel": "p2"}
    # A press in the notebook off a plot, Escape and the chip's x let go; a press in the sidebar does not.
    assert got["pressOff"] is None and got["esc"] is None and got["unpin"] is None
    assert got["pressSide"] == {"cell": "a"}
    # Scrolled wholly out of view: only the pinned step's going lets go.
    assert got["goneOther"] == {"cell": "a"} and got["goneSelf"] is None
    assert got["removed"] is None and got["kept"] == {"cell": "a"}


# -- the summary's parts ----------------------------------------------------------------------------------

_SUMMARY = _PRELUDE + r"""
const tools = { prepare: { name: "Prepare data" }, cluster: { name: "Clustering", icon: "cluster", summary: "Groups cells." },
    umap: { name: "UMAP" }, markers: { name: "Find markers" }, hotspots: { name: "Hotspots" }, interaction: { name: "Interaction" },
    quality: { name: "Check quality" } };
const cells = [
    { id: "p", tool: "prepare", state: "done" },
    { id: "k", tool: "cluster", state: "done", created_at: 1 },
    { id: "u", tool: "umap", state: "failed" },
    { id: "m", tool: "markers", state: "outdated", derived: { switch: { from: "a", to: "b" } } },
    { id: "h", tool: "hotspots", state: "outdated", stale: { derived: "needs_fixing" } },
    { id: "i", tool: "interaction", state: "outdated" },
    { id: "q", tool: "quality", state: "idle" },
];
const wf = { found: [
    { kind: "computed", text: "11 clusters across 100 cells.", cell: "k" },
    { kind: "check", text: "Cluster 3 is tiny.", cell: "k" },
    { kind: "computed", text: "Gone step.", cell: "zz" },
    { kind: "computed", text: "Two.", cell: "i" }, { kind: "computed", text: "Three.", cell: "m" }, { kind: "computed", text: "Four.", cell: "u" } ] };
const suggest = (cell) => cell.id === "k" ? [{ tool: "umap", why: "A map." }, { tool: "markers" }] : [];
const fields = { fields: [
    { name: "method", label: "Method", kind: "segmented", default: "leiden", group: "advanced", choices: [["leiden", "Leiden"]] },
    { name: "resolution", label: "Resolution", kind: "slider", default: 0.6, show_if: { method: "leiden" } },
    { name: "k", label: "Clusters", kind: "number", default: 10, show_if: { method: "kmeans" } },
    { name: "markers", label: "Markers", kind: "markers", default: null },
    { name: "label", label: "Result name", kind: "label", default: null },
    { name: "source", label: "Groups", kind: "column", default: null },
    { name: "split", label: "Split by", kind: "column", default: null, optional: true },
    { name: "fit", label: "Fit on", kind: "segmented", default: "auto", choices: [["auto", "A sample"], ["all", "Every cell"]] },
    { name: "color", label: "Color by", kind: "column", default: null, display: true } ] };
process.stdout.write(JSON.stringify({
    attention: F.attention(cells, tools).map((r) => [r.id, r.index, r.why, r.tone]),
    found: F.found(wf, cells, tools, 3),
    guided: F.nextUp({ guided: true, stage: { id: "s", index: 4, title: "Cell types", summary: "Name cells." } }),
    guidedDone: F.nextUp({ guided: true, stage: null }),
    custom: F.nextUp({ guided: false, cells, suggest, tools }),
    start: F.nextUp({ guided: false, cells: [cells[0]], suggest: () => [], start: [{ id: "x", title: "X" }, { id: "cluster", title: "Clustering" }],
        availability: { x: { enabled: false }, cluster: { enabled: true } }, tools }),
    nothing: F.nextUp({ guided: false, cells: [], suggest }),
    settings: F.settings(fields, { markers: ["CD3", "CD4"] }, { markers: ["CD3", "CD4", "CD8"] },
        { choices: { source: ["leiden", "kmeans"] } }),
    settingsAll: F.settings(fields, { fit: "all" }, { markers: ["CD3", "CD4", "CD8"] }, { choice_defaults: { source: "leiden" } }),
    rail: cells.map((c) => F.railState(c)),
}));
"""


def test_the_summary_parts_from_the_page_and_the_server():
    got = _node(_SUMMARY, str(STATIC / "scimapFollow.js"))
    # Failed, Keep or switch, Needs fixing and Out of date, one row each, in notebook order.
    assert got["attention"] == [["u", 3, "Failed", "failed"], ["m", 4, "Keep or switch", "warn"],
                                ["h", 5, "Needs fixing", "failed"], ["i", 6, "Out of date", "warn"]]
    # The final card's computed lines, of steps still in the notebook, three at most, each with its step.
    assert [(f["cell"], f["index"], f["name"]) for f in got["found"]] == [("k", 2, "Clustering"), ("i", 6, "Interaction"),
                                                                       ("m", 4, "Find markers")]
    assert got["guided"]["label"] == "Step 4 · Cell types" and got["guidedDone"] is None
    # Custom: the first "Suggested next" of the last finished step.
    assert got["custom"]["tool"] == "umap" and got["custom"]["after"] == "k" and got["custom"]["why"] == "A map."
    assert got["start"]["tool"] == "cluster" and got["nothing"] is None
    assert got["rail"] == ["done", "done", "failed", "outdated", "failed", "outdated", "idle"]


def test_a_step_not_run_says_its_main_settings_in_short():
    got = _node(_SUMMARY, str(STATIC / "scimapFollow.js"))
    # Advanced, name and display fields stay in the step; a column left to choose reads the form's default.
    assert got["settings"] == [["Resolution", "0.6"], ["Markers", "2 of 3"], ["Groups", "kmeans"], ["Fit on", "A sample"]]
    assert got["settingsAll"] == [["Resolution", "0.6"], ["Markers", "All 3"], ["Groups", "leiden"], ["Fit on", "Every cell"]]


# -- the server: "found so far" in any mode ---------------------------------------------------------------

RESULTS = {"r_k": {"headline": {"strong": "11 clusters", "rest": " across 100 cells."}},
           "r_c": {"headline": {"strong": "11 groups", "rest": " in 4 images."}}}


def _cell(cid, tool, state="done"):
    return {"id": cid, "tool": tool, "params": {}, "run": {"status": "done", "run_id": f"r_{cid}"}, "state": state,
            "created_at": 1}


def _doc(cells, workflow_state=None):
    return {"id": "nb_follow", "context": {"kind": "dataset", "id": "d", "name": "d", "projects": ["a"]},
            "working": {"path": "/tmp/x.h5ad"}, "cells": cells, "workflow": workflow_state or {"mode": "custom"}}


def test_found_so_far_is_the_final_cards_lines_in_a_custom_notebook(monkeypatch):
    calls = []
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: calls.append(run_id) or RESULTS.get(run_id))
    present = {"r_k"}
    monkeypatch.setattr(store, "cached_runs", lambda nb, ids: {r for r in ids if r in present})
    workflow._FOUND_MEMO.clear()
    cells = [_cell("p", "prepare"), _cell("k", "cluster"), _cell("c", "composition"), _cell("x", "umap", "outdated")]
    doc = _doc(cells)
    shown = workflow.view(doc, WORK, {"cells": cells})
    assert shown["mode"] == "custom"
    assert [(s["kind"], s["text"], s["cell"]) for s in shown["found"]] == [
        ("computed", "11 clusters across 100 cells.", "k"), ("computed", "11 groups in 4 images.", "c")]
    # The same runs answer from the memo: no second read of the results.
    reads = len(calls)
    assert workflow.view(doc, WORK, {"cells": cells})["found"] == shown["found"] and len(calls) == reads
    # A result cached since (the page read it after its run) is read again, not taken from the memo.
    present.add("r_c")
    workflow.view(doc, WORK, {"cells": cells})
    assert len(calls) > reads
    # Nothing done: nothing found.
    assert workflow.view(_doc([_cell("p", "prepare")]), WORK, {"cells": []})["found"] == []


def test_found_so_far_reaches_a_guided_notebook_before_its_final_card(monkeypatch):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: RESULTS.get(run_id))
    monkeypatch.setattr(store, "cached_runs", lambda nb, ids: set(ids))
    workflow._FOUND_MEMO.clear()
    listed = [{"id": "identity", "status": "done", "cells": ["k"]}, {"id": "composition", "status": None, "cells": []}]
    found = workflow.found_so_far(_doc([_cell("k", "cluster")]), WORK, listed, None)
    assert found == [{"kind": "computed", "text": "11 clusters across 100 cells.", "cell": "k"}]
    src = Path(workflow.__file__).read_text(encoding="utf-8")
    view = _between(src, "def view(document, work, bits)", "#: The last few")
    # A finished guide's summary says its card's lines, each in plain words where the step has them.
    assert 'out["found"] = _plainly(document, (out["final"] or {}).get("sentences") or [])' in view
    assert view.count("found_so_far(") == 3


# -- the wiring -----------------------------------------------------------------------------------------------


def test_the_follow_is_measured_by_observers_not_scroll_handlers():
    follow = _js("scimapFollow.js")
    assert follow.count("new IntersectionObserver(") == 4
    assert '"scroll"' not in follow and "addEventListener(\"scroll\"" not in follow
    # No layout read on the observers' hot path but the scrollable check, read inside their callbacks.
    assert "getBoundingClientRect" not in _between(follow, "onArea(entries) {", "/** The person is in the sidebar")
    plugin = (STATIC.parent / "__init__.py").read_text(encoding="utf-8")
    assert plugin.index('"scimapFollow.js"') < plugin.index('"scimapInspector.js"')


def test_the_workspace_drives_the_follow_and_the_old_steps_list_is_gone():
    work = _js("scimapWorkspace.js")
    shell = _between(work, "renderShell() {", "// -- Prepare's guided setup")
    assert "new window.ScimapFollow.Follow(this)" in shell and "this.follow.attach(this.main, this.column)" in shell
    assert "if (this.follow) this.follow.sync();" in _between(work, "paintColumn() {", "// BEGINNER-13: a finished guided")
    assert "this.follow.unpin();" in _between(work, "key(e) {", "if (e.key === \"/\"")
    assert "this.follow.pinTo(cellId, panelId)" in _between(work, "inspect(cellId, panelId, section) {", "readHelp(cellId) {")
    assert "if (this.follow) { this.follow.goTo(id); return; }" in work
    assert "if (this.follow) { this.follow.destroy(); this.follow = null; }" in _between(work, "clear() {", "header(kind, options) {")
    insp = _js("scimapInspector.js")
    # No Steps list, view counts or "Select a plot" hint: the rail and the step in view replace them.
    for gone in ("sm-insp-step-n", "sm-insp-steps", "Select a plot to customize it", "nbAcc", '"Steps"'):
        assert gone not in insp
    summary = _between(insp, "paintSummary(nb) {", "sumSection(id, title, content, sub) {")
    assert "window.ScimapFollow.summary(this.ctx)" in summary
    assert "runAll" not in summary  # the top bar's own button is the one
    assert "this.ctx.guideButton" in summary
    # The data row is the top bar's own picker.
    assert "this.ctx.pickData(e.currentTarget)" in insp and "dataEntry: () => this.dataEntry()" in work
    assert "pickData: (anchor) => this.pickData(anchor)" in work


def test_the_rail_is_accessible_and_wears_no_blue():
    follow = _js("scimapFollow.js")
    rail = _between(follow, "class Rail {", "// -- following")
    assert '"aria-label": "Steps"' in rail and '"aria-label": "Step " + num' in rail and '"aria-current", "step"' in rail
    assert "this.root.hidden = cells.length <= 1;" in rail
    css = _js("scimap.css")
    block = css[css.index("/* -- the rail: one mark per step"):css.index("@keyframes sm-rail-pulse")]
    assert "--sm-run-ink" not in block and not re.search(r"#0369a1|#2563eb|#3b82f6|blue", block)
    assert ".sm-rail-step:focus-visible { box-shadow: 0 0 0 2px rgba(58, 68, 89, 0.28); }" in block
    assert "position: sticky" in block and "top: 50%" in block and "height: 0" in block
    pin = css[css.index(".sm-insp-pin {"):css.index("/* -- the crossfade")]
    assert "border-radius: var(--sm-ui-radius)" in pin
    # The state dot in the step card: a running step pulses in ink, never the old blue.
    assert ".sm-insp-step-state.is-running { border-color: var(--sm-ui-mark);" in css


def test_the_crossfade_lays_the_old_content_over_the_new():
    insp = _js("scimapInspector.js")
    swap = _between(insp, "swap(fade, render) {", "dropGhost() {")
    assert "prefers-reduced-motion" in swap and 'h("div.sm-insp-ghost"' in swap and "render();" in swap
    paint = _between(insp, "paint() {", "// -- the crossfade")
    assert "const fade = this.shownId !== null && id !== this.shownId;" in paint
    css = _js("scimap.css")
    assert ".sm-insp-ghost.is-out { opacity: 0; }" in css


def test_the_sidebar_holds_while_it_is_in_use():
    busy = _between(_js("scimapFollow.js"), "busy() {", "apply(id, force) {")
    assert "root.contains(act)" in busy and 'root.matches(":hover")' in busy
    assert ".is-open:not(.sm-ui-acc)" in busy


# -- the step head's result-name chip ------------------------------------------------------------------------


def test_a_cut_result_name_chip_gives_way_and_keeps_its_name_in_a_tooltip():
    cells = _js("scimapCells.js")
    assert "const CHIP_MIN = 56;" in cells and "function codeChip(text) {" in cells
    assert "parts.push(codeChip(label));" in cells and "codeChip(ctx.work.file)" in cells
    assert 'el.toggleAttribute("data-tooltip", el.scrollWidth > el.clientWidth + 1)' in cells
    assert 'h("span.sm-code-chip", null, label)' not in cells
    css = _js("scimap.css")
    assert ".sm-cell-head .sm-code-chip.is-cramped {" in css


_ADDED = _PRELUDE + r"""
let shown = null;
const cells = ["a", "b"].map((id) => ({ id, tool: "umap" }));
const ws = { view: { notebook: { cells } }, inspector: { root: { isConnected: false }, setPinned() {} } };
const f = Object.create(F.Follow.prototype);
Object.assign(f, { ws, pin: { cell: "a", panel: "p" }, lead: null, applied: "a", atTop: false, line: new Set(["a"]), band: new Set(["a"]),
    visible: new Map([["a", 200]]), nodes: new Map(), main: null, rail: { mark() {} }, show() { shown = this.target().id; } });
const seen = (id, on) => { const target = {}; f.nodes.set(id, target); f.idOf = () => id; f.onArea([{ target, isIntersecting: on, intersectionRect: { height: 90 } }]); };
f.lookAt("b");
const added = shown;
const press = (id) => f.press({ target: { closest: (s) => (s === "[data-cell]" ? { dataset: { cell: id } } : null) } });
f.nodes.set("b", {}); press("b");      // a click on its settings
const worked = f.decideNow();
seen("b", false);                       // first measured, below the fold: it still holds
const below = f.decideNow();
seen("b", true); seen("b", false);      // seen, then scrolled away: the sidebar follows the line again
process.stdout.write(JSON.stringify({ added, pin: f.pin, worked, below, gone: f.decideNow() }));
process.exit(0);
"""


def test_a_step_just_added_is_the_one_the_sidebar_shows():
    got = _node(_ADDED, str(STATIC / "scimapFollow.js"))
    assert got == {"added": "b", "pin": None, "worked": "b", "below": "b", "gone": "a"}
    ws = _js("scimapWorkspace.js")
    assert "this.follow.lookAt(cellId)" in _between(ws, "        stage(cellId) {", "startingRun(cellId) {")
