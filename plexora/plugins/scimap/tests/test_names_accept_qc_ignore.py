"""Two owner reports from 12-06.

Name groups: an accepted suggestion becomes the field's typed value and stays it. The fields were right as
accepted, but a view that left the server before the save landed (a poll while a step ran, the focus check,
another op's answer) and the step was drawn again from it: the names were saved while every field showed the
suggestion as its placeholder again, and the next accept sent the older names. The page now lays its unsaved
settings over every view that arrives (Workspace.keepUnsaved); Accept suggestions fills the fields in place.

Check quality: "Ignore" keeps every cell and stops the "Includes N flagged cells" reminders after it, for
that run only. The flag column stays in the data and the leave-out stays on offer (notebooks.flags_ignored).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import notebooks, store, workflow
from plexora.plugins.scimap.server.adapter import RunError

STATIC = Path(__file__).resolve().parents[1] / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


# A small DOM: enough of one for the real h(), U.combo and the step's tables.
_DOM = r"""
const fs = require("fs");
class Node_ {
    constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {};
        this.style = {}; this.dataset = {}; this._cls = new Set(); this.parentNode = null;
        this.disabled = false; this.hidden = false; this.checked = false; }
    get className() { return [...this._cls].join(" "); }
    set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
    get classList() { const s = this._cls; return { add: (...c) => c.forEach((x) => s.add(x)), remove: (...c) => c.forEach((x) => s.delete(x)),
        contains: (c) => s.has(c), toggle: (c, f) => { const on = f === undefined ? !s.has(c) : Boolean(f); if (on) s.add(c); else s.delete(c); return on; } }; }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    get value() { return this._value !== undefined ? this._value : (this.attrs.value || ""); }
    set value(v) { this._value = String(v); }
    get placeholder() { return this.attrs.placeholder || ""; }
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; }
    append(...cs) { cs.flat(Infinity).forEach((c) => { if (c !== null && c !== undefined) this.appendChild(typeof c === "string" ? new Text_(c) : c); }); }
    removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; }
    replaceChildren(...cs) { this.children.slice().forEach((c) => this.removeChild(c)); this.append(...cs); }
    remove() { if (this.parentNode) this.parentNode.removeChild(this); }
    get textContent() { return this.children.map((c) => c.textContent).join(""); }
    set textContent(v) { this.children.forEach((c) => { c.parentNode = null; }); this.children = []; if (v) this.appendChild(new Text_(String(v))); }
    set innerHTML(v) { this.textContent = ""; }
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
    removeEventListener() {}
    fire(t, ev) { (this.listeners[t] || []).forEach((f) => f(Object.assign({ preventDefault() {}, stopPropagation() {},
        currentTarget: this, target: this }, ev || {}))); }
    click() { if (!this.disabled) this.fire("click"); }
    matches(sel) {
        const [tag, ...cls] = sel.split(".");
        return (!tag || this.tagName === tag.toUpperCase()) && cls.every((c) => this._cls.has(c));
    }
    querySelectorAll(sel) {
        const out = [];
        if (sel.startsWith(":scope > ")) { const s = sel.slice(9); return this.children.filter((c) => c.matches && c.matches(s)); }
        const walk = (n) => n.children.forEach((c) => { if (c.matches && c.matches(sel)) out.push(c); if (c.children) walk(c); });
        walk(this);
        return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    closest(sel) { let n = this; while (n) { if (n.matches && n.matches(sel)) return n; n = n.parentNode; } return null; }
    get isConnected() { return false; }
    get offsetWidth() { return 200; }
    focus() { document.activeElement = this; }
    select() {}
    scrollIntoView() {}
    getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
}
class Text_ extends Node_ { constructor(t) { super("#text"); this.data = t; } get textContent() { return this.data; } matches() { return false; } }
global.Node = Node_;
global.document = { createElement: (t) => new Node_(t), createTextNode: (t) => new Text_(t), activeElement: null,
    querySelector: () => null, body: new Node_("body"), addEventListener() {}, removeEventListener() {} };
global.window = { ScimapIcons: { el: () => new Node_("span") }, matchMedia: () => ({ matches: false }), addEventListener() {},
    removeEventListener() {}, dispatchEvent() {}, innerWidth: 1200, innerHeight: 900, localStorage: { getItem: () => null, setItem() {} },
    sessionStorage: { getItem: () => null, setItem() {} } };
