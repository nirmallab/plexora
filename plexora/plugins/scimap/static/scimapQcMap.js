// SCIMAP notebook: the QC review's tissue map, one image's cells drawn on the GPU (ScimapScatterGL) so it zooms
// and pans with no wait: scroll to zoom about the pointer, drag to pan, double-click to fit.
//
// The positions come once per image (review/points.bin, float32 x,y) and the finding's flags once per finding and
// image (review/flags.bin, a byte a cell), so changing the finding or the cycle re-uploads one byte per cell and
// nothing else. Flagged cells are drawn on top in the review's orange; when few are flagged each also gets a ring,
// since a handful of dots among thousands is found by eye only that way.
//
// When the cells have an image linked, the image lies under them (review/frame says where its pixels sit; review/
// tile.jpg draws a rectangle of it): a small picture of all of it at once, then, a moment after the view stops
// moving, a sharp one of what is on screen. The cells never wait for the pixels. Layers turn on and off: the
// image, its cell outlines (when there is a mask), the flagged cells, every other cell; and a second channel.
//
// ScimapQcMap.create({ label, onOpen, prefs: {get, set} }) ->
//   { node, show(xy, flags), flags(flags), image({ frame, url } | null), fit(), destroy() }
// ScimapQcMap.supported() -> whether this browser draws WebGL2 (else the review keeps the PNG map).
window.ScimapQcMap = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const FLAG = [232, 93, 63, 255];
    const REST = [176, 182, 192, 200];
    const RINGS = 400;
    const SETTLE_MS = 260;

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

    function create(options) {
        const o = options || {};
        const prefs = o.prefs || { get: (k, d) => d, set: () => {} };
        const canvas = h("canvas.sm-qr-viewer-gl", { "aria-label": o.label || "Tissue map", role: "img" });
        const rings = h("canvas.sm-qr-viewer-rings", { "aria-hidden": "true" });
        const under = h("div.sm-qr-viewer-under", { "aria-hidden": "true" });
        const overview = h("img.sm-qr-viewer-pic", { alt: "", decoding: "async", hidden: true });
        const detail = h("img.sm-qr-viewer-pic.is-detail", { alt: "", decoding: "async", hidden: true });
        under.append(overview, detail);
        const tool = (glyph, tip, fn) => h("button.sm-qr-viewer-btn", { type: "button", "aria-label": tip, "data-tooltip": tip,
            onclick: (e) => { e.stopPropagation(); fn(); } }, icon(glyph, "xs"));
        const tools = h("div.sm-qr-viewer-tools", null,
            tool("plus", "Zoom in", () => gl && gl.zoomBy(1.6)),
            tool("minus", "Zoom out", () => gl && gl.zoomBy(1 / 1.6)),
            tool("fit", "Fit the image", () => gl && gl.fit(true)),
            o.onOpen ? tool("external", "View in tissue", () => o.onOpen()) : null);
        const layersBox = h("div.sm-qr-viewer-layers");
        const said = h("span.sm-qr-viewer-said", { "aria-live": "polite" });
        const hint = h("span.sm-qr-viewer-hint", null, "Scroll to zoom · drag to move · double-click to fit");
        const node = h("div.sm-qr-viewer", null, under, canvas, rings, tools, layersBox, h("div.sm-qr-viewer-foot", null, said, hint));
        let gl = null;
        let lit = null;
        let xy = null;
        let pic = null;          // { frame, url }: the image under the cells, when there is one
        const layer = {
            image: prefs.get("layer:image", true), outlines: prefs.get("layer:outlines", false),
            flagged: prefs.get("layer:flagged", true), others: prefs.get("layer:others", null), channel: prefs.get("layer:channel", ""),
        };
        try { gl = window.ScimapScatterGL.create(canvas); } catch (err) { gl = null; }
        if (gl) {
            gl.setStyle({ sel: FLAG, rest: 1, base: 2.4, selOwn: false });
            gl.onView = () => { drawRings(); placePictures(); settle(); };
        }

        // -- layers ------------------------------------------------------------------------------------------
        const othersOn = () => (layer.others === null ? !(pic && layer.image) : layer.others);
        function paintLayers() {
            layersBox.textContent = "";
            const check = (key, text, on, disabled) => {
                const box = h("input", { type: "checkbox", checked: on ? true : null, disabled: disabled ? true : null,
                    onchange: () => { layer[key] = box.checked; prefs.set("layer:" + key, box.checked); changed(key); } });
                return h("label.sm-qr-viewer-layer" + (disabled ? ".is-off" : ""), null, box, h("span", null, text));
            };
            const rows = [];
            if (pic) {
                rows.push(check("image", "Image", layer.image));
                if (pic.frame.mask) rows.push(check("outlines", "Cell outlines", layer.outlines, !layer.image));
            }
            rows.push(check("flagged", "Flagged cells", layer.flagged), check("others", "Other cells", othersOn()));
            if (pic && layer.image) {
                const nuclear = pic.frame.nuclear;
                const select = h("select.sm-qr-viewer-select", { "aria-label": "Second channel",
                    onchange: () => { layer.channel = select.value; prefs.set("layer:channel", select.value); changed("channel"); } },
                h("option", { value: "" }, (nuclear || "Nuclear") + " only"),
                (pic.frame.channels || []).filter((c) => c !== nuclear).map((c) => h("option", { value: c }, "+ " + c)));
                select.value = (pic.frame.channels || []).includes(layer.channel) ? layer.channel : "";
                rows.push(select);
            }
            layersBox.append(...rows);
        }
        function changed(key) {
            if (key === "image" || key === "outlines" || key === "channel") {
                if (key === "image" && layer.others === null) recolor();
                loadPictures(true);
            }
            if (key === "flagged") { if (gl && xy) gl.setFlags(layer.flagged ? lit : new Uint8Array(lit.length), true); recolor(); drawRings(); }
            if (key === "others") recolor();
            paintLayers();
        }

        // -- the cells ---------------------------------------------------------------------------------------
        function recolor() {
            if (!gl || !xy) return;
            const n = xy.length >> 1;
            const rgba = new Uint8Array(4 * n);
            const rest = othersOn();
            for (let i = 0; i < n; i++) {
                const flagged = layer.flagged && lit && lit[i];
                if (flagged || rest) rgba.set(REST, 4 * i);
                // A flagged cell stays drawn when the others are hidden (its colour is the flag's; alpha keeps it).
            }
            gl.setColors(rgba);
        }

        function drawRings() {
            const dpr = window.devicePixelRatio || 1;
            const w = Math.max(1, Math.round(rings.clientWidth * dpr)), hgt = Math.max(1, Math.round(rings.clientHeight * dpr));
            if (rings.width !== w || rings.height !== hgt) { rings.width = w; rings.height = hgt; }
            const ctx = rings.getContext("2d");
            ctx.clearRect(0, 0, w, hgt);
            if (!gl || !lit || !xy || !layer.flagged) return;
            let count = 0;
            for (let i = 0; i < lit.length && count <= RINGS; i++) if (lit[i]) count++;
            if (!count || count > RINGS) return;
            ctx.strokeStyle = "rgba(255, 120, 80, 0.95)";
            ctx.lineWidth = 1.5 * dpr;
            ctx.beginPath();
            for (let i = 0; i < lit.length; i++) {
                if (!lit[i]) continue;
                const [sx, sy] = gl.toScreen(xy[2 * i], xy[2 * i + 1]);
                if (sx < -10 || sy < -10 || sx > rings.clientWidth + 10 || sy > rings.clientHeight + 10) continue;
                ctx.moveTo(sx * dpr + 7 * dpr, sy * dpr);
                ctx.arc(sx * dpr, sy * dpr, 7 * dpr, 0, 2 * Math.PI);
            }
            ctx.stroke();
        }

        // -- the image under them ----------------------------------------------------------------------------
        // Pixel = a * value + b on each axis (review/frame), so a rectangle of pixels has a place on the map.
        const toData = (px, py) => { const [ax, bx, ay, by] = pic.frame.transform; return [(px - bx) / ax, (py - by) / ay]; };
        const toPixel = (x, y) => { const [ax, bx, ay, by] = pic.frame.transform; return [ax * x + bx, ay * y + by]; };
        function place(img) {
            const box = img.box;
            if (!box || !gl) return;
            const [dx0, dy0] = toData(box[0], box[1]);
            const [dx1, dy1] = toData(box[0] + box[2], box[1] + box[3]);
            const [sx0, sy0] = gl.toScreen(dx0, dy0);
            const [sx1, sy1] = gl.toScreen(dx1, dy1);
            img.style.left = Math.min(sx0, sx1) + "px";
            img.style.top = Math.min(sy0, sy1) + "px";
            img.style.width = Math.abs(sx1 - sx0) + "px";
            img.style.height = Math.abs(sy1 - sy0) + "px";
        }
        function placePictures() { if (pic) { place(overview); place(detail); } }
        let settleTimer = 0, ask = 0;
        function settle() {
            clearTimeout(settleTimer);
            if (!pic || !layer.image) return;
            settleTimer = setTimeout(() => loadDetail(), SETTLE_MS);
        }
        function channels() {
            const list = [pic.frame.nuclear || (pic.frame.channels || [])[0]].filter(Boolean);
            if (layer.channel && layer.channel !== list[0]) list.push(layer.channel);
            return list;
        }
        function loadPictures(fresh) {
            const show = !!(pic && layer.image);
            under.hidden = !show;
            if (!show) return;
            if (fresh) { detail.hidden = true; detail.box = null; }
            const W = pic.frame.width, H = pic.frame.height;
            const side = 1024;
            const scale = side / Math.max(W, H);
            const box = [0, 0, W, H];
            const url = pic.url(box, [Math.max(16, Math.round(W * scale)), Math.max(16, Math.round(H * scale))],
                channels(), layer.outlines && pic.frame.mask);
            if (overview.dataset.url !== url) {
                overview.dataset.url = url;
                const next = new Image();
                next.decoding = "async";
                next.onload = () => { if (overview.dataset.url !== url) return; overview.src = url; overview.box = box; overview.hidden = false; place(overview); };
                // A picture that cannot be drawn: the cells stay, and the map says why the image is not under them.
                next.onerror = () => { if (overview.dataset.url !== url) return; said.textContent = "The image could not be drawn; the cells are shown on their own."; };
                next.src = url;
            }
            loadDetail();
        }
        /** A sharp picture of what is on screen, when the view is closer than the overview can show. */
        function loadDetail() {
            if (!pic || !layer.image || !gl) return;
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
            if (shownW * dpr <= (x1 - x0) * overviewScale * 1.15) { detail.hidden = true; return; }
            const ow = Math.round(Math.min(2048, Math.min(shownW * dpr, (x1 - x0) * 2)));
            const oh = Math.round(Math.min(2048, Math.min(shownH * dpr, (y1 - y0) * 2)));
            const box = [x0, y0, x1 - x0, y1 - y0];
            const url = pic.url(box, [Math.max(16, ow), Math.max(16, oh)], channels(), layer.outlines && pic.frame.mask);
            if (detail.dataset.url === url) return;
            const mine = ++ask;
            const next = new Image();
            next.decoding = "async";
            next.onload = () => {
                if (mine !== ask || !pic) return;
                detail.src = url;
                detail.dataset.url = url;
                detail.box = box;
                detail.hidden = false;
                place(detail);
            };
            next.src = url;
        }

        // -- moving about: the wheel zooms about the pointer, a drag pans, a double-click fits
        if (gl) {
            canvas.addEventListener("wheel", (e) => {
                e.preventDefault();
                const box = canvas.getBoundingClientRect();
                const step = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
                gl.zoomAt(e.clientX - box.left, e.clientY - box.top, Math.exp(-step * 0.0018));
            }, { passive: false });
            let drag = null;
            canvas.addEventListener("pointerdown", (e) => {
                if (e.button !== 0) return;
                drag = { x: e.clientX, y: e.clientY };
                canvas.setPointerCapture(e.pointerId);
                node.classList.add("is-dragging");
            });
            canvas.addEventListener("pointermove", (e) => {
                if (!drag) return;
                gl.panBy(e.clientX - drag.x, e.clientY - drag.y);
                drag = { x: e.clientX, y: e.clientY };
            });
            const end = () => { drag = null; node.classList.remove("is-dragging"); };
            canvas.addEventListener("pointerup", end);
            canvas.addEventListener("pointercancel", end);
            canvas.addEventListener("dblclick", () => gl.fit(true));
        }
        const watch = typeof ResizeObserver === "function" ? new ResizeObserver(() => { if (gl) gl.redraw(); }) : null;
        if (watch) watch.observe(node);
        paintLayers();

        return {
            node,
            /** One image: its positions (Float32Array, x,y interleaved) and the finding's flags (Uint8Array). */
            show(points, flagged) {
                if (!gl) return;
                xy = points;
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
            /** The image under the cells (`{frame, url(box, size, channels, outlines)}`), or null for none, with why. */
            image(next, why) {
                pic = next && next.frame && !next.frame.none ? next : null;
                overview.hidden = true; overview.dataset.url = ""; overview.box = null;
                detail.hidden = true; detail.dataset.url = ""; detail.box = null;
                said.textContent = pic ? (pic.frame.warn || "") : (why || "");
                paintLayers();
                recolor();
                loadPictures(true);
            },
            fit() { if (gl) gl.fit(false); },
            destroy() {
                clearTimeout(settleTimer);
                if (watch) watch.disconnect();
                if (gl) gl.destroy();
                gl = null;
                pic = null;
            },
        };
    }

    return { create, supported };
})();
