"""Footer follow-ups (owner, 2026-12-06): a finished step's footer under its result; Prepare, Subset, ROIs and Gate on
the data on the shared footer (`stepBar`); View in tissue one outlined control across the notebook."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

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


# A fake DOM: enough of h(), button() and a node's replaceWith to run the footer builders in node.
_DOM = r"""
const mk = (tag, attrs, ...kids) => {
    const node = { tag, attrs: Object.assign({}, attrs || {}), disabled: Boolean(attrs && attrs.disabled), parent: null,
        kids: [], classList: { contains: (c) => node.tag.split(".").includes(c), add() {}, toggle() {} },
        setAttribute(k, v) { this.attrs[k] = v; }, hasAttribute(k) { return k in this.attrs; }, removeAttribute(k) { delete this.attrs[k]; },
        append(...more) { more.flat(Infinity).filter((k) => k != null && k !== false).forEach((k) => { if (typeof k === "object") k.parent = node; node.kids.push(k); }); },
        replaceWith(other) { const at = this.parent.kids.indexOf(this); other.parent = this.parent; this.parent.kids[at] = other; },
        querySelector() { return null; }, querySelectorAll() { return []; }, addEventListener() {} };
    node.append(...kids);
    return node;
};
const text = (n) => n == null ? "" : typeof n === "string" ? n : (n.kids || []).map(text).join("");
const all = (n, cls, out = []) => { if (n && typeof n === "object") { if (n.tag.split(".").includes(cls)) out.push(n); (n.kids || []).forEach((k) => all(k, cls, out)); } return out; };
const button = (label, o) => { o = o || {}; return mk("button.sm-btn" + (o.kind ? ".sm-btn-" + o.kind : "") + (o.class ? "." + o.class.split(" ").join(".") : ""),
    { onclick: o.onclick, disabled: o.disabled || null }, label); };
global.window = { ScimapDom: { h: mk, icon: () => null, iconButton: () => null, button, n: String, pct: String, seconds: String, clock: String, tildePath: String },
    ScimapKit: { VIEW_IN_TISSUE: "View in tissue", STATES: {} }, ScimapApi: {} };
global.fetch = () => new Promise(() => {});
global.document = { getElementById: () => null };
const vm = require("vm");
const load = (file, patch) => { let src = require("fs").readFileSync(file, "utf8"); if (patch) src = patch(src); vm.runInThisContext(src); };
const guided = { stepInfo: () => ({ index: 1, total: 10, done: 0, of: 8, next: "Check quality", skip: () => null }) };
const custom = { stepInfo: () => null };
const shape = (bar) => ({ tag: bar.tag, where: all(bar, "sm-stepbar-where").length, skip: all(bar, "sm-stepbar-skip").length,
    last: text(bar.kids[bar.kids.length - 1]), lastTag: bar.kids[bar.kids.length - 1] ? bar.kids[bar.kids.length - 1].tag : null,
    lastAttrs: bar.kids[bar.kids.length - 1] ? Object.keys(bar.kids[bar.kids.length - 1].attrs) : [],
    buttons: (function walk(n, out) { if (n && typeof n === "object") { if (n.tag.startsWith("button")) out.push(text(n)); (n.kids || []).forEach((k) => walk(k, out)); } return out; })(bar, []) });
