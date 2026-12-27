"""View data's Spatial tab: the embedding read for one data object, read-only.

The server reads the data object `data` names (a subset reads its own cells;
"main" or none is All cells) on every embedding route, and keeps a subset's
identity cache apart from All cells'. The page side runs in Node: every read
names the data object, a write refuses, the hover card's grid finds the same
nearest point as looking at every cell (fast on a million), and the opacity
keeps cells with no value as much fainter as before.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import numpy as np
import pytest

from plexora.plugins.scimap.server import embedding, notebooks
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.tests.test_wp26_subset_views import STATIC, scoped, unpack  # noqa: F401


# -- the server: `data` on every embedding read ------------------------------------------------------------------------


def test_a_subset_data_object_reads_its_own_cells(scoped):  # noqa: F811
    info = notebooks.embedding_info("nb_wp26", data_id="d_s")
    assert info["data_id"] == "d_s"
    assert "celltypes" in json.dumps(info["columns"]), "Color by lists the subset's own columns"
    assert "X_pca" in [e["key"] for e in info["embeddings"]]
    assert "cell_column" in info and "image_column" in info
    meta, arrays = unpack(notebooks.embedding_coords("nb_wp26", "spatial", data_id="d_s"))
    assert meta["n"] == 48 and arrays["xy"].size == 96
    meta, arrays = unpack(notebooks.embedding_color("nb_wp26", "celltypes", data_id="d_s"))
    assert arrays["values"].size == 48
    # "main" and none are All cells.
    for main in ("main", None):
        assert notebooks.embedding_info("nb_wp26", data_id=main)["data_id"] == "main"
        meta, _ = unpack(notebooks.embedding_coords("nb_wp26", "spatial", data_id=main))
        assert meta["n"] == 60
    with pytest.raises(RunError, match="no column celltypes"):
        notebooks.embedding_color("nb_wp26", "celltypes", data_id="main")


def test_an_unknown_data_object_is_refused(scoped):  # noqa: F811
    with pytest.raises(RunError, match="no such data"):
        notebooks.embedding_info("nb_wp26", data_id="d_gone")


def test_a_subsets_identity_has_its_own_cache_file(scoped, tmp_path, monkeypatch):  # noqa: F811
    calls = []

    def fake(work, projects):
        n = 48 if work["path"].endswith("passed.h5ad") else 60
        calls.append(n)
        return np.zeros(n, dtype=np.uint16), np.arange(1, n + 1, dtype=np.uint32)

    monkeypatch.setattr(embedding, "_identity", fake)
    meta, arrays = unpack(notebooks.embedding_identity("nb_wp26", data_id="d_s"))
    assert meta["n"] == 48 and arrays["labels"].size == 48
    meta, _ = unpack(notebooks.embedding_identity("nb_wp26"))
    assert meta["n"] == 60
    # Read again, each from its own file: neither overwrote the other.
    unpack(notebooks.embedding_identity("nb_wp26", data_id="d_s"))
    unpack(notebooks.embedding_identity("nb_wp26"))
    assert calls == [48, 60]
    assert (tmp_path / "cache" / "identity.npz").exists()
    assert (tmp_path / "cache" / "data-d_s" / "identity.npz").exists()


def test_the_routes_pass_data_through(monkeypatch):
    import plexora

    from plexora.plugins.scimap.server import embedding as emb

    seen = {}
    blob = emb.pack({"n": 0}, [("x", np.zeros(0, np.float32))])
    monkeypatch.setattr(notebooks, "embedding_info", lambda nb, cell, data_id=None: seen.update(info=data_id) or {})
    monkeypatch.setattr(notebooks, "embedding_coords",
                        lambda nb, key, dims, image=None, cell_id=None, data_id=None: seen.update(coords=data_id) or blob)
    monkeypatch.setattr(notebooks, "embedding_identity", lambda nb, cell, data_id=None: seen.update(identity=data_id) or blob)
    monkeypatch.setattr(notebooks, "embedding_color",
                        lambda nb, column, layer=None, cell_id=None, data_id=None: seen.update(color=data_id) or blob)
    c = plexora.app.test_client()
    base = "/plugins/scimap/api/notebooks/nb1/embedding"
    for path in ("", "/coords?key=spatial&", "/identity?", "/color?column=a&"):
        url = base + (path if path else "?") + "data=d_s"
        response = c.get(url)
        assert response.status_code == 200, (url, response.data[:200])
    assert seen == {"info": "d_s", "coords": "d_s", "identity": "d_s", "color": "d_s"}


# -- the page side, in Node --------------------------------------------------------------------------------------------


def node(script: str):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    source = (STATIC / "scimapEmbed.js").read_text(encoding="utf-8")
    program = ("const window = globalThis;\n" + source + "\nconst E = window.ScimapEmbed;\n"
               "const P = E.Embed.prototype;\n(async () => {\n" + script + "\n})().catch((e) => { console.error(e); process.exit(1); });")
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_every_read_names_the_data_object_and_a_write_refuses():
    got = node("""
        const urls = [];
        globalThis.fetch = async (url, init) => {
            urls.push(url);
            const body = JSON.stringify({ success: true, embedding: {}, window: { columns: ["CellID"], index: ["c7"], rows: [[8]] } });
            return { ok: true, status: 200, json: async () => JSON.parse(body), arrayBuffer: async () => { throw new Error("no"); } };
        };
        const d = new E.Data("/plugins/scimap", "nb1", null, "d_s");
        await d.info();
        for (const read of [() => d.coords("spatial", 1, { image: "A" }), () => d.identity(1), () => d.color("CD3", 1, "raw")]) {
            try { await read(); } catch (e) { /* the fake answers no binary */ }
        }
        const row = await d.row(7, ["CellID"]);
        let refused = "";
        try { await d.post("/labels", {}); } catch (e) { refused = e.message; }
        const main = new E.Data("/plugins/scimap", "nb1", null, "main");
        const step = new E.Data("/plugins/scimap", "nb1", "c3", null);
        console.log(JSON.stringify({ urls, row, refused, mainOn: main.on, mainKey: main.key, stepOn: step.on,
                                     subKey: d.key }));
    """)
    reads = got["urls"][:4]
    assert len(reads) == 4 and all("data=d_s" in u for u in reads), reads
    assert "/embedding/coords?key=spatial&image=A&data=d_s" in reads[1]
    assert got["urls"][4].endswith("/dataview/table")
    assert got["row"] == {"index": "c7", "CellID": 8}
    assert got["refused"], "a write on a data object never reaches All cells"
    assert got["mainOn"] == "" and got["stepOn"] == "cell=c3"
    assert got["subKey"] != got["mainKey"], "the page's cache keeps the two apart"


def test_the_hover_grid_finds_the_nearest_drawn_point_as_a_full_scan_does():
    got = node("""
        let seed = 7;
        const rand = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
        const make = (n) => {
            const xy = new Float32Array(n * 2);
            for (let i = 0; i < n * 2; i += 1) xy[i] = rand() * 1000;
            xy[0] = NaN; xy[1] = NaN;  // a cell of another image
            return xy;
        };
        const fakeGl = (xy, upp) => ({ xy, n: xy.length >> 1, extent: [0, 1000, 0, 1000], shown: null, hasSelection: false,
            style: { selOwn: false }, unitsPerPixel: () => upp, toData: (px, py) => [px * upp, py * upp] });
        const view = (gl) => ({ gl, rows: null, grid: null, gridIndex: P.gridIndex, nearest: P.nearest });
        const xy = make(20000);
        const v = view(fakeGl(xy, 0.5));
        const shown = new Uint8Array(20000).fill(1);
        for (let i = 0; i < 20000; i += 3) shown[i] = 0;
        let agree = 0, found = 0, total = 300;
        for (let q = 0; q < total; q += 1) {
            v.gl.shown = q % 2 ? shown : null;
            const px = rand() * 2000, py = rand() * 2000;
            const got = v.nearest(px, py, 8);
            const dx = px * 0.5, dy = py * 0.5, r2 = (8 * 0.5) ** 2;
            let best = -1, bd = r2;
            for (let i = 0; i < 20000; i += 1) {
                if (v.gl.shown && !v.gl.shown[i]) continue;
                const ex = xy[2 * i] - dx, ey = xy[2 * i + 1] - dy, d = ex * ex + ey * ey;
                if (d === d && d <= bd) { bd = d; best = i; }
            }
            if (best === got) agree += 1;
            if (got >= 0) found += 1;
        }
        // A million cells: one build, then a thousand lookups.
        const big = view(fakeGl(make(1000000), 0.9));
        const t0 = Date.now();
        big.gridIndex();
        const built = Date.now() - t0;
        const t1 = Date.now();
        for (let q = 0; q < 1000; q += 1) big.nearest(rand() * 1100, rand() * 1100, 8);
        const looked = Date.now() - t1;
        console.log(JSON.stringify({ agree, found, total, built, looked, sameGrid: big.gridIndex() === big.grid }));
    """)
    assert got["agree"] == got["total"]
    assert got["found"] > 0
    assert got["sameGrid"], "built once per coordinates load"
    assert got["built"] < 1500 and got["looked"] < 1500, got


def test_opacity_scales_every_alpha_and_keeps_no_value_fainter():
    got = node("""
        const run = (opacity, glass) => {
            let colors = null;
            const view = { glass, scatter: opacity === null ? null : { opacity }, settings: {},
                gl: { n: 3, setShown() {}, setStyle() {}, setColors(c) { colors = c; } },
                colorMeta: { kind: "category", categories: ["a"], colors: ["#ff0000"] },
                colorValues: new Uint16Array([0, 65535, 0]),
                hiddenSet: () => new Set(), chosenOpacity: P.chosenOpacity };
            P.paintColors.call(view);
            const numbers = { glass, scatter: opacity === null ? null : { opacity }, settings: {},
                gl: { n: 2, setShown() {}, setStyle() {}, setColors(c) { colors = c; } },
                colorMeta: { kind: "number", range: [0, 1] }, colorValues: new Float32Array([0.5, NaN]),
                chosenOpacity: P.chosenOpacity, rampLut: P.rampLut, cmapName: P.cmapName, colorRange: (r) => r, state: {}, o: {} };
            const cat = [colors[3], colors[7]];
            P.paintColors.call(numbers);
            return { cat, num: [colors[3], colors[7]], shown: P.opacity.call(view) };
        };
        console.log(JSON.stringify({ unset: run(null, false), half: run(0.5, false), glass: run(null, true),
                                     bad: run(7, false) }));
    """)
    assert got["unset"] == {"cat": [215, 110], "num": [215, 90], "shown": 0.84}, "the default looks as before"
    assert got["glass"]["cat"] == [230, 110]
    assert got["half"]["cat"] == [128, round(110 * 128 / 215)]
    assert got["half"]["num"] == [128, round(90 * 128 / 215)]
    assert got["half"]["shown"] == 0.5
    assert got["bad"]["cat"] == [215, 110], "an opacity out of range is the default"


def test_read_only_wiring():
    js = (STATIC / "scimapEmbed.js").read_text(encoding="utf-8")
    css = (STATIC / "scimapEmbed.css").read_text(encoding="utf-8")
    # No Annotate panel, no Annotate button, no label or saved selection.
    assert 'this.panel = this.readOnly ? null' in js
    assert 'this.annotateButton = this.readOnly ? null' in js
    for guarded in ("async submitLabel() {\n            if (this.readOnly) return;",
                    "async undoLabel() {\n            if (this.readOnly) return;",
                    "showSave(anchor, placement) {\n            if (this.readOnly) return;",
                    "annotateMenu(anchor) {\n            if (this.readOnly) return;"):
        assert guarded in js
    # Selecting still publishes to the bus; the rows are offered to the caller.
    assert "selectedRows()" in js and "get rows()" in js
    # The opacity sits with the point size; the outlines and the card exist only when asked for.
    assert 'row("Opacity", 0.1, 1, 0.05, this.opacity()' in js
    assert 'this.roiCanvas = this.o.outlines ?' in js and 'this.card = this.o.inspect ?' in js
    assert '"/regions/outlines?image="' in js
    for selector in (".sm-emb-rois", ".sm-emb-inspect", ".sm-emb-roi-toggle", ".sm-emb-inspect-open"):
        assert selector in css


# -- the legend reads the selection; a click on empty space clears -----------------------------------------------------

#: Just enough of a DOM for `fillLegend` (h, icon, append) to run in Node.
DOM = """
class Node {
    constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.style = {}; this.className = "";
        this.classList = { toggle: (c, on) => { const s = new Set(this.className.split(" ").filter(Boolean));
            if (on === undefined ? !s.has(c) : on) s.add(c); else s.delete(c); this.className = [...s].join(" "); } }; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    removeAttribute(k) { delete this.attrs[k]; }
    addEventListener() {}
    append(...c) { c.forEach((x) => this.children.push(x)); }
    set innerHTML(v) { this.html = v; }
    get textContent() { return this.children.map((c) => (typeof c === "string" ? c : c.text !== undefined ? c.text : c.textContent)).join(""); }
    set textContent(v) { this.children = []; }
}
globalThis.Node = Node;
globalThis.document = { createElement: (t) => new Node(t), createTextNode: (t) => { const n = new Node("#text"); n.text = t; return n; } };
const find = (node, cls, out = []) => { if (node && node.className !== undefined && node.className.split(" ").includes(cls)) out.push(node);
    (node.children || []).forEach((c) => typeof c === "object" && find(c, cls, out)); return out; };
