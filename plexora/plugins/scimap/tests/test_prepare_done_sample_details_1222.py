"""Sample details stay reachable once Prepare has run (owner, 2026-12-22).

scimapPrepare.js `done()`: the finished Prepare step's footer holds a quiet "Sample details" action, first,
beside "Edit data settings". It opens the setup the same way Compare groups' "Add sample details" fix does
(`openSetup("samples")`: the Data step with the sheet open). It is there with or without the data card.

The real `done()` runs in node with ScimapDom and ScimapCells stubbed.
"""

from __future__ import annotations

import json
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
