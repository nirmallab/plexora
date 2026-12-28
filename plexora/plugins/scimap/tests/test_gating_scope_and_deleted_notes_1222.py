"""Gating from a notebook offers the notebook's markers; a deleted notebook's notes go (2026-12-22).

scimapViewerReturn.js, on every viewer page:

- `window.PlexoraGatingScope.hidden()` answers `{markers}`, the markers the notebook left out at Prepare,
  from the tab's note "plexora:scimap-gating" (written by scimapWorkspace.noteGating; it applies when its
  `projects` holds the project on screen) or "plexora:gating-handoff" (the Gate step's openViewer; when
  its `project` is the one on screen). Only within 6 h, only when `markers_left_out` names something, and
  never for a notebook known to be deleted. csvGatingList.js reads it to leave those rows out.
- `pruneNotes()` runs as the page loads: a "plexora:scimap-gating" or "plexora:scimap-draw" note whose
  notebook answers `{exists: false}` at GET /plugins/scimap/api/notebooks/<id>/exists is removed. A
  failed or non-ok answer keeps the note. `arrive()` waits for it before showing a card, so a project
  imported again under the same name is not met by a deleted notebook's card.

The writers: noteGating (scimapWorkspace.js) and the Gate step's openViewer (scimapGate.js) carry
`markers_left_out` from the working record. ScimapApi.remove (scimapApi.js) drops the notes of the
notebooks it deleted. The server's /exists route is tested with the Flask client.

Each JS check runs the real file in node, with window, document, sessionStorage and fetch stubbed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
HOUR = 60 * 60 * 1000


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node, "-e", script, *[str(a) for a in args]], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


# -- the viewer page ----------------------------------------------------------------------------------------

# argv: the file, then a JSON setup:
#   project       the project on screen (window.flaskVariables.datasource)
#   notes         {key: note}; a note's `age` (ms) becomes `at: now - age`; a string is stored as is
#   exists        {notebook_id: true | false | "fail" | 404}: how /exists answers
#   delay         ms before an /exists answer arrives
#   readyState    "complete" runs land() (arrive) at load; "loading" does not
#   rewrite       {notebook_id: note} put back into "plexora:scimap-gating" after pruning
_VIEWER = r"""
const fs = require("fs");
const vm = require("vm");
const setup = JSON.parse(process.argv[2]);
const now = Date.now();

const store = new Map();
const sessionStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k) };
const put = (key, note) => sessionStorage.setItem(key, typeof note === "string" ? note
    : JSON.stringify(Object.assign({}, note, { at: now - (note.age || 0) })));
Object.entries(setup.notes || {}).forEach(([k, v]) => put(k, v));

const events = [];
class Elem {
    constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.style = {}; this.attrs = {}; this.dataset = {};
        this.id = ""; this.className = ""; this.parentNode = null; this.offsetWidth = 200; this.offsetHeight = 40;
        const cls = new Set(); this.classList = { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }; }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === doc.body || n === doc.head; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
    append(...cs) { cs.forEach((c) => this.appendChild(c)); }
    prepend(c) { c.parentNode = this; this.children.unshift(c); }
    remove() { if (this.parentNode) { this.parentNode.children = this.parentNode.children.filter((x) => x !== this); this.parentNode = null; } }
    addEventListener() {}
    getBoundingClientRect() { return { left: 0, top: 0, width: 200, height: 40 }; }
    get text() { return [this.textContent || ""].concat(this.children.map((c) => c.text)).join(""); }
}
const find = (n, id) => { if (n.id === id) return n; for (const c of n.children) { const f = find(c, id); if (f) return f; } return null; };
const doc = {
    readyState: setup.readyState || "loading",
    body: new Elem("body"), head: new Elem("head"),
    createElement: (t) => new Elem(t),
    getElementById: (id) => find(doc.body, id) || find(doc.head, id),
    addEventListener() {}, removeEventListener() {},
};
doc.body.dataset = {};
const origAppend = doc.body.appendChild.bind(doc.body);
doc.body.appendChild = (c) => { if (c.id === "sm_viewer_return") events.push("card"); return origAppend(c); };

const fetched = [];
const answer = (body, status) => ({ ok: (status || 200) < 400, status: status || 200, json: async () => body });
async function fetch(url, init) {
    fetched.push(url);
    const m = /\/plugins\/scimap\/api\/notebooks\/([^/]+)\/exists$/.exec(url);
    if (m) {
        const id = decodeURIComponent(m[1]);
        events.push("exists:" + id);
        if (setup.delay) await new Promise((r) => setTimeout(r, setup.delay));
        const said = (setup.exists || {})[id];
        events.push("answered:" + id);
        if (said === "fail") throw new TypeError("Failed to fetch");
        if (typeof said === "number") return answer({ success: false }, said);
        return answer({ success: true, exists: said === undefined ? true : said });
    }
    if (/\/plugins\/scimap\/api\/overlay$/.test(url)) { events.push("overlay"); return answer({ overlay: null }); }
    return answer({});
}

