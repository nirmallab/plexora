"""The data field asks where each cell is when the file names nothing like a position.

`PlexoraDataSourceField` (plexora/client/src/js/views/dataSourceField.js) inspects the path through
`inspect_data`. When the answer carries `coordinates: {}` (the server looked and found nothing) and the
file has obs columns or obsm arrays, the field shows X and Y selects:

- `value().coordinates` is `{source: "obs", x_column, y_column}` once both columns are chosen, or
  `{source: "obsm", obsm_key}` when X names an obsm array (it holds both axes; Y is disabled);
- `blocking()` says what is still wanted until they are chosen;
- an answer with no `coordinates` key (an older server, a data node) asks nothing, nor does a found
  position or a file with nothing to choose from.

The real file runs in node with a small DOM, `Option` and `fetch` stubbed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FIELD = Path(__file__).resolve().parents[1] / "plexora" / "client" / "src" / "js" / "views" / "dataSourceField.js"

_FIELD = r"""
const fs = require("fs");
const vm = require("vm");
const setup = JSON.parse(process.argv[2]);

class Elem {
    constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {};
        this.hidden = false; this.disabled = false; this.parentNode = null; this.className = ""; this._text = "";
        const cls = new Set(); this.classList = { add: (...c) => c.forEach((x) => cls.add(x)), remove: (...c) => c.forEach((x) => cls.delete(x)),
            contains: (c) => cls.has(c) }; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
    append(...cs) { cs.forEach((c) => this.appendChild(c)); }
    replaceChildren(...cs) { this.children = []; this._value = undefined; this.append(...cs); }
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
    set textContent(v) { this._text = String(v); }
    get options() { return this.children.filter((c) => c.tagName === "OPTION"); }
    get value() {
        if (this.tagName !== "SELECT") return this._value === undefined ? "" : this._value;
        if (this._value !== undefined) return this._value;
        return this.options.length ? this.options[0].value : "";
    }
    set value(v) {
        if (this.tagName !== "SELECT") { this._value = String(v); return; }
        // A select takes only a value one of its options has, as a browser's does.
        this._value = this.options.some((o) => o.value === String(v)) ? String(v) : "";
    }
}
class Option extends Elem {
    constructor(text, value) { super("option"); this._text = text; this._value = value === undefined ? text : String(value); }
    get value() { return this._value; }
}
const walk = (n, f) => { const out = []; const go = (x) => { if (f(x)) out.push(x); x.children.forEach(go); }; go(n); return out; };

const asked = [];
async function fetch(url, init) {
    asked.push({ url, body: JSON.parse(init.body) });
    return { ok: true, json: async () => setup.payload };
}
const window = {};
const sandbox = { window, document: { createElement: (t) => new Elem(t) }, Option, fetch, console, setTimeout, clearTimeout,
    plexoraUrl: (p) => "/" + p };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox, { filename: process.argv[1] });

const container = new Elem("div");
const emitted = [];
const field = window.PlexoraDataSourceField.mount(container, { value: "C:/data/cells.h5ad", inspect: true,
    onChange: (v) => emitted.push(v) });

const xSelect = walk(container, (n) => n.getAttribute && n.getAttribute("aria-label") === "X coordinate")[0];
const ySelect = walk(container, (n) => n.getAttribute && n.getAttribute("aria-label") === "Y coordinate")[0];
const coordField = xSelect.parentNode.parentNode;
const snap = (label) => ({
    label,
    shown: !coordField.hidden,
    blocking: field.blocking(),
    coordinates: field.value().coordinates === undefined ? "absent" : field.value().coordinates,
    last: emitted.length ? (emitted[emitted.length - 1].coordinates === undefined ? "absent" : emitted[emitted.length - 1].coordinates) : null,
    x: xSelect.options.map((o) => [o.textContent, o.value]),
    y: ySelect.options.map((o) => [o.textContent, o.value]),
    yDisabled: ySelect.disabled,
});
const choose = (select, value) => { select.value = value; select.onchange && select.onchange(); };

