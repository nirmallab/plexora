// SCIMAP notebook: the QC review's tissue map, one image's cells drawn on the GPU (ScimapScatterGL) over the image
// itself when one is linked.
//
// The positions come once per image (review/points.bin, float32 x,y) and the finding's flags once per finding and
// image (review/flags.bin, a byte a cell), so changing the finding or the cycle re-uploads one byte per cell and
// nothing else. Flagged cells are drawn on top in the review's orange; when few of those in view are flagged each
// also gets a ring, since a handful of dots among thousands is found by eye only that way.
//
// The image is drawn the way the main viewer draws it: OpenSeadragon, a pyramid of 512-pixel tiles loaded coarse
// to fine for what is on screen, kept in its cache, each channel its own layer added onto the others ("lighter"),
// and OpenSeadragon's springs for the pan and the zoom. The tiles come from the review (review/tile.jpg, Plexora's
// render_region with the project's display calibration) rather than the main viewer's tile route, which serves one
// loaded project at a time: asking it for another image would reload the main viewer's. Each channel's tiles are
// drawn in its colour by the server, so adding a channel adds a layer and removing one drops it; nothing else is
// fetched again. The cell outlines are a layer of their own, added only once cells are big enough on screen to read
// them. The cells follow OpenSeadragon's view frame by frame.
//
// With no image, the cells are drawn alone and the map moves itself, with the same springs.
//
// Above the stage, a bar: the channels drawn, each a chip with its colour and a remove button, "+ Channel" with a
// search over the image's channels, and the layers as toggles whose swatches are the map's legend. Below: the
// caller's caption and how to move.
//
// ScimapQcMap.create({ label, onOpen, prefs: {get, set}, caption }) ->
//   ({ lead }: a node at the start of the bar, the caller's: the image's name and the previous / next buttons.)
//   { node, stage, show(xy, flags), flags(flags), image({ frame, url } | null, why), fit(), destroy() }
// ScimapQcMap.supported() -> whether this browser draws WebGL2 (else the review keeps the PNG map).
window.ScimapQcMap = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const FLAG = [232, 93, 63, 255];
    const REST = [176, 182, 192, 200];
    const RINGS = 400;
    const MAX_ZOOM = 400;
    const TILE = 512;
    // How far past one image pixel a screen pixel the view zooms (OpenSeadragon's maxZoomPixelRatio), and so how many
    // levels the outlines have past full resolution: 2^4 = 16.
    const MAX_PIXEL_RATIO = 16, BEYOND = 4;
    // Cell outlines are drawn once a cell is big enough on screen to read them: at least this many screen pixels per
    // image pixel. Further out they are a mesh that hides the tissue.
    const OUTLINE_MIN = 0.45;
    // The cells-only map's springs: OpenSeadragon's (1.2 s at stiffness 6.5) close the gap with a time constant of
    // about 0.18 s. A drag let go faster than FLICK_MIN (px/s) carries on for FLICK_S at the speed it had.
    const TAU = 0.16;
    const FLICK_MIN = 120, FLICK_S = 0.25;
    const PALETTE = ["#3d7bff", "#ffd23f", "#39e07a", "#ff4fd8", "#ff7a45", "#3fe0ff"];
    const BLANK = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";

    let support = null;
    function supported() {
        if (support === null) {
            try { support = !!(window.ScimapScatterGL && document.createElement("canvas").getContext("webgl2")); } catch (err) { support = false; }
        }
        return support;
    }

    function extentOf(xy) {
        let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
        for (let i = 0; i < xy.length; i += 2) {
            const x = xy[i], y = xy[i + 1];
            if (x !== x || y !== y) continue;
            if (x < x0) x0 = x; if (x > x1) x1 = x;
            if (y < y0) y0 = y; if (y > y1) y1 = y;
        }
        if (!Number.isFinite(x0)) return [0, 1, 0, 1];
        if (x1 === x0) x1 = x0 + 1;
        if (y1 === y0) y1 = y0 + 1;
        return [x0, x1, y0, y1];
    }

    /** A round length for a scale bar about `target` microns long. */
    function niceLength(target) {
        const p = Math.pow(10, Math.floor(Math.log10(target)));
        const m = target / p;
        return (m >= 5 ? 5 : m >= 2 ? 2 : 1) * p;
    }

    function create(options) {
        const o = options || {};
        const prefs = o.prefs || { get: (k, d) => d, set: () => {} };
        const OSD = window.OpenSeadragon || null;

        // -- the stage ---------------------------------------------------------------------------------------
        const osdHost = h("div.sm-qv-osd", { hidden: true });
        const canvas = h("canvas.sm-qv-gl", { "aria-label": o.label || "Tissue map", role: "img" });
        const rings = h("canvas.sm-qv-rings", { "aria-hidden": "true" });
        const tool = (glyph, tip, fn) => h("button.sm-qv-btn", { type: "button", "aria-label": tip, "data-tooltip": tip, "data-tooltip-pos": "left",
            onclick: (e) => { e.stopPropagation(); fn(); } }, icon(glyph, "sm"));
        const tools = h("div.sm-qv-tools", null,
            h("div.sm-qv-tool-group", null,
                tool("plus", "Zoom in (+)", () => zoomStep(1.6)),
                tool("minus", "Zoom out (−)", () => zoomStep(1 / 1.6)),
                tool("fit", "Fit the image (0)", () => fitView(true))),
            o.onOpen ? h("div.sm-qv-tool-group", null, tool("external", "View in tissue", () => o.onOpen())) : null);
        const scaleLine = h("span.sm-qv-scale-line");
        const scaleText = h("span.sm-qv-scale-text");
        const scale = h("div.sm-qv-scale", { hidden: true, "aria-hidden": "true" }, scaleLine, scaleText);
        const zoomRead = h("span.sm-qv-zoom", { "aria-hidden": "true" });
        const outlineHint = h("span.sm-qv-pill", { hidden: true }, "Zoom in to see the cell outlines");
        const loading = h("div.sm-qv-loading", { "aria-hidden": "true" });
        const note = h("div.sm-qv-note", { role: "status", "aria-live": "polite", hidden: true });
        const stage = h("div.sm-qv-stage", { tabindex: "0", "aria-label": (o.label || "Tissue map") + ". Arrow keys move, plus and minus zoom, 0 fits." },
            osdHost, canvas, rings, loading, tools, note, h("div.sm-qv-hud", null, scale, h("span.sm-spacer"), outlineHint, zoomRead));

        // -- the bar and the foot ----------------------------------------------------------------------------
        const chans = h("div.sm-qv-chans", { role: "group", "aria-label": "Channels" });
        const toggles = h("div.sm-qv-toggles", { role: "group", "aria-label": "Layers" });
        const bar = h("div.sm-qv-bar", null, o.lead ? h("div.sm-qv-lead", null, o.lead) : null, chans, toggles);
        const hint = h("span.sm-qv-hint", null, "Scroll to zoom · drag to move · double-click to fit");
        const foot = h("div.sm-qv-foot", null, o.caption || null, h("span.sm-spacer"), hint);
        const node = h("div.sm-qv", null, bar, stage, foot);

        let gl = null;
        let lit = null;
        let xy = null;
        let pic = null;          // { frame, url }: the image under the cells, when there is one
        const layer = {
            image: prefs.get("layer:image", true), outlines: prefs.get("layer:outlines", false),
            flagged: prefs.get("layer:flagged", true), others: prefs.get("layer:others", null),
            channels: prefs.get("layer:channels", null),     // [{name, color}], or null for the nuclear stain alone
        };
        try { gl = window.ScimapScatterGL.create(canvas); } catch (err) { gl = null; }
        if (gl) {
            gl.setStyle({ sel: FLAG, rest: 1, base: 2.4, selOwn: false });
            gl.onView = () => { drawRings(); drawScale(); };
        }

        function say(text) { note.textContent = text || ""; note.hidden = !text; }

        // -- channels ----------------------------------------------------------------------------------------
        const palette = () => (pic && pic.frame.colors && pic.frame.colors.length ? pic.frame.colors : PALETTE);
        function active() {
            if (!pic) return [];
            const names = pic.frame.channels || [];
            if (layer.channels === null) {
                const first = pic.frame.nuclear || names[0];
                return first ? [{ name: first, color: palette()[0] }] : [];
            }
            return layer.channels.filter((c) => names.includes(c.name));
        }
        function setChannels(list) {
            layer.channels = list.map((c) => ({ name: c.name, color: c.color }));
            prefs.set("layer:channels", layer.channels);
            paintBar();
            syncLayers();
        }
        function addChannel(name) {
            const now = active();
            if (now.some((c) => c.name === name) || now.length >= palette().length) return;
            const used = new Set(now.map((c) => c.color));
            const color = palette().find((c) => !used.has(c)) || palette()[now.length % palette().length];
            if (!layer.image) { layer.image = true; prefs.set("layer:image", true); }
            setChannels(now.concat([{ name, color }]));
        }
        function removeChannel(name) { setChannels(active().filter((c) => c.name !== name)); }

        let pop = null;
        function closePop(refocus) {
            if (!pop) return;
            pop.node.remove();
            document.removeEventListener("pointerdown", pop.outside, true);
            const back = pop.button;
            pop = null;
            if (refocus && back && back.isConnected) back.focus();
        }
        function openPop(button) {
            if (pop) { closePop(false); return; }
            const taken = new Set(active().map((c) => c.name));
            const all = (pic.frame.channels || []).filter((c) => !taken.has(c));
            const input = h("input", { type: "search", placeholder: "Find a channel", "aria-label": "Find a channel", autocomplete: "off", spellcheck: "false" });
            const list = h("div.sm-qv-pop-list", { role: "listbox", "aria-label": "Channels to add" });
            const paint = () => {
                const q = input.value.trim().toLowerCase();
                const mine = all.filter((c) => !q || c.toLowerCase().includes(q));
                list.textContent = "";
                if (!mine.length) { list.append(h("p.sm-qv-pop-empty", null, all.length ? "No channel matches." : "Every channel is shown.")); return; }
                mine.forEach((c) => {
                    const item = h("button.sm-qv-pop-item", { type: "button", role: "option", onclick: () => { closePop(true); addChannel(c); } },
                        h("span", null, c), c === pic.frame.nuclear ? h("span.sm-qv-pop-tag", null, "nuclear") : null);
                    item.qrCancel = () => { closePop(true); return true; };
                    list.append(item);
                });
            };
            input.qrCancel = () => { closePop(true); return true; };
            input.addEventListener("input", paint);
            input.addEventListener("keydown", (e) => {
                if (e.key === "Enter") { const first = list.querySelector(".sm-qv-pop-item"); if (first) { e.preventDefault(); first.click(); } }
                if (e.key === "ArrowDown") { const first = list.querySelector(".sm-qv-pop-item"); if (first) { e.preventDefault(); first.focus(); } }
            });
            list.addEventListener("keydown", (e) => {
                const items = Array.from(list.querySelectorAll(".sm-qv-pop-item"));
                const k = items.indexOf(document.activeElement);
                if (e.key === "ArrowDown" && k >= 0) { e.preventDefault(); (items[k + 1] || items[k]).focus(); }
                if (e.key === "ArrowUp" && k >= 0) { e.preventDefault(); (k === 0 ? input : items[k - 1]).focus(); }
            });
            const left = palette().length - taken.size;
            const box = h("div.sm-qv-pop", { role: "dialog", "aria-label": "Add a channel" },
                h("div.sm-search.sm-qv-pop-search", null, icon("search"), input), list,
                h("p.sm-qv-pop-foot", null, left > 0 ? "Up to " + left + " more, each in its own colour." : "Six channels at most: remove one first."));
            const outside = (e) => { if (!box.contains(e.target) && e.target !== button && !button.contains(e.target)) closePop(false); };
            document.addEventListener("pointerdown", outside, true);
            pop = { node: box, outside, button };
            bar.append(box);
            const b = button.getBoundingClientRect(), host = bar.getBoundingClientRect();
            box.style.left = Math.max(0, Math.min(b.left - host.left, host.width - 280)) + "px";
            paint();
            input.focus();
        }

        // -- the bar: channels and layers --------------------------------------------------------------------
        const othersOn = () => (layer.others === null ? !showing() : layer.others);
        function toggle(key, text, on, swatch, disabled, tip) {
            return h("button.sm-qv-toggle", {
                type: "button", "aria-pressed": on ? "true" : "false", disabled: disabled ? true : null,
                title: tip || (on ? "Hide " : "Show ") + text.toLowerCase(),
                onclick: () => {
                    layer[key] = !on;
                    prefs.set("layer:" + key, layer[key]);
                    changed(key);
                },
            }, h("span.sm-qv-swatch.is-" + swatch, { "aria-hidden": "true" }), h("span", null, text));
        }
        function paintBar() {
            closePop(false);
            chans.textContent = "";
            toggles.textContent = "";
            if (pic) {
                const list = active();
                const dim = !layer.image;
                list.forEach((c) => {
                    const chip = h("span.sm-qv-chip" + (dim ? ".is-dim" : ""), null,
                        h("span.sm-qv-chip-dot", { "aria-hidden": "true" }),
                        h("span.sm-qv-chip-name", { title: c.name }, c.name),
                        h("button.sm-qv-chip-x", { type: "button", "aria-label": "Remove " + c.name, title: "Remove " + c.name,
                            onclick: () => removeChannel(c.name) }, icon("x", "xs")));
                    chip.style.setProperty("--c", c.color);
                    chans.append(chip);
                });
                if (!list.length) chans.append(h("span.sm-qv-none", null, "No channel shown"));
                const full = list.length >= palette().length;
                const add = h("button.sm-qv-add", { type: "button", "aria-haspopup": "dialog", disabled: full ? true : null,
                    title: full ? "Six channels at most" : null }, icon("plus", "xs"), h("span", null, "Channel"));
                add.addEventListener("click", () => openPop(add));
                chans.append(add);
                toggles.append(toggle("image", "Image", layer.image, "image", !list.length, !list.length ? "Add a channel to show the image" : null));
                if (pic.frame.mask) toggles.append(toggle("outlines", "Outlines", layer.outlines, "outline", !layer.image || !list.length));
            } else {
                chans.append(h("span.sm-qv-none", null, "Cells only"));
            }
            toggles.append(toggle("flagged", "Flagged", layer.flagged, "flag"), toggle("others", "Other cells", othersOn(), "rest"));
        }
        function changed(key) {
            if (key === "image" || key === "outlines") {
                if (key === "image" && layer.others === null) recolor();
                syncLayers();
            }
            if (key === "flagged") { if (gl && xy) gl.setFlags(layer.flagged ? lit : new Uint8Array(lit.length), true); recolor(); drawRings(); }
            if (key === "others") recolor();
            paintBar();
            drawScale();
        }

        // -- the cells ---------------------------------------------------------------------------------------
        function recolor() {
            if (!gl || !xy) return;
            const n = xy.length >> 1;
            const rgba = new Uint8Array(4 * n);
            const rest = othersOn();
            for (let i = 0; i < n; i++) {
                const flagged = layer.flagged && lit && lit[i];
                // A flagged cell stays drawn when the others are hidden (its colour is the flag's; alpha keeps it).
                if (flagged || rest) rgba.set(REST, 4 * i);
            }
            gl.setColors(rgba);
        }

        function drawRings() {
            const dpr = window.devicePixelRatio || 1;
            const cw = rings.clientWidth, ch = rings.clientHeight;
            const w = Math.max(1, Math.round(cw * dpr)), hgt = Math.max(1, Math.round(ch * dpr));
            if (rings.width !== w || rings.height !== hgt) { rings.width = w; rings.height = hgt; }
            const ctx = rings.getContext("2d");
            ctx.clearRect(0, 0, w, hgt);
            if (!gl || !lit || !xy || !layer.flagged) return;
            // Rings for the flagged cells in view, when they are few enough to be told apart.
            const spots = [];
            for (let i = 0; i < lit.length; i++) {
                if (!lit[i]) continue;
                const [sx, sy] = gl.toScreen(xy[2 * i], xy[2 * i + 1]);
                if (sx < -10 || sy < -10 || sx > cw + 10 || sy > ch + 10) continue;
                spots.push(sx, sy);
                if (spots.length > 2 * RINGS) return;
            }
            if (!spots.length) return;
            ctx.strokeStyle = "rgba(255, 120, 80, 0.95)";
            ctx.lineWidth = 1.5 * dpr;
            ctx.beginPath();
            for (let k = 0; k < spots.length; k += 2) {
                ctx.moveTo(spots[k] * dpr + 7 * dpr, spots[k + 1] * dpr);
                ctx.arc(spots[k] * dpr, spots[k + 1] * dpr, 7 * dpr, 0, 2 * Math.PI);
            }
            ctx.stroke();
        }

        // -- the scale bar and the zoom ----------------------------------------------------------------------
        let osd = null;
        /** Screen pixels per image pixel at the current view. */
        const pixelZoom = () => (pic && gl ? 1 / (gl.unitsPerPixel() * Math.abs(pic.frame.transform[0])) : 0);
        const showing = () => !!(pic && osd && layer.image && active().length);
        const outlinesWanted = () => !!(showing() && layer.outlines && pic.frame.mask);
        function drawScale() {
            if (!gl) return;
            zoomRead.textContent = (gl.view.zoom >= 10 ? Math.round(gl.view.zoom) : gl.view.zoom.toFixed(1)) + "×";
            outlineHint.hidden = !(outlinesWanted() && pixelZoom() < OUTLINE_MIN);
            const um = pic && pic.frame.um_per_px;
            if (!um) { scale.hidden = true; return; }
            const perCss = gl.unitsPerPixel() * Math.abs(pic.frame.transform[0]) * um;   // microns per CSS pixel
            if (!(perCss > 0)) { scale.hidden = true; return; }
            const length = niceLength(perCss * 110);
            scaleLine.style.width = Math.round(length / perCss) + "px";
            scaleText.textContent = length >= 1000 ? (length / 1000) + " mm" : length + " µm";
            scale.hidden = false;
        }

        // -- the image: OpenSeadragon, as the main viewer ----------------------------------------------------
        let frameItem = null;                 // a blank layer the size of the image: the world, and the view's frame
        const items = new Map();              // key -> { item, pending, key }
        let unloaded = new Set();             // layers still loading what is on screen
        function busy() { loading.classList.toggle("is-on", unloaded.size > 0); }

        /** A pyramid of TILE-pixel tiles over the image; `url(box, size)` names one tile's picture. `floor`: only the
         *  finest `floor + 1` levels of the image's own. `beyond`: that many levels past full resolution, each tile
         *  a smaller part of the image drawn at TILE pixels, so a layer drawn in screen pixels (the outlines) stays
         *  sharp and one pixel wide however far the view zooms in, instead of being magnified. */
        function source(url, floor, beyond) {
            const W = pic.frame.width, H = pic.frame.height;
            const extra = beyond || 0;
            const full = Math.ceil(Math.log2(Math.max(W, H, 2)));          // the level drawn at one image pixel a pixel
            const maxLevel = full + extra;
            const fits = Math.max(0, full - Math.ceil(Math.log2(Math.max(1, Math.max(W, H) / TILE))));
            return {
                width: W * Math.pow(2, extra), height: H * Math.pow(2, extra), tileSize: TILE, tileOverlap: 0, maxLevel,
                minLevel: Math.max(fits, floor === undefined ? 0 : full - floor),
                getTileUrl(level, x, y) {
                    const s = Math.pow(2, level - full);                      // screen pixels per image pixel at this level
                    const lw = Math.ceil(W * s), lh = Math.ceil(H * s);
                    const ow = Math.max(1, Math.min(TILE, lw - x * TILE)), oh = Math.max(1, Math.min(TILE, lh - y * TILE));
                    return url([x * TILE / s, y * TILE / s, ow / s, oh / s], [ow, oh]);
                },
            };
        }
        function addLayer(key, tileSource) {
            const held = { item: null, key };
            items.set(key, held);
            unloaded.add(key); busy();
            osd.addTiledImage({
                tileSource, compositeOperation: "lighter", opacity: 1,
                success: (e) => {
                    if (items.get(key) !== held || !osd) { if (osd) osd.world.removeItem(e.item); return; }
                    held.item = e.item;
                    e.item.addHandler("fully-loaded-change", (ev) => {
                        if (ev.fullyLoaded) unloaded.delete(key); else unloaded.add(key);
                        busy();
                    });
                    order();
                },
                error: () => { unloaded.delete(key); busy(); },
            });
        }
        function dropLayer(key) {
            const held = items.get(key);
            if (!held) return;
            items.delete(key);
            unloaded.delete(key); busy();
            if (held.item && osd) osd.world.removeItem(held.item);
        }
        /** Channels draw in the order chosen, the outlines on top of them. */
        function order() {
            if (!osd) return;
            const list = active().map((c) => items.get("ch:" + c.name + c.color)).concat([items.get("outlines")]).filter((x) => x && x.item);
            const count = osd.world.getItemCount();
            list.forEach((held, k) => osd.world.setItemIndex(held.item, Math.min(count - 1, k + 1)));
        }
        /** The layers the view wants now: a channel each while the image shows, the outlines once legible. */
        function syncLayers() {
            if (!osd || !pic || !frameItem) return;
            const want = new Map();
            if (showing()) {
                active().forEach((c) => want.set("ch:" + c.name + c.color, c));
                if (outlinesWanted() && pixelZoom() >= OUTLINE_MIN) want.set("outlines", null);
            }
            Array.from(items.keys()).forEach((k) => { if (!want.has(k)) dropLayer(k); });
            want.forEach((c, k) => {
                if (items.has(k)) return;
                if (k === "outlines") {
                    // The two finest levels only: a coarser one is never shown (OUTLINE_MIN), and its mask is a mesh.
                    addLayer(k, source((box, size) => pic.url(box, size, [], true, [], "outlines"), 1, BEYOND));
                } else {
                    addLayer(k, source((box, size) => pic.url(box, size, [c.name], false, [c.color])));
                }
            });
            order();
            drawScale();
        }
        /** The deepest zoom: MAX_PIXEL_RATIO screen pixels to an image pixel. Said outright, since OpenSeadragon would
         *  otherwise reckon it from its largest layer, and the outlines' reaches past full resolution. */
        function capZoom() {
            if (!osd || !pic) return;
            const width = osd.viewport.getContainerSize().x || 1;
            osd.viewport.maxZoomLevel = MAX_PIXEL_RATIO * pic.frame.width / width;
        }
        /** The cells under OpenSeadragon's view, this frame. */
        function follow() {
            if (!osd || !frameItem || !gl || !xy) return;
            const w = canvas.clientWidth, ht = canvas.clientHeight;
            if (!w || !ht) return;
            const centre = frameItem.viewerElementToImageCoordinates(new OSD.Point(w / 2, ht / 2));
            const p0 = frameItem.imageToViewerElementCoordinates(new OSD.Point(0, 0));
            const p1 = frameItem.imageToViewerElementCoordinates(new OSD.Point(1000, 0));
            const perImagePx = (p1.x - p0.x) / 1000;
            if (!(perImagePx > 0)) return;
            const [ax, bx, ay, by] = pic.frame.transform;
            const u = 1 / (perImagePx * Math.abs(ax));
            const span = gl.unitsPerPixel() * gl.view.zoom;
            gl.view = { cx: (centre.x - bx) / ax, cy: (centre.y - by) / ay, zoom: span / u };
            gl.draw();
            // The outlines come and go with the zoom; checked as cheaply as a comparison, every frame.
            const legible = outlinesWanted() && pixelZoom() >= OUTLINE_MIN;
            if (legible !== items.has("outlines")) syncLayers();
        }
        function openImage() {
            closeImage();
            if (!pic || !OSD) return;
            osdHost.hidden = false;
            node.classList.add("is-image");
            osd = OSD({
                element: osdHost,
                // As the main viewer (imageViewer.js): the canvas drawer, its springs, a cache of tiles.
                drawer: "canvas",
                showNavigationControl: false,
                loadTilesWithAjax: false,
                immediateRender: false,
                blendTime: 0,
                maxImageCacheCount: 400,
                imageLoaderLimit: 6,
                timeout: 60000,
                tileRetryMax: 2,
                tileRetryDelay: 1500,
                visibilityRatio: 0.2,
                minZoomImageRatio: 0.5,
                maxZoomPixelRatio: MAX_PIXEL_RATIO,
                homeFillsViewer: false,
                preserveImageSizeOnResize: true,
                gestureSettingsMouse: { clickToZoom: false, dblClickToZoom: false, flickEnabled: true },
                gestureSettingsTouch: { flickEnabled: true },
            });
            osd.addHandler("canvas-double-click", (e) => { e.preventDefaultAction = true; osd.viewport.goHome(); });
            ["animation", "update-viewport", "resize", "viewport-change"].forEach((name) => osd.addHandler(name, follow));
            osd.addHandler("resize", capZoom);
            osd.addHandler("animation-finish", () => {
                if (!osd || !pic || !frameItem) return;
                const c = osd.viewport.getCenter(true);
                prefs.set("view:" + pic.frame.project, { x: c.x, y: c.y, zoom: osd.viewport.getZoom(true) });
            });
            osd.addTiledImage({
                tileSource: source(() => BLANK), opacity: 1,
                success: (e) => {
                    if (!osd) return;
                    frameItem = e.item;
                    capZoom();
                    // Where this image was last looked at, in this tab: kept across a reload and a change of page.
                    const was = prefs.get("view:" + pic.frame.project, null);
                    if (was && Number.isFinite(was.zoom) && was.zoom > 0) {
                        osd.viewport.zoomTo(was.zoom, null, true);
                        osd.viewport.panTo(new OSD.Point(was.x, was.y), true);
                        osd.viewport.applyConstraints(true);
                    } else osd.viewport.goHome(true);
                    follow();
                    syncLayers();
                },
            });
        }
        function closeImage() {
            items.clear();
            unloaded = new Set(); busy();
            frameItem = null;
            if (osd) { try { osd.destroy(); } catch (err) { /* already gone */ } }
            osd = null;
            osdHost.textContent = "";
            osdHost.hidden = true;
            node.classList.remove("is-image");
        }

        // -- the cells-only camera: where the view is going, and the view easing there -----------------------
        let target = null;       // { cx, cy, zoom }
        let anchor = null;       // { data: [x, y], px, py }: the point a zoom keeps under the pointer
        let raf = 0, last = 0;
        const reduce = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
        const unitsAt = (zoom) => gl.unitsPerPixel() * gl.view.zoom / zoom;
        function centreFor(zoom, data, px, py) {
            const u = unitsAt(zoom);
            return [data[0] - (px - canvas.clientWidth / 2) * u, data[1] + (py - canvas.clientHeight / 2) * u * gl.ySign];
        }
        function aim() { if (!target) target = { cx: gl.view.cx, cy: gl.view.cy, zoom: gl.view.zoom }; return target; }
        function clampTarget() {
            const [x0, x1, y0, y1] = gl.extent;
            target.zoom = Math.min(MAX_ZOOM, Math.max(gl.minZoom(), target.zoom));
            target.cx = Math.min(x1, Math.max(x0, target.cx));
            target.cy = Math.min(y1, Math.max(y0, target.cy));
        }
        function run() {
            if (reduce()) { step(performance.now(), true); return; }
            if (!raf) { last = performance.now(); raf = requestAnimationFrame(step); }
        }
        function step(now, jump) {
            raf = 0;
            if (!gl || !target) return;
            const dt = Math.min(0.05, Math.max(0, (now - last) / 1000));
            last = now;
            const k = jump ? 1 : 1 - Math.exp(-dt / TAU);
            const v = gl.view;
            const zoom = Math.exp(Math.log(v.zoom) + (Math.log(target.zoom) - Math.log(v.zoom)) * k);
            let cx, cy;
            if (anchor) [cx, cy] = centreFor(zoom, anchor.data, anchor.px, anchor.py);
            else { cx = v.cx + (target.cx - v.cx) * k; cy = v.cy + (target.cy - v.cy) * k; }
            gl.view = { cx, cy, zoom };
            const u = gl.unitsPerPixel();
            const near = Math.abs(Math.log(target.zoom / zoom)) < 1e-3 && Math.hypot(target.cx - cx, target.cy - cy) / u < 0.3;
            if (near) { gl.view = { cx: target.cx, cy: target.cy, zoom: target.zoom }; target = null; anchor = null; }
            gl.draw();
            if (target) raf = requestAnimationFrame(step);
        }
        function zoomAround(at, factor) {
            if (!gl) return;
            const t = aim();
            const px = at ? at[0] : canvas.clientWidth / 2, py = at ? at[1] : canvas.clientHeight / 2;
            const data = gl.toData(px, py);
            t.zoom = Math.min(MAX_ZOOM, Math.max(gl.minZoom(), t.zoom * factor));
            [t.cx, t.cy] = centreFor(t.zoom, data, px, py);
            anchor = { data, px, py };
            run();
        }
        function panPixels(dx, dy) {
            if (osd) { osd.viewport.panBy(osd.viewport.deltaPointsFromPixels(new OSD.Point(-dx, -dy))); osd.viewport.applyConstraints(); return; }
            if (!gl) return;
            const t = aim();
            anchor = null;
            const u = unitsAt(t.zoom);
            t.cx -= dx * u;
            t.cy += dy * u * gl.ySign;
            clampTarget();
            run();
        }
        function zoomStep(factor) {
            if (osd) { osd.viewport.zoomBy(factor); osd.viewport.applyConstraints(); return; }
            zoomAround(null, factor);
        }
        function fitView(animate) {
            if (osd) { osd.viewport.goHome(!animate); return; }
            if (!gl) return;
            const [x0, x1, y0, y1] = gl.bounds;
            anchor = null;
            target = { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, zoom: 1 };
            if (animate) run(); else step(performance.now(), true);
        }

        // -- moving about the cells-only map: the wheel zooms about the pointer, a drag pans, a double-click fits.
        // Over an image the canvas lets every event through to OpenSeadragon (.is-image), which does all of it.
        if (gl) {
            canvas.addEventListener("wheel", (e) => {
                if (osd) return;
                e.preventDefault();
                const box = canvas.getBoundingClientRect();
                const delta = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
                zoomAround([e.clientX - box.left, e.clientY - box.top], Math.exp(-Math.max(-300, Math.min(300, delta)) * 0.0022));
            }, { passive: false });
            let drag = null;
            canvas.addEventListener("pointerdown", (e) => {
                if (osd || e.button !== 0) return;
                drag = { x: e.clientX, y: e.clientY, trail: [[performance.now(), e.clientX, e.clientY]] };
                canvas.setPointerCapture(e.pointerId);
                node.classList.add("is-dragging");
            });
            canvas.addEventListener("pointermove", (e) => {
                if (!drag) return;
                panPixels(e.clientX - drag.x, e.clientY - drag.y);
                drag.x = e.clientX; drag.y = e.clientY;
                const now = performance.now();
                drag.trail.push([now, e.clientX, e.clientY]);
                while (drag.trail.length > 2 && now - drag.trail[0][0] > 100) drag.trail.shift();
            });
            const end = (e) => {
                if (!drag) return;
                const trail = drag.trail;
                drag = null;
                node.classList.remove("is-dragging");
                if (!e || e.type !== "pointerup" || trail.length < 2) return;
                const [t0, x0, y0] = trail[0], [t1, x1, y1] = trail[trail.length - 1];
                const dt = (performance.now() - t0) / 1000;
                if (dt <= 0 || performance.now() - t1 > 60) return;
                const vx = (x1 - x0) / dt, vy = (y1 - y0) / dt;
                if (Math.hypot(vx, vy) < FLICK_MIN) return;
                panPixels(vx * FLICK_S, vy * FLICK_S);
            };
            canvas.addEventListener("pointerup", end);
            canvas.addEventListener("pointercancel", end);
            canvas.addEventListener("dblclick", () => { if (!osd) fitView(true); });
        }
        stage.addEventListener("pointerdown", () => closePop(false), true);
        stage.addEventListener("keydown", (e) => {
            if (e.target.closest && e.target.closest(".sm-qv-tools")) return;
            const by = 80;
            const keys = { ArrowLeft: () => panPixels(by, 0), ArrowRight: () => panPixels(-by, 0), ArrowUp: () => panPixels(0, by),
                ArrowDown: () => panPixels(0, -by), "+": () => zoomStep(1.6), "=": () => zoomStep(1.6),
                "-": () => zoomStep(1 / 1.6), "_": () => zoomStep(1 / 1.6), 0: () => fitView(true) };
            const fn = keys[e.key];
            if (fn && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); e.stopPropagation(); fn(); }
        }, true);
        const watch = typeof ResizeObserver === "function" ? new ResizeObserver(() => { if (gl) { gl.redraw(); if (osd) follow(); } }) : null;
        if (watch) watch.observe(stage);
        paintBar();

        return {
            node,
            stage,
            /** One image: its positions (Float32Array, x,y interleaved) and the finding's flags (Uint8Array). */
            show(points, flagged) {
                if (!gl) return;
                xy = points;
                target = null; anchor = null;
                gl.setPoints(points, extentOf(points), true);
                this.flags(flagged);
                if (osd) follow();
            },
            /** The finding's flags changed (another cycle, another finding): one byte a cell, nothing else re-sent. */
            flags(flagged) {
                if (!gl || !xy) return;
                lit = flagged && flagged.length === (xy.length >> 1) ? flagged : new Uint8Array(xy.length >> 1);
                gl.setFlags(layer.flagged ? lit : new Uint8Array(lit.length), true);
                recolor();
                drawRings();
            },
            /** The image under the cells (`{frame, url(box, size, channels, outlines, colors, only)}`), or null for
             *  none, with why. */
            image(next, why) {
                pic = next && next.frame && !next.frame.none ? next : null;
                if (pic && !OSD) { pic = null; why = "The image cannot be drawn in this window; the cells are shown on their own."; }
                say(pic ? (pic.frame.warn || "") : (why || ""));
                if (pic) openImage(); else closeImage();
                paintBar();
                recolor();
                drawScale();
            },
            fit() { fitView(false); },
            destroy() {
                cancelAnimationFrame(raf);
                closePop(false);
                closeImage();
                if (watch) watch.disconnect();
                if (gl) gl.destroy();
                gl = null;
                pic = null;
            },
        };
    }

    return { create, supported };
})();
