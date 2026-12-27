"""The image under a map's cells, on the page (static/scimapTissue.js and its hooks in scimapEmbed.js).

Run in Node against stand-ins for OpenSeadragon and the main viewer's GL modules. A map moves the image's camera
while one is shown; a colour, a contrast or an opacity is a repaint, never a request; the cells follow the
image's view exactly; the cells' colours become a lookup by mask label; a label tile is outlined and filled
from it. A map whose view does not ask for an image never builds one.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.tests.test_wp26_subset_views import STATIC

#: Just enough of OpenSeadragon, the GL renderer, the decoder and a DOM for scimapTissue.js to run.
STANDINS = r"""
const calls = [];
const log = (what, ...args) => calls.push([what, ...args]);
class Point { constructor(x, y) { this.x = x; this.y = y; } }
const handlers = {};
let viewer = null;
function OpenSeadragon(options) {
    let zoom = 1, centre = new Point(0.5, 0.5);
    const items = [];
    viewer = {
        options,
        world: {
            getItemCount: () => items.length, setItemIndex: (it, k) => log("index", k),
            removeItem: (it) => { items.splice(items.indexOf(it), 1); log("remove"); },
        },
        addHandler: (name, fn) => { (handlers[name] = handlers[name] || []).push(fn); },
        addTiledImage(o) {
            const item = { source: o.tileSource, opacity: o.opacity, composite: o.compositeOperation,
                setOpacity(a) { this.opacity = a; log("opacity", a); },
                // 1 image pixel = 0.5 screen pixel at zoom 1, the image's (0, 0) at the screen's (10, 20).
                imageToViewerElementCoordinates: (p) => new Point(10 + p.x * 0.5 * zoom, 20 + p.y * 0.5 * zoom),
                viewerElementToImageCoordinates: (p) => new Point((p.x - 10) / (0.5 * zoom), (p.y - 20) / (0.5 * zoom)),
                imageToViewportCoordinates: (p) => new Point(p.x / 1000, p.y / 1000) };
            items.push(item);
            log("add", o.tileSource && o.tileSource.plxKind || "frame");
            o.success({ item });
        },
        viewport: {
            panBy: (d, now) => log("panBy", d.x, d.y, now), zoomBy: (f, at) => log("zoomBy", f, at ? [at.x, at.y] : null),
            zoomTo: (z) => { zoom = z; log("zoomTo", z); }, panTo: (p) => { centre = p; log("panTo", p.x, p.y); },
            goHome: (now) => log("goHome", now), applyConstraints: () => {},
            deltaPointsFromPixels: (p) => new Point(p.x / 100, p.y / 100), pointFromPixel: (p) => new Point(p.x / 100, p.y / 100),
            getContainerSize: () => new Point(400, 300), getZoom: () => zoom, getCenter: () => centre,
            set maxZoomLevel(v) { log("maxZoom", v); },
        },
        items,
        forceRedraw: () => log("redraw"), destroy: () => log("destroy"),
        setZoom(z) { zoom = z; },
    };
    return viewer;
}
OpenSeadragon.Point = Point;
OpenSeadragon.TileSource = function (o) { Object.assign(this, o); };
globalThis.OpenSeadragon = OpenSeadragon;
globalThis.GLRenderer = function () {};
globalThis.RGB_TILE_FORMAT = 24;
globalThis.PlexoraGL = {
    GLTileTextureCache: function () {},
    createGLRenderer: (o) => { o.resolveGLReady(); return { _constantTextures: [], _otherOffset: 0, updateShape() {},
        ready: () => Promise.resolve(), gl: { canvas: { addEventListener() {} }, isContextLost: () => false } }; },
};
globalThis.PlexoraTileColorize = { createTileDrawing: () => ({ tileDrawingDefault() {},
    tileDrawingCustom: (d, e) => log("colourise", e.tiledImage.source.channel.color, e.tiledImage.source.channel.range) }) };