const window = {
    sessionStorage, localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    flaskVariables: { datasource: setup.project }, location: { search: "", href: "" },
    innerWidth: 1200, innerHeight: 800, addEventListener() {},
};
const sandbox = { window, document: doc, fetch, console, setTimeout, clearTimeout, URLSearchParams,
    requestAnimationFrame: (f) => setTimeout(f, 0), cancelAnimationFrame: clearTimeout };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox, { filename: process.argv[1] });

const scope = () => { try { return window.PlexoraGatingScope.hidden(); } catch (err) { return "threw: " + err.message; } };
(async () => {
    const before = scope();
    await new Promise((r) => setTimeout(r, (setup.delay || 0) + 150));
    Object.entries(setup.rewrite || {}).forEach(([, note]) => put("plexora:scimap-gating", note));
    const card = doc.getElementById("sm_viewer_return");
    process.stdout.write(JSON.stringify({
        before, after: scope(),
        left: Object.fromEntries([...store.entries()].map(([k, v]) => [k, v])),
        fetched, events,
        card: card ? card.text : null,
    }));
})();
"""


def _viewer(**setup):
    setup.setdefault("project", "tonsil")
    return _node(_VIEWER, STATIC / "scimapViewerReturn.js", json.dumps(setup))


GATING = "plexora:scimap-gating"
DRAW = "plexora:scimap-draw"
HANDOFF = "plexora:gating-handoff"


def _gating(**extra):
    return {"notebook_id": "nb_1", "title": "Tonsil notebook", "projects": ["tonsil", "spleen"],
            "markers_left_out": ["DNA1", "PanCK"], **extra}


# PlexoraGatingScope.hidden()


def test_the_notebooks_left_out_markers_are_the_scope_on_its_images():
    got = _viewer(notes={GATING: _gating()})
    assert got["before"] == {"markers": ["DNA1", "PanCK"], "by": "Tonsil notebook"}
    assert got["after"] == got["before"]


def test_another_projects_page_has_no_scope():
    assert _viewer(project="lung", notes={GATING: _gating()})["after"] is None


def test_a_note_older_than_six_hours_has_no_scope():
    assert _viewer(notes={GATING: _gating(age=6 * HOUR + 60_000)})["after"] is None
    assert _viewer(notes={GATING: _gating(age=6 * HOUR - 60_000)})["after"] is not None


def test_a_note_leaving_nothing_out_has_no_scope():
    assert _viewer(notes={GATING: _gating(markers_left_out=[])})["after"] is None
    assert _viewer(notes={GATING: {k: v for k, v in _gating().items() if k != "markers_left_out"}})["after"] is None


def test_the_gate_steps_handoff_is_a_scope_on_its_own_project():
    handoff = {"project": "tonsil", "marker": "CD3", "images": ["tonsil"], "markers_left_out": ["CD20"]}
    assert _viewer(notes={HANDOFF: handoff})["after"]["markers"] == ["CD20"]
    assert _viewer(project="spleen", notes={HANDOFF: handoff})["after"] is None
    assert _viewer(notes={HANDOFF: dict(handoff, age=7 * HOUR)})["after"] is None


def test_a_gating_note_leaving_nothing_out_gives_way_to_the_handoff():
    handoff = {"project": "tonsil", "markers_left_out": ["CD20"]}
    got = _viewer(notes={GATING: _gating(markers_left_out=[]), HANDOFF: handoff})
    assert got["after"]["markers"] == ["CD20"]


def test_marker_names_come_back_as_strings():
    assert _viewer(notes={GATING: _gating(markers_left_out=[7, "CD3"])})["after"]["markers"] == ["7", "CD3"]


def test_an_unreadable_note_is_no_scope_and_no_error():
    got = _viewer(notes={GATING: "{not json", HANDOFF: "also not"})
    assert got["before"] is None and got["after"] is None


def test_a_deleted_notebooks_note_is_no_scope_even_written_again():
    """Pruned at load: the note goes, and the id is remembered, so a note naming it again is skipped."""
    got = _viewer(notes={GATING: _gating()}, exists={"nb_1": False}, rewrite={"nb_1": _gating()})
    assert GATING in got["left"], "the rewritten note is in storage"
    assert got["after"] is None


# pruneNotes() at load


def test_notes_of_a_deleted_notebook_are_removed_at_load():
    got = _viewer(notes={GATING: _gating(), DRAW: {"notebook_id": "nb_2", "project": "tonsil"}},
                  exists={"nb_1": False, "nb_2": False})
    assert GATING not in got["left"] and DRAW not in got["left"]
    asked = [u for u in got["fetched"] if u.endswith("/exists")]
    assert sorted(asked) == ["/plugins/scimap/api/notebooks/nb_1/exists", "/plugins/scimap/api/notebooks/nb_2/exists"]


def test_notes_of_a_notebook_that_exists_are_kept():
    got = _viewer(notes={GATING: _gating(), DRAW: {"notebook_id": "nb_2", "project": "tonsil"}},
                  exists={"nb_1": True, "nb_2": True})
    assert GATING in got["left"] and DRAW in got["left"]
    assert got["after"] == {"markers": ["DNA1", "PanCK"], "by": "Tonsil notebook"}


@pytest.mark.parametrize("said", ["fail", 404, 500])
def test_a_server_that_does_not_answer_keeps_the_note(said):
    got = _viewer(notes={GATING: _gating()}, exists={"nb_1": said})
    assert GATING in got["left"]
    assert got["after"] is not None


def test_only_the_deleted_notebooks_note_goes():
    got = _viewer(notes={GATING: _gating(), DRAW: {"notebook_id": "nb_2", "project": "tonsil"}},
                  exists={"nb_1": True, "nb_2": False})
    assert GATING in got["left"] and DRAW not in got["left"]


def test_the_notebook_id_is_sent_encoded():
    got = _viewer(notes={GATING: _gating(notebook_id="a b/c")}, exists={"a b/c": False})
    assert "/plugins/scimap/api/notebooks/a%20b%2Fc/exists" in got["fetched"]
    assert GATING not in got["left"]


def test_a_note_without_a_notebook_is_not_asked_about_and_kept():
    note = {k: v for k, v in _gating().items() if k != "notebook_id"}
    got = _viewer(notes={GATING: note})
    assert not [u for u in got["fetched"] if u.endswith("/exists")]
    assert GATING in got["left"]


def test_other_notes_are_not_pruned():
    """Only the gating and drawing notes name a notebook to check; the Gate step's handoff is left alone."""
    got = _viewer(notes={HANDOFF: {"project": "tonsil", "notebook_id": "nb_9", "markers_left_out": ["CD3"]}},
                  exists={"nb_9": False})
    assert HANDOFF in got["left"]
    assert not [u for u in got["fetched"] if u.endswith("/exists")]


