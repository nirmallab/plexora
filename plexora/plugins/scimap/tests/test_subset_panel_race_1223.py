"""The Subsets sheet opens one editor panel at a time (2026-12-23).

Opened on a subset (a reload, its step card), the sheet reopens that subset's panel 500 ms later. A click on Edit,
a tree row or New subset in that time opened a second panel: both opens waited on the subset's fields and both
opened, and the one the sheet lost track of kept its old header after a rename. A panel also closes after a
140 ms fade, and its close set the sheet's panel to none even when a new panel had opened meanwhile.

Now each open is numbered and only the latest opens, a closing panel lets go only of itself, and the delayed reopen
gives way to anything the user opens, chooses or closes first. The harness runs the sheet's own openPanel, editNode,
select and delayed reopen (cut from the file) on a fake clock, with a panel that fades out as the real one does.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_HARNESS = r"""
const src = require("fs").readFileSync(process.argv[1], "utf8");
const cut = (from, to) => {
    const a = src.indexOf(from), b = src.indexOf(to, a);
    if (a < 0 || b < 0) throw new Error("not found: " + from);
    return src.slice(a, b);
};
const panelCode = cut("        /** The panel the sheet reopens on its own", "        /** Note what is open now, for a reload. */");
const selectCode = cut("        function select(id) {", "        /** Where a new subset goes");
const reopenCode = cut("        // Only if the user has not opened, chosen or closed anything first", "        remember(null);\n        return api;");

function sheet(opts) {
    // A fake clock: timers run in order as it advances, promises settle between them.
    let now = 0, nextId = 1, timers = [];
    const setTimeout = (fn, ms) => { const id = nextId++; timers.push({ id, at: now + (ms || 0), fn }); return id; };
    const clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
    const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };
    async function advance(ms) {
        const end = now + ms;
        for (;;) {
            await flush();
            timers.sort((a, b) => a.at - b.at || a.id - b.id);
            const t = timers[0];
            if (!t || t.at > end) break;
            timers.shift(); now = t.at; t.fn();
        }
        now = end; await flush();
    }

    // The subset's fields: at once when cached, else when the test lets them arrive.
    const waiting = [];
    const loadFields = () => opts.slowFields ? new Promise((r) => waiting.push(r)) : Promise.resolve({});
    const arrive = async () => { waiting.splice(0).forEach((r) => r({})); await flush(); };

    // The panel: in the page from open until its fade (140 ms) ends, as ScimapSubsetBrowser's shut.
    const dom = [], log = [];
    let opened = 0;
    const window = { ScimapSubsetBrowser: { open(host, o) {
        const p = { title: o.title, tab: o.tab || "cells", add: !!o.add, closing: false };
        opened += 1;
        if (dom.some((x) => !x.closing)) log.push("two panels open");
        dom.push(p);
        let closed = false;
        p.api = { el: p, close() {
            if (closed) return; closed = true; p.closing = true;
            setTimeout(() => { dom.splice(dom.indexOf(p), 1); o.onClose(); }, 140);
        }, setCount() {}, setTitle(t) { p.title = t; } };
        return p.api;
    } } };

    const S = { nodes: [{ id: "a", name: "Immune", parent: null, expr: { x: 1 }, cell: null },
                        { id: "b", name: "Tumour", parent: null, expr: { y: 1 }, cell: null }],
                sel: opts.sel || null, closed: false, browser: null, fields: new Map() };
    const find = (id) => S.nodes.find((n) => n.id === id) || null;
    const remembered = [], discarded = [];
    const scope = {
        window, setTimeout, clearTimeout, S, find, loadFields, o: { panel: opts.bar ? null : opts.panel || "cells", again: !opts.bar },
        F: () => ({ fromExpr: () => null, toExpr: () => null }), guard: (id, run) => run(), locked: () => false, baseOf: () => "main",
        fieldsFor: () => ({ markers: [] }), body: {}, gated: () => "gated", feature: () => "marker", keptOf: () => null, change: (fn) => fn(),
        nbId: "nb", previewCounts() {}, drawShape() {}, countLine: () => "",
        remember: (t) => remembered.push(t), use() {}, discard: (id) => { discarded.push(id); S.nodes = S.nodes.filter((n) => n.id !== id); },
        draw() {}, paintCard() {}, evaluateSoon() {}, labeledElsewhere: () => [], clearOfPanel() {}, backFromPanel() {}, localStorage: { setItem() {} }, LAST_NODE: "k:", ROOT: "__root__",
    };
    const names = Object.keys(scope);
    const body = "let reopen = 0;\n" + panelCode + selectCode
        + "const closeSheet = () => { cancelReopen(); if (S.browser) S.browser.close(); S.closed = true; };\n"
        + reopenCode + "return { editNode, openPanel, select, closeSheet };";
    const fns = new Function(...names, body)(...names.map((k) => scope[k]));
    const state = () => ({
        panels: dom.map((p) => p.title + ":" + p.tab), tracked: S.browser ? dom.indexOf(S.browser.el) : null, log: log.slice(),
        discarded: discarded.slice(), opened,
    });
    return Object.assign({ S, advance, arrive, state, rename(id, name) { find(id).name = name; if (S.browser && S.sel === id) S.browser.setTitle(name); } }, fns);
}