globalThis.PlexoraTileDecode = { TileDecoderPool: { create: () => null }, shareDecoded() {}, decodeLabelTile() {},
    decodeWebpInline() {} };
let fetches = 0;
globalThis.fetch = () => { fetches += 1; return new Promise(() => {}); };
globalThis.performance = globalThis.performance || { now: () => 0 };
globalThis.document = { createElement: () => ({ getContext: () => ({}) }) };
const host = { clientWidth: 400, clientHeight: 300, textContent: "" };
const frame = { width: 2000, height: 1000, transform: [2, 100, 2, 50], channels: ["DNA", "CD8"], nuclear: "DNA",
                mask: true, kind: "fluorescence", version: "v1",
                windows: { DNA: { qmin: 0, qmax: 1000, lo: 100, hi: 600 }, CD8: { qmin: 0, qmax: 400, lo: 0, hi: 200 } } };
const gl = { n: 5, view: { cx: 0, cy: 0, zoom: 1 }, unitsPerPixel() { return 3 / this.view.zoom; }, draw() { log("draw"); } };
const settle = () => new Promise((r) => setTimeout(r, 0));
"""


def node(script: str, embed: bool = False):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    source = (STATIC / "scimapTissue.js").read_text(encoding="utf-8")
    program = ("const window = globalThis;\n" + STANDINS + source + "\nconst T = window.ScimapTissue;\n")
    if embed:
        program += (STATIC / "scimapEmbed.js").read_text(encoding="utf-8") + "\nconst P = window.ScimapEmbed.Embed.prototype;\n"
    program += "(async () => {\n" + script + "\n})().catch((e) => { console.error(e); process.exit(1); });"
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_colour_a_window_or_an_opacity_is_a_repaint_never_a_request():
    got = node("""
        const layer = T.create({ host, frame, gl: () => gl, tileUrl: (l, x, y, c) => `t/${l}/${x}_${y}?ch=${c}`,
                                 labelUrl: (l, x, y) => `m/${l}/${x}_${y}` });
        await settle();
        layer.setChannels([{ name: "DNA", color: "#0000ff" }, { name: "CD8", color: "#00ff00", lo: 50, hi: 150 }]);
        const added = calls.filter((c) => c[0] === "add").map((c) => c[1]);
        const record = viewer.world && calls.length;
        const before = fetches;
        calls.length = 0;
        layer.setChannels([{ name: "DNA", color: "#ff0000", lo: 200 }, { name: "CD8", color: "#00ff00", lo: 50, hi: 150 }]);
        layer.setImageOpacity(0.4);
        const second = calls.map((c) => c[0]);
        // One tile drawn through the shared pass reads the record as it stands now.
        const src = { plxKind: "channel", channel: null };
        handlers["tile-drawing"][0]({ tiledImage: { source: Object.assign(src, { channel: { color: { r: 255, g: 0, b: 0 }, range: [0.2, 0.6] } }) },
                                      tile: {}, rendered: {} });
        console.log(JSON.stringify({ added, fetches: fetches - before, second, coloured: calls.find((c) => c[0] === "colourise"),
                                     drawer: viewer.options.drawer, mouse: viewer.options.mouseNavEnabled }));
    """)
    assert got["added"] == ["frame", "channel", "channel"], "the blank frame first, then one item per channel"
    assert got["fetches"] == 0, "a colour, a window or an opacity reads nothing"
    assert "add" not in got["second"] and "remove" not in got["second"], "the same channels: no item added or taken"
    assert got["second"].count("opacity") == 2 and "redraw" in got["second"]
    assert got["coloured"][1] == {"r": 255, "g": 0, "b": 0}
    assert got["drawer"] == "canvas" and got["mouse"] is False, "the map's own handlers drive the camera"


def test_the_window_is_a_fraction_of_the_tiles_byte_range():
    got = node("""
        const layer = T.create({ host, frame, gl: () => gl, tileUrl: () => "t", labelUrl: () => "m" });
        await settle();
        layer.setChannels([{ name: "CD8", color: "#00ff00", lo: 100, hi: 300 }, { name: "DNA", color: "#0000ff" }]);
        const ranges = viewer.items.slice(1).map((it) => it.source.channel.range);
        const url = viewer.items[1].source.getTileUrl(3, 1, 2);
        console.log(JSON.stringify({ ranges, url }));
    """)
    # CD8's tiles span 0..400: 100..300 is a quarter to three quarters; DNA's own window 100..600 of 0..1000.
    assert got["ranges"][0] == pytest.approx([0.25, 0.75])
    assert got["ranges"][1] == pytest.approx([0.1, 0.6])


def test_the_cells_follow_the_images_view_exactly():
    got = node("""
        const layer = T.create({ host, frame, gl: () => gl, tileUrl: () => "t", labelUrl: () => "m" });
        await settle();
        viewer.setZoom(2);
        handlers["update-viewport"].forEach((f) => f());
        const v1 = Object.assign({}, gl.view);
        calls.length = 0;
        handlers["update-viewport"].forEach((f) => f());
        const again = calls.filter((c) => c[0] === "draw").length;
        // A data point through the cells' view lands where OpenSeadragon draws its image pixel.
        const [ax, bx, ay, by] = frame.transform;
        const dx = 700, dy = 300;
        const ix = ax * dx + bx, iy = ay * dy + by;
        const osd = [10 + ix * 0.5 * 2, 20 + iy * 0.5 * 2];
        const upp = gl.unitsPerPixel();             // data units per screen pixel, now
        const cells = [200 + (dx - gl.view.cx) / upp, 150 + (dy - gl.view.cy) / upp];
        console.log(JSON.stringify({ v1, again, osd, cells }));
    """)
    assert got["again"] == 0, "an update-viewport with the view unchanged redraws no cell"
    assert got["osd"] == pytest.approx(got["cells"], abs=0.5)


def test_the_maps_handlers_move_the_images_camera():
    got = node("""
        const layer = T.create({ host, frame, gl: () => gl, tileUrl: () => "t", labelUrl: () => "m" });
        await settle();
        calls.length = 0;
        layer.camera.panBy(30, -10);
        layer.camera.zoomAt(100, 50, 1.5);
        layer.camera.zoomBy(0.5);
        layer.camera.fit(true);
        const routed = calls.map((c) => c.slice(0, 3));
        // The Embed: its camera is the image's while one is shown, the cells' otherwise.
        const own = { zoomBy() {} };
        const a = P.camera.call({ tissue: null, gl: own }) === own;
        const b = P.camera.call({ tissue: layer, gl: own }) === layer.camera;
        const want = (o) => P.wantsImage.call(Object.assign({ osdHost: {}, isSpatial: () => true, scatter: { overlay: {} },
            showsImage: P.showsImage, picture: () => ({ picture: true }) }, o));
        console.log(JSON.stringify({ routed, a, b, plain: want({ scatter: {} }), umap: want({ isSpatial: () => false }),
                                     glass: want({ osdHost: null }), overlay: want({}),
                                     nopicture: want({ picture: () => ({ picture: false, none: "No image." }) }) }));
    """, embed=True)
    assert got["routed"][0] == ["panBy", -0.3, 0.1]
    assert got["routed"][1] == ["zoomBy", 1.5, [1, 0.5]]
    assert ["zoomBy", 0.5, None] in got["routed"] and ["goHome", False] in got["routed"]
    assert got["a"] and got["b"]
    assert got["overlay"] is True
    assert not got["plain"] and not got["umap"] and not got["glass"], "no view asks, no image"
    assert not got["nopicture"], "an image with no picture is never read: the map is shown"


def test_the_cells_colours_by_mask_label_outline_and_fill_a_label_tile():
    got = node("""
        const identity = { codes: new Uint16Array([0, 0, 1, 0]), labels: new Uint32Array([1, 2, 1, 0]) };
        const rgba = new Uint8Array([255, 0, 0, 255,  0, 255, 0, 255,  0, 0, 255, 255,  9, 9, 9, 255]);
        const lut = T.lookup(identity, 0, rgba, null, null);
        const faded = T.lookup(identity, 0, rgba, new Uint8Array([1, 0, 0, 0]), 0.2);
        // A 4x3 tile: label 1 on the left two columns, 2 on the right two.
        const labels = new Uint32Array([1, 1, 2, 2,  1, 1, 2, 2,  1, 1, 2, 2]);
        let put = null;
        const ctx = { canvas: { width: 4, height: 3 }, clearRect() {}, createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
                      putImageData: (d) => { put = d; } };
        T.paintLabels(ctx, { _array: new Uint8Array(labels.buffer) }, lut, "outlines", 0.5, false);
        const outlines = Array.from(new Uint32Array(put.data.buffer));
        // A 5x3 tile with an inside pixel: label 1 everywhere.
        const ctx5 = Object.assign({}, ctx, { canvas: { width: 3, height: 3 } });
        T.paintLabels(ctx5, { _array: new Uint8Array(new Uint32Array(9).fill(1).buffer) }, lut, "filled", 0.5, false);
        const centre = new Uint32Array(put.data.buffer)[4];
        console.log(JSON.stringify({ table: Array.from(lut.table), faded: Array.from(faded.table), outlines, centre }));
    """)
    red, green = 0xFF0000FF, 0xFF00FF00
    assert got["table"] == [0, red, green], "project 0's labels; another project's label 1 is not taken"
    assert got["faded"][1] == red and (got["faded"][2] >> 24) == round(255 * 0.2), "unselected cells fade"
    # Every pixel of a 4x3 two-label tile touches the other label or the tile's edge only at the seam: the seam
    # columns are outlined, the outer columns are not (a tile's edge is not a cell's).
    row = got["outlines"][:4]
    assert row[0] == 0 and row[1] == red and row[2] == green and row[3] == 0
    assert got["centre"] == ((0xFF0000FF & 0x00FFFFFF) | (128 << 24)), "filled: the cell's colour at the fill's opacity"


def test_an_outline_is_two_pixels_wide_on_a_retina_screen():
    """One pixel of a screen with two or three to each of the page's was a line nobody could tell the cells by."""
    got = node("""
        let put = null;
        const row = new Uint32Array([1, 1, 1, 1, 2, 2, 2, 2]);
        const ctx = { canvas: { width: 8, height: 1 }, clearRect: () => {}, putImageData: (d) => { put = d; },
            createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) };
        const lut = { table: new Uint32Array([0, 0xFF0000FF, 0xFF00FF00]) };
        const drawn = (dpr) => {
            window.devicePixelRatio = dpr;
            T.paintLabels(ctx, { _array: new Uint8Array(row.buffer) }, lut, "outlines", 0.5, false);
            return Array.from(new Uint32Array(put.data.buffer)).map((c) => (c ? 1 : 0)).join("");
        };
        console.log(JSON.stringify([drawn(undefined), drawn(1), drawn(2), drawn(3)]));
    """)
    assert got == ["00011000", "00011000", "00111100", "01111110"]


