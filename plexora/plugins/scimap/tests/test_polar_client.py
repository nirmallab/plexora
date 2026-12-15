"""Cell polarization on the page (static/scimapPolar.js), run in Node against SCIMAP Pro's own rules.

1. The four bytes a cell travels in say what the server meant: the angle and length round-trip within the byte's
   step, a (0, +1) vector points down the screen (image frame), and 255 is "no target within reach".
2. The mean-direction field is SCIMAP Pro's `binField`: squares anchored at the lowest x and y, the mean position
   and vector of each, squares under three cells left out.
3. One arrow per cell only while the arrows can be told apart (14 px, 30,000 in view), with hysteresis.
4. A large slide's levels are binned on a Worker: a draw never waits, the nearest level stands in, the Worker's
   level is the page's own `bin`, and a failed Worker falls back to binning in place. Both maps.
5. The page and the views are wired: the script loads before the GL program, the sliders are kept on the page
   (LOCAL), and the tissue map's spec carries the polar settings.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _run(script: str):
    prelude = f"const P = require({json.dumps(str(STATIC / 'scimapPolar.js'))});\n"
    out = subprocess.run([NODE, "-"], input=prelude + script, capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


def test_the_four_bytes_round_trip_and_point_down_for_y_down():
    got = _run("""
        const meta = {length_max: 2, strength_max: 4};
        const out = new Uint8Array(16);
        P.encode(0, 1, 2, 0.5, meta, out, 0);     // straight down the screen
        P.encode(-1, 0, 4, null, meta, out, 1);   // left, at full strength, no target
        P.encode(0.3, -0.4, 0, -1, meta, out, 2);
        P.encode(1, 1, 1, 1, meta, out, 3);
        const d = [0, 1, 2, 3].map((k) => P.decode(out, k, meta));
        console.log(JSON.stringify({bytes: Array.from(out), d}));
    """)
    b = got["bytes"]
    assert b[0] == 64, "a (0, +1) vector is a quarter turn: down the screen in the image frame"
    assert b[4] == 128 and b[7] == 255, "left; no target is 255"
    d = got["d"]
    assert d[0]["v"] == pytest.approx(1, abs=2 / 255 * 2) and abs(d[0]["u"]) < 0.02
    assert d[0]["toward"] == pytest.approx(0.5, abs=1 / 254)
    assert d[1]["toward"] is None and d[1]["strength"] == pytest.approx(4, abs=1e-9)
    assert d[2]["u"] == pytest.approx(0.3, abs=0.02) and d[2]["v"] == pytest.approx(-0.4, abs=0.02)
    assert d[2]["toward"] == pytest.approx(-1)
    assert d[3]["toward"] == pytest.approx(1)


def test_the_field_is_scimap_pros_bin_field():
    pytest.importorskip("scimappro")
    import pandas as pd
    from scimappro.pl._vectors import binField

    rng = np.random.default_rng(3)
    m = 4000
    # The page holds positions as float32: SCIMAP Pro gets the same values, so a cell on a square's edge falls
    # in the same square on both sides.
    x = rng.uniform(0, 1000, m).astype(np.float32).astype(np.float64)
    y = rng.uniform(0, 600, m).astype(np.float32).astype(np.float64)
    u = rng.normal(0.2, 0.3, m)
    v = rng.normal(-0.1, 0.3, m)
    meta = {"length_max": float(np.hypot(u, v).max()) * 1.01, "strength_max": 1.0}
    size = 1000 / 28
    got = _run(f"""
        const xy = Float32Array.from({json.dumps(np.column_stack([x, y]).ravel().tolist())});
        const rows = Uint32Array.from({json.dumps(list(range(m)))});
        const meta = {json.dumps(meta)};
        const u = {json.dumps(u.tolist())}, v = {json.dumps(v.tolist())};
        const pol = new Uint8Array({m} * 4);
        for (let k = 0; k < {m}; k += 1) P.encode(u[k], v[k], 0.5, null, meta, pol, k);
        const placed = P.place(xy, rows);
        const f = P.bin(placed, pol, meta, {size});
        const out = [];
        for (let k = 0; k < f.cells.length; k += 1) {{
            const d = P.decode(f.pol, k, meta);
            out.push([f.at[k * 2], f.at[k * 2 + 1], d.u, d.v, f.cells[k]]);
        }}
        console.log(JSON.stringify(out));
    """)
    from scipy.spatial import cKDTree

    ours = pd.DataFrame(got, columns=["x", "y", "u", "v", "n"])
    want = binField(x, y, u, v, size)
    assert len(ours) == len(want)
    # Each square of ours is one of SCIMAP Pro's (positions are float32 on the page, so matched by place).
    dist, nearest = cKDTree(want[["x", "y"]].to_numpy()).query(ours[["x", "y"]].to_numpy())
    assert dist.max() < 1e-3 and len(set(nearest.tolist())) == len(want)
    want = want.iloc[nearest].reset_index(drop=True)
    assert (ours["n"].to_numpy() == want["nCells"].to_numpy()).all()
    step = meta["length_max"] / 255
    assert np.allclose(ours["u"], want["u"], atol=2 * step + 0.02)
    assert np.allclose(ours["v"], want["v"], atol=2 * step + 0.02)


def test_the_main_viewers_field_is_scimap_pros_bin_field_too():
    """Cell Explorer draws the arrows the viewer is sent (`arrows` layer: x, y, u, v, value, weight) with its own
    binning, which must give SCIMAP Pro's squares as the notebook's map does."""
    pytest.importorskip("scimappro")
    import pandas as pd
    from scimappro.pl._vectors import binField
    from scipy.spatial import cKDTree

    rng = np.random.default_rng(5)
    m = 3000
    x = rng.uniform(0, 800, m).astype(np.float32).astype(np.float64)
    y = rng.uniform(0, 500, m).astype(np.float32).astype(np.float64)
    u = rng.normal(0.1, 0.3, m).astype(np.float32).astype(np.float64)
    v = rng.normal(0.2, 0.3, m).astype(np.float32).astype(np.float64)
    data = np.column_stack([x, y, u, v, np.full(m, np.nan), np.full(m, 0.5)]).ravel()
    layers = STATIC.parent.parent / "cell_explorer" / "static" / "cellExplorerAnnotationLayers.js"
    script = (f"const C = require({json.dumps(str(layers))});\n"
              f"const d = Float32Array.from({json.dumps([None if v != v else v for v in data.tolist()])}"
              ".map((v) => v === null ? NaN : v));\n"
              "const e = C.extent(d, 6); const b = C.binArrows(d, e, 800 / 28);\n"
              "console.log(JSON.stringify(Array.from(b.data, (v) => v !== v ? null : v)));")
    out = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60, check=True)
    ours = pd.DataFrame(np.asarray(json.loads(out.stdout), dtype=float).reshape(-1, 6),
                        columns=["x", "y", "u", "v", "value", "weight"])
    want = binField(x, y, u, v, 800 / 28)
    assert len(ours) == len(want)
    dist, nearest = cKDTree(want[["x", "y"]].to_numpy()).query(ours[["x", "y"]].to_numpy())
    assert dist.max() < 1e-3 and len(set(nearest.tolist())) == len(want)
    want = want.iloc[nearest].reset_index(drop=True)
    assert np.allclose(ours["u"], want["u"], atol=1e-5) and np.allclose(ours["v"], want["v"], atol=1e-5)
    assert ours["value"].isna().all() and np.allclose(ours["weight"], 0.5)


# A Worker in the test's own thread: messages cross on the next turn, as a real one's do, and the Worker side runs
# the file's own `serve`.
FAKE_WORKER = """
function fakeWorker(serve, log, fail) {
    const w = { dead: false, postMessage(msg) {
        log.push(msg.type + (msg.octave === undefined ? "" : ":" + msg.octave));
        setTimeout(() => { if (!w.dead) scope.onmessage({ data: msg }); }, 0);
    }, terminate() { w.dead = true; } };
    const scope = { postMessage(msg) { setTimeout(() => {
        if (w.dead) return;
        if (fail) w.onerror({ preventDefault() {} }); else w.onmessage({ data: msg });
    }, 0); } };
    serve(scope);
    return w;
}
const tick = () => new Promise((r) => setTimeout(r, 5));
"""


def test_a_large_slides_levels_are_binned_off_the_frame():
    got = _run(FAKE_WORKER + """
        (async () => {
            const m = 120000;   // past WORKER_FROM
            const xy = new Float32Array(m * 2), pol = new Uint8Array(m * 4);
            let seed = 9; const rnd = () => ((seed = (seed * 1103515245 + 12345) >>> 0) / 4294967296);
            for (let k = 0; k < m; k += 1) { xy[2 * k] = rnd() * 5000; xy[2 * k + 1] = rnd() * 3000;
                                              for (let j = 0; j < 4; j += 1) pol[4 * k + j] = (rnd() * 255) | 0; }
            const rows = Uint32Array.from({length: m}, (_, k) => k);
            const meta = {length_max: 1, strength_max: 1};
            const placed = P.place(xy, rows);
            const log = [], ready = [];
            const b = P.binner(placed, pol, meta, (o) => ready.push(o), {worker: () => fakeWorker(P.serve, log)});
            const size = (o) => P.binSize(placed.extent, 2 ** o).size;
            const first = b.get(2, size(2));               // not binned yet: no wait
            const standIn = b.nearest(2);
            await tick(); await tick(); await tick();
            const fit = b.nearest(0);                       // octave 0 is asked for at load
            const two = b.get(2, size(2));
            await tick(); await tick(); await tick();
            const same = P.bin(placed, pol, meta, size(2));
            // A failing Worker: the asked level is binned in place on the next draw.
            const log2 = [], ready2 = [];
            const c = P.binner(placed, pol, meta, (o) => ready2.push(o), {worker: () => fakeWorker(P.serve, log2, true)});
            await tick(); await tick();
            const after = c.get(1, size(1));
            // Small: in place, at once, no Worker made.
            let made = false;
            const d = P.binner(P.place(xy.subarray(0, 2000), rows.subarray(0, 1000)), pol, meta, null,
                               {worker: () => { made = true; return fakeWorker(P.serve, []); }});
            const small = d.get(0, 10);
            b.destroy(); c.destroy();
            console.log(JSON.stringify({
                first: first === undefined, standIn: standIn === undefined, fit: Boolean(fit), ready,
                log, two: two && Array.from(two.pol.slice(0, 400)).join(),
                same: Array.from(same.pol.slice(0, 400)).join(), twoCells: two && two.cells.length,
                sameCells: same.cells.length, pending: b.pending(),
                fallBack: Boolean(after) && c.worker === null && ready2.length > 0, made, small: Boolean(small),
            }));
        })();
    """)
    assert got["first"] and got["standIn"], "a draw is answered at once: nothing binned yet, nothing to stand in"
    assert got["fit"], "the fitted view's level is binned as soon as the sources arrive"
    assert got["log"][:3] == ["load", "bin:0", "bin:2"]
    assert "bin:3" in got["log"] and "bin:1" in got["log"], "the levels either side follow the one asked for"
    assert 2 in got["ready"], "the page hears when a level comes, to redraw"
    assert got["two"] == got["same"] and got["twoCells"] == got["sameCells"], "the Worker's level is the page's bin"
    assert got["fallBack"], "a Worker that fails: binned in place from then on"
    assert not got["made"] and got["small"], "a small slide bins in place, no Worker"


def test_the_main_viewers_large_layers_are_binned_off_the_frame_too():
    layers = STATIC.parent.parent / "cell_explorer" / "static" / "cellExplorerAnnotationLayers.js"
    script = (f"const C = require({json.dumps(str(layers))});\n" + FAKE_WORKER + """
        (async () => {
            const n = 110000;
            const d = new Float32Array(n * 6);
            let seed = 4; const rnd = () => ((seed = (seed * 1103515245 + 12345) >>> 0) / 4294967296);
            for (let i = 0; i < n; i += 1) { d[6 * i] = rnd() * 4000; d[6 * i + 1] = rnd() * 2000; d[6 * i + 2] = rnd() - 0.5;
                                              d[6 * i + 3] = rnd() - 0.5; d[6 * i + 4] = i % 3 ? rnd() * 2 - 1 : NaN; d[6 * i + 5] = rnd(); }
            const e = C.extent(d, 6);
            const sizeOf = (k) => 4000 / 28 / 2 ** k;
            const log = []; let ready = 0;
            const b = C.binner(d, e, sizeOf, () => { ready += 1; }, () => fakeWorker(C.serve, log));
            const first = b.get(1);
            await tick(); await tick(); await tick();
            const one = b.get(1);
            const same = C.binArrows(d, e, sizeOf(1));
            const eq = one && one.count === same.count && one.data.every((v, j) => v === same.data[j] || (v !== v && same.data[j] !== same.data[j]));
            const small = C.binner(d.subarray(0, 600), e, sizeOf, null, () => { throw new Error("no Worker for this"); }).get(0);
            b.destroy();
            console.log(JSON.stringify({ first: first === undefined, ready, eq, log, small: Boolean(small) }));
        })();
    """)
    out = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60, check=True)
    got = json.loads(out.stdout)
    assert got["first"] and got["ready"] >= 2
    assert got["eq"], "the Worker's squares are the page's binArrows"
    assert got["log"][:3] == ["load", "bin:0", "bin:1"] and "bin:2" in got["log"]
    assert got["small"]


def test_the_workers_load_the_pages_own_binning():
    """Each Worker imports the script beside it with the page's query (its ?v=), so it runs that file's binning."""
    polar = (STATIC / "scimapPolarWorker.js").read_text(encoding="utf-8")
    assert 'importScripts("scimapPolar.js" + self.location.search);' in polar and "ScimapPolar.serve(self)" in polar
    ce = (STATIC.parent.parent / "cell_explorer" / "static" / "cellExplorerArrowsWorker.js").read_text(encoding="utf-8")
    assert 'importScripts("cellExplorerAnnotationLayers.js" + self.location.search);' in ce
    assert "CellExplorerAnnotationLayers.serve(self)" in ce
    got = _run('console.log(JSON.stringify(P.workerUrl()));')
    assert got == "", "outside a page there is no script address and no Worker"


def test_one_arrow_per_cell_only_where_they_can_be_told_apart():
    got = _run("""
        const placed = {spacing: 10, m: 1000, extent: [0, 100, 0, 100]};
        const at = (px, view, was) => P.level(placed, px, view, was);
        console.log(JSON.stringify({
            far: at(1, 1, null),            // 10 px apart: the field
            near: at(0.5, 1, null),         // 20 px apart: one per cell
            edgeIn: at(10 / 15, 1, "field"),   // 15 px, coming from the field: not yet (16 to switch)
            edgeOut: at(10 / 13, 1, "cells"),  // 13 px, from cells: stays (12 to switch back)
            many: at(0.1, 1, null) === "cells" && P.level({spacing: 10, m: 40000, extent: [0, 1, 0, 1]}, 0.1, 1, null),
            scale: P.lengthScale({typical: 0.5}, 20),
            bins: [P.binSize([0, 2800, 0, 100], 1), P.binSize([0, 2800, 0, 100], 2.5), P.binSize([0, 2800, 0, 100], 4)],
        }));
    """)
    assert got["far"] == "field" and got["near"] == "cells"
    assert got["edgeIn"] == "field" and got["edgeOut"] == "cells"
    assert got["many"] == "field", "more than 30,000 arrows in view: the field"
    assert got["scale"] == pytest.approx(0.9 * 20 / 0.5), "a typical arrow spans 0.9 of the spacing"
    assert [b["size"] for b in got["bins"]] == [100, 50, 25], "28 squares along at fit, halved per octave"


def test_the_page_loads_the_module_and_keeps_the_sliders_on_the_page():
    init = (STATIC.parent / "__init__.py").read_text(encoding="utf-8")
    assert init.index('"scimapPolar.js"') < init.index('"scimapScatterGL.js"')
    views_js = (STATIC / "scimapViews.js").read_text(encoding="utf-8")
    assert '["polar_scale", "polar_opacity", "polar_min"].forEach((k) => LOCAL.add(k));' in views_js
    gl = (STATIC / "scimapScatterGL.js").read_text(encoding="utf-8")
    # The sliders are uniforms: setting them uploads nothing.
    style = gl[gl.index("setArrowStyle(style) {"):gl.index("drawArrows() {")]
    assert "bufferData" not in style and "texImage2D" not in style
    embed = (STATIC / "scimapEmbed.js").read_text(encoding="utf-8")
    assert "this.gl.style.hideDots = arrows && hide" in embed, "under a mask the dots step aside, the arrows stay"


def test_the_tissue_map_spec_carries_the_arrows_settings():
    from types import SimpleNamespace

    from plexora.plugins.scimap.server import views

    c = SimpleNamespace(features=["CD3", "GZMB"], top="GZMB", tested=True, unit="µm", towards=["T", "Tumor"],
                        top_toward="Tumor", polar_groups=["T", "Tumor"], tool="polarization", contact=False)
    spec = views.polar_spec(c, {"polar_marker": "CD3", "polar_group": "T", "polar_toward": "Tumor",
                                "polar_layers": "both", "polar_color": "strength", "polar_scale": 9,
                                "polar_opacity": 0.4, "polar_min": -1})
    # `from` is the cell type read, `to` what the marker points toward (the page's polar.bin query).
    assert spec["marker"] == "CD3" and spec["from"] == "T" and spec["to"] == "Tumor"
    unset = views.polar_spec(c, {"polar_group": "all", "polar_toward": "nope"})
    assert unset["from"] is None and unset["to"] == "Tumor", "all cells; the strongest pair"
    assert spec["layers"] == "both" and spec["color"] == "strength"
    assert spec["scale"] == 4.0 and spec["opacity"] == 0.4 and spec["min"] == 0.0, "clamped to the sliders' ranges"
    measured = SimpleNamespace(features=["CD3"], top="CD3", tested=False, unit="px", towards=[], top_toward=None,
                               polar_groups=[], tool="polarization", contact=False)
    assert views.polar_spec(measured, {"polar_color": "toward"})["color"] == "strength", "nothing to point toward"
    # Contacts: only with Neighbors Touching; the map is told which way the cosine is measured.
    assert spec["direction"] == "nearest" and spec["contacts"] is False
    assert views.polar_spec(c, {"polar_contacts": True})["contacts"] is False
    touch = SimpleNamespace(**{**vars(c), "contact": True})
    assert views.polar_spec(touch, {"polar_contacts": True})["contacts"] is True
    assert views.polar_spec(touch, {})["direction"] == "contact" and views.polar_spec(touch, {})["contacts"] is False
