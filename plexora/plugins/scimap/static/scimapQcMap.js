// SCIMAP notebook: the QC review's tissue map, one image's cells drawn on the GPU (ScimapScatterGL) over the image
// itself when one is linked.
//
// The positions come once per image (review/points.bin, float32 x,y) and the finding's flags once per finding and
// image (review/flags.bin, a byte a cell), so changing the finding or the cycle re-uploads one byte per cell and
// nothing else. Flagged cells are drawn on top in the review's orange; when few of those in view are flagged each
// also gets a ring, since a handful of dots among thousands is found by eye only that way.
//
// The image lies under the cells (review/frame says where its pixels sit; review/tile.jpg draws a rectangle of
// it): a small picture of all of it at once, then, a moment after the view stops moving, a sharp one of what is
// on screen. The cells never wait for the pixels.
//
// Moving about feels as the main viewer does (OpenSeadragon's springs): a drag, the wheel and the buttons set
// where the view is going and the view eases there, so a pan glides to a stop; a quick drag carries on a little
// once let go. Keys: arrows pan, + and - zoom, 0 fits.
//
// Above the stage, a bar: the channels drawn, each a chip with its colour and a remove button, "+ Channel" with a
// search over the image's channels, and the layers (image, cell outlines when there is a mask, flagged cells,
// other cells) as toggles whose swatches are the map's legend. Below: the caller's caption and how to move.
//
// ScimapQcMap.create({ label, onOpen, prefs: {get, set}, caption }) ->
//   { node, show(xy, flags), flags(flags), image({ frame, url } | null, why), fit(), destroy() }
// ScimapQcMap.supported() -> whether this browser draws WebGL2 (else the review keeps the PNG map).
window.ScimapQcMap = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const FLAG = [232, 93, 63, 255];
    const REST = [176, 182, 192, 200];
    const RINGS = 400;
    const SETTLE_MS = 260;
    const MAX_ZOOM = 400;
    // OpenSeadragon's spring (1.2 s at stiffness 6.5) closes the gap with a time constant of about 0.18 s.
    const TAU = 0.16;
    // A drag let go faster than this (px/s) carries on for this long at the speed it had (OpenSeadragon's flick).
    const FLICK_MIN = 120, FLICK_S = 0.25;
    // Cell outlines are drawn once a cell is big enough on screen to read them: at least this many screen pixels per
    // image pixel. Further out they are a mesh that hides the tissue.
    const OUTLINE_MIN = 0.45;
    const PALETTE = ["#3d7bff", "#ffd23f", "#39e07a", "#ff4fd8", "#ff7a45", "#3fe0ff"];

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

        // -- the stage ---------------------------------------------------------------------------------------
        const canvas = h("canvas.sm-qv-gl", { "aria-label": o.label || "Tissue map", role: "img" });
        const rings = h("canvas.sm-qv-rings", { "aria-hidden": "true" });
        const under = h("div.sm-qv-under", { "aria-hidden": "true", hidden: true });
        const overview = h("img.sm-qv-pic", { alt: "", decoding: "async", hidden: true });
        const detail = h("img.sm-qv-pic.is-detail", { alt: "", decoding: "async", hidden: true });
        under.append(overview, detail);
        const tool = (glyph, tip, fn) => h("button.sm-qv-btn", { type: "button", "aria-label": tip, "data-tooltip": tip, "data-tooltip-pos": "left",
            onclick: (e) => { e.stopPropagation(); fn(); } }, icon(glyph, "sm"));
        const tools = h("div.sm-qv-tools", null,
            h("div.sm-qv-tool-group", null,
                tool("plus", "Zoom in", () => zoomAround(null, 1.6)),
                tool("minus", "Zoom out", () => zoomAround(null, 1 / 1.6)),
                tool("fit", "Fit the image", () => fitView(true))),
            o.onOpen ? h("div.sm-qv-tool-group", null, tool("external", "View in tissue", () => o.onOpen())) : null);
        const scaleLine = h("span.sm-qv-scale-line");
        const scaleText = h("span.sm-qv-scale-text");
        const scale = h("div.sm-qv-scale", { hidden: true, "aria-hidden": "true" }, scaleLine, scaleText);
        const zoomRead = h("span.sm-qv-zoom", { "aria-hidden": "true" });
        const outlineHint = h("span.sm-qv-pill", { hidden: true }, "Zoom in to see the cell outlines");
        const loading = h("div.sm-qv-loading", { "aria-hidden": "true" });
        const note = h("div.sm-qv-note", { role: "status", "aria-live": "polite", hidden: true });
        const stage = h("div.sm-qv-stage", { tabindex: "0", "aria-label": (o.label || "Tissue map") + ". Arrow keys move, plus and minus zoom, 0 fits." },
            under, canvas, rings, loading, tools, note, h("div.sm-qv-hud", null, scale, h("span.sm-spacer"), outlineHint, zoomRead));

        // -- the bar and the foot ----------------------------------------------------------------------------
        const chans = h("div.sm-qv-chans", { role: "group", "aria-label": "Channels" });
        const toggles = h("div.sm-qv-toggles", { role: "group", "aria-label": "Layers" });
        const bar = h("div.sm-qv-bar", null, chans, toggles);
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
            gl.onView = () => { drawRings(); placePictures(); drawScale(); settle(); };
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
            loadPictures(true);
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
        const othersOn = () => (layer.others === null ? !(pic && layer.image && active().length) : layer.others);
        function toggle(key, text, on, swatch, disabled, tip) {
            return h("button.sm-qv-toggle" + (swatch ? ".has-swatch" : ""), {
                type: "button", "aria-pressed": on ? "true" : "false", disabled: disabled ? true : null, title: tip || null,
                onclick: () => {
                    layer[key] = !on;
                    prefs.set("layer:" + key, layer[key]);
                    changed(key);
                },
            }, swatch ? h("span.sm-qv-swatch.is-" + swatch, { "aria-hidden": "true" }) : null, h("span", null, text));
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
                chans.append(h("span.sm-qv-label", null, "Cells"));
            }
            toggles.append(toggle("flagged", "Flagged", layer.flagged, "flag"), toggle("others", "Other cells", othersOn(), "rest"));
        }
        function changed(key) {
            if (key === "image" || key === "outlines") {
                if (key === "image" && layer.others === null) recolor();
                loadPictures(true);
                drawScale();
            }
            if (key === "flagged") { if (gl && xy) gl.setFlags(layer.flagged ? lit : new Uint8Array(lit.length), true); recolor(); drawRings(); }
            if (key === "others") recolor();
            paintBar();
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
        /** Screen pixels per image pixel at the current view. */
        const pixelZoom = () => (pic ? 1 / (gl.unitsPerPixel() * Math.abs(pic.frame.transform[0])) : 0);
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

        // -- the image under them ----------------------------------------------------------------------------
        // Pixel = a * value + b on each axis (review/frame), so a rectangle of pixels has a place on the map.
        const toData = (px, py) => { const [ax, bx, ay, by] = pic.frame.transform; return [(px - bx) / ax, (py - by) / ay]; };
        const toPixel = (x, y) => { const [ax, bx, ay, by] = pic.frame.transform; return [ax * x + bx, ay * y + by]; };
        function place(img) {
            const box = img.box;
            if (!box || !gl || !img.naturalWidth) return;
            const [dx0, dy0] = toData(box[0], box[1]);
            const [dx1, dy1] = toData(box[0] + box[2], box[1] + box[3]);
            const [sx0, sy0] = gl.toScreen(dx0, dy0);
            const [sx1, sy1] = gl.toScreen(dx1, dy1);
            // A transform, not a size: the picture moves on the compositor and never lays the page out again.
            const w = img.naturalWidth, ht = img.naturalHeight;
            if (img.style.width !== w + "px") { img.style.width = w + "px"; img.style.height = ht + "px"; }
            img.style.transform = "translate(" + Math.min(sx0, sx1) + "px," + Math.min(sy0, sy1) + "px) scale("
                + (Math.abs(sx1 - sx0) / w) + "," + (Math.abs(sy1 - sy0) / ht) + ")";
        }
        function placePictures() { if (pic) { place(overview); place(detail); } }
        let settleTimer = 0, ask = 0, pending = 0;
        function busy(delta) { pending = Math.max(0, pending + delta); loading.classList.toggle("is-on", pending > 0); }
        function settle() {
            clearTimeout(settleTimer);
            if (!pic || !layer.image) return;
            settleTimer = setTimeout(() => loadDetail(), SETTLE_MS);
        }
        const showing = () => !!(pic && layer.image && active().length);
        function urlFor(box, size, outlines) {
            const list = active();
            return pic.url(box, size, list.map((c) => c.name), !!outlines, list.map((c) => c.color));
        }
        function loadPictures(fresh) {
            under.hidden = !showing();
            if (!showing()) return;
            if (fresh) { detail.hidden = true; detail.box = null; detail.dataset.url = ""; }
            const W = pic.frame.width, H = pic.frame.height;
            const scaleTo = 1024 / Math.max(W, H);
            const box = [0, 0, W, H];
            // The picture of the whole image never has outlines: at that size they would only hide the tissue.
            const url = urlFor(box, [Math.max(16, Math.round(W * scaleTo)), Math.max(16, Math.round(H * scaleTo))], false);
            if (overview.dataset.url !== url) {
                overview.dataset.url = url;
                const next = new Image();
                next.decoding = "async";
                busy(1);
                next.onload = () => {
                    busy(-1);
                    if (overview.dataset.url !== url) return;
                    overview.src = url; overview.box = box; overview.hidden = false;
                    (overview.decode ? overview.decode() : Promise.resolve()).catch(() => {}).then(() => place(overview));
                };
                // A picture that cannot be drawn: the cells stay, and the map says why the image is not under them.
                next.onerror = () => { busy(-1); if (overview.dataset.url !== url) return; say("The image could not be drawn; the cells are shown on their own."); };
                next.src = url;
            }
            loadDetail();
        }
        /** A sharp picture of what is on screen, when the view is closer than the overview can show. */
        function loadDetail() {
            if (!showing() || !gl) return;
            const w = canvas.clientWidth, hgt = canvas.clientHeight;
            const dpr = Math.min(2, window.devicePixelRatio || 1);
            const a = toPixel(...gl.toData(0, 0)), b = toPixel(...gl.toData(w, hgt));
            const W = pic.frame.width, H = pic.frame.height;
            const x0 = Math.max(0, Math.floor(Math.min(a[0], b[0]))), x1 = Math.min(W, Math.ceil(Math.max(a[0], b[0])));
            const y0 = Math.max(0, Math.floor(Math.min(a[1], b[1]))), y1 = Math.min(H, Math.ceil(Math.max(a[1], b[1])));
            if (x1 - x0 < 2 || y1 - y0 < 2) return;
            const shownW = w * (x1 - x0) / Math.abs(b[0] - a[0]), shownH = hgt * (y1 - y0) / Math.abs(b[1] - a[1]);
            // The overview holds 1024 pixels across the whole image: enough while the view shows less detail.
            const overviewScale = 1024 / Math.max(W, H);
            const outlines = outlinesWanted() && shownW / (x1 - x0) >= OUTLINE_MIN;
            if (shownW * dpr <= (x1 - x0) * overviewScale * 1.15 && !outlines) { detail.hidden = true; detail.dataset.url = ""; return; }
            const ow = Math.round(Math.min(2048, Math.min(shownW * dpr, (x1 - x0) * 2)));
            const oh = Math.round(Math.min(2048, Math.min(shownH * dpr, (y1 - y0) * 2)));
            const box = [x0, y0, x1 - x0, y1 - y0];
            const url = urlFor(box, [Math.max(16, ow), Math.max(16, oh)], outlines);
            if (detail.dataset.url === url) return;
            const mine = ++ask;
            const next = new Image();
            next.decoding = "async";
            busy(1);
            const done = () => busy(-1);
            next.onerror = done;
            next.onload = () => {
                done();
                if (mine !== ask || !pic) return;
                detail.src = url;
                detail.dataset.url = url;
                detail.box = box;
                (detail.decode ? detail.decode() : Promise.resolve()).catch(() => {}).then(() => {
                    if (mine !== ask) return;
                    detail.hidden = false;
                    place(detail);
                });
            };
            next.src = url;
        }

        // -- the camera: where the view is going, and the view easing there ----------------------------------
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
            const t = aim();
            anchor = null;
            const u = unitsAt(t.zoom);
            t.cx -= dx * u;
            t.cy += dy * u * gl.ySign;
            clampTarget();
            run();
        }
        function fitView(animate) {
            if (!gl) return;
            const [x0, x1, y0, y1] = gl.bounds;
            anchor = null;
            target = { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, zoom: 1 };
            if (animate) run(); else step(performance.now(), true);
        }

        // -- moving about: the wheel zooms about the pointer, a drag pans, a double-click fits, keys too
        if (gl) {
            canvas.addEventListener("wheel", (e) => {
                e.preventDefault();
                const box = canvas.getBoundingClientRect();
                const delta = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
                zoomAround([e.clientX - box.left, e.clientY - box.top], Math.exp(-Math.max(-300, Math.min(300, delta)) * 0.0022));
            }, { passive: false });
            let drag = null;
            canvas.addEventListener("pointerdown", (e) => {
                if (e.button !== 0) return;
                closePop(false);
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
            canvas.addEventListener("dblclick", () => fitView(true));
            stage.addEventListener("keydown", (e) => {
                if (e.target !== stage) return;
                const step = 80;
                const keys = { ArrowLeft: () => panPixels(step, 0), ArrowRight: () => panPixels(-step, 0), ArrowUp: () => panPixels(0, step),
                    ArrowDown: () => panPixels(0, -step), "+": () => zoomAround(null, 1.6), "=": () => zoomAround(null, 1.6),
                    "-": () => zoomAround(null, 1 / 1.6), "_": () => zoomAround(null, 1 / 1.6), 0: () => fitView(true) };
                const fn = keys[e.key];
                if (fn) { e.preventDefault(); fn(); }
            });
        }
        const watch = typeof ResizeObserver === "function" ? new ResizeObserver(() => { if (gl) gl.redraw(); }) : null;
        if (watch) watch.observe(stage);
        paintBar();

        return {
            node,
            /** One image: its positions (Float32Array, x,y interleaved) and the finding's flags (Uint8Array). */
            show(points, flagged) {
                if (!gl) return;
                xy = points;
                target = null; anchor = null;
                gl.setPoints(points, extentOf(points), true);
                this.flags(flagged);
            },
            /** The finding's flags changed (another cycle, another finding): one byte a cell, nothing else re-sent. */
            flags(flagged) {
                if (!gl || !xy) return;
                lit = flagged && flagged.length === (xy.length >> 1) ? flagged : new Uint8Array(xy.length >> 1);
                gl.setFlags(layer.flagged ? lit : new Uint8Array(lit.length), true);
                recolor();
                drawRings();
            },
            /** The image under the cells (`{frame, url(box, size, channels, outlines, colors)}`), or null for none,
             *  with why. */
            image(next, why) {
                pic = next && next.frame && !next.frame.none ? next : null;
                overview.hidden = true; overview.dataset.url = ""; overview.box = null;
                detail.hidden = true; detail.dataset.url = ""; detail.box = null;
                say(pic ? (pic.frame.warn || "") : (why || ""));
                paintBar();
                recolor();
                loadPictures(true);
                drawScale();
            },
            fit() { fitView(false); },
            destroy() {
                clearTimeout(settleTimer);
                cancelAnimationFrame(raf);
                closePop(false);
                if (watch) watch.disconnect();
                if (gl) gl.destroy();
                gl = null;
                pic = null;
            },
        };
    }

    return { create, supported };
})();
