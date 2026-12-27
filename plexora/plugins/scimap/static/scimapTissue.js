// SCIMAP notebook: the image under a map's cells (server/tissue.py), drawn the way the main viewer draws it.
//
// One OpenSeadragon viewer per map that shows an image, under the map's WebGL cells (ScimapScatterGL). Each channel
// is its own tiled image of 512-pixel 8-bit grey tiles, added onto the others ("lighter"), and coloured on the
// client by the main viewer's own per-tile pass (tileColorize.js over glInit.js's renderer, frag.glsl): a colour,
// a contrast or an opacity is a repaint of the tiles on screen, never a request. The tiles' pixels are fetched and
// decoded here (the main viewer's worker pool, tileDecode.js), so OpenSeadragon never decodes a WebP itself.
//
// The cell mask is one more tiled image, of labels (RGBA = uint32), served at every level, as the main viewer
// serves its mask, and four levels past full resolution, so an outline stays as thin however far one
// zooms. Its tiles
// are painted here from a lookup table of each cell's colour (the map's own colours, by mask label), as outlines or
// filled; a new colour, a hidden group or a selection is a new table and a repaint of the tiles on screen.
//
// OpenSeadragon drives the camera while an image is shown; the cells follow its view every frame (`follow`). The
// map keeps its own pointer handling and calls this layer's camera (`camera`), so the selection tools, the hover
// card and the keyboard work as they do without an image.
//
// One WebGL renderer, one texture cache and one decoder pool for every map on the page: a context per map would
// soon meet the browser's limit (ScatterGL already holds one each).
//
// ScimapTissue.create({ host, frame, tileUrl(level, x, y, channel), labelUrl(level, x, y), gl, onView, onMoving })
//   -> { camera, follow, resize, setChannels([{name, color, lo, hi, visible}]), setImageOpacity(a),
//        setMask({ mode, opacity, white }), setCells({ table | null }), view(), setView(v), close() }
// ScimapTissue.cellsBar({ mode, opacity, onMode(mode), onOpacity(a) }) -> { node, opacityRow, set({ mode, mask }) }:
// how a map that is not a ScimapEmbed (the Subsets and ROI maps) draws its cells over the image: the Embed's layer
// bar (Dots, Outlines, Filled), and an Opacity row (the main viewer's slider) for the map's display card.
// ScimapTissue.supported() -> whether the page has what the image layer needs (OpenSeadragon, WebGL2, the tile
// pass); without it the map draws its cells alone.
// ScimapTissue.pictureOf(info, image) -> { picture, none, link, project }: whether the image has a picture under its
// cells, from `/embedding`'s `pictures` (server/tissue.py pictures), or from a frame's `{none, link, project}`.
// ScimapTissue.imageChoice({ value, short, className, onChange(v) }) -> { node, linkNode, value, wanted, set(v),
// setPicture(state) }: the "Tissue map | Image overlay" choice every map of positions offers, the same everywhere.
// ScimapTissue.onLinked(fn) -> unsubscribe; ScimapTissue.linked(project): an image was linked (ScimapWorkflow
// .linkImage), so every open map asks again.
window.ScimapTissue = (function () {
    "use strict";

    const TILE = 512;
    //: Screen pixels per image pixel at the deepest zoom.
    const MAX_PIXEL_RATIO = 16;
    //: Levels of the mask past full resolution (server/tissue.py BEYOND).
    const BEYOND = 4;
    //: Screen pixels per image pixel from which a cell reads as a cell (the QC review's rings give way to it).
    const MASK_MIN = 0.4;
    const BLANK = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";

    let support = null;
    function supported() {
        if (support === null) {
            try {
                support = Boolean(window.OpenSeadragon && window.PlexoraGL && window.PlexoraTileColorize
                    && window.PlexoraTileDecode && window.GLRenderer
                    && document.createElement("canvas").getContext("webgl2"));
            } catch (err) { support = false; }
        }
        return support;
    }

    // -- what every map on the page shares ------------------------------------------------------------------------

    let shared = null;
    const live = new Set();

    function hexRgb(value) {
        const m = /^#?([0-9a-f]{6})$/i.exec(String(value || ""));
        const n = m ? parseInt(m[1], 16) : 0xffffff;
        return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
    }

    /** The texture units the tile shader's constant textures sit on (imageViewer.indexOfTexture, constants only:
     *  this layer draws no cell textures through it). */
    function indexOf(renderer) {
        return (label) => {
            const k = renderer._constantTextures.indexOf(label);
            return k > -1 ? k + renderer._otherOffset : -1;
        };
    }

    function selectTexture(gl, texture, idx) {
        if (texture === undefined) throw new TypeError("Cannot bind undefined to texture " + idx + ".");
        gl.activeTexture(gl["TEXTURE" + idx]);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 1);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    }

    function getShared() {
        if (shared) return shared;
        let resolveReady;
        const glReady = new Promise((resolve) => { resolveReady = resolve; });
        const holder = {};
        const renderer = window.PlexoraGL.createGLRenderer({
            indexOfTexture: (label) => holder.index(label), selectTexture, resolveGLReady: () => resolveReady(),
        });
        holder.index = indexOf(renderer);
        // The notebook's maps hold far fewer tiles than the main viewer: a smaller texture budget.
        renderer._tileTextureCache = new window.PlexoraGL.GLTileTextureCache(renderer.gl, 128 * 1024 * 1024);
        globalThis.PlexoraPerf?.noteGl?.(renderer, "tissue");
        renderer.updateShape(TILE, TILE);
        renderer.width = TILE;
        renderer.height = TILE;
        if (typeof window.keepTileCanvasesOnGpu === "function") window.keepTileCanvasesOnGpu();
        // The stand-ins for the main viewer's cell state: a channel tile reads only its bounds from these.
        const centre = (tile, source) => ({
            pie_radius_1f: 8.5, magnitude_2iv: [1, 1], id_end_1i: 0, picked_end_1i: -1, modes_2i: [0, 0],
            key_end_1i: 0, marker_sample_4iv: [-1, -1, -1, -1], tile_scale_1f: 1, tile_fraction_1f: 1,
            x_bounds_2fv: new Float32Array([0, 1]), y_bounds_2fv: new Float32Array([0, 1]),
            origin_2fv: new Float32Array([0, 0]),
        });
        const drawing = window.PlexoraTileColorize.createTileDrawing({
            renderer, floatRange: [0, 1], findCurrentChannel: () => null, selectCenterProps: centre,
            labelOutlinesEnabled: () => false, modeFlags: () => ({ edge: 0, or: 0 }), maskDrawList: () => [],
        });
        let pool = null;
        try {
            const url = typeof window.plexoraUrl === "function" ? window.plexoraUrl("client/src/js/workers/tileDecoder.js")
                : "/client/src/js/workers/tileDecoder.js";
            pool = window.PlexoraTileDecode.TileDecoderPool.create(url, 2);
        } catch (err) { pool = null; }
        const built = (typeof renderer.ready === "function" ? renderer.ready() : renderer.init());
        const ready = Promise.all([built, glReady]).then(() => {
            if (!renderer.gl?.isContextLost?.()) renderer.contextLost = false;
        });
        // A restored context comes back empty: the program again, then every map's tiles coloured again.
        renderer.gl?.canvas?.addEventListener?.("webglcontextrestored", () => {
            const again = typeof renderer.ready === "function" ? renderer.ready() : renderer.init();
            Promise.resolve(again).then(() => {
                renderer.contextLost = false;
                live.forEach((layer) => layer.repaint());
            });
        });
        shared = { renderer, drawing, pool, ready };
        return shared;
    }

    // -- one tile's pixels, fetched and decoded here --------------------------------------------------------------

    function context(width, height) {
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, width);
        canvas.height = Math.max(1, height);
        return canvas.getContext("2d", { willReadFrequently: false });
    }

    async function decodeChannel(buffer, pool) {
        if (pool) {
            try { return await pool.decode(buffer, "webp", { transfer: true }); } catch (err) { /* inline below */ }
        }
        return window.PlexoraTileDecode.decodeWebpInline(buffer);
    }

    /** OpenSeadragon's download step for one of this layer's tiles: fetch, decode, hang the pixels on the tile, and
     *  finish the job with an empty canvas of the tile's size (what the colourise pass draws into). */
    function downloader(kind, pool, stats) {
        return function (job) {
            const controller = typeof AbortController === "function" ? new AbortController() : null;
            job.userData = job.userData || {};
            job.userData.controller = controller;
            const started = performance.now();
            fetch(job.src, { credentials: "same-origin", signal: controller ? controller.signal : undefined })
                .then((response) => {
                    if (!response.ok) throw new Error("HTTP " + response.status);
                    return response.arrayBuffer();
                })
                .then(async (buffer) => {
                    stats.bytes += buffer.byteLength;
                    const tile = job.tile;
                    if (kind === "labels") {
                        const got = window.PlexoraTileDecode.decodeLabelTile(buffer);
                        if (tile) { tile._array = got.data; tile._format = "u32"; tile._labelWidth = got.width; tile._labelHeight = got.height; }
                        job.finish(context(got.width, got.height), null, "context2d");
                    } else if (kind === "rgb") {
                        const bitmap = await createImageBitmap(new Blob([buffer]));
                        const ctx = context(bitmap.width, bitmap.height);
                        ctx.drawImage(bitmap, 0, 0);
                        if (bitmap.close) bitmap.close();
                        job.finish(ctx, null, "context2d");
                    } else {
                        const got = await decodeChannel(buffer, pool);
                        if (tile) { tile._array = got.array; tile._format = "u8"; }
                        job.finish(context(got.width, got.height), null, "context2d");
                    }
                    stats.tiles += 1;
                    stats.ms += performance.now() - started;
                })
                .catch((err) => {
                    if (err && err.name === "AbortError") return;
                    stats.failed += 1;
                    job.fail(String(err && err.message || err));
                });
        };
    }

    function aborter(job) {
        const c = job.userData && job.userData.controller;
        if (c) c.abort();
    }

    // -- painting a mask tile from the cells' colours --------------------------------------------------------------

    /** Paint one label tile: each cell outlined (and filled) in its colour from `lut` (packed RGBA by mask label,
     *  0 = not drawn). A pixel is on the outline when a neighbor in the tile holds another label. The outline is one
     *  pixel of the page wide, two of a Retina screen's: one of those was a line too faint to tell the cells by. */
    function paintLabels(rendered, tile, lut, mode, fillAlpha, white) {
        const w = rendered.canvas.width, h = rendered.canvas.height;
        rendered.clearRect(0, 0, w, h);
        const arr = tile._array;
        // White with no lookup: every cell outlined (a map whose cells are not tied to the mask's labels).
        if (!arr || (!lut && !white) || mode === "none") return;
        const n = w * h;
        if (arr.length < n * 4) return;
        const labels = new Uint32Array(arr.buffer, arr.byteOffset, n);
        const out = rendered.createImageData(w, h);
        const px = new Uint32Array(out.data.buffer);
        const fill = Math.max(0, Math.min(255, Math.round(fillAlpha * 255)));
        const filled = mode === "filled";
        const wide = Math.max(1, Math.round((typeof window !== "undefined" && window.devicePixelRatio) || 1));
        const table = lut ? lut.table : null;
        const map = lut ? lut.map : null;
        const WHITE = 0xe6ffffff;
        for (let y = 0, p = 0; y < h; y += 1) {
            for (let x = 0; x < w; x += 1, p += 1) {
                const l = labels[p];
                if (!l) continue;
                const c = !lut ? 0xffffffff : table ? (l < table.length ? table[l] : 0) : (map.get(l) || 0);
                if (!(c >>> 24)) continue;
                let edge = false;
                for (let d = 1; d <= wide && !edge; d += 1) {
                    edge = (x >= d && labels[p - d] !== l) || (x < w - d && labels[p + d] !== l)
                        || (y >= d && labels[p - d * w] !== l) || (y < h - d && labels[p + d * w] !== l);
                }
                // The outline at the cell's own alpha: the map's Opacity, and a faded cell outside a selection.
                if (edge) px[p] = white ? WHITE : ((c & 0x00ffffff) | ((c >>> 24) << 24)) >>> 0;
                else if (filled) px[p] = ((c & 0x00ffffff) | (Math.round(((c >>> 24) / 255) * fill) << 24)) >>> 0;
            }
        }
        rendered.putImageData(out, 0, 0);
    }

    // -- one map's image layer ------------------------------------------------------------------------------------

    //: A piece whose cells cover more than this share of the image is the image: home frames it all.
    const PIECE_MAX_COVER = 0.9;
    //: The margin round a piece's cells, a share of their larger side (the main viewer's tissueFrame.js MARGIN).
    const PIECE_MARGIN = 0.06;

    function create(options) {
        const o = options || {};
        const OSD = window.OpenSeadragon;
        const S = getShared();
        const frame = o.frame;
        const W = frame.width, H = frame.height;
        const full = Math.ceil(Math.log2(Math.max(W, H, 2)));
        const fits = Math.max(0, full - Math.ceil(Math.log2(Math.max(1, Math.max(W, H) / TILE))));
        const rgb = frame.kind === "brightfield";
        const stats = { tiles: 0, bytes: 0, ms: 0, failed: 0 };
        const items = new Map();          // key -> { item, source, record, pending }
        const state = { channels: [], imageOpacity: 1, showImage: true, mask: { mode: "none", opacity: 0.6, white: false },
                        lut: null, lutVersion: 0, moving: false, lastView: "" };
        let viewer = null;
        let frameItem = null;
        let destroyed = false;

        o.host.textContent = "";
        viewer = OSD({
            element: o.host,
            drawer: "canvas",
            mouseNavEnabled: false,
            showNavigationControl: false,
            immediateRender: false,
            blendTime: 0,
            maxImageCacheCount: 256,
            imageLoaderLimit: frame.remote ? 4 : 8,
            timeout: 60000,
            tileRetryMax: 2,
            tileRetryDelay: 1500,
            visibilityRatio: 0.2,
            minZoomImageRatio: 0.5,
            maxZoomPixelRatio: MAX_PIXEL_RATIO,
            homeFillsViewer: false,
            preserveImageSizeOnResize: true,
            // OpenSeadragon's own springs (1.2 s at stiffness 6.5), as the main viewer has them: a drag and a
            // wheel ease to where they aim, and a drag let go fast carries on (`camera.release`).
            gestureSettingsMouse: { clickToZoom: false, dblClickToZoom: false, flickEnabled: false, scrollToZoom: false },
            gestureSettingsTouch: { flickEnabled: false },
            keyboardNavEnabled: false,
        });

        /** A pyramid of TILE-pixel tiles over the image; `beyond` levels past full resolution, each a smaller part
         *  of the image drawn at TILE pixels (the mask), and from `floor` levels below full resolution only. */
        function source(url, kind, floor, beyond) {
            const extra = beyond || 0;
            const src = {
                width: W * Math.pow(2, extra), height: H * Math.pow(2, extra), tileSize: TILE, tileOverlap: 0,
                maxLevel: full + extra, minLevel: Math.max(fits, floor === undefined ? 0 : full - floor),
                getTileUrl: (level, x, y) => url(level, x, y),
                tileFormat: kind === "labels" ? "labels" : (kind === "rgb" ? window.RGB_TILE_FORMAT : 8),
                plxKind: kind,
            };
            return src;
        }

        function attach(src) {
            const ts = new OSD.TileSource(src);
            Object.assign(ts, src);
            ts.downloadTileStart = downloader(src.plxKind, S.pool, stats);
            ts.downloadTileAbort = aborter;
            ts.getTileKey = (level, x, y) => String(src.getTileUrl(level, x, y));
            ts.toTileLevels = (level, x, y) => ({ outputTile: { level, x, y }, relativeImageScale: 1 });
            ts.toMagnifiedBounds = () => ({ x: [0, 1], y: [0, 1] });
            return ts;
        }

        function addItem(key, src, opts) {
            const held = { item: null, source: src, key };
            items.set(key, held);
            viewer.addTiledImage({
                tileSource: attach(src), opacity: opts.opacity === undefined ? 1 : opts.opacity,
                compositeOperation: opts.composite || "lighter",
                success: (e) => {
                    if (destroyed || items.get(key) !== held) { viewer && viewer.world.removeItem(e.item); return; }
                    held.item = e.item;
                    held.ts = e.item.source;
                    order();
                },
                error: () => { if (items.get(key) === held) items.delete(key); },
            });
            return held;
        }

        function dropItem(key) {
            const held = items.get(key);
            if (!held) return;
            items.delete(key);
            if (held.item && viewer) viewer.world.removeItem(held.item);
        }

        /** Channels in the order chosen, the mask on top. */
        function order() {
            if (!viewer) return;
            const list = state.channels.map((c) => items.get("ch:" + c.name)).concat([items.get("labels")])
                .filter((x) => x && x.item);
            const count = viewer.world.getItemCount();
            list.forEach((held, k) => viewer.world.setItemIndex(held.item, Math.min(count - 1, k + 1)));
        }

        /** The channel record the colourise pass reads off the tile source, mutated in place: a colour or a window
         *  changes the tile's signature, and only the tiles on screen are coloured again. */
        function record(c) {
            const w = (frame.windows || {})[c.name] || { qmin: 0, qmax: 1, lo: 0, hi: 1 };
            const span = Math.max(1e-9, w.qmax - w.qmin);
            const lo = c.lo === undefined || c.lo === null ? w.lo : c.lo;
            const hi = c.hi === undefined || c.hi === null ? w.hi : c.hi;
            const a = (lo - w.qmin) / span, b = (hi - w.qmin) / span;
            return { color: hexRgb(c.color), range: [Math.max(0, a), Math.max(a + 1e-4, b)] };
        }

        function pixelZoom() {
            if (!viewer || !frameItem) return 0;
            const p0 = frameItem.imageToViewerElementCoordinates(new OSD.Point(0, 0));
            const p1 = frameItem.imageToViewerElementCoordinates(new OSD.Point(1000, 0));
            return (p1.x - p0.x) / 1000;
        }

        function maskWanted() {
            return Boolean(frame.mask && state.mask.mode !== "none" && (state.lut || state.mask.white));
        }

        function sync() {
            if (!viewer || !frameItem) return;
            const want = new Map();
            if (!state.showImage) {
                // The cells alone: no channel tile is read.
            } else if (rgb) {
                if (state.channels.length && state.channels[0].visible !== false) want.set("ch:rgb", null);
            } else {
                state.channels.filter((c) => c.visible !== false).forEach((c) => want.set("ch:" + c.name, c));
            }
            if (maskWanted()) want.set("labels", null);
            Array.from(items.keys()).forEach((k) => { if (!want.has(k)) dropItem(k); });
            want.forEach((c, k) => {
                if (items.has(k)) {
                    const held = items.get(k);
                    if (c && held.source.channel) Object.assign(held.source.channel, record(c));
                    if (c && held.ts && held.ts.channel !== held.source.channel) held.ts.channel = held.source.channel;
                    return;
                }
                if (k === "labels") {
                    // Every level, as the main viewer reads its mask: outlines and fills at any zoom.
                    const src = source((level, x, y) => o.labelUrl(level, x, y), "labels", undefined, BEYOND);
                    addItem(k, src, { composite: "source-over" });
                } else if (k === "ch:rgb") {
                    const src = source((level, x, y) => o.tileUrl(level, x, y, "rgb"), "rgb");
                    addItem(k, src, { composite: "source-over", opacity: state.imageOpacity });
                } else {
                    const src = source((level, x, y) => o.tileUrl(level, x, y, c.name), "channel");
                    src.channel = record(c);
                    addItem(k, src, { opacity: state.imageOpacity });
                }
            });
            order();
            viewer.forceRedraw();
        }

        // Every tile of this viewer, coloured: channels by the shared pass, the mask from the cells' colours.
        viewer.addHandler("tile-drawing", (e) => {
            const src = e.tiledImage.source;
            if (src.plxKind === "labels") {
                const sig = e.tile.cacheKey + "|" + state.lutVersion + "|" + state.mask.mode + "|" + state.mask.opacity
                    + "|" + state.mask.white;
                if (e.rendered._plexoraSig === sig) return;
                paintLabels(e.rendered, e.tile, state.lut, state.mask.mode, state.mask.opacity, state.mask.white);
                e.rendered._plexoraSig = sig;
                return;
            }
            if (src.plxKind === "rgb") return;
            S.drawing.tileDrawingCustom(S.drawing.tileDrawingDefault, e);
        });
        viewer.addHandler("tile-loaded", (e) => window.PlexoraTileDecode.shareDecoded(e.tile));
        viewer.addHandler("tile-unloaded", (e) => { if (e.tile) delete e.tile._array; });
        globalThis.PlexoraPerf?.watchViewer?.(viewer);

        // -- the cells follow the image -----------------------------------------------------------------------

        /** The map's cells under OpenSeadragon's view, now. Skipped when the view has not moved (6.1 raises
         *  `update-viewport` as tiles arrive too, and 500,000 cells are not redrawn for a tile). */
        function follow(force) {
            const gl = o.gl && o.gl();
            if (!viewer || !frameItem || !gl || !gl.n) return;
            const w = o.host.clientWidth, ht = o.host.clientHeight;
            if (!w || !ht) return;
            const centre = frameItem.viewerElementToImageCoordinates(new OSD.Point(w / 2, ht / 2));
            const per = pixelZoom();
            if (!(per > 0)) return;
            const key = centre.x.toFixed(3) + "," + centre.y.toFixed(3) + "," + per.toFixed(6) + "," + w + "," + ht;
            if (!force && key === state.lastView) return;
            state.lastView = key;
            const [ax, bx, ay, by] = frame.transform;
            const u = 1 / (per * Math.abs(ax));                       // data units per CSS pixel
            const span = gl.unitsPerPixel() * gl.view.zoom;           // the same at zoom 1
            gl.view = { cx: (centre.x - bx) / ax, cy: (centre.y - by) / ay, zoom: span / u };
            gl.draw();
            const wanted = maskWanted();
            if (wanted !== items.has("labels")) sync();
            if (o.onView) o.onView(per);
        }

        /** The cells' part of the image, as a viewport rectangle with a margin, or null: what home frames when the
         *  map's cells are one piece of the image (a sample separated from a slide of several), not most of it.
         *  Read off the points the map already holds (the cell layer's `bounds`): nothing is fetched or scanned.
         *  Zooming out still shows the whole image; without such a piece, home is the whole image, as before. */
        function cellsRect() {
            const gl = o.gl && o.gl();
            const b = gl && gl.n > 0 ? gl.bounds : null;
            if (!frameItem || !b || !frame.transform) return null;
            const [ax, bx, ay, by] = frame.transform;
            const xs = [ax * b[0] + bx, ax * b[1] + bx], ys = [ay * b[2] + by, ay * b[3] + by];
            const x0 = Math.max(0, Math.min(xs[0], xs[1])), x1 = Math.min(W, Math.max(xs[0], xs[1]));
            const y0 = Math.max(0, Math.min(ys[0], ys[1])), y1 = Math.min(H, Math.max(ys[0], ys[1]));
            const w = x1 - x0, h = y1 - y0;
            if (!(w > 0 && h > 0) || !Number.isFinite(w * h) || w * h >= PIECE_MAX_COVER * W * H) return null;
            const m = PIECE_MARGIN * Math.max(w, h);
            const left = Math.max(0, x0 - m), top = Math.max(0, y0 - m);
            return frameItem.imageToViewportRectangle(left, top, Math.min(W, x1 + m) - left, Math.min(H, y1 + m) - top);
        }

        /** Home: the cells' piece when they are one (cellsRect), else the whole image. */
        function home(immediately) {
            const rect = cellsRect();
            if (rect) viewer.viewport.fitBounds(rect, immediately);
            else viewer.viewport.goHome(immediately);
        }

        function capZoom() {
            if (!viewer) return;
            const width = viewer.viewport.getContainerSize().x || 1;
            viewer.viewport.maxZoomLevel = MAX_PIXEL_RATIO * W / width;
        }

        viewer.addHandler("update-viewport", () => follow(false));
        viewer.addHandler("resize", () => { capZoom(); follow(true); });
        viewer.addHandler("animation-start", () => { state.moving = true; if (o.onMoving) o.onMoving(true); });
        viewer.addHandler("animation-finish", () => { state.moving = false; if (o.onMoving) o.onMoving(false); });

        const opened = new Promise((resolve) => {
            viewer.addTiledImage({
                tileSource: { width: W, height: H, tileSize: Math.max(W, H), tileOverlap: 0, minLevel: 0, maxLevel: 0,
                              getTileUrl: () => BLANK },
                opacity: 0,
                success: (e) => {
                    if (destroyed) return;
                    frameItem = e.item;
                    capZoom();
                    home(true);
                    resolve();
                },
                error: () => resolve(),
            });
        });
        Promise.all([opened, S.ready]).then(() => {
            if (destroyed) return;
            sync();
            follow(true);
        });

        // -- the camera the map's own handlers call --------------------------------------------------------------

        // A drag's last moves, for the flick when it is let go: OpenSeadragon's own (flickMinSpeed 120 px/s,
        // flickMomentum 0.25 s), which its mouse navigation would do if the map did not handle the pointer.
        const trail = [];
        const FLICK_MIN = 120, FLICK_S = 0.25;
        const camera = {
            panBy(dx, dy) {
                if (!viewer) return;
                viewer.viewport.panBy(viewer.viewport.deltaPointsFromPixels(new OSD.Point(-dx, -dy)));
                viewer.viewport.applyConstraints();
                const now = performance.now();
                trail.push([now, dx, dy]);
                while (trail.length && now - trail[0][0] > 100) trail.shift();
            },
            /** The drag is over: a fast one glides on, as in the main viewer. */
            release() {
                if (!viewer || trail.length < 2) { trail.length = 0; return; }
                const now = performance.now();
                const recent = trail.filter((t) => now - t[0] <= 100);
                trail.length = 0;
                if (recent.length < 2) return;
                const dt = Math.max(16, now - recent[0][0]) / 1000;
                let sx = 0, sy = 0;
                for (const [, dx, dy] of recent) { sx += dx; sy += dy; }
                const vx = sx / dt, vy = sy / dt;
                if (Math.hypot(vx, vy) < FLICK_MIN) return;
                viewer.viewport.panBy(viewer.viewport.deltaPointsFromPixels(new OSD.Point(-vx * FLICK_S, -vy * FLICK_S)));
                viewer.viewport.applyConstraints();
            },
            zoomAt(px, py, factor) {
                if (!viewer) return;
                viewer.viewport.zoomBy(factor, viewer.viewport.pointFromPixel(new OSD.Point(px, py), true));
                viewer.viewport.applyConstraints();
            },
            zoomBy(factor) {
                if (!viewer) return;
                viewer.viewport.zoomBy(factor);
                viewer.viewport.applyConstraints();
            },
            fit(animate) {
                if (!viewer) return;
                home(!animate);
            },
            /** Centre a point of the data (the map's units) at `zoom` screen pixels per image pixel. */
            focusData(x, y, perPixel) {
                if (!viewer || !frameItem) return;
                const [ax, bx, ay, by] = frame.transform;
                const p = frameItem.imageToViewportCoordinates(new OSD.Point(ax * x + bx, ay * y + by));
                if (perPixel) {
                    const now = pixelZoom();
                    if (now > 0) viewer.viewport.zoomTo(viewer.viewport.getZoom() * perPixel / now, null, false);
                }
                viewer.viewport.panTo(p, false);
            },
        };

        const layer = {
            frame,
            camera,
            stats,
            follow: () => follow(true),
            resize() { if (viewer) { capZoom(); follow(true); } },
            pixelZoom,
            isMoving: () => state.moving,
            channels: () => state.channels.slice(),
            setChannels(list) {
                state.channels = (list || []).map((c) => ({ name: c.name, color: c.color, lo: c.lo, hi: c.hi,
                                                            visible: c.visible !== false }));
                sync();
            },
            /** The image shown or not (an overlay's "Cells" only): its channels kept for when it comes back. */
            setShowImage(on) {
                if (state.showImage === Boolean(on)) return;
                state.showImage = Boolean(on);
                sync();
            },
            setImageOpacity(a) {
                state.imageOpacity = Math.max(0, Math.min(1, Number(a)));
                items.forEach((held, k) => { if (k !== "labels" && held.item) held.item.setOpacity(state.imageOpacity); });
            },
            /** How the mask is drawn: `mode` none | outlines | filled, the fill's opacity, and white outlines (the
             *  image alone) or each cell's colour. */
            setMask(mask) {
                const before = JSON.stringify(state.mask);
                Object.assign(state.mask, mask || {});
                if (JSON.stringify(state.mask) === before) return;
                sync();
                if (viewer) viewer.forceRedraw();
            },
            /** Each cell's colour by mask label: `{table: Uint32Array}` (packed RGBA, little-endian) or `{map}`. */
            setCells(lut) {
                state.lut = lut || null;
                state.lutVersion += 1;
                sync();
                if (viewer) viewer.forceRedraw();
            },
            maskLegible: () => pixelZoom() >= MASK_MIN,
            view() {
                if (!viewer) return null;
                const c = viewer.viewport.getCenter(true);
                return { x: c.x, y: c.y, zoom: viewer.viewport.getZoom(true) };
            },
            setView(v) {
                if (!viewer || !v || !(v.zoom > 0)) return;
                viewer.viewport.zoomTo(v.zoom, null, true);
                viewer.viewport.panTo(new OSD.Point(v.x, v.y), true);
                viewer.viewport.applyConstraints(true);
            },
            /** The image as drawn now (channels and mask, no interface), for an export. */
            canvas() {
                return viewer && viewer.drawer && viewer.drawer.canvas ? viewer.drawer.canvas : null;
            },
            repaint() { if (viewer) { items.forEach((held) => { if (held.item) held.item._needsDraw = true; }); viewer.forceRedraw(); } },
            close() {
                destroyed = true;
                live.delete(layer);
                items.clear();
                frameItem = null;
                if (viewer) { try { viewer.destroy(); } catch (err) { /* already gone */ } }
                viewer = null;
                o.host.textContent = "";
            },
        };
        live.add(layer);
        return layer;
    }

    /** A cell-colour lookup table by mask label, from a map's per-row colours: the rows of one project (`code`)
     *  with a label, each row's RGBA (`rgba`, 4 bytes a row), selected rows kept and the rest faded when there is
     *  a selection (`flags`, bit 0). */
    function lookup(identity, code, rgba, flags, rest) {
        const labels = identity.labels, codes = identity.codes;
        let max = 0;
        for (let i = 0; i < labels.length; i += 1) if (codes[i] === code && labels[i] > max) max = labels[i];
        const packed = (i) => {
            let a = rgba[4 * i + 3];
            if (flags && rest !== null && rest !== undefined && !(flags[i] & 1)) a = Math.round(a * rest);
            return ((a << 24) | (rgba[4 * i + 2] << 16) | (rgba[4 * i + 1] << 8) | rgba[4 * i]) >>> 0;
        };
        if (max <= 16 * 1024 * 1024) {
            const table = new Uint32Array(max + 1);
            for (let i = 0; i < labels.length; i += 1) if (codes[i] === code && labels[i]) table[labels[i]] = packed(i);
            return { table, map: null };
        }
        const map = new Map();
        for (let i = 0; i < labels.length; i += 1) if (codes[i] === code && labels[i]) map.set(labels[i], packed(i));
        return { table: null, map };
    }

    /** The layer bar every map over an image has (the Embed's, the ROI and Subsets maps'; bottom centre, glass):
     *  Dots / Outlines / Filled when the image has a mask, then the Image and the Cells, each on or off
     *  (`toggles`); and an Opacity row on the main viewer's slider, which the map puts in its display card
     *  (`.sm-emb-dock`), apart from the bar. */
    function cellsBar(options) {
        const o = options || {};
        // `mask`: the image has a segmentation mask (Dots / Outlines / Filled are offered); `image`: an image is
        // shown under the cells (the Image and Cells toggles are offered, when `toggles`). `show`: "both", "image"
        // (the cells off) or "overlay" (the image off), the words of every map's overlay settings.
        const state = { mode: o.mode || "outlines", opacity: o.opacity || 0.85, mask: false, image: false,
                        show: ["image", "overlay"].includes(o.show) ? o.show : "both" };
        const make = (tag, cls, attrs) => {
            const node = document.createElement(tag);
            if (cls) node.className = cls;
            Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
            return node;
        };
        const node = make("div", "sm-emb-layers sm-glass sm-cells-bar", { role: "group", "aria-label": "Layers" });
        const seg = make("div", "sm-emb-layer-seg", { role: "radiogroup", "aria-label": "Cells drawn as" });
        const buttons = [["centroids", "Dots", "Each cell a dot"], ["outlines", "Outlines", "The segmentation mask's outlines"],
                         ["filled", "Filled", "The segmentation mask, each cell filled in its colour"]].map(([v, label, tip]) => {
            const b = make("button", "sm-emb-layer", { type: "button", role: "radio", "data-tip": tip });
            b.textContent = label;
            b.addEventListener("click", () => { state.mode = v; paint(); if (o.onMode) o.onMode(v); });
            b.dataset.value = v;
            seg.append(b);
            return b;
        });
        const rule = make("span", "sm-emb-layer-rule");
        // The image and the cells, each on or off; never both off: turning one off while the other is off turns
        // that one back on.
        const toggle = (label, swatch) => {
            const b = make("button", "sm-emb-layer is-toggle", { type: "button" });
            const sw = make("span", "sm-emb-layer-sw is-" + swatch, { "aria-hidden": "true" });
            b.append(sw, document.createTextNode(label));
            return b;
        };
        const imageBtn = toggle("Image", "image"), cellsBtn = toggle("Cells", "cells");
        const setShow = (v) => { state.show = v; paint(); if (o.onShow) o.onShow(v); };
        imageBtn.addEventListener("click", () => {
            const image = state.show !== "overlay", cells = state.show !== "image";
            setShow(image ? (cells ? "overlay" : "both") : "both");
        });
        cellsBtn.addEventListener("click", () => {
            const image = state.show !== "overlay", cells = state.show !== "image";
            setShow(cells ? (image ? "image" : "both") : "both");
        });
        const mount = make("div", "sm-emb-slider");
        if (typeof window.PlexoraSlider === "function") {
            new window.PlexoraSlider(mount, { min: 0.1, max: 1, step: 0.05, value: state.opacity, unit: "", label: "Opacity",
                onInput: (v) => { state.opacity = Number(v); if (o.onOpacity) o.onOpacity(state.opacity); },
                onChange: (v) => { state.opacity = Number(v); if (o.onOpacity) o.onOpacity(state.opacity); } });
        } else {
            const input = make("input", "sm-emb-input", { type: "range", min: "0.1", max: "1", step: "0.05", "aria-label": "Opacity" });
            input.value = String(state.opacity);
            input.addEventListener("input", () => { state.opacity = Number(input.value); if (o.onOpacity) o.onOpacity(state.opacity); });
            mount.append(input);
        }
        const opacityRow = make("div", "sm-emb-dock-row");
        opacityRow.append(mount);
        node.append(seg, rule);
        if (o.toggles) node.append(imageBtn, cellsBtn);
        // A press or a wheel on the bar is not a pan or a zoom of the map under it.
        ["pointerdown", "wheel", "dblclick"].forEach((t) => node.addEventListener(t, (e) => e.stopPropagation()));
        function paint() {
            const toggles = Boolean(o.toggles && state.image);
            node.hidden = !state.mask && !toggles;
            seg.hidden = !state.mask;
            rule.hidden = !(state.mask && toggles);
            imageBtn.hidden = cellsBtn.hidden = !toggles;
            const cells = state.show !== "image", image = state.show !== "overlay";
            buttons.forEach((b) => {
                const on = b.dataset.value === state.mode;
                b.classList.toggle("is-on", on);
                b.setAttribute("aria-checked", String(on));
                b.disabled = !cells;
            });
            [[imageBtn, image], [cellsBtn, cells]].forEach(([b, on]) => {
                b.classList.toggle("is-on", on);
                b.setAttribute("aria-pressed", String(on));
            });
        }
        paint();
        return {
            node,
            opacityRow,
            get mode() { return state.mask ? state.mode : "centroids"; },
            get opacity() { return state.opacity; },
            /** "both", "image" or "overlay"; "both" while no image is shown. */
            get show() { return state.image ? state.show : "both"; },
            set(next) { Object.assign(state, next || {}); paint(); },
        };
    }

    // -- whether the image shown has a picture, and the one choice every map makes of it ---------------------------

    /** Whether `image`'s cells have a picture under them: `{picture, none, link, project}`. Read from `/embedding`'s
     *  `pictures` (one answer per image: a dataset of a project with an image and one without offers the overlay
     *  for the first only), or, given a frame (`{none, link, project}` when there is none), from it. A picture when
     *  nothing says otherwise: the frame says why there is none then. */
    function pictureOf(info, image) {
        if (info && info.none) {
            return { picture: false, none: typeof info.none === "string" ? info.none : "This image has no picture under its cells.",
                     link: info.link === true, project: info.project || null };
        }
        if (info && info.transform) return { picture: true, project: info.project || null };
        const all = info && info.pictures;
        if (!all) return { picture: true };
        const names = Object.keys(all);
        const one = all[String(image === null || image === undefined ? "" : image)]
            || (names.length === 1 ? all[names[0]] : null);
        if (!one) return { picture: true };
        return one.picture === false
            ? { picture: false, none: one.none || "This image has no picture under its cells.", link: one.link === true,
                project: one.project || null }
            : { picture: true, project: one.project || null };
    }

    const linkedFns = new Set();
    /** Called after an image is linked (`ScimapWorkflow.linkImage`): every open map reads its pictures again. */
    function onLinked(fn) {
        linkedFns.add(fn);
        return () => linkedFns.delete(fn);
    }
    function linked(project) {
        linkedFns.forEach((fn) => { try { fn(project); } catch (err) { console.error(err); } }); // eslint-disable-line no-console
    }

    /** "Link an image…" for a project with no picture: the notebook's one dialog (ScimapWorkflow.linkImage). */
    function canLink(state) {
        return Boolean(state && state.link && state.project && window.ScimapWorkflow && window.ScimapWorkflow.linkImage
            && window.__scimap);
    }
    function askLink(state) {
        if (canLink(state)) window.ScimapWorkflow.linkImage(window.__scimap, state.project);
    }

    /** The "Tissue map | Image overlay" choice of every map of positions (View data's Spatial, the ROI and Subsets
     *  maps; ScimapUi.segmented, as the notebook's other two-way choices). `value` is the person's choice and is
     *  kept whatever image is shown: on an image with no picture (`setPicture({picture: false, none, link,
     *  project})`) the map is shown, Image overlay is disabled with the reason as its tooltip, and "Link an image…"
     *  (`linkNode`, beside it) opens the link dialog for its project; the next image with a picture shows the
     *  overlay again. `value` is what the map shows; `wanted` the person's choice. `short`: "Map | Image", for a
     *  small panel. */
    function imageChoice(options) {
        const o = options || {};
        let wanted = o.value === "overlay" ? "overlay" : "map";
        let why = null;
        const shown = () => (wanted === "overlay" && !why ? "overlay" : "map");
        const seg = window.ScimapUi.segmented({ className: o.className || "sm-emb-imagemode", label: "Tissue map or image overlay",
            value: shown(),
            choices: o.short
                ? [{ value: "map", label: "Map", tip: "Tissue map: the cells" },
                   { value: "overlay", label: "Image", tip: "Image overlay: the cells over the image" }]
                : [{ value: "map", label: "Tissue map" }, { value: "overlay", label: "Image overlay" }],
            onChange: (v) => { wanted = v; if (o.onChange) o.onChange(v); } });
        const linkNode = document.createElement("button");
        linkNode.type = "button";
        linkNode.className = "sm-ui-link";
        linkNode.textContent = "Link an image…";
        linkNode.hidden = true;
        linkNode.addEventListener("click", () => askLink(why));
        function paint() {
            seg.setDisabled("overlay", why ? why.none : null);
            seg.set(shown());
            linkNode.hidden = !canLink(why);
            if (!linkNode.hidden) linkNode.setAttribute("data-tooltip", "Link an image to " + why.project);
        }
        return {
            node: seg.node,
            linkNode,
            get value() { return shown(); },
            get wanted() { return wanted; },
            /** The person's choice, set from outside (a view's spec): no onChange. */
            set(v) { wanted = v === "overlay" ? "overlay" : "map"; paint(); },
            /** What `pictureOf` says of the image shown; null or a picture: the overlay can be chosen. */
            setPicture(state) { why = state && state.picture === false ? state : null; paint(); },
        };
    }

    return { create, supported, lookup, paintLabels, cellsBar, MASK_MIN, pictureOf, imageChoice, onLinked, linked, askLink, canLink };
})();