"""


def test_the_legend_shows_what_is_in_the_selection():
    got = node(DOM + """
        const meta = { kind: "category", column: "phenotype", categories: ["T", "B", "Tumour"], colors: ["#f00", "#0f0", "#00f"],
                       counts: [300, 200, 100], missing: 0 };
        const view = { colorMeta: meta, colorValues: new Uint16Array([0, 0, 1, 2, 65535, 0]),
                       rows: new Uint8Array([1, 1, 1, 0, 1, 0]), selVersion: 3, count1: P.count1 };
        const sel = P.selectionByGroup.call(view);
        const again = P.selectionByGroup.call(view);
        const legend = new Node("div");
        E.fillLegend(legend, meta, { n: 600, sel: { counts: new Uint32Array([128, 0, 306, 0]), total: 434 } });
        const rows = find(legend, "sm-emb-legend-row").map((r) => ({ text: r.textContent, empty: r.className.includes("is-empty") }));
        const line = find(legend, "sm-emb-legend-sel")[0].textContent;
        const plain = new Node("div");
        E.fillLegend(plain, meta, { n: 600 });
        const plainRows = find(plain, "sm-emb-legend-row").map((r) => r.textContent);
        const none = P.selectionByGroup.call({ ...view, rows: new Uint8Array(6), selGroups: null });
        const numbers = { colorMeta: { kind: "number" }, colorValues: new Float32Array([1, 2, 3, NaN, 10]),
                          rows: new Uint8Array([1, 0, 1, 1, 0]), count1: P.count1 };
        const means = P.selectionMeans.call(numbers);
        console.log(JSON.stringify({ sel: { counts: Array.from(sel.counts), total: sel.total }, cached: sel === again,
            rows, line, plainRows, none, means, hasSel: legend.className.includes("has-sel") }));
    """)
    # One pass over the rows: per group, the last count is "no value".
    assert got["sel"] == {"counts": [2, 1, 0, 1], "total": 4} and got["cached"]
    assert got["none"] is None, "no selection, no selection counts"
    assert got["line"] == "434 selected of 600"
    assert got["rows"] == [{"text": "T12829.5%", "empty": False}, {"text": "B00.0%", "empty": True},
                           {"text": "Tumour30670.5%", "empty": False}]
    assert got["plainRows"] == ["T30050.0%", "B20033.3%", "Tumour10016.7%"], "without a selection, the usual counts"
    assert got["hasSel"]
    assert got["means"] == {"count": 3, "selected": 2, "all": 4}


def test_the_legend_of_one_image_counts_that_image():
    """View data's Spatial shows one image of the data at a time: 41.8% of all cells beside a map of CRC_29 was not
    what the map showed."""
    got = node(DOM + """
        const meta = { kind: "category", column: "celltypes", categories: ["T", "B"], colors: ["#f00", "#0f0"],
                       counts: [4, 1], missing: 1 };
        const N = NaN;
        const gl = { n: 6, placed: 3, xy: new Float32Array([1, 1, 2, 2, 3, 3, N, N, N, N, N, N]) };
        const view = { o: { countImage: true }, state: { image: "CRC_29" }, isSpatial: () => true, gl, colorMeta: meta,
                       colorValues: new Uint16Array([0, 1, 65535, 0, 0, 0]), oneImageOfMany: P.oneImageOfMany };
        const here = P.imageByGroup.call(view);
        const legend = new Node("div");
        E.fillLegend(legend, meta, { n: 6, here });
        const rows = (l) => find(l, "sm-emb-legend-row").map((r) => r.textContent);
        const line = find(legend, "sm-emb-legend-sel")[0].textContent;
        const selected = new Node("div");
        E.fillLegend(selected, meta, { n: 6, here, sel: { counts: new Uint32Array([1, 0, 0]), total: 1 } });
        const off = [P.imageByGroup.call({ ...view, o: {} }), P.imageByGroup.call({ ...view, gl: { ...gl, placed: 6 } })];
        const numbers = { ...view, colorMeta: { kind: "number" }, colorValues: new Float32Array([2, 4, NaN, 100, 100, 100]),
                          rows: new Uint8Array([1, 0, 0, 0, 0, 0]), count1: P.count1 };
        console.log(JSON.stringify({ counts: Array.from(here.counts), line, rows: rows(legend),
            selLine: find(selected, "sm-emb-legend-sel")[0].textContent, off, means: P.selectionMeans.call(numbers) }));
    """)
    assert got["counts"] == [1, 1, 1]
    assert got["line"] == "CRC_29 · 3 cells"
    assert got["rows"] == ["T133.3%", "B133.3%", "No value133.3%"]
    assert got["selLine"] == "1 selected of 6", "a selection is counted first"
    assert got["off"] == [None, None], "only where the page asks, and only for one image of several"
    assert got["means"] == {"count": 1, "selected": 2, "all": 3, "of": "CRC_29"}


def test_a_click_on_empty_space_clears_the_selection_read_only():
    got = node("""
        const run = (o) => {
            let cleared = 0, pinned = null, hidden = 0, asked = 0;
            const view = { gl: {}, state: { loading: false }, readOnly: o.readOnly, card: o.card ? {} : null,
                nearest: () => { asked += 1; return o.hit; }, clear: () => { cleared += 1; },
                showCard: (i, pin) => { pinned = [i, pin]; }, hideCard: () => { hidden += 1; } };
            const row = P.clickAt.call(view, [10, 10]);
            return { row, cleared, pinned, hidden, asked };
        };
        console.log(JSON.stringify({
            empty: run({ readOnly: true, card: true, hit: -1 }),
            cell: run({ readOnly: true, card: true, hit: 5 }),
            plain: run({ readOnly: true, card: false, hit: -1 }),
            step: run({ readOnly: false, card: false, hit: -1 }),
            stepCard: run({ readOnly: false, card: true, hit: -1 }),
        }));
    """)
    assert got["empty"] == {"row": -1, "cleared": 1, "pinned": None, "hidden": 1, "asked": 1}
    assert got["cell"] == {"row": 5, "cleared": 0, "pinned": [5, True], "hidden": 0, "asked": 1}, "a cell pins its card"
    assert got["plain"]["cleared"] == 1
    assert got["step"] == {"row": -1, "cleared": 0, "pinned": None, "hidden": 0, "asked": 0}, "step views keep their clicks"
    assert got["stepCard"]["cleared"] == 0 and got["stepCard"]["hidden"] == 1
    js = (STATIC / "scimapEmbed.js").read_text(encoding="utf-8")
    # The polygon's clicks place points; only Navigate and the Lasso click.
    assert 'if (click && (done.tool === "navigate" || done.tool === "lasso")) this.clickAt(done.start);' in js
    assert "if (this.colorMeta && this.legendSel !== this.selVersion) this.paintLegend();" in js


def test_the_overview_describes_the_subsets_own_labels(scoped):  # noqa: F811
    """`celltypes` is a column of the subset, not of All cells: the page read it off All cells as "0 groups"."""
    from plexora.plugins.scimap.server import dataview, store

    doc = store.load("nb_wp26")
    mine = dataview.structure(doc, "d_s")
    assert mine["labels"]["celltypes"]["n"] > 1 and mine["labels"]["celltypes"]["categories"]
    assert sum(mine["image_counts"].values()) == 48
    whole = dataview.structure(doc, "main")
    assert "celltypes" not in whole["labels"] and sum(whole["image_counts"].values()) == 60