global.requestAnimationFrame = (f) => f();
const load = (p) => require("vm").runInThisContext(fs.readFileSync(p, "utf8"), { filename: p });
const text = (n) => n.textContent.trim();
const find = (root, sel, words) => root.querySelectorAll(sel).find((b) => text(b) === words);
"""

_NAMES = _DOM + r"""
load(process.argv[1]); load(process.argv[2]); load(process.argv[3]);
const U = window.ScimapUi;
U.names.take("leiden", [
    { cluster: "0", name: "B cell", tier: "high", candidates: [{ name: "B cell", confidence: 0.9 }] },
    { cluster: "1", name: "T cell (likely)", tier: "likely", candidates: [{ name: "T cell", confidence: 0.6 }] },
    { cluster: "2", name: "Epithelial", tier: "high", candidates: [{ name: "Epithelial", confidence: 0.9 }] },
    { cluster: "3", name: "Macrophage (likely)", tier: "likely", candidates: [{ name: "Macrophage", confidence: 0.5 }] },
    { cluster: "4", name: "Smooth muscle cell", tier: "high", candidates: [{ name: "Smooth muscle cell", confidence: 0.9 }] }]);
const cell = { id: "n", tool: "name_groups", params: { source: "leiden", names: {} } };
const saved = [];
// The step footer's slot for the table's own actions (compact steps: Accept suggestions sits beside Save names).
const local = { nameActs: new Node_("span") };
const ctx = { nb: { cells: [cell] }, local: () => local, colorOf: () => () => "#000", rerender() { saved.push("redraw"); },
    run() {}, setParams: (id, params, now) => { Object.assign(cell.params, params); saved.push({ names: Object.assign({}, params.names), now: Boolean(now) }); } };
const summary = { groups: ["0", "1", "2", "3", "4"].map((id) => ({ id, count: 100 })), top_markers: [] };
const draw = () => window.ScimapCells.nameTable(cell, ctx, summary, local, "leiden");
const rowsOf = (table) => table.querySelectorAll("div.sm-annot-row").filter((r) => !r.classList.contains("is-head"));
const read = (table) => rowsOf(table).map((r) => {
    const input = r.querySelector("input.sm-ui-combo-input");
    const combo = r.querySelector("div.sm-ui-combo");
    return { value: input.value, placeholder: input.placeholder, typed: combo.classList.contains("has-value"),
             status: text(r.querySelector("span.sm-annot-status").querySelector(":scope > span")) };
});
let table = draw();
const before = read(table);
const input = (i) => rowsOf(table)[i].querySelector("input.sm-ui-combo-input");
// The check at the field's right.
rowsOf(table)[0].querySelector("button.sm-ui-combo-accept").click();
const afterCheck = read(table)[0];
const savedCheck = saved[saved.length - 1];
// Enter, then Tab, in an empty field with a suggestion.
input(1).fire("keydown", { key: "Enter", shiftKey: false });
const afterEnter = read(table)[1];
input(3).fire("keydown", { key: "Tab", shiftKey: false });
const afterTab = read(table)[3];
// The footer's Accept suggestions: the sure ones still empty, in place.
const all = find(local.nameActs, "button.sm-btn", "Accept suggestions");
const redraws = saved.filter((s) => s === "redraw").length;
all.click();
const afterBulk = read(table);
const savedBulk = saved[saved.length - 1];
// Drawn again from the step's settings: every name is the field's value.
table = draw();
process.stdout.write(JSON.stringify({ before, afterCheck, savedCheck, afterEnter, afterTab, afterBulk, savedBulk,
    bulkDisabled: all.disabled, bulkRedrew: saved.filter((s) => s === "redraw").length > redraws, redrawn: read(table) }));