(async () => {
    const out = {};

    // Nobody does anything: the remembered panel opens at 500 ms, on the part it was on.
    let s = sheet({ sel: "a", panel: "markers" });
    await s.advance(499); out.idleBefore = s.state();
    await s.advance(1); out.idle = s.state();

    // Opened from the top bar: the tree alone, no panel over it.
    s = sheet({ sel: "a", bar: true });
    await s.advance(1500); out.fromBar = s.state();

    // The user clicks Edit before the reopen: theirs is the panel, the reopen never fires.
    s = sheet({ sel: "a" });
    await s.advance(300); s.editNode("a", "markers");
    await s.advance(1000); out.clickFirst = s.state();

    // Fields still loading: the reopen fires, then the user clicks Edit before they arrive. One panel, theirs.
    s = sheet({ sel: "a", slowFields: true });
    await s.advance(500); s.editNode("a", "markers");
    await s.arrive(); await s.advance(1000);
    s.rename("a", "Renamed"); out.bothPending = s.state();

    // Fields cached: the reopen's panel is open, the user clicks Edit: the old one fades, the new one stays the sheet's.
    s = sheet({ sel: "a" });
    await s.advance(500); s.editNode("a", "markers");
    await s.advance(1000); s.rename("a", "Renamed"); out.replaced = s.state();

    // The user picks another subset in the tree before the reopen: only its panel.
    s = sheet({ sel: "a" });
    await s.advance(200); s.select("b");
    await s.advance(1000); out.treeRow = s.state();

    // New subset before the reopen: made with add; the reopen neither replaces nor discards it.
    s = sheet({ sel: "a" });
    s.S.nodes.push({ id: "n", name: "Subset 3", parent: null, expr: null, cell: null });
    await s.advance(100); s.S.sel = "n"; s.openPanel("n", "cells", true);
    await s.advance(1000); out.newSubset = s.state();
    // A second open on the new subset (Edit on its card) hands over: the subset is not dropped as left empty.
    s.editNode("n", "markers"); await s.advance(1000); out.newSubsetEdited = s.state();
    // Closed with nothing of its own, it is not made at all, as before.
    if (s.S.browser) s.S.browser.close();
    await s.advance(1000); out.newSubsetClosed = s.state();

    // The sheet closes before the reopen: nothing opens.
    s = sheet({ sel: "a", slowFields: true });
    await s.advance(200); s.closeSheet();
    await s.advance(1000); await s.arrive(); out.closed = s.state();

    process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e.stack || e)); process.exit(1); });
"""


def _run():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapSubsetSheet.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_one_subset_panel_whatever_the_order_of_the_delayed_reopen_and_a_click():
    got = _run()
    for name, state in got.items():
        assert state["log"] == [], name
        assert len(state["panels"]) <= 1, (name, state)
        if state["panels"]:
            assert state["tracked"] == 0, (name, state)   # the panel in the page is the sheet's own
    # The remembered panel still reopens when the user does nothing.
    assert got["idleBefore"]["panels"] == []
    assert got["idle"]["panels"] == ["Immune:markers"]
    assert got["fromBar"]["panels"] == []
    # A later open wins, a rename reaches it.
    assert got["clickFirst"]["panels"] == ["Immune:markers"]
    # Only the later open opens: no panel flashes up to be replaced.
    assert got["bothPending"]["panels"] == ["Renamed:markers"] and got["bothPending"]["opened"] == 1
    assert got["replaced"]["panels"] == ["Renamed:markers"]
    assert got["treeRow"]["panels"] == ["Tumour:cells"]
    assert got["newSubset"]["panels"] == ["Subset 3:cells"] and got["newSubset"]["discarded"] == []
    assert got["newSubsetEdited"]["panels"] == ["Subset 3:markers"] and got["newSubsetEdited"]["discarded"] == []
    assert got["newSubsetClosed"]["panels"] == [] and got["newSubsetClosed"]["discarded"] == ["n"]
    assert got["closed"]["panels"] == []

