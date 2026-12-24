"""The latest gate wins, never a question (owner, 2026-12-22).

A Gate step change whose viewer gate moved since it was made asked "moved in the viewer since you changed it:
choose whose to keep first", and Done stayed blocked with "1 not applied yet" until the person chose. Now the
later of the two is kept. A conflict means the viewer moved after the change was made (its base is what the viewer
held then), so the viewer's wins -- also when it moved while the page was closed -- unless the change was made
after the page saw the viewer move.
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
const g = { setup: null, p: { drafts: c.drafts } };
for (const setup of c.loads) { R.noteViewerMoves(g, setup); g.setup = setup; }
if (c.shift) Object.keys(g.viewerAt || {}).forEach((k) => { g.viewerAt[k] += c.shift; });
const dropped = R.settleConflicts(g);
process.stdout.write(JSON.stringify({ dropped, drafts: g.p.drafts }));
"""


def _run(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


IMAGES = [{"name": "a", "project": "a"}]


def _setup(value):
    return {"images": IMAGES, "stored": {"MHCII": {"a": value}}}


def test_a_viewer_move_made_while_the_page_was_closed_wins():
    # The change was made on the viewer's 4.0; the page opens on 5.0: the viewer moved after the change (the
    # viewer opened in this tab, the usual way). The review of 2026-12-22 saw the older change kept and applied.
    got = _run({"loads": [_setup(5.0)], "drafts": {"MHCII": {"a": {"value": 7.0, "base": 4.0, "at": 1000}}}})
    assert got["dropped"] == ["MHCII"]
    assert got["drafts"] == {}


def test_a_move_seen_after_the_change_wins():
    # The page read 4.0, then saw 5.0: that move is now, after the change made at 1000 ms.
    got = _run({"loads": [_setup(4.0), _setup(5.0)], "drafts": {"MHCII": {"a": {"value": 7.0, "base": 4.0, "at": 1000}}}})
    assert got["dropped"] == ["MHCII"]
    assert got["drafts"] == {}


def test_a_change_made_after_the_move_was_seen_wins():
    # The move was seen, and the change made after it (its time later than the move's).
    got = _run({"loads": [_setup(4.0), _setup(5.0)], "shift": -10**13,
                "drafts": {"MHCII": {"a": {"value": 7.0, "base": 4.0, "at": 1000}}}})
    assert got["dropped"] == []
    assert got["drafts"]["MHCII"]["a"]["base"] == 5.0


def test_the_step_never_asks():
    src = (STATIC / "scimapGate.js").read_text(encoding="utf-8")
    save = src.split("function saveGates(view, only)", 1)[1].split("\n    }\n", 1)[0]
    assert save.index("settle(view);") < save.index("const wanted")
    paint = src.split("    function paint(view)", 1)[1].split("\n    }\n", 1)[0]
    assert "settle(view);" in paint
    assert "choose whose" not in src
