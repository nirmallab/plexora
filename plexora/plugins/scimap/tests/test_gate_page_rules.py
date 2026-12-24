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
const g = { setup: c.setup, p: { drafts: c.drafts } };
if (c.refused) { process.stdout.write(JSON.stringify(R.refusalLines(c.refused))); process.exit(0); }
const dropped = R.dropSaved(g);
let counted = null;
if (c.values) {
    const vals = Float32Array.from(c.values);
    const ident = { meta: { projects: c.projects }, arrays: { codes: Int16Array.from(c.codes) } };
    if (c.image_names) { ident.meta.images = c.image_names; ident.arrays.image_codes = Uint16Array.from(c.image_codes); }
    const view = { g, vals: { CD3: vals }, ident };
    counted = R.count(view, "CD3", c.images);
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


_RULES_HARNESS = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; }, querySelector() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const R = window.ScimapGate.rules;
const c = JSON.parse(process.argv[2]);
const g = { setup: c.setup, undo: [], redo: [], tick: 0,
    p: { drafts: c.drafts || {}, checked: c.checked || {}, shown: null, layer: null, log: c.log !== false } };
const view = { g };
Object.assign(R.gmmTable(g), c.gmm || {});
const names = c.images || c.setup.images.map((i) => i.name);
const markers = c.markers || c.setup.markers;
const out = {};
if (c.which) { out.fill = R.gmmFill(g, c.which, markers, names); out.todo = R.gmmTodo(g, c.which, markers, names); }
if (c.set) { R.setGate(view, c.set.marker, c.set.images, () => c.set.value); out.drafts = g.p.drafts; }
out.targets = R.targets(g, names);
out.totals = R.totals(g);
out.check = Object.fromEntries(c.setup.markers.map((m) => [m, [...R.stat(g, m).check]]));
process.stdout.write(JSON.stringify(out));
"""


def _rules(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _RULES_HARNESS, str(STATIC / "scimapGate.js"), json.dumps(case)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def _auto(value, base=None):
    return {"value": value, "base": base, "gmm": True}


def _mixed(which):
    """CD3: by hand on a, none on b. CD8: moved here on a, none on b. CD4: automatic on both. KI67: by AI on a,
    none on b. SMA: locked."""
    return {"which": which,
            "setup": {"images": IMAGES, "markers": ["CD3", "CD8", "CD4", "KI67", "SMA"],
                      "stored": {"CD3": {"a": 4.0}, "CD4": {"a": 2.0, "b": 2.0}, "KI67": {"a": 1.0}},
                      "by": {"CD3": {"a": "hand"}, "CD4": {"a": "auto", "b": "auto"}, "KI67": {"a": "ai"}},
                      "status": {"SMA": "locked"}},
            "drafts": {"CD8": {"a": {"value": 2.0, "base": None, "at": 5}}},
            "gmm": {m: {"a": 5.0, "b": 5.5} for m in ("CD3", "CD8", "CD4", "KI67", "SMA")}}


def test_auto_gate_fills_only_what_is_not_set():
    """The main button (owner, 2026-12-24): every marker and image without a gate, never one set by hand, by AI
    or already automatic, and never a locked marker."""
    got = _rules(_mixed("none"))
    assert got["fill"] == {"CD3": {"b": _auto(5.5)}, "CD8": {"b": _auto(5.5)}, "KI67": {"b": _auto(5.5)}}
    assert got["todo"] == ["CD3", "CD8", "KI67"]


def test_everything_except_by_hand_fits_the_automatic_ones_again():
    got = _rules(_mixed("redo"))
    assert got["fill"] == {"CD3": {"b": _auto(5.5)}, "CD8": {"b": _auto(5.5)}, "KI67": {"b": _auto(5.5)},
                           "CD4": {"a": _auto(5.0, 2.0), "b": _auto(5.5, 2.0)}}


def test_everything_replaces_gates_set_by_hand_but_not_a_locked_marker():
    got = _rules(_mixed("all"))
    assert got["fill"]["CD3"] == {"a": _auto(5.0, 4.0), "b": _auto(5.5)}
    assert got["fill"]["CD8"]["a"] == _auto(5.0) and got["fill"]["KI67"]["a"] == _auto(5.0, 1.0)
    assert "SMA" not in got["fill"] and "SMA" not in got["todo"]


def test_a_marker_not_fitted_yet_is_still_to_do_and_one_the_fit_failed_on_is_not():
    case = {"which": "none", "setup": {"images": IMAGES, "markers": ["CD45", "CD3"], "stored": {}},
            "drafts": {"CD45": {"a": {"value": 7.9, "base": None, "at": 1}}}, "gmm": {"CD3": {"a": None, "b": None}}}
    got = _rules(case)
    assert got["todo"] == ["CD45"] and got["fill"] == {}
    case["gmm"] = {"CD45": {"a": 8.1, "b": 7.3}}
    assert _rules(case)["fill"] == {"CD45": {"b": _auto(7.3)}}      # moved on a only: b gets its own fit


def test_the_head_counts_gates_by_who_set_them():
    totals = _rules(_mixed("none"))["totals"]
    assert (totals["hand"], totals["auto"], totals["ai"], totals["none"]) == (2, 2, 1, 5)
    assert totals["markers"] == 5 and totals["full"] == 1 and totals["fill"] == 3       # SMA is locked


TEN = [{"name": f"s{i}", "project": f"s{i}"} for i in range(10)]


def test_an_automatic_gate_far_from_the_other_images_is_to_check():
    values = {f"s{i}": 5.0 + 0.05 * (i % 3) for i in range(10)}
    values["s7"] = 7.5
    setup = {"images": TEN, "markers": ["CD3"], "stored": {"CD3": values}, "by": {"CD3": dict.fromkeys(values, "auto")}}
    assert _rules({"setup": setup})["check"] == {"CD3": ["s7"]}
    # Said to look right: cleared, until its gate moves again.
    assert _rules({"setup": setup, "checked": {"CD3": {"s7": 7.5}}})["check"] == {"CD3": []}
    assert _rules({"setup": setup, "checked": {"CD3": {"s7": 6.9}}})["check"] == {"CD3": ["s7"]}
    # Set by hand: the person's own.
    by = dict(setup["by"]["CD3"], s7="hand")
    assert _rules({"setup": {**setup, "by": {"CD3": by}}})["check"] == {"CD3": []}
    # Under eight images there is nothing to compare with.
    few = {k: values[k] for k in ("s1", "s2", "s7")}
    assert _rules({"setup": {**setup, "images": [TEN[1], TEN[2], TEN[7]], "stored": {"CD3": few}}})["check"] == {"CD3": []}


def test_back_on_the_viewers_gate_is_no_change_and_clear_is_one():
    setup = {"images": IMAGES, "markers": ["CD3"], "stored": {"CD3": {"a": 4.0}}}
    moved = {"CD3": {"a": {"value": 6.0, "base": 4.0, "at": 1}}}
    assert _rules({"setup": setup, "drafts": moved, "set": {"marker": "CD3", "images": ["a"], "value": 4.0}})["drafts"] == {}
    got = _rules({"setup": setup, "set": {"marker": "CD3", "images": ["a", "b"], "value": None}})["drafts"]
    assert list(got["CD3"]) == ["a"] and got["CD3"]["a"]["clear"] is True and got["CD3"]["a"]["base"] == 4.0


def test_undo_gives_back_what_a_change_replaced_and_redo_the_change():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    harness = """
const fs = require("fs");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {} } };
global.document = { getElementById() { return null; }, querySelector() { return null; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const R = window.ScimapGate.rules;
const setup = { images: [{ name: "a", project: "a" }, { name: "b", project: "b" }], markers: ["CD3", "CD8"], stored: {} };
const g = { setup, undo: [], redo: [], tick: 0, p: { drafts: {}, checked: {}, layer: null, log: true } };
const view = { g };
const seen = [];
const look = () => seen.push(JSON.stringify(Object.fromEntries(Object.entries(g.p.drafts).map(([m, per]) => [m, Object.keys(per).length]))));
look();
R.pushUndo(g); R.setGate(view, "CD3", ["a"], () => 1); look();
R.pushUndo(g); R.setGate(view, "CD3", ["a", "b"], () => 2); R.setGate(view, "CD8", ["b"], () => 3); look();
const back = (which) => { const from = which === "undo" ? g.undo : g.redo; const n = from.length; try { R.undoRedo(view, which); } catch (err) { /* the page's paint */ } if (from.length !== n - 1) throw new Error(which); look(); };
back("undo"); const first = g.p.drafts.CD3.a.value; back("undo"); back("redo"); back("redo");
process.stdout.write(JSON.stringify({ seen: seen.map((x) => JSON.parse(x)), first, last: g.p.drafts.CD3.a.value }));
"""
    done = subprocess.run([node, "-e", harness, str(STATIC / "scimapGate.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout)
    one, two = {"CD3": 1}, {"CD3": 2, "CD8": 1}
    assert got["seen"] == [{}, one, two, one, {}, one, two]
    assert got["first"] == 1 and got["last"] == 2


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


def test_moving_a_piece_moves_the_other_pieces_of_its_image():
    setup = {"images": PIECES, "markers": ["CD3"]}
    assert _rules({"setup": setup, "images": ["p_s2"]})["targets"] == ["p_s1", "p_s2"]
    assert _rules({"setup": setup, "images": ["q"]})["targets"] == ["q"]
    got = _rules({"setup": setup, "set": {"marker": "CD3", "images": ["p_s2"], "value": 3.0}})["drafts"]
    assert {k: v["value"] for k, v in got["CD3"].items()} == {"p_s1": 3.0, "p_s2": 3.0}


def test_auto_gate_replaces_per_piece_fills_the_viewer_refused_with_the_shared_one():
    """An earlier version filled each piece with its own GMM gate, which the viewer refused (it keeps one gate
    for the pieces): Auto gate gives them the one fit on all their cells. A gate the person moved stays."""
    got = _rules({"which": "none", "setup": {"images": PIECES, "markers": ["CD3", "CD8", "CD4"], "stored": {}},
                  "drafts": {"CD3": {"p_s1": {"value": 7.77, "base": None}, "p_s2": {"value": 7.66, "base": None}},
                             "CD8": {"p_s1": {"value": 2.0, "base": None}, "p_s2": {"value": 2.0, "base": None}}},
                  "gmm": {"CD3": {"p_s1": 7.7, "p_s2": 7.7}, "CD8": {"p_s1": 1.0, "p_s2": 1.0},
                          "CD4": {"p_s1": 4.5, "p_s2": 4.5}}})
    fill = got["fill"]
    assert fill["CD3"] == {"p_s1": _auto(7.7), "p_s2": _auto(7.7)}
    assert "CD8" not in fill                       # the same on both pieces: savable, and maybe the person's
    assert fill["CD4"] == {"p_s1": _auto(4.5), "p_s2": _auto(4.5)}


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