def test_the_overlay_spec_decides_the_mask_the_image_and_the_dots():
    got = node("""
        const seen = [];
        const tissue = { frame: { project: "P2", mask: true }, maskLegible: () => true,
            setShowImage: (on) => seen.push(["image", on]), setMask: (m) => seen.push(["mask", m.mode]),
            setCells: (lut) => seen.push(["cells", lut && Array.from(lut.table)]) };
        const run = (overlay, selected) => {
            seen.length = 0;
            const canvas = { style: { visibility: "" } };
            const view = Object.assign(Object.create(P), { tissue, canvas, scatter: { overlay },
                identity: { projects: ["P1", "P2"], codes: new Uint16Array([1, 1, 0]), labels: new Uint32Array([1, 2, 1]) },
                lastRgba: new Uint8Array([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255]),
                rows: new Uint8Array([selected ? 1 : 0, 0, 0]), count1: () => (selected ? 1 : 0) });
            view.paintCellsOnImage();
            return { seen: seen.slice(), dots: canvas.style.visibility };
        };
        console.log(JSON.stringify({ filled: run({ mask: "filled", show: "both" }, false),
                                     picked: run({ mask: "outlines", show: "both" }, true),
                                     dots: run({ mask: "centroids", show: "both" }, false),
                                     cells: run({ mask: "outlines", show: "overlay" }, false),
                                     image: run({ mask: "outlines", show: "image" }, false) }));
    """, embed=True)
    red, green = 0xFF0000FF, 0xFF00FF00
    assert got["filled"]["seen"] == [["image", True], ["cells", [0, red, green]], ["mask", "filled"]], \
        "the open image's own project, by mask label"
    assert got["filled"]["dots"] == "hidden", "the fill is the cell: no dot over it"
    assert got["picked"]["seen"][1][1][2] >> 24 == round(255 * 0.18), "a selection fades the rest"
    assert got["dots"]["seen"][-1] == ["mask", "none"] and got["dots"]["dots"] == ""
    assert ["image", False] in got["cells"]["seen"], "Cells only: no channel tile"
    assert got["image"]["seen"][-1] == ["mask", "none"] and got["image"]["dots"] == "hidden", "the image alone"