"""


def test_every_accept_makes_the_suggestion_the_fields_typed_value_and_saves_it():
    got = _node(_NAMES, str(STATIC / "scimapApi.js"), str(STATIC / "scimapUi.js"), str(STATIC / "scimapCells.js"))
    assert [r["value"] for r in got["before"]] == [""] * 5
    assert got["before"][0]["placeholder"] == "B cell" and got["before"][0]["status"] == "Unlabeled"
    for row, name in ((got["afterCheck"], "B cell"), (got["afterEnter"], "T cell (likely)"),
                      (got["afterTab"], "Macrophage (likely)")):
        assert row == {"value": name, "placeholder": name, "typed": True, "status": "Labeled"}
    assert got["savedCheck"]["names"] == {"0": "B cell"}
    # Bulk: the high-tier rows still empty (2, 4) take their names in place, without a redraw.
    assert [r["value"] for r in got["afterBulk"]] == ["B cell", "T cell (likely)", "Epithelial", "Macrophage (likely)",
                                                      "Smooth muscle cell"]
    assert all(r["typed"] and r["status"] == "Labeled" for r in got["afterBulk"])
    assert got["savedBulk"] == {"names": {"0": "B cell", "1": "T cell (likely)", "2": "Epithelial",
                                          "3": "Macrophage (likely)", "4": "Smooth muscle cell"}, "now": True}
    assert got["bulkDisabled"] is True and got["bulkRedrew"] is False
    assert [r["value"] for r in got["redrawn"]] == [r["value"] for r in got["afterBulk"]]
    assert all(r["typed"] for r in got["redrawn"])


_OWN = _DOM + r"""
load(process.argv[1]); load(process.argv[2]); load(process.argv[3]);
const run = (ids, names) => {
    const cell = { id: "n", tool: "name_groups", params: { source: "phenotype", names } };
    const local = { nameActs: new Node_("span") };
    const ctx = { nb: { cells: [cell] }, local: () => local, colorOf: () => () => "#000", rerender() {}, run() {},
        setParams: (id, params) => Object.assign(cell.params, params) };
    const table = window.ScimapCells.nameTable(cell, ctx, { groups: ids.map((id) => ({ id, count: 5 })), top_markers: [] }, local, "phenotype");
    const fields = table.querySelectorAll("input.sm-ui-combo-input").map((i) => i.placeholder);
    const all = find(local.nameActs, "button.sm-btn", "Accept all");
    if (all) all.click();
    return { fields, button: Boolean(all), names: cell.params.names, inferred: /inferred/i.test(table.textContent) };
};
const types = ["B cell", "CD8 T cell", "CD8 T cell (likely)", "Unknown"];
for (let i = 0; i < 12; i += 1) types.push("Type " + "abcdefghijkl"[i]);
process.stdout.write(JSON.stringify({ types: run(types, { "B cell": "My B" }), numbers: run(["0", "1"], {}), words: run(["Cluster 1", "Cluster 2"], {}) }));
"""


def test_groups_that_are_cell_types_can_all_be_accepted_as_they_are():
    """After Cell types from gates nothing could be accepted (owner, 2027-01-02): each type is offered its own
    name, a likely one its type's; a name typed stays; rows not drawn yet are filled too."""
    got = _node(_OWN, str(STATIC / "scimapApi.js"), str(STATIC / "scimapUi.js"), str(STATIC / "scimapCells.js"))
    types = got["types"]
    assert types["button"] and types["fields"][1:4] == ["CD8 T cell", "CD8 T cell", "Enter a name"]
    assert types["names"]["B cell"] == "My B" and types["names"]["CD8 T cell (likely)"] == "CD8 T cell"
    assert types["names"]["Type l"] == "Type l" and "Unknown" not in types["names"] and not types["inferred"]
    assert not got["numbers"]["button"] and not got["words"]["button"]