"""


# -- 1. a finished step's footer goes below its result ------------------------------------------------------------


def test_a_finished_steps_footer_is_under_its_result_and_its_notes():
    cells = _js("scimapCells.js")
    step = cells[cells.index("function renderStep(cell, ctx)"):]
    done = step.index("section.append(doneBar(cell, ctx")
    # After the result slot (its headline and Suggestions and notes fold are inside it) and after the leave-out
    # offers: the bottom of the card.
    assert step.index('const slot = h("div.sm-result"') < step.index("section.append(slot)") < done
    # Check quality's card draws inside the result slot (scimapQc.js), so nothing sits between it and the footer.
    assert "followups(cell, ctx)" not in step
    assert step.index("Promise.all([ctx.result(cell.id, run.run_id)") > done
    # Running, failed, unrun: the footer stays after the settings (or the progress line), above any result.
    assert "section.append(progress(cell, ctx), runningBar(cell, ctx))" in step
    assert step.index("if (retryInBar(cell, ctx)) section.append(failedBar(cell, ctx))") < step.index('h("div.sm-result"')
    # Settings open: the step's own settings, then their footer (Run as vN); the result folds away meanwhile.
    settings = step[step.index("if (settings) {"):step.index('let sub = "";')]
    assert "section.append(...configureBody(cell, ctx))" in settings and "doneBar" not in settings
    # The guided Next block stays outside the card (smAfter), and the done footer never says "Next:" (next: false).
    bar = cells[cells.index("function doneBar(cell, ctx, o)"):cells.index("function opensButton")]
    assert bar.count("next: false") == 3    # the third: a custom plot's, with Rerun as its main button
    assert "section.smAfter = after(cell, ctx, isNext ? foot : null)" in cells


_DONE = _DOM + r"""
load(process.argv[1], (s) => s.replace("return { render,", "return { doneBar, render,"));
const C = window.ScimapCells;
let ran = 0;
const ctx = Object.assign({ run: () => { ran += 1; }, viewInViewer: () => null, tools: { cluster: { name: "Clustering" } },
    work: { images: ["a"] }, nb: { context: { projects: ["a"] } } }, custom);
const cell = { id: "k", tool: "cluster", state: "done", run: { status: "done" } };
const plain = C.doneBar(cell, ctx);
const moved = C.doneBar(Object.assign({}, cell, { state: "outdated", stale: { kind: "data" } }), ctx);
const banner = C.doneBar(Object.assign({}, cell, { state: "outdated", stale: { kind: "params" } }), ctx);
const roi = C.doneBar(Object.assign({}, cell, { tool: "regions" }), ctx, { quiet: [button("Edit ROIs", { kind: "quiet" })] });
const rerun = all(moved, "sm-btn-primary")[0];
rerun.attrs.onclick();
process.stdout.write(JSON.stringify({ plain: shape(plain), moved: shape(moved), banner: shape(banner), roi: shape(roi),
    rerunRuns: "data-run" in rerun.attrs, ran,
    quietRerun: all(plain, "sm-btn-quiet").map(text), viewTag: all(plain, "sm-view-tissue")[0].tag }));
