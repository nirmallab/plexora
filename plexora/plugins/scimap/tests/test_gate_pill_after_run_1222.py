"""A Gate step folded by Done says "Applied", not "1 not applied yet" (owner, 2026-12-22).

The run applied the change and the server dropped it from the step's params (`_drop_saved_drafts`), but the
page kept the copy of the drafts it made when the step was first read, and only a load of the step's body
(opening it) dropped them. The head's pill now drops what the finished run sent and the server no longer
holds; a change made since, or one the viewer refused, stays.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_HARNESS = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const R = window.ScimapGate.rules;
const c = JSON.parse(process.argv[2]);
const g = { p: { drafts: c.local } };
const first = R.syncRun(g, c.cell);
const again = R.syncRun(g, c.cell);
process.stdout.write(JSON.stringify({ first, again, drafts: g.p.drafts }));
"""


def _run(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


SENT = {"MHCII": {"s2": {"value": 7.746, "base": 8.39, "at": 1000}}}


def _cell(kept, status="done"):
    return {"params": {"drafts": kept}, "run": {"status": status, "finished_at": 50.0, "params": {"drafts": SENT}}}


def test_a_change_the_run_applied_leaves_the_page():
    # The page's copy was rebased since it was sent: the value decides, not the whole record.
    local = {"MHCII": {"s2": {"value": 7.746, "base": 9.0, "at": 1000}}}
    got = _run({"local": local, "cell": _cell({})})
    assert got["first"] is True and got["drafts"] == {}
    assert got["again"] is False                                   # once per run


def test_a_change_the_viewer_refused_stays():
    local = json.loads(json.dumps(SENT))
    got = _run({"local": local, "cell": _cell(SENT)})
    assert got["drafts"] == SENT


def test_a_change_made_after_the_run_was_sent_stays():
    local = {"MHCII": {"s2": {"value": 6.0, "at": 2000}}, "GL7": {"s1": {"value": 3.0, "at": 2000}}}
    got = _run({"local": local, "cell": _cell({})})
    assert got["drafts"] == local


def test_a_run_not_finished_drops_nothing():
    local = json.loads(json.dumps(SENT))
    got = _run({"local": local, "cell": _cell({}, status="failed")})
    assert got["first"] is False and got["drafts"] == SENT