# arrive() waits for the pruning


def test_a_deleted_notebooks_gating_card_is_not_shown_even_when_the_answer_is_slow():
    got = _viewer(readyState="complete", delay=120, notes={GATING: _gating()}, exists={"nb_1": False})
    assert got["card"] is None, f"a deleted notebook's card was shown: {got['card']!r}"
    assert GATING not in got["left"]
    # With no note left, the page goes on to ask for an overlay, after the answer.
    assert got["events"].index("answered:nb_1") < got["events"].index("overlay")


def test_a_deleted_notebooks_drawing_card_is_not_shown():
    got = _viewer(readyState="complete", delay=120, notes={DRAW: {"notebook_id": "nb_2", "project": "tonsil",
                                                                  "title": "Tonsil notebook"}},
                  exists={"nb_2": False})
    assert got["card"] is None
    assert DRAW not in got["left"]


def test_a_live_notebooks_gating_card_is_shown_after_the_answer():
    got = _viewer(readyState="complete", delay=120, notes={GATING: _gating()}, exists={"nb_1": True})
    assert got["card"] is not None and "Gating" in got["card"] and "Tonsil notebook" in got["card"]
    assert got["events"].index("answered:nb_1") < got["events"].index("card")


def test_a_failed_answer_still_shows_the_card():
    got = _viewer(readyState="complete", notes={GATING: _gating()}, exists={"nb_1": "fail"})
    assert got["card"] is not None and "Gating" in got["card"]


# -- the writers of markers_left_out ------------------------------------------------------------------------

_NOTE_GATING = r"""
const store = new Map();
global.window = { ScimapDom: {}, ScimapApi: {},
    sessionStorage: { getItem: (k) => store.get(k) || null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const W = window.ScimapWorkspace.Workspace.prototype;
const out = {};
for (const [name, working] of Object.entries({ left: { exists: true, markers_left_out: ["DNA1", "PanCK"] },
                                               none: { exists: true }, noWorking: undefined })) {
    store.clear();
    const ws = { notebookId: "nb_1", view: { notebook: { title: "T" }, workflow: { stages: [] }, working } };
    W.noteGating.call(ws, ["tonsil"], { project: "tonsil" });
    out[name] = JSON.parse(store.get("plexora:scimap-gating"));
}
process.stdout.write(JSON.stringify(out));
"""


