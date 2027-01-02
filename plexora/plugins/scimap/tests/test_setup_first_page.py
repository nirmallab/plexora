"""The Prepare setup opens on the first page after the data is chosen (Columns), even when every answer is
already filled in: a notebook opened from Segment & Quantify on an .h5ad went straight to Review (owner,
2026-12-14). The Data step comes first only when the data itself needs an answer."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"

_FIRST = r"""
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, n() {}, tildePath() {} }, ScimapApi: {}, ScimapKit: {} };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const first = window.ScimapSetup.Setup.prototype.firstStep;
const steps = window.ScimapSetup.STEPS.filter((s) => s.id !== "pieces");
const setup = (needs) => ({ visible: () => steps, needs: (id) => needs.includes(id) });
process.stdout.write(JSON.stringify({
    settled: first.call(setup([])),
    preprocess: first.call(setup(["preprocess"])),
    data: first.call(setup(["data", "columns"])),
}));
"""


def test_the_setup_opens_after_the_data_is_chosen_even_when_all_is_preselected():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _FIRST, str(STATIC / "scimapSetup.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == {"settled": "columns", "preprocess": "columns", "data": "data"}


_ACROSS = r"""
global.document = { activeElement: null };
global.window = { ScimapDom: { h() { return {}; }, icon() {}, button() {}, n: String, tildePath() {} }, ScimapApi: {}, ScimapKit: {} };
const load = (p) => require("vm").runInThisContext(require("fs").readFileSync(p, "utf8"), { filename: p });
load(process.argv[1]); load(process.argv[2]);
const P = window.ScimapSetup.Setup.prototype;
const row = (project, columns, roles, more) => Object.assign({ project, has_table: true, supported: true, type: "csv", src: project + ".csv",
    columns, marker_names: columns.filter((c) => /^CD/.test(c)), metadata: columns.filter((c) => !/^CD/.test(c)), roles, missing: [],
    shape_key: project, single_image: false, pixel_size: null }, more);
const make = (rows) => {
    const s = Object.create(P);
    Object.assign(s, { data: { rows }, said: [], painted: 0, ws: { view: { notebook: { id: "n", cells: [] } }, toast: (t) => s.said.push(t) },
        state: { drafts: {}, group: 0, step: "columns", notice: null, picked: new Set() },
        paint() { s.painted += 1; }, paintRail() {}, paintFoot() {} });
    return s;
};
const A = () => row("A", ["id", "x1", "y1", "img", "CD3", "CD4"], { cell_id: "id", x: "x1", y: "y1", image_id: null });
const B = () => row("B", ["id", "x1", "y1", "img", "CD3", "CD8", "area"], { cell_id: null, x: null, y: null, image_id: null }, { missing: ["cell_id"] });
const C = () => row("C", ["id", "x1", "row", "CD3"], { cell_id: null, x: "x1", y: "row", image_id: null });
const D = () => row("D", [], { x: null, y: null }, { type: "anndata", metadata: ["id", "x1", "y1", "img"], missing: ["x", "y"] });
(async () => {
    const s = make([A(), B(), C(), D()]);
    const key = (p) => s.groups().find((g) => g.rows[0].project === p).key;
    const mine = s.draftOf(s.groups()[0]);
    s.state.drafts[key("A")] = Object.assign({}, mine, { roles: Object.assign({}, mine.roles, { image_id: "img" }), single_image: false,
        markers: ["CD4"], metadata: ["id", "x1", "y1", "img", "CD3"], dirty: true });
    s.useForAll();
    const out = { B: s.state.drafts[key("B")], C: s.state.drafts[key("C")], D: s.state.drafts[key("D")], said: s.said };
    const again = make([A(), A()]);
    again.data.rows[1].project = "A2"; again.data.rows[1].shape_key = "A2";
    again.useForAll();
    out.same = [again.said, Object.keys(again.state.drafts).length];

    // The records stamp moved while A is being edited.
    const look = async (rows) => {
        const t = make([A(), B()]);
        t.state.drafts.A = Object.assign({}, t.draftOf(t.groups()[0]), { dirty: true, roles: { image_id: "img" } });
        window.ScimapApi.data = async () => ({ data: { rows } });
        await t.refresh();
        return { notice: t.state.notice, kept: Boolean(t.state.drafts.A), rows: t.data.rows.length, painted: t.painted };
    };
    out.own = await look([A(), Object.assign(B(), { stamp: 2, cells: 10 })]);
    out.more = await look([A(), B(), C()]);
    out.elsewhere = await look([Object.assign(A(), { roles: { cell_id: "id", x: "x1", y: "y1", image_id: "img" } }), B()]);
    process.stdout.write(JSON.stringify(out));
})();
"""


def _across():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", _ACROSS, str(STATIC / "scimapColumns.js"), str(STATIC / "scimapSetup.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_the_columns_chosen_on_one_table_are_used_for_every_other():
    got = _across()
    b = got["B"]
    assert {k: b["roles"][k] for k in ("cell_id", "x", "y", "image_id")} == {"cell_id": "id", "x": "x1", "y": "y1", "image_id": "img"}
    assert b["dirty"] and b["missing"] == [] and b["single_image"] is False
    # The side a shared column is on goes with them; a column only this table has stays where it was.
    assert b["markers"] == ["CD8"] and "CD3" in b["metadata"] and "area" in b["metadata"]
    # What a table lacks stays as it was there, and is named.
    assert got["C"]["roles"] == {"cell_id": "id", "x": "x1", "y": "row", "image_id": None} and got["C"]["single_image"] is True
    assert got["D"]["roles"]["x"] == "x1" and got["D"]["roles"]["y"] == "y1" and got["D"]["missing"] == []
    assert got["said"] == ["Used for 3 more tables. C has no y1 and img."]
    assert got["same"] == [["Every table has these already."], 0]


def test_only_a_change_to_the_tables_being_edited_asks_to_reload():
    """Owner, 2027-01-02: choosing the image ID column said "This data changed in Plexora. Reload"."""
    got = _across()
    assert got["own"] == {"notice": None, "kept": True, "rows": 2, "painted": 0}
    assert got["more"] == {"notice": None, "kept": True, "rows": 3, "painted": 1}
    assert got["elsewhere"]["notice"] == "This data changed in Plexora." and got["elsewhere"]["kept"]
