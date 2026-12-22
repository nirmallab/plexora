"""Gating opened from a SCIMAP notebook offers only the markers that notebook analyses.

A notebook's Prepare can leave markers out of the analysis. When the person goes from that notebook to
gate in the viewer, the gating list (csvGatingList.js `init`) asks `window.PlexoraGatingScope.hidden()`
(set by scimapViewerReturn.js) which markers to leave out of its rows:

- the rows are the dataset's markers less the scope's `markers`;
- a scope that would hide every marker is ignored: all are kept;
- no scope at all (gating opened on its own) keeps every marker.

The real `init`, run in node with the DOM, d3 and Dropzone stubbed; `_.each` records the list it is
asked to draw rows for instead of drawing them.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

GATING = Path(__file__).resolve().parents[1] / "static" / "csvGatingList.js"

_INIT = r"""
const vm = require("vm");
const fs = require("fs");
const scope = JSON.parse(process.argv[2]);

const element = () => ({ style: {}, classList: { add() {}, remove() {} }, children: [],
    appendChild(c) { this.children.push(c); return c; }, setAttribute() {}, addEventListener() {},
    getBoundingClientRect() { return { left: 0, top: 0, width: 300, height: 400 }; }, click() {} });
const drawn = [];
const sandbox = {
    console,
    window: { Plexora: { registerPlugin() {} } },
    document: { getElementById: () => element(), createElement: () => element() },
    _: { each: (list) => { drawn.push([...list]); } },
    d3: { select: () => ({ style() { return this; } }) },
    Dropzone: class { constructor() {} on() {} },
};
sandbox.globalThis = sandbox;
if (scope.kind === "hides") {
    sandbox.window.PlexoraGatingScope = { hidden: () => ({ markers: scope.markers, by: "Notebook" }) };
} else if (scope.kind === "null") {
    sandbox.window.PlexoraGatingScope = { hidden: () => null };
} else if (scope.kind === "not-a-function") {
    sandbox.window.PlexoraGatingScope = { hidden: "nope" };
}
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8") + "\nglobalThis.CSVGatingList = CSVGatingList;", sandbox,
                { filename: process.argv[1] });

const markers = ["DNA1", "CD3", "CD8a", "PanCK"];
const list = { dataset: { table: { markers } }, ctx: { url: (p) => p }, datasource: "ds",
    addDownloadEvents() {}, addEventsLinked() {} };
sandbox.CSVGatingList.prototype.init.call(list, {}, null);
process.stdout.write(JSON.stringify({ columns: list.columns, drawn: drawn[0], markers }));
"""


def _init(scope):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", _INIT, str(GATING), json.dumps(scope)], capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def test_markers_the_notebook_left_out_are_not_rows():
    got = _init({"kind": "hides", "markers": ["DNA1", "PanCK"]})
    assert got["columns"] == ["CD3", "CD8a"]
    assert got["drawn"] == ["CD3", "CD8a"], "the rows drawn are the kept markers, in the dataset's order"


def test_a_scope_naming_a_marker_the_dataset_lacks_hides_only_what_it_has():
    got = _init({"kind": "hides", "markers": ["CD20", "DNA1"]})
    assert got["columns"] == ["CD3", "CD8a", "PanCK"]


def test_a_scope_that_would_hide_every_marker_is_ignored():
    got = _init({"kind": "hides", "markers": ["DNA1", "CD3", "CD8a", "PanCK"]})
    assert got["columns"] == got["markers"]
    assert got["drawn"] == got["markers"]


@pytest.mark.parametrize("kind", ["absent", "null", "not-a-function"])
def test_without_a_scope_every_marker_is_a_row(kind):
    got = _init({"kind": kind})
    assert got["columns"] == got["markers"]
    assert got["drawn"] == got["markers"]


def test_the_rows_are_a_copy_not_the_datasets_own_list():
    """`this.columns` is mutated elsewhere in the list (rebuilds); it must never alias the shared
    dataset's marker list, with or without a scope."""
    script = _INIT.replace(
        'process.stdout.write(JSON.stringify({ columns: list.columns, drawn: drawn[0], markers }));',
        'process.stdout.write(JSON.stringify({ same: list.columns === markers }));')
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    for scope in ({"kind": "absent"}, {"kind": "hides", "markers": ["DNA1", "CD3", "CD8a", "PanCK"]}):
        done = subprocess.run([node, "-e", script, str(GATING), json.dumps(scope)], capture_output=True,
                              text=True, encoding="utf-8", timeout=60)
        assert done.returncode == 0, done.stderr[-3000:]
        assert json.loads(done.stdout) == {"same": False}
