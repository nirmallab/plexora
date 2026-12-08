"""A spatial step's "Set pixel size", set in place (owner, 2026-12-06).

The note's button opens a small popover (scimapPixel.js) instead of Prepare's Columns step. Its Save goes
through the same server path as the Columns step (`data.edit_project`, POST .../data/projects/<name>): the same
check of the number and the same project record. A pixel size alone leaves Prepare's file as it is (it holds
pixels either way), so the working record takes the size at once: the ask is gone, and a done step that
measured a length says Data changed through its `coords` facet. A change of columns still makes Prepare out of
date, as before.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

STATIC = Path(__file__).resolve().parents[1] / "static"
MARKERS = ["DNA1", "CD3", "CD20"]


def _write(path, seed=0, n=300):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 900, n),
                          "Y_centroid": rng.uniform(0, 900, n)})
    for m in MARKERS:
        frame[m] = rng.lognormal(5, 0.5, n)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """Two table projects in one notebook, prepared (a record naming no pixel size) with a done Prepare and a
    done Check quality whose run stored the `coords` facet."""
    use_data_root(monkeypatch, tmp_path)
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    from plexora.plugins.scimap.server import data, facets, notebooks, store

    first = data.create_table_project(str(_write(tmp_path / "in" / "a.csv")))
    doc = notebooks.create("project", first["name"])
    data.add_table(doc["id"], str(_write(tmp_path / "in" / "b.csv", seed=1)))
    work = {"x_column": "X_centroid", "y_column": "Y_centroid", "coordinates": "px",
            "pixel_size": {"a": None, "b": None}}

    def prepared(document):
        document["working"] = {"path": str(tmp_path / "work.h5ad"), **work}
        document["cells"] = [
            {"id": "c_prep", "tool": "prepare", "params": {}, "run": {"status": "done"}},
            {"id": "c_qc", "tool": "quality", "params": {}, "run": {"status": "done", "facets": {
                "coords": facets._print([work["x_column"], work["y_column"], work["coordinates"], work["pixel_size"]])}}},
        ]
    store.mutate(doc["id"], prepared)
    return doc["id"], data, store, facets


def test_a_pixel_size_alone_updates_the_record_and_leaves_prepare_done(pair):
    nb, data, store, facets = pair
    data.edit_project(nb, "a", {"pixel_size": "0.325", "projects": ["a", "b"]})
    # Stored on each project, as the Columns step stores it.
    assert api.project_info("a")["pixel_size_effective"] == pytest.approx(0.325)
    assert api.project_info("b")["pixel_size_effective"] == pytest.approx(0.325)
    doc = store.load(nb)
    assert doc["working"]["pixel_size"] == {"a": pytest.approx(0.325), "b": pytest.approx(0.325)}
    prep = next(c for c in doc["cells"] if c["tool"] == "prepare")
    assert not prep.get("stale"), prep.get("stale")
    # The done spatial step's coords facet no longer matches: it says Data changed, worded for a pixel size.
    qc = next(c for c in doc["cells"] if c["tool"] == "quality")
    work = doc["working"]
    now = {"coords": facets._print([work["x_column"], work["y_column"], work["coordinates"], work["pixel_size"]])}
    assert facets.changed(qc, now) == "coords"
    assert "pixel size" in facets.stale_of("coords")["reason"]


def test_the_same_check_refuses_a_word_and_a_negative_number(pair):
    nb, data, _store, _facets = pair
    from plexora.plugins.scimap.server.adapter import RunError

    for bad in ("abc", "-1"):
        with pytest.raises(RunError, match="µm per pixel"):
            data.edit_project(nb, "a", {"pixel_size": bad, "projects": ["a"]})


def test_a_change_of_columns_still_makes_prepare_out_of_date(pair):
    nb, data, store, _facets = pair
    data.edit_project(nb, "a", {"markers": ["CD3", "CD20"], "metadata": ["CellID", "X_centroid", "Y_centroid", "DNA1"],
                                "pixel_size": "0.5", "projects": ["a"]})
    doc = store.load(nb)
    prep = next(c for c in doc["cells"] if c["tool"] == "prepare")
    assert "edited" in (prep.get("stale") or {}).get("reason", "")
    # The record takes the size either way.
    assert doc["working"]["pixel_size"]["a"] == pytest.approx(0.5)


def test_the_route_is_the_one_the_columns_step_posts_to(pair):
    nb, _data, store, _facets = pair
    with plexora.app.test_client() as c:
        answer = c.post(f"/plugins/scimap/api/notebooks/{nb}/data/projects/a",
                        json={"edits": {"pixel_size": "0.65", "projects": ["a", "b"]}}).get_json()
    assert answer["success"], answer
    assert store.load(nb)["working"]["pixel_size"] == {"a": pytest.approx(0.65), "b": pytest.approx(0.65)}


def test_ask_projects_lists_each_project_and_the_shared_size(monkeypatch):
    from plexora.plugins.scimap.server import images, units

    monkeypatch.setattr(images, "build", lambda d, w: {"entries": [
        {"value": "core1", "project": "tma"}, {"value": "core2", "project": "tma"}, {"value": "b", "project": "b"},
        {"value": "c", "project": "c"}]})
    work = {"pixel_size": {"tma": None, "b": None, "c": 0.5}}
    got = units.ask_projects({}, work, {"ask": ["core1", "core2", "b"]})
    assert got == {"projects": [{"project": "tma", "images": ["core1", "core2"]}, {"project": "b", "images": ["b"]}],
                   "known": 0.5}
    assert units.ask_projects({}, work, {"ask": []})["projects"] == []


# -- the popover (node probe) ----------------------------------------------------------------------------------

_PROBE = r"""
const mk = (tag, attrs, ...kids) => {
    const node = { tag, attrs: {}, kids: [], listeners: {}, hidden: false, disabled: false, textContent: "", value: "", placeholder: "",
        classes: new Set(tag.split(".").slice(1)),
        setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
        append(...more) { this.kids.push(...more.flat(Infinity).filter((k) => k != null && k !== false)); },
        addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
        fire(type, e) { (this.listeners[type] || []).forEach((fn) => fn(Object.assign({ target: this, preventDefault() {}, stopPropagation() {} }, e || {}))); },
        focus() { focused = this; }, select() {},
        querySelector(sel) { return find(this, (n) => n.tag.split(".")[0] === sel); } };
    node.classList = { add: (c) => node.classes.add(c), remove: (c) => node.classes.delete(c),
        toggle: (c, on) => (on ? node.classes.add(c) : node.classes.delete(c)), contains: (c) => node.classes.has(c) };
    Object.entries(attrs || {}).forEach(([k, v]) => {
        if (v == null) return;
        if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
        else if (k === "hidden") node.hidden = Boolean(v);
        else node.attrs[k] = v;
    });
    node.append(...kids.map((k) => (typeof k === "string" ? { tag: "#text", text: k, kids: [] } : k)));
    if (kids.length === 1 && typeof kids[0] === "string") node.textContent = kids[0];
    return node;
};
let focused = null;
const find = (n, ok) => { for (const k of n.kids || []) { if (k.tag && ok(k)) return k; const f = find(k, ok); if (f) return f; } return null; };
const findAll = (n, ok, out = []) => { (n.kids || []).forEach((k) => { if (k.tag && ok(k)) out.push(k); findAll(k, ok, out); }); return out; };
const text = (n) => n.tag === "#text" ? n.text : (n.kids || []).length ? n.kids.map(text).join(" ") : (n.textContent || "");
const byClass = (n, c) => find(n, (k) => k.classes && k.classes.has(c));
global.window = { ScimapDom: { h: mk, icon: () => null,
    button: (label, o) => mk("button.sm-btn" + ((o || {}).kind ? ".sm-btn-" + o.kind : ""), { onclick: (o || {}).onclick }, mk("span", null, label)) } };