"""


def test_view_in_tissue_is_the_finished_steps_main_action_and_rerun_takes_over_when_data_moved():
    got = _node(_DONE, str(STATIC / "scimapCells.js"))
    # Settings unchanged: View in tissue outlined and last; Rerun quiet before it, still the button a run starts from.
    assert got["plain"]["buttons"] == ["Rerun", "View in tissue"] and got["plain"]["last"] == "View in tissue"
    assert "sm-view-tissue" in got["viewTag"] and "sm-btn-primary" not in got["viewTag"] and "sm-btn-quiet" not in got["viewTag"]
    assert got["quietRerun"] == ["Rerun"]
    # A data setting changed under the result: Rerun is the dark primary, last; View in tissue outlined beside it.
    assert got["moved"]["buttons"] == ["View in tissue", "Rerun"] and "sm-btn-primary" in got["moved"]["lastTag"]
    assert got["rerunRuns"] is True and got["ran"] == 1
    # An out-of-date banner holds its own way on: no Rerun, View in tissue alone.
    assert got["banner"]["buttons"] == ["View in tissue"]
    # ROIs: Edit ROIs first, quiet.
    assert got["roi"]["buttons"] == ["Edit ROIs", "Rerun", "View in tissue"]


def test_view_in_tissue_reads_the_same_everywhere():
    css = _js("scimap.css")
    rule = css[css.index(".sm-btn.sm-view-tissue,"):]
    rule = rule[:rule.index("}")]
    assert "height: 28px" in rule and "border-radius: 8px" in rule and "border-color: var(--border-strong)" in rule
    embed = _js("scimapEmbed.js")
    # The embedding's bar and a pinned cell's card: the same class and the image mark, not the external arrow.
    assert 'h("button.sm-emb-btn.sm-view-tissue"' in embed and 'icon("image", 14), h("span.sm-emb-view-word", null, "View in tissue")' in embed
    assert 'h("button.sm-emb-inspect-open.sm-view-tissue"' in embed and 'icon("image", 13)' in embed
    ecss = _js("scimapEmbed.css")
    assert ".sm-emb-btn.sm-view-tissue," in ecss and "height: 28px" in ecss[ecss.index(".sm-emb-btn.sm-view-tissue,"):]
    # No blue in either rule.
    for sheet, start in ((css, ".sm-btn.sm-view-tissue,"), (ecss, ".sm-emb-btn.sm-view-tissue,")):
        block = sheet[sheet.index(start):sheet.index(start) + 900]
        assert "e-acc" not in block and "#0284c7" not in block
    # The guide points at the footer's View in tissue.
    assert '".sm-stepbar .sm-view-tissue"' in _js("scimapGuide.js")


# -- 2. Prepare, Subset, ROIs and Gate on the data on the shared footer -------------------------------------------------


_SETUP = _DOM + r"""
const [cellsJs, prepJs, regionsJs, subsetJs] = process.argv.slice(1);
load(cellsJs); load(prepJs); load(regionsJs); load(subsetJs);
let opened = 0, sheets = 0, subsets = 0;
window.ScimapRegionSheet = { open: () => { sheets += 1; } };
window.__scimap = { view: { notebook: { context: {} } } };
const base = { nb: { id: "nb", context: { kind: "dataset", projects: ["a", "b"], name: "four" }, cells: [] }, openSetup: () => { opened += 1; },
    tools: { subset: { name: "Subset", run_label: "Make the subset" } }, ws: { openSubsets: () => { subsets += 1; } },
    view: { subsets: { tree: true, nodes: [{ id: "s1", name: "T cells", cell: "s", words: "CD3 high" }] } } };
const prepCell = { id: "p", tool: "prepare", state: "idle" };
const [prepBody, prepGuided] = window.ScimapPrepare.manager(prepCell, Object.assign({}, base, guided));
const prepCustom = window.ScimapPrepare.manager(prepCell, Object.assign({}, base, custom))[1];
all(prepGuided, "sm-btn-primary")[0].attrs.onclick();
const roiCell = { id: "r", tool: "regions", state: "idle" };
const [roiBody, roiBar] = window.ScimapRegions.form(roiCell, Object.assign({}, base, guided));
const before = shape(roiBar);
roiBody.__onRegions(0);
const none = shape(roiBar);
roiBody.__onRegions(3);
const some = shape(roiBar);
all(roiBar, "sm-btn-primary")[0].attrs.onclick();
const quietEdit = window.ScimapRegions.editButton(roiCell, base);
const subCell = { id: "s", tool: "subset", state: "idle", params: { node: "s1" } };
const [subCard, subBar] = window.ScimapSubset.form(subCell, Object.assign({}, base, guided));
all(subBar, "sm-btn-primary")[0].attrs.onclick({ currentTarget: null });
process.stdout.write(JSON.stringify({
    prep: shape(prepGuided), prepCustom: shape(prepCustom), opened, prepBodyButtons: all(prepBody, "sm-btn").length,
    roi: [before, none, some], sheets, quietEdit: quietEdit.tag,
    sub: shape(subBar), subsets, subCardButtons: all(subCard, "sm-btn").length }));