def test_note_gating_carries_the_markers_left_out_at_prepare():
    got = _node(_NOTE_GATING, STATIC / "scimapWorkspace.js")
    assert got["left"]["markers_left_out"] == ["DNA1", "PanCK"]
    assert got["left"]["notebook_id"] == "nb_1" and got["left"]["projects"] == ["tonsil"]
    assert got["none"]["markers_left_out"] == []
    assert got["noWorking"]["markers_left_out"] == []


_GATE_HANDOFF = r"""
const store = new Map();
const dom = new Proxy({}, { get: () => () => ({}) });
global.window = { ScimapDom: dom, ScimapApi: {}, ScimapKit: {}, ScimapUi: {},
    sessionStorage: { getItem: (k) => store.get(k) || null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) } };
const src = require("fs").readFileSync(process.argv[1], "utf8");
const marker = "return { body, reload,";
if (!src.includes(marker)) throw new Error("scimapGate.js no longer ends with `" + marker + "`");
require("vm").runInThisContext(src.replace(marker, "return { openViewer, body, reload,"));
const out = {};
for (const [name, working] of Object.entries({ left: { markers_left_out: ["CD20"] }, none: {}, nothing: null })) {
    store.clear();
    const viewed = [];
    const g = { p: { marker: "CD3", markerB: null, images: ["tonsil"] }, setup: { images: [{ name: "tonsil", project: "tonsil" }] } };
    const ctx = { working: () => working, viewInViewer: (id, body) => viewed.push([id, body]) };
    window.ScimapGate.openViewer({ g, cell: { id: "c1" }, ctx, vals: {} });
    out[name] = { note: JSON.parse(store.get("plexora:gating-handoff")), viewed };
}
process.stdout.write(JSON.stringify(out));
"""


def test_the_gate_steps_handoff_carries_the_markers_left_out():
    got = _node(_GATE_HANDOFF, STATIC / "scimapGate.js")
    assert got["left"]["note"]["markers_left_out"] == ["CD20"]
    assert got["left"]["note"]["project"] == "tonsil" and got["left"]["note"]["marker"] == "CD3"
    assert got["left"]["viewed"] == [["c1", {"project": "tonsil", "tool": "gating"}]]
    assert got["none"]["note"]["markers_left_out"] == []
    assert got["nothing"]["note"]["markers_left_out"] == []


_HANDOFF_TAKEN = r"""
const fs = require("fs");
const vm = require("vm");
const GATING_STATIC = process.argv[2];
const store = new Map();
const sessionStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k) };
store.set("plexora:gating-handoff", JSON.stringify({ project: "tonsil", marker: "CD3", images: ["tonsil"], at: Date.now(),
    markers_left_out: ["CD20"] }));
const ready = [];
const document = { readyState: "loading", addEventListener: (t, f) => { if (t === "DOMContentLoaded") ready.push(f); },
    body: { dataset: {} } };
const window = { sessionStorage, localStorage: { getItem: () => null, setItem() {} }, flaskVariables: { datasource: "tonsil" },
    location: { search: "?tool=gating" }, addEventListener() {} };
const sandbox = { window, document, console, setTimeout, clearTimeout, URLSearchParams,
    fetch: async () => ({ ok: true, json: async () => ({ success: true, exists: true, overlay: null }) }) };
vm.createContext(sandbox);
// The viewer page's plugin scripts, both of them loaded with the page.
vm.runInContext(fs.readFileSync(GATING_STATIC + "/gatingAgentBridge.js", "utf8"), sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
// The page finishes parsing; the gating list's init comes later, after the dataset's description arrives
// over the network (main.js activatePluginInstance -> record.instance.init(databaseDescription, ...)).
ready.forEach((f) => f());
setTimeout(() => {
    process.stdout.write(JSON.stringify({ scope: window.PlexoraGatingScope.hidden(), note: store.has("plexora:gating-handoff") }));
    process.exit(0);
}, 50);
"""


def test_the_gate_steps_scope_survives_until_the_gating_list_is_built():
    got = _node(_HANDOFF_TAKEN, STATIC / "scimapViewerReturn.js",
                STATIC.parents[1] / "gating" / "static")
    assert got["scope"] == {"markers": ["CD20"], "by": "the notebook"}, got


# -- ScimapApi.remove drops the deleted notebooks' notes ---------------------------------------------------

