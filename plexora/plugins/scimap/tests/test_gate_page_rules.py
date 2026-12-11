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
if (c.refused) { process.stdout.write(JSON.stringify(R.refusalLines(c.refused))); process.exit(0); }
const dropped = R.dropSaved(g);
let counted = null;
if (c.values) {
    const vals = Float32Array.from(c.values);
    const ident = { meta: { projects: c.projects }, arrays: { codes: Int16Array.from(c.codes) } };
    if (c.image_names) { ident.meta.images = c.image_names; ident.arrays.image_codes = Uint16Array.from(c.image_codes); }
    const view = { g, vals: { CD3: vals }, ident };
    counted = R.count(view, "CD3");
}
process.stdout.write(JSON.stringify({ dropped, drafts: g.p.drafts, counted }));
"""


def _page(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _HARNESS, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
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


def test_refusals_read_as_plain_sentences_on_the_page():
    why = "the viewer's values don't match this dataset's"
    lines = _page({"setup": {}, "drafts": {}, "refused": [
        {"marker": "CD3", "image": "b", "status": "not convertible", "why": why, "reason": "raw off by 11%"},
        {"marker": "PANCK", "image": "b", "status": "not convertible", "why": why, "reason": "raw off by 11%"},
        {"marker": "CD8", "image": "a", "status": "locked", "reason": "'CD8' is locked"},
        {"marker": "SMA", "image": "a", "status": "refused", "reason": "an older run, no plain reason"}]})
    assert lines == ["b: the viewer's values don't match this dataset's, so CD3 and PANCK can't be shared with the viewer.",
                     "a: locked in the viewer, so CD8 can't be shared with the viewer.",
                     # never a bare "refused" when the receipt says why (2026-12-11)
                     "a: the viewer refused it (an older run, no plain reason), so SMA can't be shared with the viewer."]


_GMM_HARNESS = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; }, querySelector() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const R = window.ScimapGate.rules;
const c = JSON.parse(process.argv[2]);
const g = { setup: c.setup, p: { drafts: c.drafts, images: null, mode: "same", autoGmm: c.autoGmm, layer: null, log: false } };
const view = { g, stamp: "s" };
Object.assign(R.gmmTable(g, "s"), c.gmm);
g.p.mode = c.mode || "same"; g.p.images = c.images || null; g.p.active = c.active || null;
process.stdout.write(JSON.stringify({ fill: R.gmmFill(view), pending: R.gmmPending(view), targets: R.targets(g) }));
"""