_RACE = _DOM + r"""
load(process.argv[1]); load(process.argv[2]);
const W = window.ScimapWorkspace.Workspace;
const ws = Object.create(W.prototype);
const viewWith = (names) => ({ notebook: { revision: 3, cells: [{ id: "n", tool: "name_groups", params: { source: "leiden", names } }] } });
Object.assign(ws, { pending: new Map(), locals: new Map(), cellNodes: new Map(), signatures: new Map(), view: viewWith({}), destroyed: false,
    setSaving() {}, refreshDefaultLabel() {}, followDataCurrent() {}, refusal() {} });
const names = () => JSON.stringify(ws.view.notebook.cells[0].params.names);
const answers = [];
ws.patchOps = (ops) => new Promise((resolve) => answers.push(() => resolve({ view: viewWith(ops[0].params.names) })));
// 1. Accepted, waiting for its save: a poll's view (no names) lands.
ws.setParams("n", { names: { "0": "B cell" } });
clearTimeout(ws.flushTimer);
ws.apply(viewWith({}));
const queued = names();
// 2. The save is on the wire: another view without it lands.
const flushing = ws.flush();
ws.apply(viewWith({}));
const onTheWire = names();
// 3. Another accept while the first save is out; the answer to the first lands.
ws.setParams("n", { names: { "0": "B cell", "2": "Epithelial" } });
clearTimeout(ws.flushTimer);
answers.shift()();
flushing.then(async () => {
    const afterFirst = names();
    const second = ws.flush();
    await new Promise((r) => setTimeout(r, 0));
    answers.shift()();
    await second;
    process.stdout.write(JSON.stringify({ queued, onTheWire, afterFirst, saved: names(), inflight: ws.inflight || null }));
});
"""


def test_a_view_that_arrives_before_the_save_never_puts_the_suggestion_back():
    got = _node(_RACE, str(STATIC / "scimapApi.js"), str(STATIC / "scimapWorkspace.js"))
    assert json.loads(got["queued"]) == {"0": "B cell"}
    assert json.loads(got["onTheWire"]) == {"0": "B cell"}
    assert json.loads(got["afterFirst"]) == {"0": "B cell", "2": "Epithelial"}
    assert json.loads(got["saved"]) == {"0": "B cell", "2": "Epithelial"} and got["inflight"] is None


def test_every_view_the_page_takes_keeps_its_unsaved_settings():
    ws = _js("scimapWorkspace.js")
    assert "this.view = this.keepUnsaved(view);" in ws  # apply: polls, the focus check, ops, runs
    assert "this.view = this.keepUnsaved(answer.view);" in ws  # a PATCH answer, loadView, a quiet op
    assert "this.view = answer.view;" not in ws and "this.view = a.view;" not in ws


# -- Check quality: ignore the flags ----------------------------------------------------------------------------------


def _doc():
    quality = {"id": "q", "tool": "quality", "params": {},
               "run": {"status": "done", "run_id": "rq", "effective": {"label": "spatialOutlier"}}}
    later = {"id": "c", "tool": "cluster", "params": {}}
    doc = {"id": "nb_q", "working": {"path": "/tmp/w.h5ad", "n_cells": 35000},
           "cells": [{"id": "p", "tool": "prepare", "params": {}}, quality, later]}
    return doc, quality, later


@pytest.fixture
def flagged(monkeypatch):
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"flagged": 3294} if run_id in ("rq", "rq2") else None)


def test_ignore_flags_silences_the_steps_after_and_undo_brings_them_back(flagged):
    doc, quality, later = _doc()
    assert notebooks.scope_note(doc, later)["text"] == "Includes 3,294 flagged cells."
    notebooks._apply(doc, {"op": "ignore_flags", "id": "q", "ignore": True})
    assert quality["flags_ignored"] == "rq", "stored in the notebook, keyed to that run"
    assert notebooks.flags_ignored(doc, quality) is True
    assert notebooks.scope_note(doc, later) is None, "no strip, no head chip"
    # Nothing is deleted and the QC review stays open to decide.
    assert notebooks.review_status(doc, quality)["state"] == "open"
    notebooks._apply(doc, {"op": "ignore_flags", "id": "q", "ignore": False})
    assert "flags_ignored" not in quality
    assert notebooks.scope_note(doc, later)["text"] == "Includes 3,294 flagged cells."


def test_a_new_check_quality_run_asks_again(flagged):
    doc, quality, later = _doc()
    notebooks._apply(doc, {"op": "ignore_flags", "id": "q"})
    assert notebooks.scope_note(doc, later) is None
    quality["run"] = {"status": "done", "run_id": "rq2", "effective": {"label": "spatialOutlier"}}
    assert notebooks.flags_ignored(doc, quality) is False
    assert notebooks.scope_note(doc, later)["text"] == "Includes 3,294 flagged cells."