(async () => {
    await new Promise((r) => setTimeout(r, 0));
    await field.settled();
    const out = [snap("inspected")];
    for (const [which, value] of setup.picks || []) {
        choose(which === "x" ? xSelect : ySelect, value);
        out.push(snap(which + "=" + value));
    }
    process.stdout.write(JSON.stringify({ steps: out, asked }));
})();
"""


def _field(payload, picks=()):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", _FIELD, str(FIELD), json.dumps({"payload": payload, "picks": list(picks)})],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def _answer(**extra):
    return {"ok": True, "data_type": "anndata", "tables": [], "ambiguous": [], **extra}


NOTHING_FOUND = _answer(coordinates={}, obs_columns=["CellID", "px", "py", "Area"],
                        obsm=[{"name": "X_umap", "shape": [60, 2]}, {"name": "positions", "shape": [60, 2]}])


def test_nothing_found_shows_the_x_and_y_selects_and_blocks():
    first = _field(NOTHING_FOUND)["steps"][0]
    assert first["shown"] is True
    assert first["blocking"] and "X and Y" in first["blocking"]
    assert first["coordinates"] == "absent"
    assert first["x"] == [["X…", ""], ["CellID", "obs:CellID"], ["px", "obs:px"], ["py", "obs:py"], ["Area", "obs:Area"],
                          ["X_umap (obsm, X and Y)", "obsm:X_umap"], ["positions (obsm, X and Y)", "obsm:positions"]]
    assert first["y"] == [["Y…", ""], ["CellID", "CellID"], ["px", "px"], ["py", "py"], ["Area", "Area"]]


def test_two_obs_columns_answer_it():
    steps = _field(NOTHING_FOUND, picks=[("x", "obs:px"), ("y", "py")])["steps"]
    x_only, both = steps[1], steps[2]
    assert x_only["coordinates"] == "absent" and x_only["blocking"], "X alone is not an answer"
    assert both["coordinates"] == {"source": "obs", "x_column": "px", "y_column": "py"}
    assert both["blocking"] is None
    assert both["last"] == both["coordinates"], "onChange carries the answer"


def test_y_first_then_x_answers_it():
    steps = _field(NOTHING_FOUND, picks=[("y", "py"), ("x", "obs:px")])["steps"]
    assert steps[1]["coordinates"] == "absent" and steps[1]["blocking"]
    assert steps[2]["coordinates"] == {"source": "obs", "x_column": "px", "y_column": "py"}


def test_an_obsm_array_answers_both_axes():
    steps = _field(NOTHING_FOUND, picks=[("x", "obsm:positions")])["steps"]
    assert steps[1]["coordinates"] == {"source": "obsm", "obsm_key": "positions"}
    assert steps[1]["blocking"] is None
    assert steps[1]["yDisabled"] is True


def test_going_back_from_an_array_to_a_column_asks_for_y_again():
    steps = _field(NOTHING_FOUND, picks=[("x", "obsm:positions"), ("x", "obs:px")])["steps"]
    back = steps[2]
    assert back["yDisabled"] is False
    assert back["coordinates"] == "absent" and back["blocking"]


def test_clearing_x_takes_the_answer_back():
    steps = _field(NOTHING_FOUND, picks=[("x", "obs:px"), ("y", "py"), ("x", "")])["steps"]
    assert steps[3]["coordinates"] == "absent" and steps[3]["blocking"]
    assert steps[3]["last"] == "absent"


def test_obsm_alone_is_enough_to_ask():
    first = _field(_answer(coordinates={}, obs_columns=[], obsm=[{"name": "positions"}]))["steps"][0]
    assert first["shown"] is True and first["blocking"]
    assert first["x"][-1] == ["positions (obsm, X and Y)", "obsm:positions"]


@pytest.mark.parametrize("payload", [
    _answer(obs_columns=["px", "py"], obsm=[]),                                        # no `coordinates` key
    _answer(coordinates={"source": "obs", "x_column": "X_centroid", "y_column": "Y_centroid"},
            obs_columns=["X_centroid", "Y_centroid"]),                                 # found
    _answer(coordinates={}, obs_columns=[], obsm=[]),                                  # nothing to choose from
], ids=["absent", "found", "no-columns"])
def test_no_question_when_the_answer_does_not_call_for_one(payload):
    first = _field(payload)["steps"][0]
    assert first["shown"] is False
    assert first["blocking"] is None
    assert first["coordinates"] == "absent"


def test_the_inspection_is_the_one_the_field_sends():
    got = _field(NOTHING_FOUND)
    assert got["asked"] == [{"url": "/inspect_data", "body": {"path": "C:/data/cells.h5ad", "table": None,
                                                              "datasource": None}}]
