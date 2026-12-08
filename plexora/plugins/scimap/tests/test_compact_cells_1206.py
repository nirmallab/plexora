"""The compact step (owner, 2026-12-06): every step's one footer (`stepBar`), its action-specific primary
(`tools.run_label`), Skip step in a guided analysis only, Reset defaults on the More settings line."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.server import modes, tools

STATIC = Path(__file__).resolve().parents[1] / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


# -- the primary says what it does ------------------------------------------------------------------------------


def test_run_labels_name_the_action():
    assert tools.run_label("cluster", "Clustering") == "Run clustering"
    assert tools.run_label("celltypes", "Cell types from gates") == "Run phenotyping"
    assert tools.run_label("umap", "UMAP") == "Generate UMAP"
    assert tools.run_label("markers", "Find markers") == "Find markers"
    assert tools.run_label("name_groups", "Name groups") == "Save names"
    # An acronym keeps its capitals; an unknown tool reads "Run <name>".
    assert tools.run_label("pca", "PCA & neighbors") == "Run PCA & neighbors"
    assert tools.run_label("interaction", "Cell–cell interaction") == "Run cell–cell interaction"
    assert tools.run_label("nothing", "") == "Run"
    # Every override names a tool that exists.
    assert set(tools.RUN_LABELS) <= set(tools.TOOLS)


def test_every_tool_in_the_catalogue_carries_its_run_label():
    rows = [t for c in tools.describe() for t in c["tools"]]
    assert rows and all(t["run_label"] == tools.run_label(t["id"], t["name"]) for t in rows)
    # The per-notebook catalogue keeps it, in either kind of data (a renamed tool follows its new name).
    for mode in ("imaging", "st-cell"):
        listed = [t for c in modes.catalog({"facts": {"mode": mode}}) for t in c["tools"] if "fields" in t and t["id"] in tools.TOOLS]
        assert listed and all(t.get("run_label") for t in listed)


# -- one footer ------------------------------------------------------------------------------------------------

_CELLS = r"""
const mk = (tag, attrs, ...kids) => {
    const node = { tag, attrs: Object.assign({}, attrs || {}), kids: kids.flat(Infinity).filter((k) => k != null && k !== false),
        setAttribute(k, v) { this.attrs[k] = v; }, append(...more) { this.kids.push(...more.flat(Infinity).filter((k) => k != null)); } };
    return node;
};
const text = (n) => n == null ? "" : typeof n === "string" ? n : (n.kids || []).map(text).join("");
const all = (n, cls, out = []) => { if (n && typeof n === "object") { if (n.tag.includes(cls)) out.push(n); (n.kids || []).forEach((k) => all(k, cls, out)); } return out; };
global.window = { ScimapDom: { h: mk, icon: () => null, iconButton: () => null, n: String, pct: String, seconds: String, clock: String, tildePath: String,
    button: (label, o) => mk("button.sm-btn" + ((o || {}).kind ? ".sm-btn-" + o.kind : ""), { onclick: (o || {}).onclick }, label) },
    ScimapKit: { VIEW_IN_TISSUE: "View in tissue", STATES: {} } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const C = window.ScimapCells;
const cell = { id: "k", tool: "cluster", state: "idle" };
let skipped = 0;
const guided = { stepInfo: () => ({ index: 3, total: 10, done: 2, of: 8, next: "Cluster annotation", skip: () => { skipped += 1; } }) };
const custom = { stepInfo: () => null };
const run = C.runButton(C.actionLabel({ name: "Clustering", run_label: "Run clustering" }), () => null);
const bar = C.stepBar(cell, guided, { primary: run, hint: "" });
all(bar, "sm-stepbar-skip")[0].attrs.onclick();
const plain = C.stepBar(cell, custom, { primary: run });
const busy = C.stepBar(Object.assign({}, cell, { state: "running" }), guided, { primary: run, next: false });
process.stdout.write(JSON.stringify({
    classes: bar.tag,
    step: text(all(bar, "sm-stepbar-step")[0]),
    next: text(all(bar, "sm-stepbar-next")[0]),
    track: all(bar, "sm-stepbar-fill")[0].attrs.style.width,
    skip: text(all(bar, "sm-stepbar-skip")[0]),
    skipped,
    last: text(bar.kids[bar.kids.length - 1]),
    dataRun: "data-run" in run.attrs,
    custom: [all(plain, "sm-stepbar-where").length, all(plain, "sm-stepbar-skip").length, text(plain.kids[plain.kids.length - 1])],
    running: [all(busy, "sm-stepbar-next").length, all(busy, "sm-stepbar-skip").length],
    labels: [C.actionLabel({ name: "UMAP" }), C.actionLabel({ name: "Spatial distance" }), C.actionLabel(null)],
}));
"""


def test_the_footer_holds_the_step_what_follows_skip_and_the_primary():
    got = _node(_CELLS, str(STATIC / "scimapCells.js"))
    assert got["classes"] == "div.sm-run-row.sm-stepbar.is-guided"
    assert got["step"] == "Step 3 of 10" and got["next"] == "Next: Cluster annotation"
    assert got["track"] == "25.0%"
    assert got["skip"] == "Skip step" and got["skipped"] == 1
    # The primary is last, bottom-right, and the page finds it by `data-run`.
    assert got["last"] == "Run clustering" and got["dataRun"] is True
    # Custom analysis: no step, no progress, no Skip; the primary stays.
    assert got["custom"] == [0, 0, "Run clustering"]
    # A running step: no "Next" and no Skip.
    assert got["running"] == [0, 0]
    assert got["labels"] == ["Run UMAP", "Run spatial distance", "Run"]


def test_every_state_draws_the_shared_footer():
    cells = _js("scimapCells.js")
    step = cells[cells.index("function renderStep(cell, ctx)"):]
    # Running: the progress line, then the footer with Stop and "Running…"; its Cancel row is the footer's Stop.
    assert "section.append(progress(cell, ctx), runningBar(cell, ctx))" in step
    assert "ScimapProgress.line(cell, ctx, { actions: false })" in cells
    # Failed: Retry is the footer's primary unless the refusal is a choice to make first.
    assert "if (retryInBar(cell, ctx)) section.append(failedBar(cell, ctx))" in step
    bar = cells[cells.index("function failedBar(cell, ctx)"):cells.index("function failure(cell, ctx)")]
    assert 'runButton("Retry"' in bar and "failSettings(cell, ctx)" in bar
    # The refusal block then holds no Retry, Settings or note of its own, and no second primary.
    assert 'err.code === "too_few_samples" || inBar ? null : () => ctx.run(cell.id)' in cells
    assert "quietAction: inBar," in cells and "o.retry || o.quietAction ? null" in _js("scimapError.js")
    # Done: the footer (View in tissue, Rerun) sits under the result, at the bottom of the card (owner, 2026-12-06,
    # tests/test_footer_below_1206.py); the old result foot is gone.
    assert step.index("section.append(doneBar(cell, ctx") > step.index('h("div.sm-result"')
    assert "function resultFoot" not in cells and "function runRow" not in cells
    # Name groups' Save names is the footer's primary too.
    assert "const save = runButton(actionLabel(ctx.tools[cell.tool])" in cells
    # The page and the guide find the primary by `data-run`, whatever its words.
    assert '"[data-run]:not(:disabled)"' in _js("scimapWorkspace.js")
    assert '"[data-run]:not(:disabled)"' in _js("scimapGuide.js")


def test_reset_defaults_is_a_text_action_on_the_more_settings_line():
    cells = _js("scimapCells.js")
    form = cells[cells.index("function form(cell, ctx, opts)"):cells.index("function confirmStrip")]
    assert '"Reset defaults"' in form and 'op: "reset_params"' in form
    assert 'h("div.sm-folds", null, moreSlot, adv, reset)' in form
    assert '"Reset to defaults"' not in cells
    css = _js("scimap.css")
    assert ".sm-folds .sm-folds-reset { order: 3; margin-left: auto; }" in css
    # Advanced carries the sliders mark beside More settings (the owner's mock-up).
    assert 'icon("sliders", "xs"), "Advanced"' in _js("scimapAdvanced.js")


def test_a_field_help_is_one_line_with_the_rest_on_hover():
    got = _node(r"""
const mk = (tag, attrs, ...kids) => ({ tag, attrs: Object.assign({}, attrs || {}), kids, setAttribute(k, v) { this.attrs[k] = v; } });
global.window = { ScimapDom: { h: mk, icon: () => null, button: () => null, iconButton: () => null }, ScimapKit: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8").replace("return { render,", "return { helpLine, render,"));
const H = window.ScimapCells.helpLine;
const a = H("x", "Higher resolution → more clusters. 0.6 suits most panels.");
const b = H("y", "Short help.");
process.stdout.write(JSON.stringify([a.kids[0], a.attrs["data-tooltip"], a.tag, b.kids[0], b.attrs["data-tooltip"]]));
""", str(STATIC / "scimapCells.js"))
    assert got == ["Higher resolution → more clusters", "Higher resolution → more clusters. 0.6 suits most panels.",
                   "span.sm-form-help.is-line", "Short help.", None]


# -- Skip step: guided only, reversible ---------------------------------------------------------------------------

_FLOW = r"""
const fs = require("fs");
const h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k != null && k !== false) });
global.window = { ScimapDom: { h, icon: () => null, button: (label) => h("button.sm-btn", null, label), iconButton: () => null },
    ScimapKit: { STATES: { done: { word: "Done" }, outdated: { word: "Out of date" }, running: { word: "Running" }, failed: { word: "Failed" } } } };
global.requestAnimationFrame = () => 0;
eval(fs.readFileSync(process.argv[1], "utf8"));
const F = window.ScimapWorkflow;
const stages = [
  { id: "prepare", index: 1, title: "Prepare the data", status: "done", cells: ["p"], tool: "prepare" },
  { id: "quality", index: 2, title: "Check quality", status: "done", cells: ["q"], tool: "quality" },
  { id: "identity", index: 3, title: "Clustering", status: "current", cells: ["k"], tool: "cluster" },
  { id: "names", index: 4, title: "Cluster annotation", status: "locked", cells: [], tool: "name_groups" },
];
const ws = { view: { workflow: { mode: "guided", status: "active", stages, progress: { done: 2, total: 8 } },
                     notebook: { cells: [{ id: "p" }, { id: "q", tool: "quality" }, { id: "k", tool: "cluster" }] } } };
const cur = F.stepInfo(ws, { id: "k", tool: "cluster" });
const done = F.stepInfo(ws, { id: "q", tool: "quality" });
const prep = F.stepInfo(ws, { id: "p", tool: "prepare" });
const custom = F.stepInfo({ view: { workflow: { mode: "custom", stages: [] } } }, { id: "k", tool: "cluster" });
process.stdout.write(JSON.stringify({
    cur: [cur.index, cur.total, cur.done, cur.of, cur.next, typeof cur.skip],
    done: [done.index, done.next, done.skip], prep: prep.skip, custom,
    foot: F.stepFoot(ws, { id: "k", tool: "cluster" }),
}));
"""


def test_skip_is_offered_on_a_guided_step_not_yet_resolved_and_never_in_custom():
    got = _node(_FLOW, str(STATIC / "scimapWorkflow.js"))
    assert got["cur"] == [3, 4, 2, 8, "Cluster annotation", "function"]
    # A done step says where it stands, without Next or Skip (the Next block under it says what follows).
    assert got["done"] == [2, None, None]
    # Prepare cannot be skipped (workflow.apply refuses it too); Custom analysis has no guided footer at all.
    assert got["prep"] is None and got["custom"] is None
    # The old in-card skip bar is gone: an unresolved step's footer is the step's own.
    assert got["foot"] is None
    flow = _js("scimapWorkflow.js")
    assert "skip: canSkip ? () => skip(ws, st.id) : null" in flow
    # Reversible: the skipped step offers itself again from the step list.
    assert '"Do this step after all"' in flow and 'op: "unskip"' in flow