def test_a_leave_out_wins_over_ignored_flags(flagged):
    doc, quality, later = _doc()
    notebooks._apply(doc, {"op": "ignore_flags", "id": "q"})
    doc["cells"].insert(2, {"id": "s", "tool": "subset", "params": {"where": {"spatialOutlier": ["keep"]}}})
    assert notebooks.flags_ignored(doc, quality) is False


def test_only_a_finished_check_quality_has_flags_to_ignore():
    doc, quality, later = _doc()
    with pytest.raises(RunError):
        notebooks._apply(doc, {"op": "ignore_flags", "id": "c"})
    quality["run"]["status"] = "running"
    with pytest.raises(RunError):
        notebooks._apply(doc, {"op": "ignore_flags", "id": "q"})
    # A choice about the page's reminders, never refused as a stale settings change.
    assert "ignore_flags" in notebooks._LAYOUT_OPS


def test_the_check_line_stops_warning_once_the_flags_are_ignored(flagged):
    doc, quality, _later = _doc()
    body = {"n_cells": 10000, "flagged": 3000}
    assert workflow.check_line("quality", body, doc, quality)["tone"] == "warn"
    notebooks._apply(doc, {"op": "ignore_flags", "id": "q"})
    line = workflow.check_line("quality", body, doc, quality)
    assert line["tone"] == "ok" and line["text"].startswith("Flags ignored.")
    # The step's view says yes or no for this run (an older run's id never reaches the page).
    view_cell = {**quality, "flags_ignored": True}
    assert notebooks.flags_ignored(doc, view_cell) is True
    assert notebooks.flags_ignored(doc, {**view_cell, "run": {**quality["run"], "run_id": "rq2"}}) is True
    assert notebooks.flags_ignored(doc, {**quality, "flags_ignored": "rq0"}) is False
    src = Path(notebooks.__file__).read_text(encoding="utf-8")
    assert 'out.pop("flags_ignored", None)\n    if flags_ignored(document, cell):\n        out["flags_ignored"] = True' in src


_CARD = _DOM + r"""
load(process.argv[1]); load(process.argv[2]);
const opened = [];
const ctx = { ws: { id: "ws" }, local: () => ({}) };
window.ScimapSheet = null;
const body = { flagged: 4119, n_cells: 35000 };
const said = (status) => {
    const cell = { id: "q", tool: "quality", state: "done", run: { run_id: "rq" }, review_status: status };
    const card = window.ScimapQc.card(cell, ctx, body, () => null);
    const go = card.querySelector("button.sm-qr-card-go");
    return { text: text(card), go: text(go), guide: go.getAttribute("data-guide") };
};
process.stdout.write(JSON.stringify({
    open: said({ state: "open", reviewed: 0 }),
    draft: said({ state: "draft", reviewed: 3 }),
    applied: said({ state: "applied", subset: "s", kept: 30881, out: 5, kept_findings: 4 }),
    kept: said({ state: "applied", subset: null, out: 0, kept_findings: 9 }),
    stale: said({ state: "stale" }),
}));
"""


def test_check_quality_card_says_where_its_review_stands_and_opens_it():
    """The step's card is one count, the review's state and the one way into it (the old leave-out bar is gone)."""
    got = _node(_CARD, str(STATIC / "scimapApi.js"), str(STATIC / "scimapQc.js"))
    assert got["open"]["text"].startswith("4,119 of 35,000 cells flagged · 11.8% · nothing deleted")
    assert got["open"]["go"] == "Review findings" and got["open"]["guide"] == "quality.review"
    assert "3 findings reviewed · nothing applied yet" in got["draft"]["text"] and got["draft"]["go"] == "Continue review"
    assert "Passed quality · 30,881 cells · 5 findings excluded, 4 kept" in got["applied"]["text"]
    assert got["applied"]["go"] == "Review again"
    assert "every finding kept, every cell stays" in got["kept"]["text"]
    assert "Ran again: your decisions carry over" in got["stale"]["text"]
    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert "function followups(" not in cells and "leaveOutWords" not in cells


def test_the_steps_after_redraw_when_the_note_goes():
    ws = _js("scimapWorkspace.js")
    sig = ws[ws.index("        signature(cell) {"):ws.index("        workflowKey() {")]
    assert "cell.flags_ignored || null, cell.scope_note ? cell.scope_note.text : null" in sig