def _gmm(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _GMM_HARNESS, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_done_applies_gmm_only_where_there_is_no_gate_and_no_change():
    """Done with Auto GMM on (owner 2026-12-10): a marker only looked at gets its GMM gate; a gate in the
    viewer, a moved gate and a locked marker are kept as they are; an ungated marker not proposed yet is
    pending (Done fetches it first)."""
    case = {"autoGmm": True,
            "setup": {"images": IMAGES, "markers": ["CD3", "CD8", "CD4", "SMA", "KI67"],
                      "stored": {"CD3": {"a": 4.0}}, "status": {"SMA": "locked"}},
            "drafts": {"CD8": {"a": {"value": 2.0, "base": None}}},
            "gmm": {"CD3": {"a": 3.0, "b": 3.5}, "CD8": {"a": 1.0, "b": 1.5}, "CD4": {"a": 5.0, "b": 5.5},
                    "SMA": {"a": 6.0, "b": 6.5}}}
    got = _gmm(case)
    assert got["fill"] == {"CD3": {"b": {"value": 3.5, "base": None, "gmm": True}},
                           "CD8": {"b": {"value": 1.5, "base": None, "gmm": True}},
                           "CD4": {"a": {"value": 5.0, "base": None, "gmm": True}, "b": {"value": 5.5, "base": None, "gmm": True}}}
    assert got["pending"] == ["CD3", "CD8", "CD4", "KI67"]
    case["autoGmm"] = False
    got = _gmm(case)
    assert got["fill"] == {} and got["pending"] == []


def test_a_gate_moved_on_one_image_leaves_the_others_to_gmm():
    """CD45 moved on one image only, its proposal not fetched yet (a reload since): Done still fetches it and
    gates the other images by GMM (2026-12-11: they were left ungated, the marker counted as gated)."""
    case = {"autoGmm": True, "setup": {"images": IMAGES, "markers": ["CD45", "CD3"], "stored": {"CD3": {"a": 1.0, "b": 1.0}}},
            "drafts": {"CD45": {"a": {"value": 7.9, "base": None}}}, "gmm": {}}
    assert _gmm(case)["pending"] == ["CD45"]
    case["gmm"] = {"CD45": {"a": 8.1, "b": 7.3}}
    got = _gmm(case)
    assert got["fill"] == {"CD45": {"b": {"value": 7.3, "base": None, "gmm": True}}}


#: Image p split into separate samples p_s1 and p_s2: one image in the viewer, one gate there for both.
PIECES = [{"name": "p_s1", "project": "p"}, {"name": "p_s2", "project": "p"}, {"name": "q", "project": "q"}]


def test_a_pieces_cells_are_counted_by_their_own_image_name():
    """The cells' project codes name the viewer image (p), which no piece is called: the count reads each
    row's own image value (2026-12-11: a piece showed "0 (-)")."""
    got = _page({"setup": {"images": PIECES, "stored": {"CD3": {"p_s1": 2.0, "p_s2": 2.0}}}, "drafts": {},
                 "images": ["p_s1"], "projects": ["p", "q"], "codes": [0, 0, 0, 0, 1],
                 "image_names": ["p_s1", "p_s2", "q"], "image_codes": [0, 0, 1, 1, 2],
                 "values": [1, 3, 3, 3, 9]})
    assert got["counted"]["cells"] == 2 and got["counted"]["positive"] == 1


def test_one_image_at_a_time_still_moves_the_pieces_of_a_split_image_together():
    got = _gmm({"autoGmm": False, "setup": {"images": PIECES, "markers": ["CD3"]}, "drafts": {}, "gmm": {},
                "mode": "each", "images": ["p_s1", "p_s2", "q"], "active": "p_s2"})
    assert got["targets"] == ["p_s1", "p_s2"]
    got = _gmm({"autoGmm": False, "setup": {"images": PIECES, "markers": ["CD3"]}, "drafts": {}, "gmm": {},
                "mode": "each", "images": ["p_s1", "p_s2", "q"], "active": "q"})
    assert got["targets"] == ["q"]


def test_done_replaces_per_piece_gmm_fills_the_viewer_refused_with_the_shared_one():
    """An earlier Done filled each piece with its own GMM gate, which the viewer refused (it keeps one gate
    for the pieces): the next Done gives them the one fit on all their cells. A gate the person moved stays."""
    got = _gmm({"autoGmm": True, "setup": {"images": PIECES, "markers": ["CD3", "CD8", "CD4"], "stored": {}},
                "drafts": {"CD3": {"p_s1": {"value": 7.77, "base": None}, "p_s2": {"value": 7.66, "base": None}},
                           "CD8": {"p_s1": {"value": 2.0, "base": None}, "p_s2": {"value": 2.0, "base": None}},
                           "CD4": {"p_s1": {"value": 4.0, "base": None, "gmm": True}}},
                "gmm": {"CD3": {"p_s1": 7.7, "p_s2": 7.7}, "CD8": {"p_s1": 1.0, "p_s2": 1.0},
                        "CD4": {"p_s1": 4.5, "p_s2": 4.5}}})
    fill = got["fill"]
    assert fill["CD3"] == {"p_s1": {"value": 7.7, "base": None, "gmm": True},
                           "p_s2": {"value": 7.7, "base": None, "gmm": True}}
    assert "CD8" not in fill                       # the same on both pieces: savable, and maybe the person's
    assert fill["CD4"] == {"p_s1": {"value": 4.5, "base": None, "gmm": True},
                           "p_s2": {"value": 4.5, "base": None, "gmm": True}}


def test_a_save_that_would_give_one_viewer_image_two_gates_is_stopped_on_the_page():
    """The viewer keeps one gate per marker for the images on one of its images: different gates for them are
    said before saving, never sent to be refused (2026-12-11)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    harness = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; }, querySelector() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const c = JSON.parse(process.argv[2]);
const g = { setup: c.setup, p: { drafts: c.drafts } };
process.stdout.write(JSON.stringify(window.ScimapGate.rules.splitGates(g, c.markers)));
"""
    case = {"setup": {"images": PIECES, "stored": {"CD8": {"p_s1": 2.0, "p_s2": 2.0}}},
            "drafts": {"CD3": {"p_s1": {"value": 1.0, "base": None}, "p_s2": {"value": 1.5, "base": None}},
                       "CD8": {"p_s1": {"value": 3.0, "base": 2.0}},
                       "CD4": {"p_s1": {"value": 4.0, "base": None}, "p_s2": {"value": 4.0, "base": None},
                               "q": {"value": 9.0, "base": None}}},
            "markers": ["CD3", "CD8", "CD4"]}
    done = subprocess.run([node, "-e", harness, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == [{"marker": "CD3", "images": ["p_s1", "p_s2"]},
                                       {"marker": "CD8", "images": ["p_s1", "p_s2"]}]