def test_a_map_of_one_piece_of_a_slide_opens_on_that_piece():
    """A sample separated from a slide of several shows its whole image (owner, 2026-12-20): the map's home is
    its cells' part of it, read off the points the map already holds, with a margin; a map whose cells cover
    the image (or most of it) keeps the whole image, as before. Nothing is fetched to know it."""
    got = node("""
        const plain = globalThis.OpenSeadragon;
        globalThis.OpenSeadragon = Object.assign(function (o) {
            const v = plain(o);
            v.viewport.fitBounds = (r, now) => log("fitBounds", r, now);
            const add = v.addTiledImage;
            v.addTiledImage = function (opts) {
                const success = opts.success;
                return add.call(this, Object.assign({}, opts, { success: (e) => {
                    e.item.imageToViewportRectangle = (x, y, w, h) => ({ x, y, w, h });
                    success(e);
                } }));
            };
            return v;
        }, plain);
        const homes = () => calls.filter((c) => c[0] === "fitBounds" || c[0] === "goHome");
        const run = async (bounds) => {
            calls.length = 0;
            const cells = Object.assign({}, gl, { bounds });
            const before = fetches;
            const layer = T.create({ host, frame, gl: () => cells, tileUrl: () => "t", labelUrl: () => "m" });
            await settle();
            const opened = homes();
            calls.length = 0;
            layer.camera.fit(true);
            return { opened, calls: homes(), fetches: fetches - before };
        };
        // frame: 2000 x 1000 pixels, pixel = 2 * value + (100, 50).
        const piece = await run([50, 250, 25, 175]);       // pixels x 200..600, y 100..400
        const whole = await run([-50, 950, -25, 475]);     // every pixel
        const none = await run(null);
        console.log(JSON.stringify({ piece, whole, none }));
    """)
    fit = got["piece"]["calls"]
    assert fit and fit[-1][0] == "fitBounds", fit
    rect = fit[-1][1]
    # 6% of the cells' larger side (400 px) round them: 24 px.
    assert rect == {"x": 176, "y": 76, "w": 448, "h": 348}
    assert fit[-1][2] is False, "fit(true) animates"
    assert got["piece"]["opened"] == [["fitBounds", rect, True]], "the map opens there, at once"
    assert got["piece"]["fetches"] == 0
    assert got["whole"]["calls"][-1][0] == "goHome"
    assert got["none"]["calls"][-1][0] == "goHome"
