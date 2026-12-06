"""The Gate step's page rules that follow a save (audit 2026-12-06).

* A save the viewer took on some images and refused on others keeps only the
  refused changes: a draft equal to the viewer's gate is dropped, not shown as
  "moved in the viewer to 4.44 (yours 4.44)".
* A count over several images gives its share of the cells of the images that
  have a gate (one image gated of four: its share, not a quarter of it).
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
const g = { setup: c.setup, p: { drafts: c.drafts, images: c.images || null, mode: "same" } };
const dropped = R.dropSaved(g);
let counted = null;
if (c.values) {
    const vals = Float32Array.from(c.values);
    const view = { g, vals: { CD3: vals }, ident: { meta: { projects: c.projects }, arrays: { codes: Int16Array.from(c.codes) } } };
    counted = R.count(view, "CD3");
}
process.stdout.write(JSON.stringify({ dropped, drafts: g.p.drafts, counted }));
"""


def _page(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


IMAGES = [{"name": "a", "project": "a"}, {"name": "b", "project": "b"}]


def test_a_draft_the_viewer_now_holds_is_dropped():
    got = _page({"setup": {"images": IMAGES, "stored": {"CD3": {"a": 4.44}}},
                 "drafts": {"CD3": {"a": {"value": 4.44, "base": None}, "b": {"value": 4.44, "base": None}},
                            "CD8": {"a": {"value": 2.0, "base": None}}}})
    assert got["dropped"] is True
    assert got["drafts"] == {"CD3": {"b": {"value": 4.44, "base": None}}, "CD8": {"a": {"value": 2.0, "base": None}}}


def test_a_cleared_gate_the_viewer_no_longer_has_is_dropped_and_others_stay():
    got = _page({"setup": {"images": IMAGES, "stored": {"CD3": {"a": 5.0}}},
                 "drafts": {"CD3": {"a": {"value": 9.9, "clear": True, "base": 5.0}},
                            "PANCK": {"b": {"value": 9.9, "clear": True, "base": 3.0}}}})
    # CD3 is still 5.0 in the viewer: the clear is unsaved. PANCK has no viewer gate on b any more: saved.
    assert got["drafts"] == {"CD3": {"a": {"value": 9.9, "clear": True, "base": 5.0}}}
    assert got["dropped"] is True


def test_nothing_saved_drops_nothing():
    got = _page({"setup": {"images": IMAGES, "stored": {}}, "drafts": {"CD3": {"a": {"value": 1.0, "base": None}}}})
    assert got["dropped"] is False and got["drafts"] == {"CD3": {"a": {"value": 1.0, "base": None}}}


def test_the_share_is_of_the_gated_images_cells():
    # Image a: 4 cells, 1 above its gate (2.0); image b: 6 cells and no gate.
    got = _page({"setup": {"images": IMAGES, "stored": {"CD3": {"a": 2.0}}}, "drafts": {}, "images": ["a", "b"],
                 "projects": ["a", "b"], "codes": [0, 0, 0, 0, 1, 1, 1, 1, 1, 1],
                 "values": [1, 1, 1, 3, 9, 9, 9, 9, 9, 9]})
    counted = got["counted"]
    assert counted["positive"] == 1 and counted["cells"] == 4
    assert counted["per"]["b"] == {"cells": 6, "positive": None, "gate": None}