"""


def test_prepare_regions_and_subset_use_the_shared_footer_with_their_own_primaries():
    got = _node(_SETUP, *(str(STATIC / f) for f in ("scimapCells.js", "scimapPrepare.js", "scimapRegions.js", "scimapSubset.js")))
    # Prepare: step N of M and what follows in a guided analysis, never Skip; its primary opens the setup.
    assert got["prep"]["tag"] == "div.sm-run-row.sm-stepbar.is-guided" and got["prep"]["where"] == 1 and got["prep"]["skip"] == 0
    assert got["prep"]["last"] == "Prepare data" and "data-opens" in got["prep"]["lastAttrs"] and "data-run" not in got["prep"]["lastAttrs"]
    assert got["opened"] == 1 and got["prepBodyButtons"] == 0
    assert got["prepCustom"]["where"] == 0 and got["prepCustom"]["last"] == "Prepare data"
    # ROIs: the primary opens the sheet; Add ROIs while the projects have none, Edit ROIs once they do; Skip in guided.
    before, none, some = got["roi"]
    assert before["skip"] == 1 and before["last"] == "Edit ROIs"
    assert none["last"] == "Add ROIs" and some["last"] == "Edit ROIs" and "data-opens" in some["lastAttrs"]
    assert got["sheets"] == 1 and "sm-btn-quiet" in got["quietEdit"]
    # Subset in the Subsets tree: the footer's primary opens it there; the card keeps no action of its own.
    assert got["sub"]["last"] == "Open in Subsets" and got["subsets"] == 1 and got["subCardButtons"] == 0


def test_subset_conditions_footer_keeps_make_the_subset_and_its_rules():
    sub = _js("scimapSubset.js")
    form = sub[sub.index("function form(cell, ctx)"):sub.index("function condition(row, i)")]
    # The primary is the step's run (data-run), worded by the server (tools.run_label "Make the subset").
    assert 'Cells.runButton(cell.run ? "Make it again" : Cells.actionLabel(ctx.tools[cell.tool]), () => ctx.run(cell.id))' in form
    assert "Cells.stepBar(cell, ctx, { quiet: [resetBtn], primary: go })" in form
    # The same refusals as before, now kept on the footer's button as the conditions change.
    assert "go.disabled = !any || Boolean(waiting) || kept === 0;" in form
    assert '"Add a condition first"' in form and '"No cell meets every condition"' in form
    assert "resetBtn.disabled = !any;" in form and "return [wrap, bar];" in sub
    # Done: Edit filters / Open in Subsets and Save data quiet, Use it below outlined and last.
    done = sub[sub.index("function done(cell, ctx)"):]
    assert "stepBar(cell, ctx, { quiet: [back, keep], primary: use, next: false })" in done
    assert "sm-sub-actions" not in sub


def test_gates_are_applied_from_the_steps_footer():
    gate = _js("scimapGate.js")
    foot = gate[gate.index("function footer(view)"):gate.index("function paintFoot(view")]
    # Apply gates is the step's run (data-run), applying every changed gate; the number changed is said beside
    # undo / redo, so there is no Save gate or Save all (owner, 2026-12-10; the redesign of 2026-12-24).
    assert 'C.runButton("Apply gates", () => done(view), { icon: "check" })' in foot
    assert "C.stepBar(cell, ctx, { quiet: [r.undo, r.redo], primary: r.save })" in foot
    assert "Save all" not in gate and '"Save gate"' not in gate
    # Nothing is fitted by applying: Auto gate is its own button, and says what it covers.
    done = gate[gate.index("async function done(view)"):gate.index("async function finishBack(")]
    assert "gmm" not in done.lower() and "autoGate" not in done
    assert "autoGate(view, \"none\")" in gate[gate.index("function header(view)"):gate.index("function autoMenu(")]
    guide = _js("scimapGuide.js")
    assert '"gate.save": (t, s) => s && (byText(s, ".sm-gate .sm-stepbar button", [/^Appl(y|ied)/])' in guide
    yaml = (STATIC.parent / "guides" / "modules" / "gate.yaml").read_text(encoding="utf-8")
    assert "**Apply gates**" in yaml and "**Auto gate**" in yaml and "**Done**" not in yaml


def test_a_primary_that_opens_something_never_says_starting():
    cells = _js("scimapCells.js")
    start = cells.index("function opensButton(")
    opens = cells[start:cells.index("\n    }\n", start)]
    assert 'b.setAttribute("data-opens", "")' in opens and "data-run" not in opens
    for name in ("scimapWorkspace.js", "scimapGuide.js"):
        assert '".sm-run-row .sm-btn-primary:not([data-opens])"' in _js(name)
