// SCIMAP notebook: the tissue map that floats over the Subset sheet (scimapSubsetSheet.js).
//
// Every cell of one image in light grey, the selected subset's cells in the accent colour, drawn
// on the GPU (ScimapScatterGL) so nothing is sampled. It sits at the bottom right of the tree's
// stage and never takes a column of its own: drag its head to move it, drag its corner to size
// it, fold it to a pill, or open it over the stage; where it was is remembered per browser.
// Wheel zooms, a drag pans, the lasso (L) draws a shape that the sheet turns into a filter.
//
// ScimapSubsetMap.create(stage, options) -> { setMask(bytes|null, total), draw(onShape), image(),
//                                             insets(), relayout(), destroy() }
//   options: { notebookId, images: [names], onShape(polygon, image, at), onLayout() }
window.ScimapSubsetMap = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const KEY = "scimap.subsetMap.v1";
    const REST = [196, 203, 214, 255];       // every cell: light grey
    const ACCENT = [2, 132, 199, 255];       // the subset: the notebook's accent (--accent-channel)
    const ON_IMAGE = [255, 178, 36, 255];    // the subset over an image: blue is lost on a blue nuclear stain
    const REST_ON_IMAGE = 0.3;               // the cells left out over an image: faint, so the subset is what one sees
    const DOT_FILL = 0.7;                    // a dot's size as a share of the space between cells, at any size of the map
    const MARGIN = 16, MIN_W = 240, MIN_H = 200;

    function stored() {
        try { return JSON.parse(localStorage.getItem(KEY) || "null") || {}; } catch (err) { return {}; }
    }
    function remember(place) {
        try { localStorage.setItem(KEY, JSON.stringify(place)); } catch (err) { /* private window: not kept */ }
    }

    function create(stage, options) {
        const o = options || {};
        const images = (o.images || []).map(String);
        const place = Object.assign({ w: 420, h: 340, dx: MARGIN, dy: MARGIN, folded: false, wide: false, mode: "map",
                                      cells: "outlines", opacity: 0.85 }, stored());
        let image = place.image && images.includes(place.image) ? place.image : images[0] || null;
        let refit = false;   // the panel changed between small and large: the whole image shows again at its new size
        let gl = null, mask = null, total = 0, n = 0, loading = null, drawing = null, shape = null;
        const cache = new Map();

        const canvas = h("canvas.sb-map-gl");
        const ink = h("canvas.sb-map-ink");
        const status = h("span.sb-map-status");
        const imageBtn = images.length > 1 ? h("button.sb-map-image", { type: "button", "data-tooltip": (image || "") + " · Show another image",
            onclick: (e) => pickImage(e.currentTarget) }, h("span", null, image || ""), icon("chevD", "xs")) : null;
        const lassoBtn = h("button.sb-map-btn", { type: "button", "aria-label": "Draw a shape (L)", "data-tooltip": "Draw a shape (L)",
            "aria-pressed": "false", onclick: () => (drawing ? stopDrawing() : startDrawing(null)) }, icon("lasso", "xs"));
        const wideBtn = h("button.sb-map-btn", { type: "button", onclick: () => { place.wide = !place.wide; refit = true; layout(true); } });
        // Tissue map or Image overlay, the choice every map offers (ScimapTissue.imageChoice; short words: the panel
        // is small). `place.mode` is the person's choice, kept; an image with no picture shows the map, and
        // "Link an image…" sits in the foot.
        const modeSeg = window.ScimapTissue.imageChoice({ short: true, className: "sb-map-mode", value: place.mode,
            onChange: (v) => { place.mode = v; remember(Object.assign({}, place, { image })); syncImage(); } });
        const head = h("div.sb-map-head", null,
            modeSeg.node, imageBtn, h("span.sb-grow"),
            lassoBtn,
            h("button.sb-map-btn", { type: "button", "aria-label": "Fit", "data-tooltip": "Fit (F)", onclick: () => gl && cam().fit(true) }, icon("fit", "xs")),
            // The share every map has: this map in the image viewer, the subset as the cells chosen.
            h("button.sb-map-btn", { type: "button", "aria-label": "Open in the image viewer", "data-tooltip": "Open in the image viewer, as shown here",
                onclick: () => share() }, icon("external", "xs")),
            wideBtn,
            h("button.sb-map-btn", { type: "button", "aria-label": "Fold", "data-tooltip": "Fold", onclick: () => fold(true) }, icon("minus", "xs")));
        const grip = h("span.sb-map-grip", { "aria-hidden": "true" });
        // The image under the cells (scimapTissue.js) in Image overlay: OpenSeadragon draws it and drives the camera.
        const osdHost = h("div.sb-map-osd", { "aria-hidden": "true" });
        // How the cells are drawn (Dots, Outlines, Filled over an image with a mask) and their opacity: the bar every
        // map has (ScimapTissue.cellsBar, the Embed's layer bar).
        const cellsBar = window.ScimapTissue && window.ScimapTissue.cellsBar ? window.ScimapTissue.cellsBar({
            mode: place.cells, opacity: place.opacity, show: place.show, toggles: true,
            onMode: (v) => { place.cells = v; remember(Object.assign({}, place, { image })); paintCells(); },
            onShow: (v) => { place.show = v; remember(Object.assign({}, place, { image })); paintCells(); },
            onOpacity: (a) => { place.opacity = a; remember(Object.assign({}, place, { image })); paintCells(); },
        }) : null;
        // The display card, bottom right as on every map: the cells' opacity (glass over the image).
        const dock = cellsBar ? h("div.sm-emb-dock.sm-glass.sb-map-dock", { role: "group", "aria-label": "Display" }, cellsBar.opacityRow) : null;
        if (dock) ["pointerdown", "wheel", "dblclick"].forEach((t) => dock.addEventListener(t, (e) => e.stopPropagation()));
        const body = h("div.sb-map-body", null, osdHost, canvas, ink, cellsBar ? cellsBar.node : null, dock);
        const panel = h("section.sb-map", { "aria-label": "Tissue map" }, head, body,
            h("div.sb-map-foot", null, status, h("span.sb-grow"), modeSeg.linkNode), grip);
        const pill = h("button.sb-map-pill", { type: "button", onclick: () => fold(false) }, icon("map", "xs"), h("span", null, "Tissue"));
        stage.append(panel, pill);

        try {
            gl = window.ScimapScatterGL.create(canvas);
            gl.setStyle({ sel: ACCENT, rest: 1, base: 1.6, fill: DOT_FILL });
            gl.onView = () => paintInk();
        } catch (err) {
            gl = null;
            body.replaceChildren(h("div.sb-map-none", null, "This browser cannot draw the map (WebGL2)."));
        }

        // -- place --------------------------------------------------------------------------

        function bounds() { return { W: stage.clientWidth, H: stage.clientHeight }; }

        function layout(animate) {
            const { W, H } = bounds();
            panel.hidden = place.folded;
            pill.hidden = !place.folded;
            panel.classList.toggle("is-wide", place.wide);
            wideBtn.replaceChildren(icon(place.wide ? "shrink" : "enlarge", "xs"));
            wideBtn.setAttribute("aria-label", place.wide ? "Smaller" : "Larger");
            wideBtn.setAttribute("data-tooltip", place.wide ? "Back beside the tree" : "Larger, over the tree");
            let w, hh, right, bottom;
            if (place.wide) {
                w = W - 2 * MARGIN; hh = H - 2 * MARGIN; right = MARGIN; bottom = MARGIN;
            } else {
                w = Math.max(MIN_W, Math.min(place.w, W - 2 * MARGIN));
                hh = Math.max(MIN_H, Math.min(place.h, H - 2 * MARGIN));
                right = Math.max(MARGIN, Math.min(place.dx, W - w - MARGIN));
                bottom = Math.max(MARGIN, Math.min(place.dy, H - hh - MARGIN));
            }
            const from = animate && !matchMedia("(prefers-reduced-motion: reduce)").matches ? panel.getBoundingClientRect() : null;
            Object.assign(panel.style, { width: w + "px", height: hh + "px", right: right + "px", bottom: bottom + "px" });
            if (from && panel.animate) {
                const to = panel.getBoundingClientRect();
                panel.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`,
                    transformOrigin: "0 0" }, { transform: "none", transformOrigin: "0 0" }], { duration: 240, easing: "cubic-bezier(.2,0,0,1)" });
            }
            sizeInk();
            if (gl) gl.redraw();
            remember(Object.assign({}, place, { image }));
            if (o.onLayout) o.onLayout();
        }

        function fold(on) {
            place.folded = on;
            layout(false);
            if (!on) { panel.animate && panel.animate([{ opacity: 0, transform: "translateY(8px) scale(.98)" }, { opacity: 1, transform: "none" }],
                { duration: 220, easing: "cubic-bezier(.16,1,.3,1)" }); }
        }

        // Move by the head; size by the corner (the panel hangs from the bottom right, so its corner is top left).
        head.addEventListener("pointerdown", (e) => {
            if (e.button !== 0 || e.target.closest("button") || place.wide) return;
            const sx = e.clientX, sy = e.clientY, dx = place.dx, dy = place.dy;
            head.setPointerCapture(e.pointerId);
            panel.classList.add("is-moving");
            const move = (ev) => { place.dx = dx - (ev.clientX - sx); place.dy = dy - (ev.clientY - sy); layout(false); };
            const up = () => { head.removeEventListener("pointermove", move); head.removeEventListener("pointerup", up); panel.classList.remove("is-moving"); };
            head.addEventListener("pointermove", move);
            head.addEventListener("pointerup", up);
        });
        grip.addEventListener("pointerdown", (e) => {
            if (e.button !== 0 || place.wide) return;
            e.preventDefault();
            const sx = e.clientX, sy = e.clientY, w = place.w, hh = place.h;
            grip.setPointerCapture(e.pointerId);
            panel.classList.add("is-moving");
            const move = (ev) => {
                const { W, H } = bounds();
                place.w = Math.max(MIN_W, Math.min(W - 2 * MARGIN, w - (ev.clientX - sx)));
                place.h = Math.max(MIN_H, Math.min(H - 2 * MARGIN, hh - (ev.clientY - sy)));
                layout(false);
            };
            const up = () => { grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", up); panel.classList.remove("is-moving"); };
            grip.addEventListener("pointermove", move);
            grip.addEventListener("pointerup", up);
        });

        // -- points -----------------------------------------------------------------------

        async function load(name) {
            if (!gl) return;
            const key = name || "";
            loading = key;
            status.textContent = "Loading the cells…";
            try {
                let found = cache.get(key);
                if (!found) {
                    const url = window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(o.notebookId)
                        + "/embedding/coords?key=spatial" + (name ? "&image=" + encodeURIComponent(name) : ""));
                    const response = await fetch(url);
                    if (!response.ok) {
                        let said = null;
                        try { said = await response.json(); } catch (err) { said = null; }
                        throw new Error((said && said.message) || "The cells' positions could not be read.");
                    }
                    found = window.ScimapEmbed.unpack(await response.arrayBuffer());
                    if (cache.size > 6) cache.clear();
                    cache.set(key, found);
                }
                if (loading !== key) return;
                const { meta, arrays } = found;
                n = meta.n;
                gl.setPoints(arrays.xy, meta.extent, meta.y_down);
                const kept = paintMask();
                syncImage();
                goHome(kept);
            } catch (err) {
                status.textContent = err.message;
            }
        }

        // -- the image ----------------------------------------------------------------------------

        let tissue = null, tissueImage = null, imageSeq = 0, chanUi = null, channels = null;
        const cam = () => (tissue ? tissue.camera : gl);

        // What the data says of its images (`/embedding`): which have a picture (ScimapTissue.pictureOf), and the
        // stamp the cells' identity is read at. Read once, and again after an image is linked.
        const data = new window.ScimapEmbed.Data(window.ScimapApi.url(""), o.notebookId);
        let info = null, infoLoad = null;
        function loadInfo() {
            if (!infoLoad) {
                infoLoad = data.info().then((got) => { info = got; syncImage(); return got; })
                    .catch((err) => { infoLoad = null; throw err; });
            }
            return infoLoad;
        }
        const noPicture = new Map();
        const pictureNow = () => noPicture.get(image || "") || window.ScimapTissue.pictureOf(info, image || "");
        const unlinked = window.ScimapTissue.onLinked(() => {
            noPicture.clear();
            infoLoad = null;
            closeImage();
            loadInfo().catch(() => {});
        });

        async function syncImage() {
            const seq = ++imageSeq;
            if (!info) loadInfo().catch(() => {});
            modeSeg.setPicture(pictureNow());
            const want = modeSeg.value === "overlay" && gl && n && window.ScimapTissue && window.ScimapTissue.supported();
            if (!want) { closeImage(); return; }
            if (tissue && tissueImage === image) { tissue.follow(); return; }
            let frame = null;
            try {
                frame = (await window.ScimapApi.tissueFrame(o.notebookId, image || "")).frame;
            } catch (err) {
                if (seq === imageSeq) status.textContent = err.message || "The image could not be read.";
                return;
            }
            if (seq !== imageSeq || !gl) return;
            closeImage();
            if (!frame || frame.none) {
                // No picture after all (a file moved, cells that do not line up): the map, and the choice says why.
                noPicture.set(image || "", window.ScimapTissue.pictureOf(frame || { none: true }));
                modeSeg.setPicture(pictureNow());
                return;
            }
            tissue = window.ScimapTissue.create({
                host: osdHost, frame, gl: () => gl,
                tileUrl: (level, x, y, channel) => window.ScimapApi.tissueTileUrl(o.notebookId, frame, level, x, y, channel),
                labelUrl: (level, x, y) => window.ScimapApi.tissueLabelUrl(o.notebookId, frame, level, x, y),
                onMoving: (on) => body.classList.toggle("is-moving", on),
                onView: () => paintInk(),
            });
            tissueImage = image;
            panel.classList.add("has-image");
            const dots = (window.ScimapEmbed && window.ScimapEmbed.IMAGE_DOTS) || { floor: 5, fill: 0.7 };
            gl.setStyle({ floor: dots.floor, fill: dots.fill });
            const have = new Set(frame.channels || []);
            const kept = (channels || []).filter((c) => have.has(c.name));
            const first = frame.nuclear || (frame.channels || [])[0];
            channels = kept.length ? kept : (first ? [{ name: first, visible: true, color: "#3d7bff" }] : []);
            tissue.setChannels(channels);
            if (!chanUi && window.ScimapChannels) {
                chanUi = window.ScimapChannels.create({ onChange: (list) => { channels = list; if (tissue) tissue.setChannels(list); } });
                body.append(chanUi.root);
            }
            if (chanUi) chanUi.set(frame, channels);
            paintCells();
        }

        async function share() {
            const ws = window.__scimap;
            if (!ws || !ws.openMapInViewer || !gl) return;
            const body = {};
            if (image) body.image = image;
            if (mask && total) {
                let text = "";
                for (let i = 0; i < mask.length; i += 0x8000) text += String.fromCharCode.apply(null, mask.subarray(i, i + 0x8000));
                body.cells = btoa(text);
                body.selection = true;
            }
            let frame = tissue ? tissue.frame : null;
            if (!frame) {
                try { frame = (await window.ScimapApi.tissueFrame(o.notebookId, image || "")).frame; } catch (err) { frame = null; }
            }
            const note = window.ScimapEmbed.viewNoteOf(gl, canvas, frame, tissue ? channels : null, null);
            ws.openMapInViewer(null, body, note);
        }

        function closeImage() {
            if (!tissue) return;
            tissue.close();
            tissue = null;
            tissueImage = null;
            panel.classList.remove("has-image");
            body.classList.remove("is-moving");
            if (chanUi) chanUi.hide();
            if (gl) { gl.setStyle({ floor: 0, fill: DOT_FILL }); gl.fit(false); }
            paintCells();
        }

        function bit(bytes, i) { return (bytes[i >> 3] >> (i & 7)) & 1; }

        // -- how the cells are drawn: dots, or the image's mask coloured as the dots are ---------------------------

        let flagsNow = null, identity = null, identityLoad = null;
        function loadIdentity() {
            if (identity || identityLoad) return;
            identityLoad = loadInfo().then((got) => data.identity(got.stamp)).then((got) => {
                identity = { projects: got.meta.projects, codes: got.arrays.codes, labels: got.arrays.labels };
                paintCells();
            }).catch(() => { identityLoad = null; });
        }

        function paintCells() {
            if (!gl || !n) return;
            const a = Math.round(Math.max(0.1, Math.min(1, place.opacity)) * 255);
            const rgba = new Uint8Array(n * 4);
            const sub = mask !== null && flagsNow;
            const ink = tissue ? ON_IMAGE : ACCENT;
            const faint = sub && tissue ? Math.round(a * REST_ON_IMAGE) : a;
            for (let i = 0; i < n; i += 1) {
                const on = sub && flagsNow[i];
                rgba.set(on ? ink : REST, i * 4);
                rgba[i * 4 + 3] = on ? a : faint;
            }
            gl.setColors(rgba);
            gl.setStyle({ sel: [ink[0], ink[1], ink[2], a] });
            const hasMask = Boolean(tissue && tissue.frame.mask);
            if (cellsBar) cellsBar.set({ mask: hasMask, image: Boolean(tissue) });
            const mode = cellsBar ? cellsBar.mode : "centroids";
            const show = cellsBar ? cellsBar.show : "both";
            if (tissue) tissue.setShowImage(show !== "overlay");
            // The cells off: no dots and no mask over the image.
            if (show === "image") {
                if (tissue) tissue.setMask({ mode: "none" });
                canvas.style.visibility = "hidden";
                return;
            }
            let masked = false;
            if (tissue && hasMask && mode !== "centroids") {
                if (!identity) loadIdentity();
                const code = identity ? identity.projects.indexOf(tissue.frame.cells_project || tissue.frame.project) : -1;
                if (code >= 0) {
                    tissue.setCells(window.ScimapTissue.lookup(identity, code, rgba, null, null));
                    tissue.setMask({ mode });
                    masked = true;
                }
            }
            if (tissue && !masked) tissue.setMask({ mode: "none" });
            // Outlines or Filled: the mask is each cell at every zoom, the dots never over it.
            canvas.style.visibility = masked ? "hidden" : "";
        }

        function paintMask() {
            if (!gl || !n) return;
            const flags = new Uint8Array(n);
            let kept = 0, here = 0;
            const xy = gl.xy;
            for (let i = 0; i < n; i += 1) {
                const shown = xy[2 * i] === xy[2 * i];   // NaN: another image's cell
                if (shown) here += 1;
                const on = mask === null ? 0 : (i < total ? bit(mask, i) : 0);
                flags[i] = on;
                if (on && shown) kept += 1;
            }
            // No subset chosen (All cells): every cell in grey, nothing marked.
            gl.setFlags(flags, mask !== null);
            flagsNow = flags;
            paintCells();
            status.textContent = !here ? "" : mask === null ? `${here.toLocaleString()} cells${image ? " on " + image : ""}`
                : `${kept.toLocaleString()} of ${here.toLocaleString()} cells${image ? " on " + image : ""}`;
            return kept;
        }

        /** The image on screen has none of the subset's cells: the one with the most is shown, unless one was picked. */
        let home = null;
        function goHome(kept) {
            const to = home;
            if (kept === undefined) return;   // the cells are still being read
            home = null;
            if (mask && kept === 0 && to && to !== image && !drawing && !shape && images.includes(to)) setImage(to);
        }

        function pickImage(anchor) {
            // The shared pick list (search from two images on, capped rows): a menu of buttons ran a screen tall
            // with a thousand images and no way to find one.
            window.ScimapUi.pickList(anchor, { title: "Image", noun: "images", items: images, value: image,
                onChange: (name) => { home = null; if (name !== image) setImage(name); } });
        }

        function setImage(name) {
            image = name;
            if (imageBtn) { imageBtn.querySelector("span").textContent = name; imageBtn.setAttribute("data-tooltip", name + " · Show another image"); }
            remember(Object.assign({}, place, { image }));
            load(image);
        }

        // -- the camera and the lasso ----------------------------------------------------------

        function sizeInk() {
            const dpr = window.devicePixelRatio || 1;
            ink.width = Math.max(1, Math.round(body.clientWidth * dpr));
            ink.height = Math.max(1, Math.round(body.clientHeight * dpr));
            paintInk();
        }

        function paintInk(path) {
            const g = ink.getContext("2d");
            const dpr = window.devicePixelRatio || 1;
            g.setTransform(dpr, 0, 0, dpr, 0, 0);
            g.clearRect(0, 0, ink.width, ink.height);
            const pts = path || (shape && gl ? shape.map(([x, y]) => gl.toScreen(x, y)) : null);
            if (!pts || pts.length < 2) return;
            g.beginPath();
            g.moveTo(pts[0][0], pts[0][1]);
            pts.slice(1).forEach((p) => g.lineTo(p[0], p[1]));
            if (!path) g.closePath();
            // White over an image, where the accent's blue is lost on the nuclei.
            g.fillStyle = tissue ? "rgba(255,255,255,.08)" : "rgba(2,132,199,.08)";
            g.strokeStyle = tissue ? "rgba(255,255,255,.95)" : "rgba(2,132,199,.9)";
            g.lineWidth = tissue ? 2 : 1.5;
            g.setLineDash(path ? [4, 3] : []);
            if (!path) g.fill();
            g.stroke();
        }

        function startDrawing(onShape) {
            drawing = { onShape };
            panel.classList.add("is-drawing");
            lassoBtn.setAttribute("aria-pressed", "true");
            if (place.folded) fold(false);
        }
        function stopDrawing() {
            drawing = null;
            panel.classList.remove("is-drawing");
            lassoBtn.setAttribute("aria-pressed", "false");
        }

        function simplify(points, most) {
            if (points.length <= most) return points;
            const step = points.length / most;
            const out = [];
            for (let i = 0; i < most; i += 1) out.push(points[Math.floor(i * step)]);
            return out;
        }

        body.addEventListener("wheel", (e) => {
            if (!gl) return;
            e.preventDefault();
            const box = canvas.getBoundingClientRect();
            cam().zoomAt(e.clientX - box.left, e.clientY - box.top, Math.exp(-e.deltaY * 0.0015));
            paintInk();
        }, { passive: false });

        body.addEventListener("pointerdown", (e) => {
            if (!gl || e.button !== 0) return;
            const box = canvas.getBoundingClientRect();
            body.setPointerCapture(e.pointerId);
            if (drawing) {
                const path = [[e.clientX - box.left, e.clientY - box.top]];
                const move = (ev) => { path.push([ev.clientX - box.left, ev.clientY - box.top]); paintInk(path); };
                const up = (ev) => {
                    body.removeEventListener("pointermove", move);
                    body.removeEventListener("pointerup", up);
                    const done = drawing.onShape;
                    stopDrawing();
                    if (path.length < 3) { paintInk(); return; }
                    const polygon = simplify(path, 240).map(([x, y]) => gl.toData(x, y).map((v) => +v.toFixed(3)));
                    shape = polygon;
                    paintInk();
                    const at = { x: ev.clientX, y: ev.clientY };
                    if (done) done(polygon, image, at);
                    else if (o.onShape) o.onShape(polygon, image, at);
                };
                body.addEventListener("pointermove", move);
                body.addEventListener("pointerup", up);
                return;
            }
            let lx = e.clientX, ly = e.clientY;
            body.classList.add("is-panning");
            const move = (ev) => { cam().panBy(ev.clientX - lx, ev.clientY - ly); lx = ev.clientX; ly = ev.clientY; paintInk(); };
            const up = () => { body.removeEventListener("pointermove", move); body.removeEventListener("pointerup", up); body.classList.remove("is-panning"); if (cam().release) cam().release(); };
            body.addEventListener("pointermove", move);
            body.addEventListener("pointerup", up);
        });

        const observer = typeof ResizeObserver === "function" ? new ResizeObserver(() => { sizeInk(); if (gl) gl.redraw(); if (tissue) tissue.resize(); if (refit && gl) { refit = false; cam().fit(false); } }) : null;
        if (observer) observer.observe(body);

        requestAnimationFrame(() => { layout(false); load(image); });

        return {
            el: panel,
            /** `fullest`: the image with the most of these cells, shown when the one on screen has none of them. */
            setMask(bytes, count, fullest) {
                mask = bytes || null;
                total = count || 0;
                home = fullest || null;
                goHome(paintMask());
            },
            /** Draw one shape for the sheet: `onShape(polygon, image)`. */
            draw(onShape) { startDrawing(onShape); },
            clearShape() { shape = null; paintInk(); },
            toggleDrawing() { if (drawing) stopDrawing(); else startDrawing(null); },
            fit() { if (gl) cam().fit(true); },
            image: () => image,
            /** What the panel covers of the stage, for the tree to fit around. */
            insets() {
                if (place.folded || place.wide) return { right: 0, bottom: place.folded ? 48 : 0 };
                return { right: panel.offsetWidth + place.dx + 12, bottom: panel.offsetHeight + place.dy + 12 };
            },
            relayout() { layout(false); },
            destroy() {
                if (observer) observer.disconnect();
                unlinked();
                imageSeq += 1;
                closeImage();
                if (chanUi) chanUi.destroy();
                if (gl) gl.destroy();
                panel.remove();
                pill.remove();
            },
        };
    }

    return { create };
})();