_REMOVE = r"""
const store = new Map();
const calls = [];
const setup = JSON.parse(process.argv[2]);
global.document = { querySelector: () => null };
global.FormData = class {};
global.fetch = async (url, init) => {
    calls.push([init.method, url, init.body ? JSON.parse(init.body) : null]);
    return { ok: setup.status < 400, status: setup.status, json: async () => (setup.status < 400 ? { success: true, deleted: [] } : { success: false, error: "unknown_notebook" }) };
};
global.window = { sessionStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k) } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
Object.entries(setup.notes).forEach(([k, v]) => store.set(k, typeof v === "string" ? v : JSON.stringify(v)));
(async () => {
    let refused = null;
    try { await window.ScimapApi.remove(setup.id, setup.body); } catch (err) { refused = err.code; }
    process.stdout.write(JSON.stringify({ left: [...store.keys()].sort(), calls, refused }));
})();
"""


def _remove(notes, id="nb_1", body=None, status=200):
    return _node(_REMOVE, STATIC / "scimapApi.js",
                 json.dumps({"notes": notes, "id": id, "body": body, "status": status}))


def test_deleting_a_notebook_drops_its_gating_and_drawing_notes():
    got = _remove({GATING: {"notebook_id": "nb_1"}, DRAW: {"notebook_id": "nb_1"}, HANDOFF: {"project": "x"}})
    assert got["left"] == [HANDOFF]
    assert got["calls"] == [["DELETE", "/api/notebooks/nb_1", {}]]


def test_the_notebooks_deleted_with_it_lose_their_notes_too():
    got = _remove({GATING: {"notebook_id": "nb_2"}, DRAW: {"notebook_id": "nb_3"}}, body={"data": True, "also": ["nb_2"]})
    assert got["left"] == [DRAW], "nb_3 was not deleted: its drawing note stays"
    assert got["calls"][0][2] == {"data": True, "also": ["nb_2"]}


def test_another_notebooks_notes_are_kept():
    got = _remove({GATING: {"notebook_id": "nb_9"}, DRAW: {"notebook_id": "nb_9"}})
    assert got["left"] == [DRAW, GATING]


def test_a_refused_delete_keeps_the_notes():
    got = _remove({GATING: {"notebook_id": "nb_1"}}, status=404)
    assert got["refused"] == "unknown_notebook"
    assert got["left"] == [GATING]


def test_an_unreadable_note_does_not_fail_the_delete():
    got = _remove({GATING: "{oops", DRAW: {"notebook_id": "nb_1"}})
    assert got["refused"] is None
    assert got["left"] == [GATING]


# -- GET /plugins/scimap/api/notebooks/<id>/exists ----------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    import plexora
    from plexora.server import plugins as plugin_registry
    from tests.helpers import use_data_root

    use_data_root(monkeypatch, tmp_path / "library")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def _notebook(client, tmp_path, name="tonsil"):
    rng = np.random.default_rng(0)
    n = 80
    path = tmp_path / "in" / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                  "Y_centroid": rng.uniform(0, 500, n), "CD3": rng.lognormal(6, 0.6, n)}).to_csv(path, index=False)
    body = client.post("/plugins/scimap/api/tables", json={"path": str(path)}).get_json()
    return body["notebook_id"]


def test_exists_says_yes_for_a_notebook_and_no_once_it_is_deleted(client, tmp_path):
    nb = _notebook(client, tmp_path)
    answer = client.get(f"/plugins/scimap/api/notebooks/{nb}/exists")
    assert answer.status_code == 200
    assert answer.get_json()["exists"] is True
    assert client.delete(f"/plugins/scimap/api/notebooks/{nb}", json={}).status_code == 200
    answer = client.get(f"/plugins/scimap/api/notebooks/{nb}/exists")
    assert answer.status_code == 200, "a deleted notebook is a plain no, not a 404 (the viewer keeps a note on a non-ok)"
    assert answer.get_json()["exists"] is False


@pytest.mark.parametrize("notebook_id", ["nb_never_made", "..", "not a valid id!"])
def test_exists_says_no_for_an_id_that_names_nothing(client, notebook_id):
    from urllib.parse import quote

    answer = client.get(f"/plugins/scimap/api/notebooks/{quote(notebook_id, safe='')}/exists")
    assert answer.status_code == 200
    assert answer.get_json()["exists"] is False


def test_exists_only_reads(client, tmp_path):
    from plexora.plugins.scimap.server import store

    nb = _notebook(client, tmp_path)
    before = store.load(nb).get("revision")
    client.get(f"/plugins/scimap/api/notebooks/{nb}/exists")
    assert store.load(nb).get("revision") == before