const calls = [], floats = [], setups = [], applied = [], toasts = [];
let closed = 0;
window.ScimapApi = { editProject: async (id, name, edits) => { calls.push([id, name, edits]); return { view: { n: calls.length } }; } };
window.ScimapKit = { input: (o) => { const input = mk("input", { "aria-label": o.label }); input.value = o.value || ""; input.placeholder = o.placeholder || "";
    return { node: mk("label.sm-kit-input", null, input), input }; } };
window.ScimapUi = { float: (anchor, node, o) => { floats.push({ anchor, node, o }); return { place() {}, close() {}, node }; }, close: () => { closed += 1; } };
global.setTimeout = (fn) => fn();
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const P = window.ScimapPixel;
const ws = { notebookId: "nb_x", openSetup: (s) => setups.push(s), apply: (v) => applied.push(v), toast: (t) => toasts.push(t) };
const cell = { id: "q", pixel_ask: "No pixel size for a, b", pixel_set: { projects: [{ project: "a", images: ["a"] }, { project: "b", images: ["b"] }, { project: "tma", images: ["c1", "c2"] }], known: null } };
const out = {};
(async () => {
    // Nothing to set: the full setup, as before.
    P.open({}, { id: "z" }, { ws });
    out.fallback = setups.slice();
    // Opened: anchored to the button, the field focused, the words.
    const anchor = { tag: "button" };
    P.open(anchor, cell, { ws });
    let pop = floats[floats.length - 1];
    out.anchored = pop.anchor === anchor;
    out.align = pop.o.align;
    out.focus = focused && focused.attrs["aria-label"];
    out.words = text(pop.node).replace(/\s+/g, " ");
    // A word: refused in place, nothing posted.
    const main = find(pop.node, (n) => n.tag === "input");
    main.value = "abc";
    pop.node.fire("keydown", { key: "Enter", target: main });
    await new Promise((r) => setImmediate(r));
    out.refused = [calls.length, byClass(pop.node, "sm-px-error").hidden, byClass(pop.node, "sm-px-error").textContent];
    // Enter saves one value for every project: one call, the same path the Columns step takes.
    main.value = "0,325";
    pop.node.fire("keydown", { key: "Enter", target: main });
    await new Promise((r) => setImmediate(r));
    out.saved = calls.slice();
    out.after = [closed, applied.length, toasts.slice()];
    // Per image: a typed row keeps its own value, blank rows the value above.
    P.open({ tag: "button" }, cell, { ws });
    pop = floats[floats.length - 1];
    byClass(pop.node, "sm-px-expand").fire("click");
    out.expanded = [byClass(pop.node, "sm-px-list").hidden, byClass(pop.node, "sm-px-scope").textContent];
    const inputs = findAll(pop.node, (n) => n.tag === "input");
    inputs[0].value = "0.5";
    inputs[0].fire("input");
    out.placeholders = inputs.slice(1).map((i) => i.placeholder);
    inputs[1].value = "0.65";
    calls.length = 0;
    toasts.length = 0;
    byClass(pop.node, "sm-btn-primary").fire("click");
    await new Promise((r) => setImmediate(r));
    out.perImage = calls.slice();
    out.perToast = toasts.slice();
    // More in data settings: the full setup.
    setups.length = 0;
    P.open({ tag: "button" }, cell, { ws });
    byClass(floats[floats.length - 1].node, "sm-px-more").fire("click");
    out.more = setups.slice();
    process.stdout.write(JSON.stringify(out));
})();
"""


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_the_popover_sets_the_size_through_the_columns_steps_call():
    got = _node(_PROBE, str(STATIC / "scimapPixel.js"))
    assert got["fallback"] == ["columns"]
    assert got["anchored"] and got["align"] == "end"
    assert got["focus"] == "Pixel size, µm per pixel"
    for words in ("Pixel size", "µm per pixel", "Often 0.325 at 20×", "Apply to all 4 images", "Set per image",
                  "More in data settings", "Cancel", "Save"):
        assert words in got["words"], (words, got["words"])
    assert got["refused"] == [0, False, "A number of µm per pixel."]
    assert got["saved"] == [["nb_x", "a", {"pixel_size": "0.325", "projects": ["a", "b", "tma"]}]]
    assert got["after"] == [1, 1, ["Pixel size set: 0.325 µm/px"]]
    assert got["expanded"] == [False, "Blank rows use the value above"]
    assert got["placeholders"] == ["0.5", "0.5", "0.5"]
    # Row a typed 0.65; b and the two-image tma left blank take 0.5: one call per value.
    assert got["perImage"] == [["nb_x", "a", {"pixel_size": "0.65", "projects": ["a"]}],
                               ["nb_x", "b", {"pixel_size": "0.5", "projects": ["b", "tma"]}]]
    assert got["perToast"] == ["Pixel sizes set for 4 images"]
    assert got["more"] == ["columns"]


def test_the_note_opens_the_popover_and_the_page_loads_it():
    from plexora.plugins.scimap import PLUGIN

    cells = (STATIC / "scimapCells.js").read_text(encoding="utf-8")
    assert "window.ScimapPixel.open(e.currentTarget, cell, ctx)" in cells
    scripts = list(PLUGIN.scripts)
    assert scripts.index("scimapUi.js") < scripts.index("scimapPixel.js") < scripts.index("scimapCells.js")
