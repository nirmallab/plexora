"""Sample details stay reachable once Prepare has run (owner, 2026-12-22).

scimapPrepare.js `done()`: the finished Prepare step's footer holds a quiet "Sample details" action, first,
beside "Edit data settings". It opens the setup the same way Compare groups' "Add sample details" fix does
(`openSetup("samples")`: the Data step with the sheet open). It is there with or without the data card.

The real `done()` runs in node with ScimapDom and ScimapCells stubbed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_DONE = r"""
const el = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids,
    setAttribute(k, v) { this.attrs[k] = v; }, append(...more) { this.kids.push(...more); } });
const made = [];
global.window = {
    ScimapDom: {
        h: el, icon: (name) => el("icon", { name }), n: (x) => String(x), tildePath: (p) => p,
        button: (label, o) => { const b = el("button", {}, label); b.label = label; b.opts = o || {}; made.push(b); return b; },
    },
    ScimapApi: {},
    ScimapSettings: JSON.parse(process.argv[2]).settings ? { open: () => {} } : undefined,
    ScimapCells: { stepBar: (cell, ctx, opts) => ({ bar: true, opts }) },
};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const c = JSON.parse(process.argv[2]);
const opened = [];
const ctx = { nb: { id: "nb_1" }, work: { path: "C:/w.h5ad", n_cells: 10, images: ["a", "b"] },
    view: { data_card: c.card ? { rows: [], checks: 0, confirmed: true } : null, checks: null },
    openSetup: (step) => opened.push(step === undefined ? null : step), rerender() {}, adopt() {}, toast() {} };
const [, bar] = window.ScimapPrepare.done({ id: "c1", tool: "prepare", state: "done", run: {} }, ctx);
const quiet = (bar.opts.quiet || []).map((b) => b.label);
const samples = (bar.opts.quiet || []).find((b) => b.label === "Sample details");
if (samples) samples.opts.onclick({});
process.stdout.write(JSON.stringify({ quiet, opened, tooltip: samples ? samples.attrs["data-tooltip"] : null }));
"""


def _done(**case):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    got = subprocess.run([node, "-e", _DONE, str(STATIC / "scimapPrepare.js"), json.dumps(case)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert got.returncode == 0, got.stderr[-3000:]
    return json.loads(got.stdout)


@pytest.mark.parametrize("card", [True, False])
def test_done_prepare_offers_sample_details_first(card):
    got = _done(settings=True, card=card)
    assert got["quiet"] == ["Sample details", "Edit data settings"]
    assert got["opened"] == ["samples"]
    assert "without preparing again" in got["tooltip"]


def test_sample_details_without_the_settings_sheet():
    got = _done(settings=False, card=True)
    assert got["quiet"] == ["Sample details"]
    assert got["opened"] == ["samples"]


_LAND = r"""
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapKit: {} };
global.requestAnimationFrame = (fn) => fn();
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const P = window.ScimapSetup.Setup.prototype;
const seen = [], stood = [];
const setup = { state: { step: "data" }, paintStage() { seen.push([this.state.samplesOpen, this.toSamples]); } };
P.go.call(setup, "data", { samples: true });
const card = { isConnected: true, scrollIntoView: (o) => stood.push(o.block) };
P.showSamples.call(setup, { querySelector: (q) => (q.includes("setup.step:samples") ? card : null) });
P.showSamples.call(setup, { querySelector: () => null });
process.stdout.write(JSON.stringify({ seen, stood }));
"""


def test_the_page_stands_at_the_sheet_when_it_is_asked_for():
    # Below 43 projects the sheet opened out of sight.
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    got = subprocess.run([node, "-e", _LAND, str(STATIC / "scimapSetup.js")], capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    assert got.returncode == 0, got.stderr[-3000:]
    assert json.loads(got.stdout) == {"seen": [[True, True]], "stood": ["start"]}


_GRID = r"""
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapCells: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const c = JSON.parse(process.argv[2]);
process.stdout.write(JSON.stringify(window.ScimapPrepare.sheetGrid(c.images, c.table)));
"""


def test_the_sheet_keeps_every_column_readable_and_scrolls_past_the_page():
    # Eleven columns in a page 1,000 px wide: the image names shrank to nothing and the last columns were cut off.
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    columns = ["patient", "Recurrence days", *[f"c{i}" for i in range(9)]]
    table = {"columns": columns, "rows": {"CRC_01": {"patient": "P01", "c0": "x" * 200}}}
    got = subprocess.run([node, "-e", _GRID, str(STATIC / "scimapPrepare.js"),
                          json.dumps({"images": ["CRC_01"], "table": table})],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert got.returncode == 0, got.stderr[-3000:]
    grid = json.loads(got.stdout)
    least = [int(w) for w in re.findall(r"minmax\((\d+)px", grid["gridTemplateColumns"])]
    assert len(least) == 1 + len(columns) and min(least) >= 104 and least[2] > least[1]
    assert max(least) == 280                                     # one long value does not take the sheet
    assert grid["minWidth"] == f"{sum(least) + 96}px" and sum(least) > 1000
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    assert re.search(r"\.sm-meta \{[^}]*overflow: auto", css)
