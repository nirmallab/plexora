// Regions: every region of the notebook's images on one sheet, whatever made it.
//
// One surface for the three ways in -- regions drawn in the viewer, drawn here over the cells, read from a QuPath
// or OMERO file -- because they end in one record: the project's ROI store, which the viewer shows too. The
// viewer's regions are in the list as the sheet opens; nothing has to be imported from Plexora. The sheet edits
// a working copy (drafts, renames, deletions, the regions left out); nothing is written until Save, which goes
// through `/regions/save` (server/regionwrite.py) and runs the Regions step.
//
// Left: the regions of the image on the map, ticked when the step uses them. Right: the image's cells (WebGL, every
// cell) with the outlines over them; the lasso and polygon draw new ones. Below the list, Review, then Save.
// A single-image notebook shows no image controls. Unsaved work survives closing the sheet and switching image:
// it is kept per notebook until saved or discarded.
window.ScimapRegionSheet = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const G = () => window.ScimapRegionGeom;
    const Kit = () => window.ScimapKit;
    const UI = () => window.ScimapUi;

    const PALETTE = ["#e4572e", "#3d8bfd", "#2eb67d", "#f2a541", "#9b5de5", "#00a6a6", "#e83f6f", "#6c757d"];
    const REST = [148, 156, 172, 170];
    const SOURCES = { viewer: "Viewer", notebook: "Drawn here", qupath: "QuPath", omero: "OMERO", geojson: "File",
        plexora: "Plexora file" };

    let current = null;
    // Unsaved work per notebook: the sheet can close (Escape, Back) without losing a drawing.
    const kept = new Map();

    // What was read from the server, per notebook, kept across opens of the sheet (the ledger): each project's ROI
    // rows by its store digest, and each image's outlines and cell counts by that digest. A reopen sends the
    // digests it holds and is sent only the projects whose ROIs changed; a new working file (its `stamp`) drops
    // the outlines and counts, which are read through it.
    // The ledger is kept for the tab (sessionStorage) too: drawing in the viewer and coming back loads the page
    // again, and that is the trip that adds ROIs. Outlines are the large part; when the tab's storage is full they
    // are left out and read again.
    const ledgers = new Map();
    const LEDGER_KEY = "plexora:scimap-roi-ledger:";
    function ledgerOf(nbId) {
        if (!ledgers.has(nbId)) {
            const L = { setup: null, rows: new Map(), revisions: {}, stamp: null, outlines: new Map(), counts: new Map() };
            try {
                const saved = JSON.parse(window.sessionStorage.getItem(LEDGER_KEY + nbId) || "null");
                if (saved && saved.setup && saved.revisions) {
                    L.rows = new Map(saved.rows || []);
                    L.revisions = saved.revisions;
                    L.stamp = saved.stamp;
                    L.outlines = new Map(saved.outlines || []);
                    L.counts = new Map(saved.counts || []);
                    L.setup = Object.assign({}, saved.setup, { regions: [].concat(...L.rows.values()) });
                }
            } catch (err) { /* read again from the server */ }
            ledgers.set(nbId, L);
        }
        return ledgers.get(nbId);
    }
    const unsaved = new Set();
    let saveTimer = null;
    /** Keep a notebook's ledger for the tab, soon (a burst of counts is one write). */
    function keepLedger(nbId) {
        unsaved.add(nbId);
        if (!saveTimer) saveTimer = setTimeout(flushLedgers, 800);
    }
    function flushLedgers() {
        clearTimeout(saveTimer);
        saveTimer = null;
        unsaved.forEach((nbId) => {
            const L = ledgers.get(nbId);
            if (!L || !L.setup || !L.revisions || !Object.keys(L.revisions).length) return;
            const body = { setup: Object.assign({}, L.setup, { regions: [] }), revisions: L.revisions, stamp: L.stamp,
                rows: [...L.rows], counts: [...L.counts] };
            for (const withOutlines of [true, false]) {
                try {
                    window.sessionStorage.setItem(LEDGER_KEY + nbId, JSON.stringify(withOutlines ? Object.assign({ outlines: [...L.outlines] }, body) : body));
                    return;
                } catch (err) { /* too large with the outlines: try without */ }
            }
            try { window.sessionStorage.removeItem(LEDGER_KEY + nbId); } catch (err) { /* nothing kept */ }
        });
        unsaved.clear();
    }
    window.addEventListener("pagehide", flushLedgers);

    /** One answer of `/regions/setup` folded into the ledger; `L.setup` is then the whole setup, every row in it. */
    function intoLedger(L, setup) {
        const fresh = new Map();
        (setup.regions || []).forEach((r) => {
            if (!fresh.has(r.project)) fresh.set(r.project, []);
            fresh.get(r.project).push(r);
        });
        if (!setup.revisions) {
            // A server without the ledger: everything every time.
            L.rows = fresh;
            L.revisions = {};
            L.stamp = null;
            L.outlines.clear();
            L.counts.clear();
            L.setup = setup;
            return;
        }
        const kept = new Set(setup.kept || []);
        const rows = new Map();
        Object.keys(setup.revisions).forEach((p) => {
            rows.set(p, kept.has(p) && L.rows.has(p) ? L.rows.get(p) : (fresh.get(p) || []));
        });
        if (L.stamp !== setup.stamp) { L.outlines.clear(); L.counts.clear(); }
        L.rows = rows;
        L.revisions = Object.assign({}, setup.revisions);
        L.stamp = setup.stamp;
        L.setup = Object.assign({}, setup, { regions: [].concat(...rows.values()), kept: [] });
    }

    function base() {
        const r = document.getElementById("sm_workspace");
        return ((r && r.dataset.base) || "/plugins/scimap").replace(/\/$/, "");
    }

    async function json(path, init) {
        const response = await fetch(base() + path, init);
        let body = null;
        try { body = await response.json(); } catch (err) { body = null; }
        if (!response.ok || !body || body.success === false) {
            const error = new Error((body && body.message) || ("The server answered " + response.status));
            error.code = body && body.code;
            throw error;
        }
        return body;
    }

    async function bin(path) {
        const response = await fetch(base() + path);
        if (!response.ok) {
            let message = "The server answered " + response.status;
            try { message = (await response.json()).message || message; } catch (err) { /* keep */ }
            throw new Error(message);
        }
        return window.ScimapEmbed.unpack(await response.arrayBuffer());
    }

    function plural(count, word, many) {
        return n(count) + " " + (count === 1 ? word : (many || word + "s"));
    }

    function rgb(hex) {
        const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ""));
        if (!m) return [120, 130, 150];
        const v = parseInt(m[1], 16);
        return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
    }

    // -- the working copy ------------------------------------------------------------------------------------------

    function blank() {
        return { drafts: new Map(), edits: new Map(), deleted: new Set(), files: new Map(), staged: new Map(),
            skip: null, label: null, overlap: null, seq: 0, undo: [], redo: [],
            // A category's colour by label, and its lock per image ("image\0label"): saved with the rest.
            catColor: new Map(), catLock: new Map() };
    }

    // The map's point size, kept per person: a display choice, not the notebook's.
    const POINT_KEY = "plexora:scimap-regions:point";
    function readPoint() {
        try { const v = parseFloat(window.localStorage.getItem(POINT_KEY)); return v >= 0.3 && v <= 3 ? v : 1; } catch (err) { return 1; }
    }
    // Tissue map or Image overlay, kept per person as the point size is.
    const MODE_KEY = "plexora:scimap-regions:mode";
    function readMode() {
        try { return window.localStorage.getItem(MODE_KEY) === "overlay" ? "overlay" : "map"; } catch (err) { return "map"; }
    }
    function writeMode(v) {
        try { window.localStorage.setItem(MODE_KEY, v); } catch (err) { /* private mode: this session only */ }
    }
    // What the map is coloured by, per notebook: a reload or a reopened sheet colours it the same way again.
    const COLOR_KEY = "plexora:scimap-regions:color:";
    function readColor(nbId) {
        try { return window.localStorage.getItem(COLOR_KEY + nbId) || ""; } catch (err) { return ""; }
    }
    function writeColor(nbId, column) {
        try {
            if (column) window.localStorage.setItem(COLOR_KEY + nbId, column);
            else window.localStorage.removeItem(COLOR_KEY + nbId);
        } catch (err) { /* this session only */ }
    }

    function writePoint(v) {
        try { window.localStorage.setItem(POINT_KEY, String(v)); } catch (err) { /* this session only */ }
    }
    // The cells' opacity, and how they are drawn over an image (dots, the mask's outlines or fills), kept as the
    // point size is.
    const LOOK_KEY = "plexora:scimap-regions:cells";
    function readLook() {
        try {
            const v = JSON.parse(window.localStorage.getItem(LOOK_KEY) || "{}") || {};
            return { opacity: v.opacity >= 0.1 && v.opacity <= 1 ? v.opacity : 1,
                     mask: ["centroids", "outlines", "filled"].includes(v.mask) ? v.mask : "outlines",
                     show: ["image", "overlay"].includes(v.show) ? v.show : "both" };
        } catch (err) { return { opacity: 1, mask: "outlines", show: "both" }; }
    }
    function writeLook(v) {
        try { window.localStorage.setItem(LOOK_KEY, JSON.stringify(v)); } catch (err) { /* this session only */ }
    }

    // A marker's colour map (scimapColormaps.js, shared with every scatter of the notebook), kept per person
    // as the point size is.
    const CM = () => window.ScimapColormaps;
    const CMAP_KEY = "plexora:scimap-regions:cmap";
    function readCmap() {
        try { return CM().name(window.localStorage.getItem(CMAP_KEY)); } catch (err) { return "viridis"; }
    }
    function writeCmap(v) {
        try { window.localStorage.setItem(CMAP_KEY, v); } catch (err) { /* this session only */ }
    }

    /** Is there anything to save? */
    function dirty(W, setup) {
        if (W.drafts.size || W.edits.size || W.deleted.size || W.staged.size) return true;
        if ((W.catColor && W.catColor.size) || (W.catLock && W.catLock.size)) return true;
        if (W.label || W.overlap) return true;
        if (W.skip) {
            const was = setup.skip || {};
            const keys = new Set([...Object.keys(was), ...W.skip.keys()]);
            for (const p of keys) {
                const a = new Set(was[p] || []), b = W.skip.get(p) || new Set();
                if (a.size !== b.size || [...a].some((x) => !b.has(x))) return true;
            }
        }
        return false;
    }

    // -- open ------------------------------------------------------------------------------------------------------

    /**
     * `options.mode`: "browse" (the list), "draw" (the lasso in hand) or "import" (the file drop).
     * `options.origin`: the element it grows out of.
     */
    function open(ws, options) {
        ws = ws || window.__scimap;
        if (!ws || !ws.view) return null;
        const o = options || {};
        if (current) { current.go(o.mode); return current; }
        if (!(ws.view.working || {}).exists) { ws.toast("Prepare the data first; ROIs label its cells."); return null; }

        const nbId = ws.notebookId;
        if (!kept.has(nbId)) kept.set(nbId, blank());
        const W = kept.get(nbId);
        const L = ledgerOf(nbId);
        const nbPath = "/api/notebooks/" + encodeURIComponent(nbId);
        if (!W.catColor) W.catColor = new Map();
        if (!W.catLock) W.catLock = new Map();
        const S = { setup: null, image: null, view: "list", search: "", source: "all", focus: null, hover: null,
            tool: o.mode === "draw" ? "freehand" : "select", coords: new Map(), counts: new Map(), loaded: new Set(),
            outlines: new Map(), drawing: null, redraw: null, seq: 0, saving: false, error: null,
            base: new Map(), info: null, colorBy: "", colorData: new Map(), colorSeq: 0, point: readPoint(), cmap: readCmap(),
            mode: readMode(),
            // Hidden on this map only (the eye: a viewing aid, as in the viewer's panel; nothing saved).
            hideRoi: new Set(), hideCat: new Set(), magic: null, magicMode: "new", magicTool: "box" };

        // -- the frame: head, list, map ----------------------------------------------------------------------------
        const title = window.ScimapSheet.title(icon("map", "sm"), "ROIs", "");
        const shut = h("button.sm-icon-btn.sm-sheet-x", { type: "button", "aria-label": "Close ROIs",
            "data-tooltip": "Close  Esc", onclick: () => close() }, icon("x"));
        // The side column: the list. The drawing tools sit in the middle of the bar above the map (owner, 2026-12-09).
        const side = h("div.sm-rg-sidebody");
        const drawHost = h("span.sm-rg-drawhost");
        const drawSlot = h("div.sm-rg-drawslot", { role: "toolbar", "aria-label": "Draw ROIs" }, drawHost);
        // Work the sheet is doing behind the list (reading changed ROIs, counting cells), in one line above it.
        const busyNode = h("div.sm-rg-busy", { role: "status", hidden: true });
        const jobs = new Map();
        let busyTimer = null;
        const sideCol = h("aside.sm-rg-side", { "aria-label": "ROIs" }, busyNode, side);
        const glCanvas = h("canvas.sm-rg-gl", { "aria-hidden": "true" });
        const ink = h("canvas.sm-rg-ink", { "aria-hidden": "true" });
        // The image under the cells (scimapTissue.js) while the map is an Image overlay: OpenSeadragon draws it,
        // the cells and the ROIs follow its camera, and every pointer stays the sheet's own.
        const osdHost = h("div.sm-rg-osd", { "aria-hidden": "true" });
        const stage = h("div.sm-rg-stage", { tabindex: "0", "aria-label": "Tissue map: the cells of the image and the ROIs over them" },
            osdHost, glCanvas, ink);
        // Laid out as View data's Spatial tab is (owner, 2026-12-05): a bar above the map -- Color by, the
        // image, then the drawing tools -- the colour key in a column beside it, the point size at the
        // bottom right of the map.
        const colorSlot = h("span.sm-rg-topslot");
        const imageSlot = h("span.sm-rg-topslot");
        const toolSlot = h("span.sm-rg-topslot.is-tools");
        // Tissue map or Image overlay: the one choice every map offers (ScimapTissue.imageChoice), in the place View
        // data's Spatial tab has it. `S.mode` is the person's choice, kept; an image with no picture shows the map.
        const modeSeg = window.ScimapTissue.imageChoice({ value: S.mode,
            onChange: (v) => { S.mode = v; writeMode(v); syncImage(); } });
        // Three parts: what the cells show (Color by, the image) on the left, the drawing tools in the middle, the
        // map's look (Tissue map or Image overlay) and undo on the right.
        const topBar = h("div.sm-rg-top", { role: "toolbar", "aria-label": "Tissue map" },
            h("div.sm-rg-topside", null, h("span.sm-rg-toplabel", null, "Color by"), colorSlot, imageSlot),
            drawSlot,
            h("div.sm-rg-topside.is-end", null, modeSeg.linkNode, modeSeg.node, toolSlot));
        const keyNode = h("div.sm-emb-legend", { hidden: true });
        const keyCol = h("div.sm-emb.is-light.sm-rg-keycol", { hidden: true }, h("div.sm-emb-legcol", null, keyNode));
        const barSize = h("div.sm-rg-dock.is-right");
        const status = h("div.sm-rg-status", { role: "status" });
        const mapWait = h("div.sm-rg-wait", null, h("span.sm-spin"), "Reading the cells…");
        // The view's own buttons on the map, as on every map (scimapEmbed.js buildZoom): zoom, fit, and the share --
        // this map in the image viewer, to draw there with its tools (unsaved work here is kept).
        const zb = (name, label, fn) => h("button.sm-emb-zoom", { type: "button", "aria-label": label.split("  ")[0], "data-tooltip": label,
            onclick: fn }, icon(name, "sm"));
        const zooms = h("div.sm-emb-zooms.sm-glass.sm-rg-zooms", null,
            zb("plus", "Zoom in", () => { if (gl) { const r = stage.getBoundingClientRect(); cam().zoomAt(r.width / 2, r.height / 2, 1.5); } }),
            zb("minus", "Zoom out", () => { if (gl) { const r = stage.getBoundingClientRect(); cam().zoomAt(r.width / 2, r.height / 2, 1 / 1.5); } }),
            zb("fit", "Fit  0", () => gl && cam().fit(true)),
            zb("external", "Open in the image viewer, to draw there with its tools", () => shareToViewer()));
        ["pointerdown", "wheel", "dblclick"].forEach((t) => zooms.addEventListener(t, (e) => e.stopPropagation()));
        // Dots, Outlines or Filled over an image with a mask, then the Image and the Cells on or off: the layer bar
        // every map has (ScimapTissue.cellsBar). The ROIs stay drawn whatever is off.
        const look = readLook();
        const cellsBar = window.ScimapTissue && window.ScimapTissue.cellsBar ? window.ScimapTissue.cellsBar({
            mode: look.mask, opacity: look.opacity, show: look.show, toggles: true,
            onMode: (v) => { look.mask = v; writeLook(look); recolor(); },
            onShow: (v) => { look.show = v; writeLook(look); recolor(); },
        }) : null;
        // The picked ROI's name and cells, or the tool's hint, in one quiet line beside Dots / Outlines / Filled.
        const foot = h("div.sm-rg-mapfoot", null, cellsBar ? cellsBar.node : null, status);
        const canvasBox = h("div.sm-rg-canvas", null, stage, zooms, barSize, foot, mapWait);
        const map = h("main.sm-rg-map", null, topBar, h("div.sm-rg-mapbody", null, canvasBox, keyCol));
        // The map's size changes with the key column, not only with the window.
        const stageSize = typeof ResizeObserver === "function" ? new ResizeObserver(() => { if (gl) gl.redraw(); if (tissue) tissue.resize(); }) : null;
        if (stageSize) stageSize.observe(stage);
        const sheet = window.ScimapSheet.open(ws, {
            label: "ROIs", cls: "sm-rg", origin: o.origin, instant: Boolean(o.instant),
            closeTo: () => { const b = document.querySelector('.sm-tbtn[data-guide="tool:regions"]'); return b && b.offsetParent ? b : null; },
            head: [title, h("span.sm-spacer"), shut],
            body: h("div.sm-rg-body", null, sideCol, map),
            focus: shut,
            onEscape: () => escape(),
            onClose: () => {
                current = null;
                // Closed by hand (or saved): a refresh no longer brings it back.
                if (window.ScimapRegions) window.ScimapRegions.forgetSheet();
                window.removeEventListener("resize", onResize);
                if (stageSize) stageSize.disconnect();
                if (picker) picker.destroy();
                unlinked();
                closeImage();
                if (chanUi) chanUi.destroy();
                if (drawBar) drawBar.destroy();
                if (S.gl) S.gl.destroy();
                clearTimeout(busyTimer);
            },
        });
        const api = { go, close, reload, get image() { return S.image; }, get dirty() { return S.setup ? dirty(W, S.setup) : false; } };
        /** Read the ROIs again (new ones joined from the viewer), keeping the image and the unsaved work: only the
         *  projects whose ROIs changed are read (the ledger). */
        function reload() {
            o.image = S.image || o.image;
            load();
        }
        current = api;
        // Open: a refresh, or the way back from the viewer, opens it again on its image.
        const remember = () => { if (window.ScimapRegions) window.ScimapRegions.keepSheet(ws); };
        remember();

        let gl = null;
        try {
            gl = window.ScimapScatterGL.create(glCanvas);
            S.gl = gl;
            gl.setStyle({ rest: 0.28, gold: [242, 184, 36, 255], base: 2.4, scale: S.point });
            gl.onView = () => paintInk();
        } catch (err) {
            mapWait.textContent = err.message;
        }
        const onResize = () => { if (gl) { gl.redraw(); } if (tissue) tissue.resize(); };

        // -- the image under the cells ----------------------------------------------------------------------------
        let tissue = null;
        let tissueImage = null;
        let imageSeq = 0;
        let chanUi = null;
        let channels = null;    // the channels shown, kept across images by name
        /** Where the pointer's pans and zooms go: the image's camera while it is shown, else the cells'. */
        const cam = () => (tissue ? tissue.camera : gl);

        function channelControls() {
            if (!chanUi && window.ScimapChannels) {
                chanUi = window.ScimapChannels.create({ onChange: (list) => { channels = list; if (tissue) tissue.setChannels(list); } });
                canvasBox.append(chanUi.root);
            }
            return chanUi;
        }

        /** The cells the ROIs will label (the step's data, else the data in use), which are the ones on this map. */
        const dataId = () => (S.setup && S.setup.data_id) || "main";
        const onData = (joint) => (dataId() === "main" ? "" : joint + "data=" + encodeURIComponent(dataId()));

        /** Whether the image on the map has a picture under its cells (ScimapTissue.pictureOf): what its frame
         *  said, else what `/embedding` said of it. */
        const noPicture = new Map();
        function pictureNow() {
            return noPicture.get(S.image) || window.ScimapTissue.pictureOf(S.info, S.image);
        }
        // An image linked from anywhere on the page (ScimapWorkflow.linkImage): asked again, shown without a reload.
        const unlinked = window.ScimapTissue.onLinked(() => {
            noPicture.clear();
            closeImage();
            loadInfo().then(() => syncImage());
        });

        /** Open, switch or close the image to match the choice and the image on the map. */
        async function syncImage() {
            const seq = ++imageSeq;
            modeSeg.setPicture(pictureNow());
            if (drawBar) renderDrawBar();
            const want = modeSeg.value === "overlay" && gl && S.image && S.coords.has(S.image)
                && window.ScimapTissue && window.ScimapTissue.supported();
            if (!want) { closeImage(); return; }
            if (tissue && tissueImage === S.image) { tissue.follow(); return; }
            let frame = null;
            try {
                frame = (await window.ScimapApi.tissueFrame(nbId, S.image, null, dataId())).frame;
            } catch (err) {
                if (seq === imageSeq) ws.toast(err.message || "The image could not be read; the cells are drawn on their own.");
                return;
            }
            if (seq !== imageSeq || !gl) return;
            closeImage();
            if (!frame || frame.none) {
                // No picture after all (a file moved, cells that do not line up): the map, and the choice says why.
                const said = window.ScimapTissue.pictureOf(frame || { none: true });
                noPicture.set(S.image, said);
                modeSeg.setPicture(said);
                if (drawBar) renderDrawBar();
                ws.toast(said.none, window.ScimapTissue.canLink(said)
                    ? { label: "Link an image…", run: () => window.ScimapTissue.askLink(said) } : null);
                return;
            }
            tissue = window.ScimapTissue.create({
                host: osdHost, frame, gl: () => gl,
                tileUrl: (level, x, y, channel) => window.ScimapApi.tissueTileUrl(nbId, frame, level, x, y, channel),
                labelUrl: (level, x, y) => window.ScimapApi.tissueLabelUrl(nbId, frame, level, x, y),
                onMoving: (on) => stage.classList.toggle("is-moving", on),
                onView: () => paintInk(),
            });
            tissueImage = S.image;
            stage.classList.add("has-image");
            canvasBox.classList.add("has-image");
            const dots = (window.ScimapEmbed && window.ScimapEmbed.IMAGE_DOTS) || { floor: 5, fill: 0.7 };
            gl.setStyle({ floor: dots.floor, fill: dots.fill });
            const have = new Set(frame.channels || []);
            const kept = (channels || []).filter((c) => have.has(c.name));
            const first = frame.nuclear || (frame.channels || [])[0];
            channels = kept.length ? kept : (first ? [{ name: first, visible: true, color: "#3d7bff" }] : []);
            tissue.setChannels(channels);
            const ui = channelControls();
            if (ui) ui.set(frame, channels);
            recolor();
            if (drawBar) renderDrawBar();
        }

        function closeImage() {
            if (!tissue) return;
            tissue.close();
            tissue = null;
            tissueImage = null;
            stage.classList.remove("has-image", "is-moving");
            canvasBox.classList.remove("has-image");
            if (chanUi) chanUi.hide();
            if (gl) { gl.setStyle({ floor: 0, fill: 0 }); gl.fit(false); }
            if (S.tool === "magic") setTool("select");
            recolor();
            if (drawBar) renderDrawBar();
        }
        window.addEventListener("resize", onResize);

        // -- the image's mask, coloured as the cells are ----------------------------------------------------------
        let identity = null, identityLoad = null;
        function loadIdentity() {
            if (identity || identityLoad) return;
            const data = new window.ScimapEmbed.Data(window.ScimapApi.url(""), nbId, null, dataId());
            identityLoad = data.info().then((info) => data.identity(info.stamp)).then((got) => {
                identity = { projects: got.meta.projects, codes: got.arrays.codes, labels: got.arrays.labels };
                recolor();
            }).catch(() => { identityLoad = null; });
        }

        /** Outlines or Filled: the mask in the cells' colours at every zoom, and no dot over it; Dots, or no mask,
         *  the dots alone. */
        function paintMaskCells(colors) {
            const hasMask = Boolean(tissue && tissue.frame.mask);
            if (cellsBar) cellsBar.set({ mask: hasMask, image: Boolean(tissue) });
            const mode = cellsBar ? cellsBar.mode : "centroids";
            const show = cellsBar ? cellsBar.show : "both";
            if (tissue) tissue.setShowImage(show !== "overlay");
            // The cells off: no dots and no mask over the image.
            if (show === "image") {
                if (tissue) tissue.setMask({ mode: "none" });
                glCanvas.style.visibility = "hidden";
                return;
            }
            let masked = false;
            if (tissue && hasMask && mode !== "centroids") {
                if (!identity) loadIdentity();
                const code = identity ? identity.projects.indexOf(tissue.frame.cells_project || tissue.frame.project) : -1;
                if (code >= 0 && identity.labels.length === (colors.length >> 2)) {
                    tissue.setCells(window.ScimapTissue.lookup(identity, code, colors, null, null));
                    tissue.setMask({ mode });
                    masked = true;
                }
            }
            if (tissue && !masked) tissue.setMask({ mode: "none" });
            glCanvas.style.visibility = masked ? "hidden" : "";
        }

        function close() { sheet.close(); }

        function go(mode) {
            if (mode === "import") { S.view = "import"; paintSide(); return; }
            if (mode === "draw") { S.view = "list"; setTool("freehand"); paintSide(); return; }
            S.view = "list";
            paintSide();
        }

        // Escape: the innermost thing first -- a shape being drawn, the namer, then a side view; else the sheet closes.
        function escape() {
            if (S.drawing) { S.drawing = null; paintInk(); paintStatus(); return true; }
            if (S.magic) { S.magic = null; paintInk(); paintStatus(); return true; }
            if (document.querySelector(".sm-rg-namer")) { UI().close(); return true; }
            if (S.redraw) { S.redraw = null; paintStatus(); return true; }
            // As in the viewer: a drawing first, then the picked ROI, then the sheet.
            if (S.focus) { S.focus = null; recolor(); paintInk(); paintSide(); return true; }
            if (S.view !== "list") { back(); return true; }
            return false;
        }

        // -- loading -------------------------------------------------------------------------------------------------
        /**
         * Every Plexora ROI of the notebook's images, in the list as the sheet opens. The first open reads them all;
         * later ones paint at once from the ledger, then ask for the projects whose ROIs changed since, and repaint
         * only when something did.
         */
        let loads = 0;
        async function load() {
            // A later load (a reload after ROIs joined from the viewer) wins over one still on its way.
            const mine = ++loads;
            const had = Boolean(L.setup);
            if (had && !S.setup) apply(L.setup, true);
            if (!S.setup) {
                side.innerHTML = "";
                side.append(h("div.sm-rg-loading", null, h("span.sm-spin"), "Reading the ROIs…"));
            } else {
                busy("setup", "Checking for new ROIs");
            }
            let answer;
            try {
                const cell = (ws.view.notebook.cells || []).filter((c) => c.tool === "regions").pop();
                const q = [];
                if (cell) q.push("cell=" + encodeURIComponent(cell.id));
                if (had && Object.keys(L.revisions).length) q.push("known=" + encodeURIComponent(JSON.stringify(L.revisions)));
                answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/regions/setup" + (q.length ? "?" + q.join("&") : ""));
            } catch (err) {
                if (current !== api || mine !== loads) return;
                busy("setup", null);
                if (!S.setup) {
                    side.innerHTML = "";
                    side.append(h("div.sm-rg-empty", null, icon("warning"), h("p", null, err.message)));
                } else {
                    ws.toast("The ROIs could not be checked for changes: " + err.message);
                }
                return;
            }
            if (current !== api || mine !== loads) return;
            busy("setup", null);
            const before = L.setup ? JSON.stringify(L.setup) : null;
            intoLedger(L, answer.setup);
            keepLedger(nbId);
            // The sheet always shows the ledger's last setup: nothing changed, nothing is repainted.
            if (!S.setup) apply(L.setup, true);
            else if (JSON.stringify(L.setup) !== before) apply(L.setup, false);
            else S.setup = L.setup;
        }

        /** A setup on the sheet: the first time with the image chosen and the map drawn, after that in place. */
        function apply(setup, first) {
            S.setup = setup;
            S.single = setup.images.length <= 1;
            // Colours given here to new categories stay; the stored ones are as stored.
            const colors = new Map((setup.categories || []).map((c) => [c.label, c.color]));
            if (S.colors) S.colors.forEach((c, label) => { if (!colors.has(label)) colors.set(label, c); });
            S.colors = colors;
            // Every region, quality-control ones too: those label their own column (`<label>_qc`), by category.
            S.byKey = new Map(setup.regions
                .map((r) => [r.project + "|" + r.id, Object.assign({ key: r.project + "|" + r.id }, r)]));
            // What the analysis uses as it opens: the step's choice, or -- before there is a step -- every region but
            // the quality-control ones, which are listed and left out until ticked.
            S.pick = Boolean(setup.supports && setup.supports.region_pick);
            const qcUsed = new Set(setup.qc_chosen || []);
            S.base = new Map();
            S.byKey.forEach((r) => {
                if (!S.base.has(r.project)) S.base.set(r.project, new Set());
                const out = setup.step ? new Set((setup.skip || {})[r.project] || []).has(r.id) || (r.qc && !qcUsed.has(r.category))
                    : r.qc;
                if (out) S.base.get(r.project).add(r.id);
            });
            title.setSub(subline());
            if (first) {
                S.reopened = dirty(W, setup);
                const picked = O_image();
                paintSide();
                paintDock();
                loadInfo();
                if (picked) showImage(picked).then(() => countEvery());
                if (o.mode === "import") go(o.mode);
                return;
            }
            // In place: only the images whose project's ROIs changed are read again (the ledger no longer has them);
            // the rest keep their outlines and counts, so nothing unchanged flickers.
            if (S.focus && !rows().some((r) => r.key === S.focus)) S.focus = null;
            setup.images.forEach((i) => {
                if (!ledgerHit(L.outlines, i.name)) S.loaded.delete(i.name);
                if (!ledgerHit(L.counts, i.name)) S.counts.delete(i.name);
            });
            const image = S.image && setup.images.some((i) => i.name === S.image) ? S.image : O_image();
            paintBars();
            if (image !== S.image) { showImage(image).then(() => countEvery()); return; }
            paintSide();
            recolor();
            paintInk();
            if (S.image && S.coords.has(S.image)) loadOutlines(S.image, S.seq).then(() => countEvery());
            else countEvery();
        }

        /** The line above the list, while `key`'s work runs (`text` null when it is done). Shown after a moment,
         *  so work the ledger makes quick never flashes it. */
        function busy(key, text, done, total) {
            if (text) jobs.set(key, { text, done, total }); else jobs.delete(key);
            const job = [...jobs.values()].pop();
            if (!job) {
                clearTimeout(busyTimer);
                busyTimer = null;
                busyNode.hidden = true;
                return;
            }
            const draw = () => {
                const now = [...jobs.values()].pop();
                if (!now) return;
                const part = now.total ? Math.round(100 * (now.done || 0) / now.total) : null;
                busyNode.replaceChildren(h("span.sm-spin"),
                    h("span.sm-rg-busy-text", null, now.text + (now.total > 1 ? " · " + n(now.done || 0) + " of " + plural(now.total, "image") : "…")),
                    h("span.sm-rg-busy-bar" + (part === null ? ".is-indef" : ""), null,
                        h("span", { style: part === null ? {} : { width: part + "%" } })));
                busyNode.hidden = false;
            };
            if (!busyNode.hidden) draw();
            else if (!busyTimer) busyTimer = setTimeout(() => { busyTimer = null; draw(); }, 300);
        }

        /** The colour-by choices: the working file's labels, metadata and markers (the UMAP's own list). */
        async function loadInfo() {
            try {
                const answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/embedding" + onData("?"));
                S.info = answer.embedding;
            } catch (err) { S.info = null; }
            if (current !== api) return;
            const kept = readColor(nbId);
            if (kept && !S.colorBy && S.info) setColorBy(kept, { quiet: true });
            else paintDock();
            // Which images have a picture is known now: the Image choice follows.
            modeSeg.setPicture(pictureNow());
            if (drawBar) renderDrawBar();
            if (modeSeg.value !== (tissue ? "overlay" : "map")) syncImage();
        }

        /** Every other image's counts, one at a time behind the first, so no image waits for its counts when it is
         *  shown. Those in the ledger cost nothing; the rest are counted with the progress above the list. */
        let counting = 0;
        async function countEvery() {
            if (!(S.setup.supports && S.setup.supports.region_counts)) return;
            const mine = ++counting;
            const todo = S.setup.images.filter((i) => i.regions && !S.counts.has(i.name)).map((i) => i.name);
            const slow = todo.filter((image) => !ledgerHit(L.counts, image)).length;
            let done = 0;
            for (const image of todo) {
                if (current !== api || mine !== counting) break;
                if (S.counts.has(image)) continue;
                const hit = ledgerHit(L.counts, image);
                if (!hit) busy("counts", "Counting cells in the ROIs", done, slow);
                try {
                    S.counts.set(image, await countsOf(image));
                    if (S.view === "list" && image === S.image) paintSide();
                } catch (err) { /* that image's rows keep their dash */ }
                if (!hit) done += 1;
            }
            if (mine === counting) busy("counts", null);
        }

        // -- the ledger's outlines and counts, per image ----------------------------------------------------------
        /** An image's entry in the ledger, while its project's ROIs are as they were when it was read. */
        function ledgerHit(map, image) {
            const rev = L.revisions[projectOf(image)];
            const hit = map.get(image);
            return hit && rev !== undefined && hit.rev === rev ? hit : null;
        }
        async function countsOf(image) {
            const hit = ledgerHit(L.counts, image);
            if (hit) return hit.cells;
            // Tagged with the digest it was asked under: a change while it is read makes it stale, never wrong.
            const rev = L.revisions[projectOf(image)];
            const answer = await json(nbPath + "/regions/counts?image=" + encodeURIComponent(image));
            const cells = answer.counts.cells || {};
            if (rev !== undefined) { L.counts.set(image, { rev, cells }); keepLedger(nbId); }
            return cells;
        }
        async function outlinesOf(image) {
            const hit = ledgerHit(L.outlines, image);
            if (hit) return hit.outlines;
            const rev = L.revisions[projectOf(image)];
            const answer = await json(nbPath + "/regions/outlines?image=" + encodeURIComponent(image));
            if (rev !== undefined) { L.outlines.set(image, { rev, outlines: answer.outlines }); keepLedger(nbId); }
            return answer.outlines;
        }

        function O_image() {
            const images = S.setup.images;
            if (o.image && images.some((i) => i.name === o.image)) return o.image;
            // The image the notebook was last on (the viewer's, after a trip there).
            const active = o.project && images.find((i) => i.project === o.project);
            if (active) return active.name;
            const withRegions = images.find((i) => i.regions);
            return (withRegions || images[0] || {}).name || null;
        }

        function subline() {
            const all = rows().filter((r) => !r.gone);
            const images = new Set(all.map((r) => r.image)).size;
            return all.length ? plural(all.length, "ROI") + (S.single ? "" : " on " + plural(images, "image"))
                : "Draw ROIs on the map, or import them";
        }

        function projectOf(image) {
            return ((S.setup.images || []).find((i) => i.name === image) || {}).project || image;
        }

        // -- one list of rows: stored regions as edited, drafts, regions staged from files ---------------------------
        function skipOf(project) {
            if (W.skip && W.skip.has(project)) return W.skip.get(project);
            return new Set(S.base.get(project) || []);
        }

        /** Every stored region is in the list (the ones left out unticked), with the drafts and the files' regions. */
        function rows() {
            const out = [];
            S.byKey.forEach((r) => {
                if (W.deleted.has(r.key)) return;
                const e = W.edits.get(r.key) || {};
                out.push(Object.assign({}, r, { name: e.name !== undefined ? e.name : r.name, category: e.category || r.category,
                    geometry: e.geometry || (S.outlines.get(r.key) || {}).geometry || null, edited: Boolean(W.edits.get(r.key)),
                    used: !skipOf(r.project).has(r.id), kind: "stored", locked: e.locked !== undefined ? e.locked : Boolean(r.locked),
                    cells: e.geometry ? e.cells : (S.counts.get(r.image) || {})[r.id] }));
            });
            W.drafts.forEach((d) => out.push(Object.assign({}, d, { kind: "draft", used: true, origin: "notebook" })));
            W.staged.forEach((f) => out.push(Object.assign({}, f, { kind: "file", used: true })));
            return out;
        }

        /** The rows of the image on the map: what the list shows. */
        function here() {
            return rows().filter((r) => r.image === S.image);
        }

        // A new category takes the first palette colour no category has yet, and keeps it when saved.
        function colorOf(category) {
            if (S.colors.has(category)) return S.colors.get(category);
            const taken = new Set([...S.colors.values()].map((c) => String(c).toLowerCase()));
            const c = PALETTE.find((p) => !taken.has(p)) || PALETTE[S.colors.size % PALETTE.length];
            S.colors.set(category, c);
            return c;
        }

        /** The name an ROI gets when none is typed: its category and the next number, as the viewer names them. */
        function freeName(category) {
            const taken = new Set(here().map((r) => String(r.name || "").toLowerCase()));
            let i = 1;
            while (taken.has((category + " " + i).toLowerCase())) i += 1;
            return category + " " + i;
        }

        function label(r) {
            return r.name || r.category || "Region";
        }

        // -- colour, lock and the eye, as the viewer's ROI panel has them ---------------------------------------------
        /** A ROI's colour: its category's, as changed here, else as stored. */
        function tint(r) { return W.catColor.get(r.category) || r.color || colorOf(r.category); }
        function catTint(category, members) { return W.catColor.get(category) || (members && members[0] && members[0].color) || colorOf(category); }
        const catKey = (image, category) => image + "\0" + category;
        /** A category's lock on one image: as changed here, else whether Plexora has it locked. */
        function catLocked(image, category) {
            const k = catKey(image, category);
            if (W.catLock.has(k)) return W.catLock.get(k);
            return rows().some((r) => r.image === image && r.category === category && r.cat_locked);
        }
        /** Locked by its own lock or by its category's: not reshaped, moved or deleted (renamed it may be). */
        function isLocked(r) { return Boolean(r.locked) || catLocked(r.image, r.category); }
        function isHidden(r) { return S.hideRoi.has(r.key) || S.hideCat.has(catKey(r.image, r.category)); }
        /** On the map: used, and not hidden by an eye. */
        function onMap(r) { return r.used && !isHidden(r); }

        function setLock(r, on) {
            if (r.kind === "draft") {
                const was = W.drafts.get(r.key);
                act((on ? "lock " : "unlock ") + label(r), () => W.drafts.set(r.key, Object.assign({}, was, { locked: on })),
                    () => W.drafts.set(r.key, was));
            } else if (r.kind === "stored") {
                const was = W.edits.get(r.key);
                act((on ? "lock " : "unlock ") + label(r), () => W.edits.set(r.key, Object.assign({}, was, { locked: on })),
                    () => { if (was) W.edits.set(r.key, was); else W.edits.delete(r.key); });
            }
        }
        function setCatLock(image, category, on) {
            const k = catKey(image, category);
            const had = W.catLock.has(k), was = W.catLock.get(k);
            const stored = rows().some((r) => r.image === image && r.category === category && r.cat_locked);
            act((on ? "lock " : "unlock ") + category, () => { if (on === stored) W.catLock.delete(k); else W.catLock.set(k, on); },
                () => { if (had) W.catLock.set(k, was); else W.catLock.delete(k); });
        }
        function setCatColor(category, hex) {
            const had = W.catColor.has(category), was = W.catColor.get(category);
            if (was === hex) return;
            act("color " + category, () => W.catColor.set(category, hex),
                () => { if (had) W.catColor.set(category, was); else W.catColor.delete(category); });
        }
        function toggleHidden(set, key) {
            if (set.has(key)) set.delete(key); else set.add(key);
            if (S.focus && rows().some((r) => r.key === S.focus && isHidden(r))) S.focus = null;
            paintSide();
            keepFocus();
            recolor();
            paintInk();
        }

        // -- undo ------------------------------------------------------------------------------------------------
        function act(what, redo, undo) {
            redo();
            W.undo.push({ what, redo, undo });
            if (W.undo.length > 100) W.undo.shift();
            W.redo = [];
            changed();
        }
        function undoLast() {
            const step = W.undo.pop();
            if (!step) return;
            step.undo();
            W.redo.push(step);
            changed();
            ws.toast("Undone: " + step.what + ".");
        }
        function redoLast() {
            const step = W.redo.pop();
            if (!step) return;
            step.redo();
            W.undo.push(step);
            changed();
        }
        /** A list button that did its work is gone with the repaint: the focus goes back to the map, so the sheet's keys
         *  (⌘Z, the tools) still reach it. */
        function keepFocus() {
            const at = document.activeElement;
            if (!at || at === document.body || !at.isConnected) stage.focus({ preventScroll: true });
        }
        function changed() {
            title.setSub(subline());
            paintSide();
            keepFocus();
            recolor();
            paintInk();
            paintBars();
        }

        function setUsed(list, on) {
            const before = new Map();
            list.forEach((r) => before.set(r.project, new Set(skipOf(r.project))));
            act(on ? "use " + plural(list.length, "ROI") : "leave out " + plural(list.length, "ROI"), () => {
                if (!W.skip) W.skip = new Map();
                list.forEach((r) => {
                    const set = new Set(skipOf(r.project));
                    if (on) set.delete(r.id); else set.add(r.id);
                    W.skip.set(r.project, set);
                });
            }, () => {
                before.forEach((set, project) => W.skip.set(project, set));
            });
        }

        function rename(r, name) {
            name = String(name || "").trim();
            if (name === (r.name || "")) return;
            if (r.kind === "draft") {
                const was = r.name;
                act("rename", () => { W.drafts.get(r.key).name = name; }, () => { W.drafts.get(r.key).name = was; });
            } else if (r.kind === "file") {
                const was = r.name;
                act("rename", () => { W.staged.get(r.key).name = name; }, () => { W.staged.get(r.key).name = was; });
            } else {
                const was = W.edits.get(r.key);
                act("rename", () => { W.edits.set(r.key, Object.assign({}, was, { name })); },
                    () => { if (was) W.edits.set(r.key, was); else W.edits.delete(r.key); });
            }
        }

        function recategorize(r, category) {
            category = String(category || "").trim();
            if (!category || category === r.category) return;
            colorOf(category);
            if (r.kind === "draft" || r.kind === "file") {
                const map = r.kind === "draft" ? W.drafts : W.staged;
                const was = r.category;
                act("change category", () => { map.get(r.key).category = category; map.get(r.key).color = colorOf(category); },
                    () => { map.get(r.key).category = was; map.get(r.key).color = colorOf(was); });
            } else {
                const was = W.edits.get(r.key);
                act("change category", () => { W.edits.set(r.key, Object.assign({}, was, { category })); },
                    () => { if (was) W.edits.set(r.key, was); else W.edits.delete(r.key); });
            }
        }

        function remove(r) { removeMany([r], label(r)); }

        /** Delete ROIs (an image's, a category's, or one) as one undo step; locked ones stay, and are said. */
        function removeMany(list, what) {
            const free = list.filter((r) => !isLocked(r));
            const locked = list.length - free.length;
            if (!free.length) { ws.toast(locked === 1 ? "Locked: unlock it to delete it." : "Every one of these is locked: unlock them to delete them."); return; }
            const drafts = free.filter((r) => r.kind === "draft").map((r) => [r.key, W.drafts.get(r.key)]);
            const files = free.filter((r) => r.kind === "file").map((r) => [r.key, W.staged.get(r.key)]);
            const stored = free.filter((r) => r.kind === "stored").map((r) => r.key);
            if (free.some((r) => r.key === S.focus)) S.focus = null;
            act("delete " + what, () => {
                drafts.forEach(([k]) => W.drafts.delete(k));
                files.forEach(([k]) => W.staged.delete(k));
                stored.forEach((k) => W.deleted.add(k));
            }, () => {
                drafts.forEach(([k, v]) => W.drafts.set(k, v));
                files.forEach(([k, v]) => W.staged.set(k, v));
                stored.forEach((k) => W.deleted.delete(k));
            });
            if (list.length > 1 || locked) {
                ws.toast(plural(free.length, "ROI") + " deleted" + (locked ? "; " + plural(locked, "locked one") + " kept" : "") + ".",
                    { label: "Undo", run: () => undoLast() });
            }
        }

        function reshape(r, geometry) {
            const xy = (S.coords.get(r.image) || {}).xy;
            const cells = xy ? G().countInside(xy, geometry) : null;
            if (r.kind === "draft") {
                const was = W.drafts.get(r.key);
                act("redraw " + label(r), () => W.drafts.set(r.key, Object.assign({}, was, { geometry, cells })),
                    () => W.drafts.set(r.key, was));
            } else {
                const was = W.edits.get(r.key);
                act("redraw " + label(r), () => W.edits.set(r.key, Object.assign({}, was, { geometry, cells })),
                    () => { if (was) W.edits.set(r.key, was); else W.edits.delete(r.key); });
            }
        }

        function addDraft(geometry, name, category) {
            const xy = (S.coords.get(S.image) || {}).xy;
            W.seq += 1;
            const key = "new:" + W.seq + ":" + Date.now().toString(36);
            const draft = { key, id: key, project: projectOf(S.image), image: S.image, name, category,
                color: W.catColor.get(category) || colorOf(category), geometry, cells: xy ? G().countInside(xy, geometry) : null };
            act("add " + (name || category), () => W.drafts.set(key, draft), () => W.drafts.delete(key));
            S.focus = key;
            W.lastCategory = category;
            changed();
        }

        // -- the side: list, import, review ------------------------------------------------------------------------
        function paintSide() {
            if (!S.setup) return;
            // The tools draw into the list: shown with it, not over an import or the review.
            drawSlot.hidden = S.view !== "list";
            // What had the focus here is painted anew: the search field gets it back with its caret; after a button (a
            // fold, a row) it goes to the map, whose keys (the tools, undo) would otherwise be dead until it is clicked.
            const at = side.contains(document.activeElement) ? document.activeElement : null;
            const caret = at && at.closest(".sm-rg-search") ? [at.selectionStart, at.selectionEnd] : null;
            side.innerHTML = "";
            if (S.view === "import") paintImport();
            else if (S.view === "review") paintReview();
            else paintList();
            const search = caret && side.querySelector(".sm-rg-search input");
            if (search) { search.focus({ preventScroll: true }); search.setSelectionRange(caret[0], caret[1]); } else if (at) keepFocus();
        }

        /** ROI files from other tools, above the list. The viewer's ROIs need no import: they are in the list. */
        function importRow() {
            return h("div.sm-rg-import", null,
                h("button.sm-rg-importbtn", { type: "button", onclick: () => go("import"),
                    "data-tooltip": "ROI files from QuPath or OMERO" },
                icon("upload", "xs"), h("span.sm-rg-importtext", null, "Import from external tools")));
        }

        function paintList() {
            const setup = S.setup;
            const pick = setup.supports && setup.supports.region_pick;
            const search = Kit().input({ icon: "search", placeholder: "Search ROIs", value: S.search, clearable: true,
                label: "Search ROIs", className: "sm-rg-search" });
            search.input.addEventListener("input", () => { S.search = search.input.value; paintRows(); });
            const sourceBtn = h("button.sm-rg-chipbtn" + (S.source !== "all" ? ".is-on" : ""), { type: "button",
                "aria-haspopup": "listbox", "data-tooltip": "Show ROIs from one source",
                onclick: (e) => {
                    const present = [...new Set(here().map((r) => r.origin || "viewer"))];
                    UI().pickList(e.currentTarget, { title: "Source", noun: "sources",
                        items: [{ value: "all", label: "All sources" }].concat(present.map((s) => ({ value: s, label: SOURCES[s] || s }))),
                        value: S.source, onChange: (v) => { S.source = v; paintSide(); } });
                } }, icon("filter", "xs"), h("span", null, S.source === "all" ? "All" : (SOURCES[S.source] || S.source)));
            side.append(importRow());
            const problem = (S.setup.images.find((i) => i.name === S.image) || {}).problem;
            if (problem) side.append(h("p.sm-rg-note.is-warn", null, icon("warning", "xs"), h("span", null, problem)));
            const exportBtn = h("button.sm-icon-btn.sm-rg-export", { type: "button", "aria-label": "Export as GeoJSON",
                "data-tooltip": "Export these ROIs as GeoJSON", onclick: () => exportGeojson() }, icon("download", "sm"));
            if (here().length) side.append(h("div.sm-rg-tools", null, search.node, sourceBtn, exportBtn));
            if (S.reopened && dirty(W, setup)) {
                // Work left unsaved when the sheet last closed: still here, and said once.
                side.append(h("p.sm-rg-note", null, icon("history", "xs"),
                    h("span", null, "Your unsaved changes are kept from before. ",
                        h("button.sm-rg-link", { type: "button", onclick: () => discard() }, "Discard them"))));
                S.reopened = false;
            }
            const list = h("div.sm-rg-list", { role: "list" });
            side.append(list);
            const foot = h("footer.sm-rg-foot");
            side.append(foot);

            function paintRows() {
                list.innerHTML = "";
                // The image on the map only: another image's ROIs are a step of the image picker away.
                const all = rows();
                const items = here();
                if (!items.length) {
                    list.append(empty(all.length > 0));
                    paintFoot(foot, all, pick);
                    return;
                }
                const q = S.search.trim().toLowerCase();
                const shown = items.filter((r) => (S.source === "all" || (r.origin || "viewer") === S.source) &&
                    (!q || (label(r) + " " + r.category).toLowerCase().includes(q)));
                if (shown.length && pick) list.append(singleHead(shown));
                // Each category folds; its ROIs are under it, each one on or off by itself.
                categories(shown).forEach(([category, members]) => {
                    const fold = foldKey(S.image, category);
                    const open = isOpen(fold, members.length) || Boolean(q);
                    const stored = members.filter((r) => r.kind === "stored");
                    const used = stored.filter((r) => r.used).length;
                    const box = !pick ? null : stored.length ? Kit().checkbox({ label: "Use every ROI of " + category,
                        checked: used === stored.length, mixed: used > 0 && used < stored.length, onChange: (on) => setUsed(stored, on) })
                        : Kit().checkbox({ label: category + " is used", checked: true, disabled: true });
                    const on = members.filter((r) => r.used).length;
                    list.append(catHead({ fold, open, category, box, members, image: S.image, actions: true,
                        meta: pick ? on + " of " + members.length : String(members.length), off: on === 0 }));
                    if (open) members.forEach((r, i) => list.append(row(r, pick, unnamed(r, i))));
                });
                if (!list.children.length) list.append(h("div.sm-rg-none.is-pad", null, "No ROIs match."));
                paintFoot(foot, all, pick);
            }
            paintRows();
            if (!pick && (S.setup.why || {}).region_pick) {
                side.insertBefore(h("p.sm-rg-note", null, icon("info", "xs"), S.setup.why.region_pick), list);
            }
        }

        /** `elsewhere`: other images have ROIs, this one has none. */
        function empty(elsewhere) {
            return h("div.sm-rg-empty", null,
                h("span.sm-rg-empty-icon", null, icon("map")),
                h("strong", null, elsewhere ? "No ROIs on this image" : "No ROIs yet"),
                h("p", null, "Draw around cells on the map with the freehand or polygon tool, or import ROIs above."),
                button("Start drawing", { class: "sm-btn-sm", kind: "primary", icon: "lasso", onclick: () => setTool("freehand") }));
        }

        /** The row actions every ROI panel row has, at its end (the viewer's roiTree.js order): ⋯, delete, the eye. */
        function rowAction(name, label, onclick, extra) {
            return h("button.sm-icon-btn.sm-rg-act" + (extra || ""), { type: "button", "aria-label": label.split("  ")[0], "data-tooltip": label,
                onclick: (e) => { e.stopPropagation(); onclick(e); } }, icon(name, "xs"));
        }
        function trashBtn(label, onclick, lockedNote) {
            const b = rowAction("trash", lockedNote || label, onclick, ".is-trash");
            if (lockedNote) b.disabled = true;
            return b;
        }
        function eyeBtn(hidden, what, onclick) {
            const b = rowAction(hidden ? "eyeOff" : "eye", (hidden ? "Show " : "Hide ") + what + " on the map", onclick, ".is-eye" + (hidden ? ".is-hidden" : ""));
            b.setAttribute("aria-pressed", String(!hidden));
            return b;
        }
        const lockMark = (on, inherited) => on ? h("span.sm-rg-lock" + (inherited ? ".is-inherited" : ""),
            { "data-tooltip": inherited ? "Locked by its category" : "Locked: not reshaped, moved or deleted" }, icon("lock", "xs")) : null;

        function singleHead(items) {
            const stored = items.filter((r) => r.kind === "stored");
            if (!stored.length) return h("span");
            const used = stored.filter((r) => r.used).length;
            const box = Kit().checkbox({ label: "Use every ROI", checked: used === stored.length,
                mixed: used > 0 && used < stored.length, onChange: (on) => setUsed(stored, on) });
            return h("div.sm-rg-group.is-single", null, box.node,
                h("span.sm-rg-group-label", null, used === stored.length ? "All ROIs used" : used + " of " + stored.length + " used"));
        }

        // -- categories: image > category (folds) > ROI ----------------------------------------------------------
        /** `[[category, rows]]`, in the order each category first appears. */
        function categories(items) {
            const out = new Map();
            items.forEach((r) => { const c = r.category || "ROI"; if (!out.has(c)) out.set(c, []); out.get(c).push(r); });
            return [...out.entries()];
        }

        function foldKey(image, category) { return S.view + "|" + image + "|" + category; }

        /** Every category starts folded; its arrow opens it. */
        function isOpen(key) {
            if (!S.folds) S.folds = new Map();
            return S.folds.get(key) === true;
        }

        /** A ROI with no name of its own reads by its place in its category. */
        function unnamed(r, i) { return r.name ? null : "ROI " + (i + 1); }

        function catHead(o) {
            const color = o.actions ? catTint(o.category, o.members) : (o.members[0] && o.members[0].color) || colorOf(o.category);
            const toggle = () => { S.folds.set(o.fold, !o.open); paintSide(); };
            const cells = o.members.reduce((s, r) => (r.cells === undefined || r.cells === null || !r.used && !o.importing ? s : s + r.cells), 0);
            const known = o.members.some((r) => r.cells !== undefined && r.cells !== null);
            return h("div.sm-rg-cathead" + (o.off ? ".is-off" : "") + (o.actions ? ".has-acts" : ""), { role: "listitem" },
                h("button.sm-icon-btn.sm-rg-fold" + (o.open ? ".is-unfolded" : ""), { type: "button", "aria-expanded": String(o.open),
                    "aria-label": (o.open ? "Fold " : "Unfold ") + o.category, onclick: toggle }, icon("chevR", "xs")),
                o.box ? o.box.node : h("span.sm-rg-gap"),
                o.actions ? catSwatch(o.category, color) : h("span.sm-rg-swatch", { style: { background: color } }),
                h("button.sm-rg-catname", { type: "button", onclick: toggle },
                    h("span", null, o.category), o.members.some((r) => r.qc) ? h("span.sm-rg-tag", null, "QC") : null),
                h("span.sm-rg-group-meta", null, o.meta),
                o.actions ? lockMark(catLocked(o.image, o.category)) : null,
                h("span.sm-rg-count" + (known ? "" : ".is-none"), { "data-tooltip": "Cells inside the ROIs that are on" }, known ? n(cells) : "–"),
                ...(o.actions ? catActions(o) : []));
        }

        /** The category's swatch is its colour picker (core's ColorSwatchPicker, the viewer's ROI panel's). */
        function catSwatch(category, color) {
            if (typeof ColorSwatchPicker !== "function") return h("span.sm-rg-swatch", { style: { background: color } }); // eslint-disable-line no-undef
            const mount = h("span.sm-rg-swatchpick", { "data-tooltip": "Color of " + category });
            new ColorSwatchPicker(mount, { value: color, title: "Color for " + category, onChange: (hex) => setCatColor(category, hex) }); // eslint-disable-line no-undef
            ["click", "pointerdown"].forEach((t) => mount.addEventListener(t, (e) => e.stopPropagation()));
            return mount;
        }

        function catActions(o) {
            const locked = catLocked(o.image, o.category);
            const hidden = S.hideCat.has(catKey(o.image, o.category));
            const more = rowAction("dots", "More for " + o.category, (e) => ws.menu(e.currentTarget, [
                { label: locked ? "Unlock all ROIs" : "Lock all ROIs", icon: "lock", onSelect: () => setCatLock(o.image, o.category, !locked) },
            ]), ".sm-rg-more");
            const free = o.members.filter((r) => !isLocked(r));
            return [more,
                trashBtn("Delete every ROI of " + o.category, () => removeMany(o.members, o.category),
                    free.length ? null : (locked ? o.category + " is locked" : "Every ROI of " + o.category + " is locked")),
                eyeBtn(hidden, "every ROI of " + o.category, () => toggleHidden(S.hideCat, catKey(o.image, o.category)))];
        }

        function row(r, pick, display) {
            const on = S.focus === r.key;
            const color = tint(r);
            // A new region is used: its tick is shown, fixed, so every row lines up and reads the same.
            const box = !pick ? h("span.sm-rg-gap")
                : r.kind === "stored" ? Kit().checkbox({ label: "Use " + label(r), checked: r.used, onChange: (v) => setUsed([r], v) }).node
                : Kit().checkbox({ label: label(r) + " is used", checked: true, disabled: true }).node;
            const tag = r.kind === "draft" ? h("span.sm-rg-tag.is-new", null, "New")
                : r.kind === "file" ? h("span.sm-rg-tag.is-file", null, SOURCES[r.origin] || "File")
                : r.edited ? h("span.sm-rg-tag", null, "Edited") : null;
            const source = r.kind === "stored" ? (SOURCES[r.origin] || "Viewer") : null;
            const count = r.cells === undefined || r.cells === null ? h("span.sm-rg-count.is-none", null, "–")
                : h("span.sm-rg-count", { "data-tooltip": "Cells inside: a cell is in an ROI when its center is" }, n(r.cells));
            const more = h("button.sm-icon-btn.sm-rg-more.sm-rg-act", { type: "button", "aria-label": "More for " + label(r),
                "data-tooltip": "More", onclick: (e) => { e.stopPropagation(); rowMenu(e.currentTarget, r); } }, icon("dots", "xs"));
            const locked = isLocked(r);
            const ownHidden = S.hideRoi.has(r.key);
            const trash = trashBtn(r.kind === "file" ? "Don't import " + label(r) : "Delete " + label(r), () => remove(r),
                locked ? "Locked: unlock to delete" : null);
            const eye = eyeBtn(isHidden(r), label(r), () => toggleHidden(S.hideRoi, r.key));
            if (!ownHidden && isHidden(r)) { eye.disabled = true; eye.dataset.tooltip = "Hidden with its category"; }
            const node = h("div.sm-rg-row.is-child" + (on ? ".is-on" : "") + (r.used ? "" : ".is-off") + (isHidden(r) ? ".is-hidden" : ""), { role: "listitem", tabindex: "-1",
                onclick: () => focusRegion(r), ondblclick: (e) => { if (e.target.closest(".sm-rg-name")) editName(node, r); },
                onmouseenter: () => { S.hover = r.key; paintInk(); }, onmouseleave: () => { S.hover = null; paintInk(); } },
            box,
            h("span.sm-rg-swatch", { style: { background: color } }),
            h("span.sm-rg-text", null,
                h("span.sm-rg-name", null, display || label(r)),
                h("span.sm-rg-sub", null, source || "")),
            tag, lockMark(locked, locked && !r.locked), count, more, trash, eye);
            return node;
        }

        function editName(node, r) {
            const field = h("input.sm-rg-rename", { type: "text", value: r.name || "", spellcheck: "false",
                "aria-label": "ROI name", placeholder: r.category });
            const name = node.querySelector(".sm-rg-name");
            name.replaceWith(field);
            field.focus();
            field.select();
            let done = false;
            const finish = (save) => {
                if (done) return;
                done = true;
                if (save && field.value.trim() !== (r.name || "")) rename(r, field.value);
                else paintSide();
            };
            field.addEventListener("keydown", (e) => {
                if (e.key === "Enter") { e.preventDefault(); finish(true); }
                if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); }
            });
            field.addEventListener("blur", () => finish(true));
        }

        function rowMenu(anchor, r) {
            const items = [
                { label: "Rename", icon: "rename", onSelect: () => {
                    const node = anchor.closest(".sm-rg-row");
                    if (node) editName(node, r);
                } },
                { label: "Change category", icon: "tag", onSelect: () => pickCategory(anchor, r.category, (c) => recategorize(r, c)) },
            ];
            const locked = isLocked(r);
            if (r.kind !== "file" && !r.solid && !locked) {
                items.push({ label: "Redraw outline", icon: "lasso", onSelect: () => startRedraw(r) });
            }
            if (r.kind !== "file") {
                items.push(locked && !r.locked
                    ? { label: "Locked by its category", icon: "lock", disabled: true }
                    : { label: r.locked ? "Unlock" : "Lock", icon: "lock", onSelect: () => setLock(r, !r.locked) });
            }
            if (r.kind === "stored") {
                items.push({ label: "Edit in the viewer", icon: "external", onSelect: () => window.ScimapRegions.drawInViewer(ws, null, r.image, { edit: true }) });
            }
            items.push({ sep: true });
            items.push({ label: r.kind === "file" ? "Don't import" : locked ? "Delete (locked)" : "Delete", icon: "trash", danger: true,
                disabled: locked || undefined, onSelect: () => remove(r) });
            ws.menu(anchor, items);
        }

        function pickCategory(anchor, value, done) {
            const labels = [...new Set([...(S.setup.categories || []).filter((c) => !c.qc).map((c) => c.label),
                ...rows().filter((r) => !r.qc).map((r) => r.category)].filter(Boolean))];
            const field = h("input.sm-input", { type: "text", value: "", placeholder: "New category", spellcheck: "false",
                "aria-label": "New category" });
            const pop = h("div.sm-rg-catpop", null,
                h("div.sm-rg-catpop-list", null, labels.map((c) => h("button.sm-rg-cat" + (c === value ? ".is-on" : ""), {
                    type: "button", onclick: () => { UI().close(); done(c); } },
                h("span.sm-rg-swatch", { style: { background: colorOf(c) } }), h("span", null, c)))),
                h("div.sm-rg-catpop-new", null, field, button("Add", { class: "sm-btn-sm", onclick: () => {
                    if (field.value.trim()) { UI().close(); done(field.value.trim()); }
                } })));
            field.addEventListener("keydown", (e) => {
                if (e.key === "Enter" && field.value.trim()) { e.preventDefault(); UI().close(); done(field.value.trim()); }
            });
            UI().float(anchor, pop, { width: 240, align: "end" });
        }

        function paintFoot(foot, all, pick) {
            foot.innerHTML = "";
            const stored = all.filter((r) => r.kind === "stored");
            const off = stored.filter((r) => !r.used).length;
            const fresh = all.length - stored.length;
            const has = dirty(W, S.setup);
            const step = Boolean(S.setup.step);
            // The list shows one image; Save covers every image, so the sum says how many it reaches.
            const reach = new Set(all.filter((r) => r.used).map((r) => r.image)).size;
            const words = [plural(all.length - off, "ROI") + " used" + (S.single || reach < 2 ? "" : " on " + plural(reach, "image"))];
            if (off) words.push(off + " left out");
            if (fresh) words.push(fresh + " new");
            foot.append(h("div.sm-rg-foot-sum", null, h("span", null, words.join(" · ")),
                has ? h("button.sm-rg-link", { type: "button", onclick: () => discard() }, "Discard changes") : null));
            const ready = all.length - off > 0;
            const primary = button(step ? (has ? "Review changes" : "No changes") : "Review and use", {
                kind: "primary", icon: "arrowR", disabled: !ready || (step && !has) || null,
                // Nothing is drawn while it is reviewed: the tool in hand is put down.
                onclick: () => { S.view = "review"; if (S.tool !== "select") setTool("select"); paintSide(); } });
            foot.append(primary);
        }

        function discard() {
            const fresh = blank();
            Object.assign(W, fresh);
            S.focus = null;
            changed();
        }

        function back() {
            S.view = "list";
            paintSide();
            paintInk();
        }

        // -- import: QuPath, OMERO and Plexora files -----------------------------------------------------------------
        function paintImport() {
            const setup = S.setup;
            const head = h("div.sm-rg-pane-head", null,
                h("button.sm-icon-btn", { type: "button", "aria-label": "Back to the ROIs", onclick: () => { S.view = "list"; paintSide(); } },
                    icon("chevL")),
                h("div", null, h("h2", null, "Import from external tools"),
                    h("p", null, "QuPath and OMERO are currently supported")));
            side.append(head);
            const supported = setup.supports && setup.supports.region_files;
            if (!supported) {
                side.append(h("p.sm-rg-note", null, icon("info", "xs"), (setup.why || {}).region_files || "Needs a newer SCIMAP Pro."));
                return;
            }
            const picker = h("input", { type: "file", multiple: true, accept: ".geojson,.json,.csv,.tsv", hidden: true,
                onchange: () => { [...picker.files].forEach(readFile); picker.value = ""; } });
            const drop = h("div.sm-rg-drop", { role: "button", tabindex: "0", onclick: () => picker.click(),
                onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); picker.click(); } } },
            icon("upload"), h("strong", null, "Drop ROI files here"), h("span", null, "or click to choose"), picker);
            ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("is-over"); }));
            ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("is-over"); }));
            drop.addEventListener("drop", (e) => [...(e.dataTransfer.files || [])].forEach(readFile));
            const body = h("div.sm-rg-files");
            body.append(drop);
            W.files.forEach((f) => body.append(fileCard(f)));
            side.append(body);
            // Only regions that land on their image count: a file placed at the wrong scale adds nothing.
            const ticked = [...W.files.values()].reduce((s, f) => s + (f.image && f.preview
                ? [...f.ticked].filter((id) => !(f.preview.off || []).includes(id)).length : 0), 0);
            side.append(h("footer.sm-rg-foot", null,
                h("div.sm-rg-foot-sum", null, W.files.size ? plural(ticked, "ROI") + " to add" : "Nothing read yet"),
                button(ticked ? "Add " + plural(ticked, "ROI") : "Add ROIs", { kind: "primary", icon: "plus",
                    disabled: !ticked || null, onclick: () => stageFiles() })));
        }

        async function readFile(file) {
            const token = "reading:" + Math.random().toString(36).slice(2);
            W.files.set(token, { token, name: file.name, reading: true, ticked: new Set(), regions: [] });
            paintSide();
            const form = new FormData();
            form.append("file", file, file.name);
            try {
                const answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/regions/import/parse",
                    { method: "POST", body: form });
                const f = answer.file;
                W.files.delete(token);
                const entry = { token: f.file, name: f.name, tool: f.tool, regions: f.regions, skipped: f.skipped || {},
                    image: f.match || (S.single ? (S.setup.images[0] || {}).name : null), scale: 1, offset: [0, 0],
                    ticked: new Set(f.regions.map((r) => r.id)), preview: null };
                W.files.set(entry.token, entry);
                if (entry.image) preview(entry);
            } catch (err) {
                W.files.set(token, { token, name: file.name, error: err.message, ticked: new Set(), regions: [] });
            }
            paintSide();
        }

        async function preview(f) {
            if (!f.image) return;
            f.previewing = (f.previewing || 0) + 1;
            const mine = f.previewing;
            try {
                const answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/regions/import/preview", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ file: f.token, image: f.image, scale: f.scale, offset: f.offset }) });
                if (mine !== f.previewing) return;
                f.preview = answer.preview;
                f.error = null;
            } catch (err) {
                if (mine !== f.previewing) return;
                f.preview = null;
                f.error = err.message;
            }
            if (S.view === "import") paintSide();
            const show = () => { paintInk(); zoomToFile(f); };
            if (f.image !== S.image) showImage(f.image).then(show);
            else show();
        }

        /** The map on a placed file's regions, so where they land is seen at once. */
        function zoomToFile(f) {
            if (!f.preview || !f.preview.matrix) return;
            const shapes = f.regions.filter((r) => f.ticked.has(r.id)).map((r) => G().transform(r.outline, f.preview.matrix));
            if (!shapes.length) return;
            // Placed off the cells (a wrong scale): stay on the cells; the warning says why nothing lands.
            if ((f.preview.off || []).length) { if (gl) cam().fit(true); return; }
            const boxes = shapes.map((g) => G().bounds(g)).filter(Boolean);
            const box = [Math.min(...boxes.map((b) => b[0])), Math.min(...boxes.map((b) => b[1])),
                Math.max(...boxes.map((b) => b[2])), Math.max(...boxes.map((b) => b[3]))];
            zoomTo({ type: "Polygon", coordinates: [[[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]], [box[0], box[1]]]] });
        }

        function fileCard(f) {
            if (f.reading) return h("div.sm-rg-file.is-wait", null, h("span.sm-spin"), h("span", null, "Reading " + f.name + "…"));
            const remove = h("button.sm-icon-btn", { type: "button", "aria-label": "Remove " + f.name,
                onclick: () => { W.files.delete(f.token); paintSide(); paintInk(); } }, icon("x"));
            if (f.error && !f.regions.length) {
                return h("div.sm-rg-file.is-err", null, h("div.sm-rg-file-head", null, icon("warning", "sm"),
                    h("strong", null, f.name), remove), h("p", null, f.error));
            }
            const skipped = Object.entries(f.skipped || {}).map(([k, v]) => v + " " + k).join(", ");
            const images = S.setup.images.map((i) => ({ value: i.name, label: i.name }));
            const where = Kit().select({ label: "Image", items: images, value: f.image || "", empty: "Choose the image",
                onChange: (v) => { f.image = v; f.preview = null; preview(f); paintSide(); } });
            const num = (value, aria, step, onChange) => {
                const field = h("input.sm-input.sm-rg-num", { type: "number", value: String(value), step: String(step),
                    "aria-label": aria });
                field.addEventListener("change", () => { const v = parseFloat(field.value); if (isFinite(v)) onChange(v); });
                return field;
            };
            const scale = num(f.scale, "Scale: file pixels per image pixel", 0.05, (v) => { if (v > 0) { f.scale = v; preview(f); } });
            const ox = num(f.offset[0], "Offset x, in file pixels", 1, (v) => { f.offset = [v, f.offset[1]]; preview(f); });
            const oy = num(f.offset[1], "Offset y, in file pixels", 1, (v) => { f.offset = [f.offset[0], v]; preview(f); });
            const p = f.preview;
            const off = p ? p.off || [] : [];
            const warn = !f.image ? h("p.sm-rg-filewarn", null, icon("warning", "xs"), "Choose the image these ROIs were drawn on.")
                : off.length ? h("p.sm-rg-filewarn", null, icon("warning", "xs"),
                    off.length + " of " + f.regions.length + " fall mostly off this image. Check the image and the scale.")
                : f.error ? h("p.sm-rg-filewarn", null, icon("warning", "xs"), f.error) : null;
            const list = h("div.sm-rg-filelist", null, f.regions.map((r) => {
                const box = Kit().checkbox({ label: "Add " + (r.name || r.category), checked: f.ticked.has(r.id),
                    onChange: (v) => { if (v) f.ticked.add(r.id); else f.ticked.delete(r.id); paintSide(); paintInk(); } });
                const cells = p && p.cells ? p.cells[r.id] : undefined;
                return h("div.sm-rg-filerow" + (off.includes(r.id) ? ".is-off" : ""), null, box.node,
                    h("span.sm-rg-swatch", { style: { background: colorOf(r.category || f.tool) } }),
                    h("span.sm-rg-text", null, h("span.sm-rg-name", null, r.name || r.category || r.id),
                        h("span.sm-rg-sub", null, r.name ? r.category : "")),
                    h("span.sm-rg-count" + (cells === undefined ? ".is-none" : ""), null, cells === undefined ? "–" : n(cells)));
            }));
            return h("div.sm-rg-file", null,
                h("div.sm-rg-file-head", null, icon("file", "sm"), h("strong", { title: f.name }, f.name),
                    h("span.sm-rg-tag.is-file", null, SOURCES[f.tool] || f.tool), remove),
                h("p.sm-rg-file-meta", null, plural(f.regions.length, "ROI") + (skipped ? " · skipped " + skipped : "")),
                h("div.sm-rg-place", null,
                    h("label", null, h("span", null, "Image"), where.node),
                    h("label", null, h("span", { "data-tooltip": "File pixels per image pixel: 0.5 when the file was drawn on a half-size image" }, "Scale"), scale),
                    h("label", null, h("span", null, "Offset"), h("span.sm-rg-pair", null, ox, oy))),
                warn, list);
        }

        function stageFiles() {
            const added = [];
            W.files.forEach((f) => {
                if (!f.image || !f.ticked.size || !f.preview) return;
                const matrix = f.preview.matrix;
                f.regions.filter((r) => f.ticked.has(r.id) && !(f.preview.off || []).includes(r.id)).forEach((r) => {
                    const key = "file:" + f.token + ":" + r.id;
                    const category = r.category || (SOURCES[f.tool] || "Imported");
                    added.push({ key, id: key, fileId: r.id, token: f.token, scale: f.scale, offset: f.offset,
                        project: projectOf(f.image), image: f.image, name: r.name || "", category, origin: f.tool,
                        color: colorOf(category), geometry: G().transform(r.outline, matrix),
                        cells: f.preview.cells ? f.preview.cells[r.id] : null });
                });
            });
            if (!added.length) return;
            act("add " + plural(added.length, "ROI") + " from files",
                () => added.forEach((a) => W.staged.set(a.key, a)), () => added.forEach((a) => W.staged.delete(a.key)));
            W.files.clear();
            S.view = "list";
            paintSide();
            const first = added[0];
            const fit = () => {
                const boxes = added.filter((a) => a.image === first.image).map((a) => G().bounds(a.geometry)).filter(Boolean);
                if (!boxes.length) return;
                zoomTo({ type: "Polygon", coordinates: [[[Math.min(...boxes.map((b) => b[0])), Math.min(...boxes.map((b) => b[1]))],
                    [Math.max(...boxes.map((b) => b[2])), Math.max(...boxes.map((b) => b[3]))]]] });
            };
            if (first.image !== S.image) showImage(first.image).then(fit);
            else fit();
        }

        // -- review and save --------------------------------------------------------------------------------------
        function changesByImage() {
            const out = new Map();
            const at = (image) => { if (!out.has(image)) out.set(image, { drawn: 0, files: new Map(), deleted: 0, edited: 0, off: 0, on: 0 }); return out.get(image); };
            W.drafts.forEach((d) => { at(d.image).drawn += 1; });
            W.staged.forEach((f) => { const c = at(f.image); c.files.set(f.origin, (c.files.get(f.origin) || 0) + 1); });
            W.deleted.forEach((k) => { const r = S.byKey.get(k); if (r) at(r.image).deleted += 1; });
            W.edits.forEach((e, k) => { const r = S.byKey.get(k); if (r && !W.deleted.has(k)) at(r.image).edited += 1; });
            S.byKey.forEach((r) => {
                if (W.deleted.has(r.key)) return;
                const was = (S.base.get(r.project) || new Set()).has(r.id);
                const now = skipOf(r.project).has(r.id);
                if (now && !was) at(r.image).off += 1;
                if (!now && was) at(r.image).on += 1;
            });
            return out;
        }

        function paintReview() {
            const head = h("div.sm-rg-pane-head", null,
                h("button.sm-icon-btn", { type: "button", "aria-label": "Back to the ROIs", onclick: () => { S.view = "list"; paintSide(); } },
                    icon("chevL")),
                h("div", null, h("h2", null, "Review"), h("p", null, "What Save writes, and the columns it labels")));
            side.append(head);
            const body = h("div.sm-rg-review");
            const changes = changesByImage();
            const used = rows().filter((r) => r.used);
            const plainUsed = used.some((r) => !r.qc), qcUsed = used.some((r) => r.qc);
            // 1. Where the ROIs go: the column, asked first, with what each column it writes holds, quietly under it.
            const labelNow = W.label || S.setup.label;
            const field = h("input.sm-input", { type: "text", value: labelNow, spellcheck: "false",
                "aria-label": "Column to save the ROIs in" });
            const commit = () => { const v = field.value.trim(); W.label = v && v !== S.setup.label ? v : null; paintSide(); };
            field.addEventListener("change", commit);
            field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } });
            const ids = S.setup.supports && S.setup.supports.region_ids;
            const cols = [];
            if (plainUsed) {
                cols.push([labelNow, "category"], [labelNow + "_name", "name"]);
                if (ids) cols.push([labelNow + "_id", "id"]);
            }
            if (qcUsed) cols.push([labelNow + "_qc", "quality control"]);
            body.append(h("h3.sm-rg-rtitle.is-ask", null, "Which column do you want to save the ROIs in?"),
                h("div.sm-rg-namefield", null, field,
                    h("button.sm-rg-enter", { type: "button", "aria-label": "Use this name", "data-tooltip": "Use this name  ↵",
                        onclick: commit }, icon("enter", "xs"))),
                h("p.sm-rg-colnote", null, "Writes ",
                    cols.map(([c, what], i) => [i ? ", " : "", h("code", null, c), " (" + what + ")"]),
                    ". A cell is in an ROI when its center is; otherwise “Outside”."));

            // 2. Where ROIs overlap: the choice, and what it means, in a line under it.
            const OVERLAP_WHAT = {
                combine: "A cell in two ROIs gets both names, joined (TLS_Tumor), so overlaps stay visible.",
                smallest: "A cell in two ROIs gets the smaller one: a structure drawn inside a compartment.",
                order: "A cell in two ROIs gets the one whose category comes first.",
            };
            let overlapNow = W.overlap || S.setup.overlap || "combine";
            const what = h("p.sm-rg-hint", null, OVERLAP_WHAT[overlapNow] || "");
            const seg = UI().segmented({ label: "Where ROIs overlap", value: overlapNow,
                choices: (S.setup.overlaps || []).map((x) => ({ value: x.value, label: x.label })),
                onChange: (v) => { overlapNow = v; W.overlap = v !== (S.setup.overlap || "combine") ? v : null; what.textContent = OVERLAP_WHAT[v] || ""; } });
            body.append(h("h3.sm-rg-rtitle", null, "Where ROIs overlap"), h("section.sm-rg-rcard", null, seg.node, what));

            // 3. What changes, summed over every image: one line per kind, however large the cohort. The images it
            // touches fold below it, closed.
            body.append(h("h3.sm-rg-rtitle", null, "Changes"));
            if (!changes.size) {
                body.append(h("p.sm-rg-rnone", null, S.setup.step ? "No changes to the ROIs." : "The ROIs as they are."));
            } else {
                const sum = { drawn: 0, edited: 0, deleted: 0, off: 0, on: 0, files: new Map() };
                changes.forEach((c) => {
                    ["drawn", "edited", "deleted", "off", "on"].forEach((k) => { sum[k] += c[k]; });
                    c.files.forEach((count, tool) => sum.files.set(tool, (sum.files.get(tool) || 0) + count));
                });
                const lines = [];
                if (sum.on) lines.push(["eye", plural(sum.on, "ROI") + " used again", "is-add"]);
                if (sum.drawn) lines.push(["plus", plural(sum.drawn, "ROI") + " drawn here", "is-add"]);
                sum.files.forEach((count, tool) => lines.push(["upload", plural(count, "ROI") + " from " + (SOURCES[tool] || tool), "is-add"]));
                if (sum.edited) lines.push(["rename", plural(sum.edited, "ROI") + " renamed or redrawn", ""]);
                if (sum.off) lines.push(["eye", plural(sum.off, "ROI") + " left out", "is-off"]);
                if (sum.deleted) lines.push(["trash", plural(sum.deleted, "ROI") + " deleted, here and in the viewer", "is-del"]);
                const card = h("section.sm-rg-change", null,
                    h("ul", null, lines.map(([ic, text, cls]) => h("li" + (cls ? "." + cls : ""), null, icon(ic, "xs"), text))));
                if (!S.single) {
                    // Per image, on demand: one short line each.
                    const per = [...changes.entries()].map(([image, c]) => {
                        const bits = [];
                        const add = c.drawn + c.on + [...c.files.values()].reduce((a, b) => a + b, 0);
                        if (add) bits.push("+" + n(add));
                        if (c.edited) bits.push(n(c.edited) + " edited");
                        if (c.off) bits.push(n(c.off) + " left out");
                        if (c.deleted) bits.push("−" + n(c.deleted));
                        return h("li", null, h("span.sm-rg-perimg-name", null, image), h("span.sm-rg-perimg-n", null, bits.join(" · ")));
                    });
                    card.append(h("details.sm-rg-perimg", null,
                        h("summary", null, "On " + plural(changes.size, "image")), h("ul", null, per)));
                }
                body.append(card);
            }
            if (W.deleted.size) {
                body.append(h("p.sm-rg-note.is-warn.is-flush", null, icon("warning", "xs"),
                    "Deleted ROIs leave the project, so the viewer no longer shows them either."));
            }

            // What Save does, in order: the last thing read before the button.
            const images = new Set(used.map((r) => r.image)).size;
            const adds = [...changes.values()].reduce((s, c) => s + c.drawn + [...c.files.values()].reduce((a, b) => a + b, 0), 0);
            body.append(h("h3.sm-rg-rtitle", null, "Save"),
                h("ol.sm-rg-steps", null,
                    adds || W.deleted.size || W.edits.size ? h("li", null, "Writes the changes to Plexora's ROIs; the viewer shows them too.") : null,
                    h("li", null, "Labels every cell by the " + plural(used.length, "ROI") + (S.single ? "" : " on " + plural(images, "image")) + " in use."),
                    h("li", null, "Undo is offered right after.")));
            side.append(body);
            const save = button(S.saving ? "Saving…" : "Save and label cells", { kind: "primary", icon: "check",
                disabled: S.saving || null, onclick: () => saveAll() });
            side.append(h("footer.sm-rg-foot", null,
                button("Back", { onclick: () => { S.view = "list"; paintSide(); } }),
                S.error ? h("span.sm-rg-err", { role: "alert" }, S.error) : h("span.sm-spacer"),
                save));
        }

        function body() {
            const create = [];
            W.drafts.forEach((d) => create.push({ image: d.image, name: d.name, category: d.category, geometry: d.geometry,
                color: W.catColor.get(d.category) || colorOf(d.category), locked: d.locked || undefined }));
            const change = [];
            W.edits.forEach((e, k) => {
                const r = S.byKey.get(k);
                if (!r || W.deleted.has(k)) return;
                const item = { image: r.image, id: r.id };
                if (e.name !== undefined) item.name = e.name;
                if (e.category) item.category = e.category;
                if (e.geometry) item.geometry = e.geometry;
                if (e.locked !== undefined) item.locked = e.locked;
                change.push(item);
            });
            const del = [];
            W.deleted.forEach((k) => { const r = S.byKey.get(k); if (r) del.push({ image: r.image, id: r.id }); });
            // A category's colour (every image's project that has it) and its lock (one image's).
            const cats = new Map();
            const catOf = (image, label) => {
                const k = projectOf(image) + "\0" + label;
                if (!cats.has(k)) cats.set(k, { image, label });
                return cats.get(k);
            };
            W.catColor.forEach((color, label) => (S.setup.images || []).forEach((i) => { catOf(i.name, label).color = color; }));
            W.catLock.forEach((on, k) => { const [image, label] = k.split("\0"); catOf(image, label).locked = on; });
            const files = new Map();
            W.staged.forEach((f) => {
                const key = f.token + "|" + f.image;
                if (!files.has(key)) files.set(key, { file: f.token, image: f.image, scale: f.scale, offset: f.offset, ids: [], names: {}, categories: {}, colors: {} });
                const entry = files.get(key);
                entry.ids.push(f.fileId);
                entry.names[f.fileId] = f.name;
                entry.categories[f.fileId] = f.category;
                entry.colors[f.category] = colorOf(f.category);
            });
            const step = {};
            // Before there is a step, what is left out (the quality-control regions, until ticked) is always sent.
            // Quality-control regions are used by category, in their own column: the categories with one in use.
            const qc = [...new Set(rows().filter((r) => r.qc && r.used).map((r) => r.category))].sort();
            if (qc.length || (S.setup.qc_chosen || []).length) step.qc = qc;
            if (S.pick && (W.skip || !S.setup.step)) {
                const skip = {};
                new Set([...S.base.keys(), ...(W.skip ? W.skip.keys() : [])]).forEach((project) => {
                    const set = skipOf(project);
                    if (set.size) skip[project] = [...set];
                });
                // Regions deleted now are not left out: there is nothing to leave.
                Object.keys(skip).forEach((p) => { skip[p] = skip[p].filter((id) => !W.deleted.has(p + "|" + id)); });
                step.skip = skip;
            }
            if (W.label) step.label = W.label;
            if (W.overlap) step.overlap = W.overlap;
            return { create, change, delete: del, categories: [...cats.values()], files: [...files.values()], step, run: true };
        }

        async function saveAll() {
            S.saving = true;
            S.error = null;
            paintSide();
            try {
                const answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/regions/save", {
                    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body()) });
                kept.delete(nbId);
                if (window.ScimapRegions) window.ScimapRegions.reset();
                const wrote = Object.values(answer.saved || {}).reduce((s, x) => s + x.created.length + x.changed.length + x.deleted.length, 0);
                close();
                ws.apply(answer.view);
                if (answer.cell) { ws.select(answer.cell); ws.focusCell(answer.cell, true); }
                const ran = answer.ran && answer.ran.error ? " " + answer.ran.error : " Labeling the cells…";
                ws.toast((wrote ? "ROIs saved." : "Choices saved.") + ran,
                    wrote ? { label: "Undo", run: () => window.ScimapRegions.undoSave(ws) } : null);
            } catch (err) {
                S.saving = false;
                S.error = err.message;
                paintSide();
            }
        }

        // -- the map -----------------------------------------------------------------------------------------------
        async function showImage(image) {
            if (!image || !gl) return;
            S.image = image;
            remember();
            S.drawing = null;
            const mine = ++S.seq;
            mapWait.hidden = false;
            mapWait.textContent = "";
            mapWait.append(h("span.sm-spin"), "Reading the cells of " + image + "…");
            paintBars();
            paintSide();
            try {
                if (!S.coords.has(image)) {
                    const q = "key=spatial" + (S.single && !(ws.view.working || {}).image_column ? "" : "&image=" + encodeURIComponent(image)) + onData("&");
                    const got = await bin("/api/notebooks/" + encodeURIComponent(nbId) + "/embedding/coords?" + q);
                    S.coords.set(image, { xy: got.arrays.xy, extent: got.meta.extent, yDown: got.meta.y_down !== false });
                }
                if (mine !== S.seq) return;
                const c = S.coords.get(image);
                gl.setPoints(c.xy, c.extent, c.yDown);
                mapWait.hidden = true;
                syncImage();
                recolor();
                await loadOutlines(image, mine);
            } catch (err) {
                if (mine !== S.seq) return;
                mapWait.textContent = err.message;
            }
        }

        async function loadOutlines(image, mine) {
            if (!S.loaded.has(image)) {
                const hit = ledgerHit(L.outlines, image);
                const found = hit ? hit.outlines : await outlinesOf(image);
                const project = found.project;
                found.features.forEach((f) => S.outlines.set(project + "|" + f.id, f));
                (found.categories || []).forEach((c) => { if (!S.colors.has(c.label)) S.colors.set(c.label, c.color); });
                S.loaded.add(image);
            }
            if (mine !== S.seq) return;
            paintSide();
            recolor();
            paintInk();
            if (!S.counts.has(image)) {
                const supported = S.setup.supports && S.setup.supports.region_counts;
                try {
                    if (supported) {
                        S.counts.set(image, await countsOf(image));
                    } else {
                        // Without hl.rois.count: the same centre rule over the outlines drawn here.
                        const xy = S.coords.get(image).xy;
                        const cells = {};
                        S.byKey.forEach((r) => {
                            const g = (S.outlines.get(r.key) || {}).geometry;
                            if (r.image === image && g) cells[r.id] = G().countInside(xy, g);
                        });
                        S.counts.set(image, cells);
                    }
                } catch (err) { S.counts.set(image, {}); }
                if (S.view === "list") paintSide();
            }
        }

        /** Cells coloured by the region they will be labelled with; the focused region's in gold. */
        function recolor() {
            const c = S.coords.get(S.image);
            if (!gl || !c) return;
            const count = c.xy.length >> 1;
            const here = rows().filter((r) => r.image === S.image && r.geometry);
            const by = S.colorBy && S.colorData.get(S.colorBy);
            const colors = by && by.values.length === count ? columnColors(by, count) : new Uint8Array(count * 4);
            if (!by) for (let i = 0; i < count; i += 1) colors.set(REST, i * 4);
            // Coloured by a column, the regions are their outlines; else their cells take the region's colour.
            if (!by) here.filter(onMap).forEach((r) => {
                const m = G().mask(c.xy, r.geometry);
                const [cr, cg, cb] = rgb(tint(r));
                for (let i = 0; i < count; i += 1) {
                    if (m[i]) { colors[i * 4] = cr; colors[i * 4 + 1] = cg; colors[i * 4 + 2] = cb; colors[i * 4 + 3] = 235; }
                }
            });
            // The Opacity set in the display card, on the dots and the mask alike.
            const k = look.opacity;
            if (k < 1) for (let i = 3; i < colors.length; i += 4) colors[i] = Math.round(colors[i] * k);
            gl.setColors(colors);
            paintMaskCells(colors);
            const focused = here.find((r) => r.key === S.focus);
            const flags = new Uint8Array(count);
            if (focused) {
                const m = G().mask(c.xy, focused.geometry);
                for (let i = 0; i < count; i += 1) if (m[i]) flags[i] = by ? 1 : 2;
            }
            // Coloured by a column, the picked ROI's cells keep that color and the others fade: what is in it reads.
            gl.setStyle({ selOwn: Boolean(by), rest: by ? 0.18 : 0.28 });
            gl.setFlags(flags, Boolean(focused));
            if (by && keyOf !== keyTag()) paintKey(by.meta);
            paintStatus();
        }

        /** Every cell's colour from a column: a group's colour, or the ramp over a marker's 1st-99th percentile. */
        function columnColors(by, count) {
            const out = new Uint8Array(count * 4);
            const none = [201, 206, 216];
            const v = by.values, meta = by.meta;
            if (meta.kind === "category") {
                const table = (meta.colors || []).map((x) => rgb(x));
                const off = new Uint8Array(65536);
                hiddenOf(S.colorBy).forEach((code) => { off[code] = 1; });
                for (let i = 0, o = 0; i < count; i += 1, o += 4) {
                    const code = v[i];
                    if (off[code]) continue;   // alpha 0: not drawn
                    const col = code === 0xFFFF ? none : table[code] || none;
                    out[o] = col[0]; out[o + 1] = col[1]; out[o + 2] = col[2]; out[o + 3] = code === 0xFFFF ? 110 : 225;
                }
                return out;
            }
            const [lo, hi] = meta.range || [0, 1];
            const span = hi > lo ? hi - lo : 1;
            const lut = CM().lut(S.cmap);
            for (let i = 0, o = 0; i < count; i += 1, o += 4) {
                const x = v[i];
                if (!(x === x)) { out[o] = none[0]; out[o + 1] = none[1]; out[o + 2] = none[2]; out[o + 3] = 90; continue; }
                const k = Math.max(0, Math.min(255, Math.round(((x - lo) / span) * 255))) * 3;
                out[o] = lut[k]; out[o + 1] = lut[k + 1]; out[o + 2] = lut[k + 2]; out[o + 3] = 225;
            }
            return out;
        }

        /** The marker's colour map: the cells, the key and the menu's ramps follow; kept for next time. */
        function setCmap(name) {
            const next = CM().name(name);
            if (next === S.cmap) return;
            S.cmap = next;
            writeCmap(next);
            paintDock();
            recolor();
        }

        async function setColorBy(column, opts) {
            S.colorBy = column || "";
            const quiet = Boolean(opts && opts.quiet);
            if (!quiet) writeColor(nbId, S.colorBy);
            const mine = ++S.colorSeq;
            if (S.colorBy && !S.colorData.has(S.colorBy)) {
                paintDock(true);
                try {
                    const got = await bin("/api/notebooks/" + encodeURIComponent(nbId) + "/embedding/color?column=" + encodeURIComponent(S.colorBy) + onData("&"));
                    S.colorData.set(S.colorBy, { meta: got.meta, values: got.arrays.values });
                    if (S.colorData.size > 6) S.colorData.delete(S.colorData.keys().next().value);
                } catch (err) {
                    if (mine !== S.colorSeq) return;
                    // A kept column the data no longer has: the map is coloured by its ROIs, and the choice is forgotten.
                    if (quiet) writeColor(nbId, "");
                    else ws.toast(err.message);
                    S.colorBy = "";
                }
            }
            if (mine !== S.colorSeq) return;
            paintDock();
            recolor();
        }

        function setPoint(v) {
            S.point = Math.max(0.3, Math.min(3, v));
            writePoint(S.point);
            if (gl) gl.setStyle({ scale: S.point });
        }

        // -- the dock under the map: colour by (left), point size (right) ------------------------------------------
        let picker = null;
        let cmapStrip = null;
        let cmapBlock = null;
        // The picker cannot pick an empty value: colouring by the ROIs themselves has a name of its own.
        const BY_ROI = "__rois__";
        function paintDock(loading) {
            if (!S.setup) return;
            const c = (S.info && S.info.columns) || {};
            const image = (S.info && S.info.image_column) || null;
            if (!picker && window.ScimapPicker) {
                picker = window.ScimapPicker.create({ theme: "light", ariaLabel: "Color cells by", title: "Color by",
                    className: "sm-rg-pick", searchPlaceholder: "Search columns and markers", accordion: true, menuWidth: 260,
                    emptyText: "No column matches", icon: icon("layers", "xs"), onChange: (v) => setColorBy(v === BY_ROI ? "" : v) });
            }
            if (picker) {
                picker.setGroups([
                    { title: null, items: [{ value: BY_ROI, label: "ROIs" }] },
                    { title: "Labels", items: (c.labels || []).map((v) => ({ value: v, label: v, mono: true })) },
                    { title: "Metadata", items: (c.metadata || []).filter((v) => v !== image || !S.single)
                        .map((v) => ({ value: v, label: v, mono: true })) },
                    { title: "Markers", items: (c.markers || []).map((v) => ({ value: v, label: v, mono: true,
                        ramp: CM().stops(S.cmap) })) },
                ].filter((g) => g.items.length));
                picker.setValue(S.colorBy || BY_ROI);
            }
            // Color by in the bar above the map, as on View data's Spatial tab.
            if (picker && picker.root.parentNode !== colorSlot) colorSlot.replaceChildren(picker.root);
            const by = S.colorBy && S.colorData.get(S.colorBy);
            paintKey(loading ? null : by ? by.meta : null, loading);
            if (!barSize.firstChild) {
                // The viewer's own slider (core views/slider.js): its rail, thumb, halo and typeable number.
                const mount = h("div.sm-rg-slider");
                // A marker's colour map under it, only while a marker colours the cells.
                cmapStrip = CM().strip({ value: S.cmap, onChange: (name) => setCmap(name) });
                cmapBlock = h("div.sm-rg-cmap", { hidden: true }, h("span.sm-rg-docktitle", null, "Color map"), cmapStrip.node);
                // Opacity under Point size, as the other maps' display cards have it.
                const fade = h("div.sm-rg-slider");
                barSize.append(h("span.sm-rg-docktitle", null, "Point size"), mount, h("span.sm-rg-docktitle", null, "Opacity"), fade, cmapBlock);
                const setLook = (v) => { look.opacity = Math.max(0.1, Math.min(1, v)); writeLook(look); recolor(); };
                if (typeof window.PlexoraSlider === "function") {
                    new window.PlexoraSlider(fade, { min: 0.1, max: 1, step: 0.05, value: look.opacity, decimals: 2, unit: "",
                        ariaLabel: "Opacity", onInput: (v) => setLook(Number(v)), onChange: (v) => setLook(Number(v)) });
                } else {
                    const range = h("input.sm-rg-range", { type: "range", min: "0.1", max: "1", step: "0.05", value: String(look.opacity),
                        "aria-label": "Opacity" });
                    range.addEventListener("input", () => setLook(parseFloat(range.value)));
                    fade.append(range);
                }
                if (typeof window.PlexoraSlider === "function") {
                    new window.PlexoraSlider(mount, { min: 0.3, max: 3, step: 0.1, value: S.point, decimals: 1, unit: "×",
                        ariaLabel: "Point size", onInput: (v) => setPoint(Number(v)), onChange: (v) => setPoint(Number(v)) });
                } else {
                    const range = h("input.sm-rg-range", { type: "range", min: "0.3", max: "3", step: "0.1", value: String(S.point),
                        "aria-label": "Point size" });
                    range.addEventListener("input", () => setPoint(parseFloat(range.value)));
                    mount.append(range);
                }
            }
            cmapStrip.set(S.cmap);
            cmapBlock.hidden = !(by && by.meta && by.meta.kind !== "category") || Boolean(loading);
        }

        /** The groups of a column turned off on the map, kept per column while the sheet is open. */
        function hiddenOf(column) {
            if (!S.hidden) S.hidden = new Map();
            if (!S.hidden.has(column)) S.hidden.set(column, new Set());
            return S.hidden.get(column);
        }

        /** The colour key beside the map: View data's (ScimapEmbed.fillLegend) -- each group with its
         *  swatch, count and share, a click hides or shows it, Alt-click shows it alone; a marker's
         *  low-to-high ramp. */
        let keyFolded = false;
        // What the key counted last: the image on the map, and the ROI picked on it.
        let keyOf = null;
        const picked = () => rows().find((r) => r.key === S.focus && r.image === S.image && r.geometry);
        const keyTag = () => [S.colorBy, S.image, S.coords.has(S.image), S.focus, (picked() || {}).cells].join("\0");
        /** The key's counts: the cells of the ROI picked, else of the image on the map (never those of images that are
         *  not shown), as {counts, total, name}; null when the map holds every cell the column has. */
        function keyHere(size) {
            const by = S.colorData.get(S.colorBy), xy = (S.coords.get(S.image) || {}).xy;
            if (!by || !xy || by.values.length * 2 !== xy.length) return null;
            const r = picked();
            const counted = G().countCodes(xy, by.values, size, r ? r.geometry : null);
            return r || counted.total < by.values.length ? Object.assign(counted, { name: r ? label(r) : S.image }) : null;
        }
        function paintKey(meta, loading) {
            keyOf = meta && !loading ? keyTag() : null;
            keyNode.textContent = "";
            keyNode.className = "sm-emb-legend";
            const shown = Boolean(meta) || Boolean(loading);
            keyNode.hidden = !shown;
            keyCol.hidden = !shown;
            if (loading) { keyNode.append(h("span.sm-spin")); return; }
            if (!meta) return;
            const Embed = window.ScimapEmbed;
            if (meta.kind === "category" && Embed && Embed.fillLegend) {
                const cats = meta.categories || [];
                const off = hiddenOf(S.colorBy);
                const total = (meta.counts || []).reduce((a, b) => a + (b || 0), 0) + (meta.missing || 0);
                keyNode.classList.toggle("is-collapsed", keyFolded);
                Embed.fillLegend(keyNode, Object.assign({ column: S.colorBy }, meta), {
                    n: total, hidden: off, collapsed: keyFolded, here: keyHere(cats.length),
                    onFold: () => { keyFolded = !keyFolded; paintKey(meta); },
                    onAll: (codes) => { off.clear(); codes.filter((c) => c < cats.length).forEach((c) => off.add(c)); paintKey(meta); recolor(); },
                });
                keyNode.onclick = (e) => {
                    const row = e.target.closest(".sm-emb-legend-row");
                    const code = row ? Number(row.dataset.code) : -1;
                    if (!(code >= 0 && code < cats.length)) return;
                    if (e.altKey) {
                        const only = off.size === cats.length - 1 && !off.has(code);
                        off.clear();
                        if (!only) cats.forEach((_, k) => { if (k !== code) off.add(k); });
                    } else if (off.has(code)) off.delete(code);
                    else off.add(code);
                    paintKey(meta);
                    recolor();
                };
                return;
            }
            const fmt = (x) => Math.abs(x) >= 100 ? Math.round(x).toString() : Number(x.toPrecision(3)).toString();
            keyNode.classList.add("is-scale");
            keyNode.onclick = null;
            keyNode.append(h("span.sm-emb-scale-name", null, S.colorBy),
                h("span.sm-emb-scale-end", null, fmt(meta.range[0])),
                h("span.sm-emb-ramp", { "data-cmap": S.cmap, style: { background: CM().gradient(S.cmap) } }),
                h("span.sm-emb-scale-end", null, fmt(meta.range[1])));
        }

        function focusRegion(r) {
            S.focus = r.key;
            const go = () => {
                recolor();
                paintInk();
                paintSide();
                const fresh = rows().find((x) => x.key === r.key);
                if (fresh && fresh.geometry) zoomTo(fresh.geometry);
            };
            if (r.image !== S.image) showImage(r.image).then(go);
            else go();
        }

        function zoomTo(geometry) {
            const b = G().bounds(geometry);
            if (!b || !gl) return;
            const w = glCanvas.clientWidth || 1, hh = glCanvas.clientHeight || 1;
            if (tissue) {
                // Screen pixels per image pixel that fit the ROI in 55% of the map.
                const [ax, , ay] = tissue.frame.transform;
                const per = Math.min(w * 0.55 / Math.max(1e-9, (b[2] - b[0]) * Math.abs(ax)), hh * 0.55 / Math.max(1e-9, (b[3] - b[1]) * Math.abs(ay)));
                tissue.camera.focusData((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, Math.min(16, per));
                return;
            }
            const span = gl.unitsPerPixel() * gl.view.zoom;
            const need = Math.max((b[2] - b[0]) / (w * 0.55), (b[3] - b[1]) / (hh * 0.55), span / 400);
            gl.animateTo({ cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, zoom: Math.min(60, Math.max(0.5, span / need)) }, 260);
        }

        function paintInk() {
            if (!gl) return;
            const dpr = window.devicePixelRatio || 1;
            const w = Math.max(1, Math.round(stage.clientWidth * dpr)), hh = Math.max(1, Math.round(stage.clientHeight * dpr));
            if (ink.width !== w || ink.height !== hh) { ink.width = w; ink.height = hh; }
            const g = ink.getContext("2d");
            g.setTransform(dpr, 0, 0, dpr, 0, 0);
            g.clearRect(0, 0, w, hh);
            if (!S.coords.has(S.image)) return;
            const trace = (geometry) => {
                g.beginPath();
                G().rings(geometry).forEach((ring) => {
                    ring.forEach(([x, y], i) => {
                        const [sx, sy] = gl.toScreen(x, y);
                        if (i) g.lineTo(sx, sy); else g.moveTo(sx, sy);
                    });
                    g.closePath();
                });
            };
            // A ROI that is turned off is gone from the map: no colour, no outline.
            const here = rows().filter((r) => r.image === S.image && r.geometry && onMap(r));
            here.sort((a, b) => Number(a.key === S.focus) - Number(b.key === S.focus));
            here.forEach((r) => {
                const color = tint(r);
                const strong = r.key === S.focus || r.key === S.hover;
                const shape = S.editing && S.editing.key === r.key ? S.editing.geometry : r.geometry;
                trace(shape);
                g.setLineDash(r.used ? (r.kind === "stored" ? [] : [6, 4]) : [3, 4]);
                if (r.used) {
                    g.globalAlpha = strong ? 0.16 : 0.07;
                    g.fillStyle = color;
                    g.fill("evenodd");
                }
                g.globalAlpha = r.used ? 1 : 0.55;
                g.lineWidth = strong ? 2.6 : 1.6;
                g.strokeStyle = r.used ? color : "#8a94a6";
                g.stroke();
                g.globalAlpha = 1;
                g.setLineDash([]);
                if (strong || r.kind !== "stored") labelAt(g, Object.assign({}, r, { geometry: shape }), color);
            });
            // The picked ROI's corners, with Select: each one a handle, as the viewer draws them.
            const editing = editable();
            if (editing) {
                const ring = (S.editing && S.editing.key === editing.key ? S.editing.geometry : editing.geometry).coordinates[0];
                const color = tint(editing);
                ring.slice(0, -1).forEach(([x, y]) => {
                    const [sx, sy] = gl.toScreen(x, y);
                    g.beginPath();
                    g.arc(sx, sy, 4.5, 0, Math.PI * 2);
                    g.fillStyle = "#ffffff";
                    g.strokeStyle = color;
                    g.lineWidth = 1.6;
                    g.fill();
                    g.stroke();
                });
            }
            // A file being placed: its outlines, dashed, before they are added.
            if (S.view === "import") {
                W.files.forEach((f) => {
                    if (f.image !== S.image || !f.preview) return;
                    f.regions.forEach((r) => {
                        if (!f.ticked.has(r.id)) return;
                        trace(G().transform(r.outline, f.preview.matrix));
                        g.setLineDash([5, 4]);
                        g.lineWidth = 1.6;
                        g.strokeStyle = (f.preview.off || []).includes(r.id) ? "#d64545" : "#0284c7";
                        g.stroke();
                        g.setLineDash([]);
                    });
                });
            }
            // Magic select's outline being made, and its clicks (kept green, taken away red).
            if (S.magic && S.magic.image === S.image && magicReady()) {
                if (S.magic.geometry) {
                    trace(S.magic.geometry);
                    g.fillStyle = "rgba(2, 132, 199, 0.16)";
                    g.fill("evenodd");
                    g.setLineDash(S.magicBusy ? [5, 4] : []);
                    g.strokeStyle = "#0284c7";
                    g.lineWidth = 2;
                    g.stroke();
                    g.setLineDash([]);
                }
                S.magic.session.shown(S.magicBusy).forEach((pt) => {
                    const [dx, dy] = fromPixel([pt.x, pt.y]);
                    const [sx, sy] = gl.toScreen(dx, dy);
                    g.beginPath();
                    g.arc(sx, sy, 5, 0, Math.PI * 2);
                    g.fillStyle = pt.label ? "#16a34a" : "#dc2626";
                    g.strokeStyle = "#ffffff";
                    g.lineWidth = 1.6;
                    g.fill();
                    g.stroke();
                });
            }
            // A closed shape waiting for its name.
            if (S.pending) {
                trace(S.pending);
                g.fillStyle = "rgba(2, 132, 199, 0.12)";
                g.fill("evenodd");
                g.strokeStyle = "#0284c7";
                g.lineWidth = 2;
                g.stroke();
            }
            // Magic select's paint: a broad soft brush laid over the object (red when it takes away), as the viewer's.
            if (S.drawing && S.drawing.kind === "paint" && S.drawing.path.length) {
                g.save();
                g.beginPath();
                S.drawing.path.forEach(([x, y], i) => {
                    const [sx, sy] = gl.toScreen(x, y);
                    if (i) g.lineTo(sx, sy); else { g.moveTo(sx, sy); g.lineTo(sx + 0.01, sy); }
                });
                g.lineCap = "round";
                g.lineJoin = "round";
                g.globalAlpha = 0.45;
                g.strokeStyle = S.drawing.remove ? "#ef4444" : "#38bdf8";
                g.lineWidth = 26;
                g.stroke();
                g.restore();
            } else if (S.drawing && S.drawing.path.length) {
                g.beginPath();
                S.drawing.path.forEach(([x, y], i) => {
                    const [sx, sy] = gl.toScreen(x, y);
                    if (i) g.lineTo(sx, sy); else g.moveTo(sx, sy);
                });
                if (S.drawing.kind === "polygon" && S.drawing.pointer) {
                    const [px, py] = gl.toScreen(S.drawing.pointer[0], S.drawing.pointer[1]);
                    g.lineTo(px, py);
                }
                if (S.drawing.kind === "rect") g.closePath();
                g.lineWidth = 2;
                g.strokeStyle = "#1d2939";
                g.setLineDash(S.drawing.kind === "polygon" ? [] : [5, 3]);
                g.stroke();
                g.setLineDash([]);
                if (S.drawing.kind === "polygon") {
                    S.drawing.path.forEach(([x, y], i) => {
                        const [sx, sy] = gl.toScreen(x, y);
                        g.beginPath();
                        g.arc(sx, sy, i === 0 ? 5 : 3, 0, Math.PI * 2);
                        g.fillStyle = i === 0 ? "#ffffff" : "#1d2939";
                        g.strokeStyle = "#1d2939";
                        g.lineWidth = 1.5;
                        g.fill();
                        g.stroke();
                    });
                }
            }
        }

        function labelAt(g, r, color) {
            const c = G().centre(r.geometry);
            if (!c) return;
            const [sx, sy] = gl.toScreen(c[0], c[1]);
            const text = label(r);
            g.font = "600 11.5px 'Source Sans Pro', 'Source Sans 3', system-ui, sans-serif";
            const wText = g.measureText(text).width;
            const pad = 6, hBox = 20;
            g.fillStyle = "rgba(255,255,255,0.94)";
            g.strokeStyle = color;
            g.lineWidth = 1;
            const x = sx - wText / 2 - pad - 5, y = sy - hBox / 2;
            if (g.roundRect) { g.beginPath(); g.roundRect(x, y, wText + pad * 2 + 10, hBox, 10); g.fill(); g.stroke(); }
            else { g.fillRect(x, y, wText + pad * 2 + 10, hBox); }
            g.fillStyle = color;
            g.beginPath();
            g.arc(x + pad + 2, sy, 3.5, 0, Math.PI * 2);
            g.fill();
            g.fillStyle = "#1d2939";
            g.textBaseline = "middle";
            g.fillText(text, x + pad + 10, sy + 0.5);
        }

        // -- the bars on the map ------------------------------------------------------------------------------------
        function paintBars() {
            imageSlot.replaceChildren();
            toolSlot.replaceChildren();
            if (!S.setup) return;
            if (!S.single) {
                // The notebook's image stepper (scimapImagePick.js), on this sheet's own image.
                const byName = new Map(S.setup.images.map((i) => [i.name, i]));
                const stepper = window.ScimapImagePick && window.ScimapImagePick.control({
                    choices: S.setup.images.map((i) => i.name), value: S.image, label: (v) => v,
                    tooltip: "The image the ROIs are drawn on",
                    hint: (v) => { const i = byName.get(v); return i && i.regions ? plural(i.regions, "ROI") : ""; },
                    onChange: (v) => showImage(v) });
                if (stepper) imageSlot.append(stepper);
            }
            paintDrawBar();
            toolSlot.append(
                h("button.sm-icon-btn", { type: "button", "aria-label": "Undo", "data-tooltip": W.undo.length ? "Undo " + W.undo[W.undo.length - 1].what + "  ⌘Z" : "Nothing to undo",
                    disabled: !W.undo.length || null, onclick: () => undoLast() }, icon("undo")),
                h("button.sm-icon-btn", { type: "button", "aria-label": "Redo", "data-tooltip": "Redo  ⇧⌘Z", disabled: !W.redo.length || null,
                    onclick: () => redoLast() }, icon("redo")),
            );
        }

        /** The other way to draw, on the image in the viewer: it opens where this map looks, with the image's
         *  channels as shown here (the share every map has; scimapViewerReturn.js applies the note once). */
        async function shareToViewer() {
            if (ws.askImageFirst && ws.askImageFirst(projectOf(S.image))) return;
            let frame = tissue ? tissue.frame : null;
            if (!frame && S.image) {
                try { frame = (await window.ScimapApi.tissueFrame(nbId, S.image, null, dataId())).frame; } catch (err) { frame = null; }
            }
            const note = window.ScimapEmbed && window.ScimapEmbed.viewNoteOf
                ? window.ScimapEmbed.viewNoteOf(gl, glCanvas, frame, tissue ? channels : null, null) : {};
            try {
                window.sessionStorage.setItem("plexora:scimap-handoff",
                    JSON.stringify(Object.assign({ project: projectOf(S.image), t: Date.now() }, note)));
            } catch (err) { /* the viewer opens where it was */ }
            window.ScimapRegions.drawInViewer(ws, null, S.image);
        }

        function setTool(tool) {
            if (tool === "magic" && !magicReady()) { ws.toast(magicWhy(), magicLink()); return; }
            S.tool = TOOLS.some((t) => t.id === tool) ? tool : "select";
            S.drawing = null;
            S.magic = null;
            showMagicBar(S.tool === "magic");
            if (S.tool === "magic") segmentApi();
            S.editing = null;
            stage.dataset.tool = S.tool;
            paintBars();
            paintStatus();
            paintInk();
        }

        // -- the drawing tools: the main viewer's own bar (core services/drawToolbar.js), at the top of the list ------
        // Select (a click picks an ROI, a drag on it moves it, a drag on a corner of the picked one moves that corner,
        // a drag elsewhere pans), Polygon, Freehand, Rectangle and Magic select, with the viewer's keys: V P F R E.
        const TOOLS = [
            { id: "select", icon: "hand", label: "Select  V" },
            { id: "polygon", icon: "polygon", label: "Polygon  P" },
            { id: "freehand", icon: "pen", label: "Freehand  F" },
            { id: "rectangle", icon: "square", label: "Rectangle  R" },
            { id: "magic", icon: "wand", label: "Magic select  E" },
        ];
        let drawBar = null;
        let drawBarLoad = null;
        /** The viewer page loads the bar; the notebook page loads it the first time the ROIs sheet opens. */
        function drawBarClass() {
            if (window.PlexoraDrawBar) return Promise.resolve(window.PlexoraDrawBar);
            if (!drawBarLoad) {
                drawBarLoad = new Promise((resolve) => {
                    const script = document.createElement("script");
                    // The version the viewer page loads (client/templates/index.html): a cached older bar has no Done.
                    script.src = (window.PLEXORA_BASE_URL || "") + "/client/src/js/services/drawToolbar.js?v=20261213_done";
                    script.onload = () => resolve(window.PlexoraDrawBar || null);
                    script.onerror = () => resolve(null);
                    document.head.append(script);
                });
            }
            return drawBarLoad;
        }
        // Magic select outlines what the image shows: offered over the Image overlay only.
        const noMagic = (id) => id === "magic" && !magicReady();
        function paintDrawBar() {
            if (drawBar) { renderDrawBar(); return; }
            drawBarClass().then((Bar) => {
                if (!Bar || drawBar || !sideCol.isConnected) return;
                drawBar = new Bar({ id: "sm_rg_draw_bar", buttonId: "sm_rg_draw_tool", label: "Drawing tools", tools: TOOLS,
                    host: drawHost, glyph: (name) => icon(FA_ICONS[name] || name, "sm"), onTool: (id) => setTool(id),
                    onDone: () => doneDrawing() });
                drawBar.show();
                renderDrawBar();
            });
        }
        // The bar names its own buttons in Font Awesome (not on this page): the notebook's icons for them.
        const FA_ICONS = { "fas fa-circle-plus": "plusCircle", "fas fa-circle-minus": "minusCircle", "fas fa-expand": "fit",
            "fas fa-paintbrush": "brush", "fas fa-xmark": "x", "far fa-square-plus": "squarePlus", "fas fa-arrow-pointer": "pointer",
            "fas fa-draw-polygon": "lasso", "fas fa-bezier-curve": "polygon", "fas fa-check": "check" };
        function renderDrawBar() {
            drawBar.render(S.tool, noMagic);
            showMagicBar(S.tool === "magic");
            const magic = drawBar.buttons && drawBar.buttons.magic;
            if (magic) magic.dataset.tooltip = magicReady() ? "Magic select  E" : magicWhy();
        }

        /**
         * Done, after the tools: finished drawing. A shape still waiting for its name -- a polygon with three corners
         * or more, a magic outline not yet an ROI -- opens the namer, as Enter does, and Done waits for it. Else
         * back to Select, with "Saved" on the button, or a note under the bar when the ROIs are kept on this sheet until
         * Review writes them (nothing here is written before Save, and kept work is called kept, never "unsaved").
         */
        function doneDrawing() {
            const poly = S.drawing && S.drawing.kind === "polygon" ? S.drawing : null;
            if (poly && poly.path.length >= 3) {
                polyDone(poly.path.slice());
                if (drawBar) drawBar.confirm("Name it to keep it", { warn: true });
                return;
            }
            if (S.magic && S.magic.geometry && !S.magic.roiKey) {
                magicName(S.magic);
                if (drawBar) drawBar.confirm("Name it to keep it", { warn: true });
                return;
            }
            S.redraw = null;
            setTool("select");
            if (!drawBar) return;
            if (S.setup && dirty(W, S.setup)) {
                drawBar.confirm("ROIs kept \u00b7 " + (S.setup.step ? "Review changes" : "Review and use") + " saves them");
            } else {
                drawBar.doneState("saved");
            }
        }

        function startRedraw(r) {
            S.redraw = r.key;
            if (r.image !== S.image) showImage(r.image);
            setTool("freehand");
        }

        function paintStatus() {
            if (S.tool === "magic") showMagicTarget();
            status.innerHTML = "";
            let text = null;
            if (S.redraw) {
                const r = rows().find((x) => x.key === S.redraw);
                text = [icon("lasso", "xs"), "Draw the new outline of ", h("strong", null, r ? label(r) : "the ROI"), h("span.sm-rg-key", null, "Esc cancels")];
            } else if (S.tool === "freehand") {
                text = [icon("pen", "xs"), "Drag around the cells of an ROI", h("span.sm-rg-key", null, "Space pans")];
            } else if (S.tool === "rectangle") {
                text = [icon("square", "xs"), "Drag from one corner to the other", h("span.sm-rg-key", null, "Space pans")];
            } else if (S.tool === "magic") {
                const how = { click: "Click the object", box: "Drag a box around the object", lasso: "Draw around the object",
                    polygon: S.drawing && S.drawing.magic ? "Click the first corner, or double-click, to close" : "Click corners around the object",
                    paint: "Paint over the object" }[S.magicTool];
                const what = { new: "for a new ROI", add: "to add it", remove: "to take it away" }[S.magicMode];
                const hint = how + " " + what + (S.magicMode === "new" ? "" : " · Shift swaps");
                text = [icon("wand", "xs"), S.magicBusy ? "Outlining…" : hint,
                    h("span.sm-rg-key", null, S.magic && S.magic.geometry && !S.magic.roiKey ? "Enter names it · Esc drops it"
                        : S.magic ? "Esc drops it" : "Space pans")];
            } else if (S.tool === "polygon") {
                text = [icon("polygon", "xs"), S.drawing ? "Click the first corner, or Enter, to close" : "Click the corners of an ROI",
                    h("span.sm-rg-key", null, "Backspace undoes a corner")];
            } else {
                const r = rows().find((x) => x.key === S.focus && x.image === S.image);
                if (r) text = [h("span.sm-rg-swatch", { style: { background: tint(r) } }), h("strong", null, label(r)),
                    r.cells !== undefined && r.cells !== null ? " · " + plural(r.cells, "cell") : ""];
            }
            status.hidden = !text;
            if (text) status.append(...text);
        }

        // -- pointer: pan, pick, lasso, polygon -------------------------------------------------------------------
        let press = null;
        let spaceHeld = false;
        const local = (e) => { const b = stage.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };

        stage.addEventListener("wheel", (e) => {
            if (!gl) return;
            e.preventDefault();
            const [x, y] = local(e);
            cam().zoomAt(x, y, Math.exp(-e.deltaY * 0.0015));
        }, { passive: false });

        /** The picked ROI when Select can reshape it: one outline of one ring (a polygon), drawn here or stored, not a
         *  quality-control region and not a file still being placed. */
        function editable() {
            if (S.tool !== "select") return null;
            const r = rows().find((x) => x.key === S.focus && x.image === S.image && onMap(x) && x.geometry);
            if (!r || r.qc || r.kind === "file" || isLocked(r)) return null;
            const g = r.geometry;
            return g && g.type === "Polygon" && g.coordinates.length === 1 ? r : null;
        }

        /** The corner of the picked ROI within reach of the pointer (9 screen pixels, as the viewer grabs), or -1. */
        function cornerAt(r, x, y) {
            const ring = r.geometry.coordinates[0];
            let best = -1, near = 9;
            for (let i = 0; i < ring.length - 1; i += 1) {
                const [sx, sy] = gl.toScreen(ring[i][0], ring[i][1]);
                const d = Math.hypot(sx - x, sy - y);
                if (d <= near) { near = d; best = i; }
            }
            return best;
        }

        /** The smallest ROI under the pointer: one drawn inside another stays pickable. */
        function roiAt(at) {
            const [dx, dy] = gl.toData(at[0], at[1]);
            return rows().filter((r) => r.image === S.image && r.geometry && onMap(r))
                .filter((r) => { const b = G().bounds(r.geometry); return b && dx >= b[0] && dx <= b[2] && dy >= b[1] && dy <= b[3]
                    && G().inside(dx, dy, G().rings(r.geometry)); })
                .sort((a, b) => G().area(a.geometry) - G().area(b.geometry))[0] || null;
        }

        function moved(geometry, dx, dy) {
            return { type: "Polygon", coordinates: geometry.coordinates.map((ring) => ring.map(([x, y]) => [x + dx, y + dy])) };
        }

        // -- magic select: core's PlexoraSegment (the viewer's), on this map's image ---------------------------------
        // A click outlines the object under it; more clicks add to that outline, Shift-clicks take away; a drag is a
        // box round the object and starts again. Enter keeps the outline (named as any shape), Esc drops it.
        let segmentLoad = null;
        function segmentApi() {
            if (window.PlexoraSegment) return Promise.resolve(window.PlexoraSegment);
            if (!segmentLoad) {
                segmentLoad = new Promise((resolve) => {
                    const script = document.createElement("script");
                    script.src = (window.PLEXORA_BASE_URL || "") + "/client/src/js/services/segmentService.js";
                    script.onload = () => resolve(window.PlexoraSegment || null);
                    script.onerror = () => { segmentLoad = null; resolve(null); };
                    document.head.append(script);
                });
            }
            return segmentLoad;
        }
        function magicReady() { return Boolean(tissue && tissue.frame && tissue.frame.transform); }
        /** Why Magic select is not offered: it outlines what the image shows, so it needs a picture under the cells
         *  (this image has none: why, and the link) or the Image overlay on. */
        function magicWhy() {
            const pic = pictureNow();
            return pic.picture === false ? "Magic select outlines what the image shows. " + pic.none
                : "Magic select outlines what the image shows: turn on Image overlay first.";
        }
        function magicLink() {
            const pic = pictureNow();
            return pic.picture === false && window.ScimapTissue.canLink(pic)
                ? { label: "Link an image…", run: () => window.ScimapTissue.askLink(pic) } : null;
        }
        const toPixel = (x, y) => { const [ax, bx, ay, by] = tissue.frame.transform; return { x: ax * x + bx, y: ay * y + by }; };
        const fromPixel = ([px, py]) => { const [ax, bx, ay, by] = tissue.frame.transform; return [(px - bx) / ax, (py - by) / ay]; };
        const toData = (g) => (g.type === "Polygon" ? { type: "Polygon", coordinates: g.coordinates.map((ring) => ring.map(fromPixel)) }
            : { type: "MultiPolygon", coordinates: g.coordinates.map((poly) => poly.map((ring) => ring.map(fromPixel))) });
        /** What the map shows, as the viewer's snapshot says it: the view in image pixels, and the channels on. */
        function magicSnapshot() {
            const f = tissue.frame;
            const a = gl.toData(0, 0), b = gl.toData(stage.clientWidth, stage.clientHeight);
            const p = toPixel(a[0], a[1]), q = toPixel(b[0], b[1]);
            const x0 = Math.max(0, Math.floor(Math.min(p.x, q.x))), y0 = Math.max(0, Math.floor(Math.min(p.y, q.y)));
            const x1 = Math.min(f.width, Math.ceil(Math.max(p.x, q.x))), y1 = Math.min(f.height, Math.ceil(Math.max(p.y, q.y)));
            const shown = tissue.channels().filter((c) => c.visible !== false).map((c) => {
                const out = { name: c.name };
                if (c.color) out.color = c.color;
                // The window the tiles are painted with: the person's, else the frame's starting one. The model sees the
                // contrast the person sees, so a channel brightened on screen is brightened for it too.
                const w = (f.windows || {})[c.name] || {};
                const lo = Number.isFinite(c.lo) ? c.lo : w.lo, hi = Number.isFinite(c.hi) ? c.hi : w.hi;
                if (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) out.range = [lo, hi];
                return out;
            });
            return { viewport: { x: x0, y: y0, width: Math.max(1, x1 - x0), height: Math.max(1, y1 - y0) }, channels: shown };
        }
        // Magic select's modes -- what a mark does: New ROI, Add to the picked ROI (or the outline in hand), Remove from
        // it -- and tools -- how it is made: Click, Box, Lasso, Polygon, Paint -- as the viewer's (roiTools.js). The tools
        // open beside the wand; the modes are words on the map, naming the ROI they change.
        const MAGIC_MODES = ["new", "add", "remove"], MAGIC_TOOLS = ["click", "box", "lasso", "polygon", "paint"];
        let magicBar = null;
        function setMagicMode(mode) {
            if (!MAGIC_MODES.includes(mode)) return;
            S.magicMode = mode;
            if (magicBar) magicBar.setMode(mode);
            stage.dataset.magic = mode;
            paintStatus();
        }
        function setMagicTool(tool) {
            if (!MAGIC_TOOLS.includes(tool)) return;
            if (S.drawing && S.drawing.magic) { S.drawing = null; paintInk(); }
            S.magicTool = tool;
            if (magicBar) magicBar.setTool(tool);
            stage.dataset.magicTool = tool;
            paintStatus();
        }
        /** Whether a mark made now takes away: Remove, or Add with Shift held. */
        const magicRemoving = (shift) => (S.magicMode === "remove" ? !shift : S.magicMode === "add" && shift);
        /** The ROI Add and Remove change, by name, on the mode strip. */
        function showMagicTarget() {
            if (!magicBar) return;
            const m = S.magic && S.magic.image === S.image ? S.magic : null;
            const sel = m && !m.roiKey ? null : magicSelected();
            const r = sel ? rows().find((x) => x.key === sel.id) : null;
            const name = r ? label(r) : m && m.geometry && !m.roiKey ? (m.name || "the new outline") : null;
            magicBar.setTarget(name);
            // The category at the head of the strip: the changed ROI's for Extend and Subtract, else the one a new
            // outline is named into (namer's default).
            const cat = (S.magicMode !== "new" && r && r.category) || (m && m.category) || W.lastCategory
                || ((S.setup.categories || []).find((c) => !c.qc) || {}).label || "";
            if (magicBar.setHead) magicBar.setHead(cat ? { words: cat, color: catTint(cat) } : {});
            // Add and Remove with nothing to change (the outline discarded, the ROI gone, nothing picked): back to New.
            if (!name && S.magicMode !== "new") setMagicMode("new");
        }
        function showMagicBar(on) {
            if (on && drawBar && !magicBar) {
                magicBar = drawBar.magicBars().show({ owner: sheet, mode: S.magicMode, tool: S.magicTool, modeHost: canvasBox,
                    onMode: (m) => setMagicMode(m), onTool: (t) => setMagicTool(t) });
                stage.dataset.magic = S.magicMode;
                stage.dataset.magicTool = S.magicTool;
                showMagicTarget();
            } else if (!on && magicBar) {
                magicBar.hide();
                magicBar = null;
                delete stage.dataset.magic;
                delete stage.dataset.magicTool;
            }
        }
        /** `d` screen pixels, in image pixels. */
        const imagePx = (d) => d / Math.max(1e-9, tissue ? tissue.pixelZoom() : 1);
        const pxGeometry = (g) => (g.type === "Polygon"
            ? { type: "Polygon", coordinates: g.coordinates.map((ring) => ring.map(([x, y]) => { const p = toPixel(x, y); return [p.x, p.y]; })) }
            : { type: "MultiPolygon", coordinates: g.coordinates.map((poly) => poly.map((ring) => ring.map(([x, y]) => { const p = toPixel(x, y); return [p.x, p.y]; }))) });
        const padded = (b, f) => { const pad = Math.max(b.width, b.height) * f;
            return { x: b.x - pad, y: b.y - pad, width: b.width + 2 * pad, height: b.height + 2 * pad }; };
        /** The same picture: the view moved less than 2% of its size. */
        function sameShot(a, b) {
            const va = a && a.viewport, vb = b && b.viewport;
            if (!va || !vb) return false;
            const tol = 0.02 * Math.max(va.width, va.height);
            return Math.abs(va.x - vb.x) <= tol && Math.abs(va.y - vb.y) <= tol && Math.abs(va.width - vb.width) <= tol
                && Math.abs(va.height - vb.height) <= tol && JSON.stringify(a.channels) === JSON.stringify(b.channels);
        }
        /** The picked ROI, as PlexoraSegment.plan wants it (image pixels), when magic select may refine it. */
        function magicSelected() {
            const r = rows().find((x) => x.key === S.focus && x.image === S.image && onMap(x) && x.geometry && !x.qc && x.kind !== "file");
            if (!r) return null;
            const g = pxGeometry(r.geometry);
            const b = G().bounds(g);
            if (!b) return null;
            return { id: r.key, locked: isLocked(r), geometry: g, bbox: { x: b[0], y: b[1], width: b[2] - b[0], height: b[3] - b[1] } };
        }

        /** A mark in image pixels -- a click (`point`), a box, a lasso or polygon (`box` + `clip`), a paint stroke
         *  (`stroke`): the mode says what it does (PlexoraSegment.plan), then the outline is asked for. */
        async function magicPrompt({ point = null, box = null, stroke = null, clip = null, shift = false } = {}) {
            const Seg = await segmentApi();
            if (!Seg) { ws.toast("Magic select could not be loaded."); return; }
            if (!magicReady() || S.tool !== "magic" || S.magicBusy) return;
            if (stroke && !stroke.length) return;
            const prompts = stroke || (point ? [point] : []);
            const shot = magicSnapshot();
            let m = S.magic && S.magic.image === S.image ? S.magic : null;
            if (m && m.roiKey && !rows().some((r) => r.key === m.roiKey)) m = null;
            // Panned or zoomed since: the model sees only the screen, so the marks so far are done with; the outline
            // they made is what the next ones change (`base`).
            if (m && !sameShot(m.shot, shot)) {
                m.session = new Seg.Session({ roiId: m.session.roiId, bbox: m.session.bbox, op: "stale" });
                m.shot = shot;
            }
            // An outline in hand, not yet added, is what Add and Remove change, whatever ROI is picked.
            const selected = m && !m.roiKey && m.geometryPx ? null : magicSelected();
            const held = m && m.session.roiId ? m.session : null;
            const plan = Seg.plan({ mode: S.magicMode, tool: S.magicTool, shift, selected,
                session: held ? { roiId: held.roiId, bbox: held.bbox, op: held.op } : null, canCreate: true });
            const marks = { stroke: Boolean(stroke) };
            switch (plan.kind) {
                case "locked":
                    ws.toast("That ROI is locked. Unlock it to change it.");
                    return;
                case "needTarget":
                    ws.toast("Pick an ROI to " + (plan.op === "remove" ? "subtract from" : "extend") + ", or add one.");
                    return;
                case "new":
                    m = { session: new Seg.Session({ roiId: "new", box, clip }), image: S.image, shot, roiKey: null, geometry: null, geometryPx: null };
                    m.session.addMany(prompts, 1, marks);
                    break;
                case "add":
                case "remove": {
                    if (plan.more) { m.session.addMany(prompts, 1, marks); break; }
                    // What is marked is outlined by itself; the server merges it into (or out of) the whole outline.
                    const mine = m && m.session.roiId === plan.roiId && m.geometryPx ? m : null;
                    const target = mine ? null : (selected && selected.id === plan.roiId ? selected : null);
                    const base = mine ? mine.geometryPx : target && target.geometry;
                    const bbox = mine ? mine.session.bbox : target && target.bbox;
                    if (!base || !bbox) return;
                    m = { session: new Seg.Session({ roiId: plan.roiId, bbox, box, clip, base, op: plan.kind }), image: S.image, shot,
                        roiKey: mine ? mine.roiKey : target.id, geometry: mine ? mine.geometry : null, geometryPx: base,
                        name: mine ? mine.name : undefined, category: mine ? mine.category : undefined };
                    m.session.addMany(prompts, 1, marks);
                    break;
                }
                default:
                    return;
            }
            S.magic = m;
            magicSend(Seg, m);
        }
        async function magicSend(Seg, m) {
            S.magicBusy = true;
            if (magicBar) magicBar.setBusy(true);
            paintStatus();
            paintInk();
            let answer = null;
            try {
                answer = await Seg.point({ datasource: tissue.frame.project, points: m.session.points,
                    box: m.session.box || undefined, snapshot: m.shot, simplifyPx: imagePx(0.75), base: m.session.base || undefined,
                    op: m.session.op, clip: m.session.clip || undefined,
                    usePrevious: m.session.refining, maskGeometry: m.session.seed || undefined,
                    retry: () => { if (S.magic === m && S.tool === "magic") magicSend(Seg, m); } });
            } finally {
                S.magicBusy = false;
                if (magicBar) magicBar.setBusy(false);
            }
            if (S.magic !== m) return;
            const drop = () => {
                m.session.undo();
                if (!m.geometry && !m.roiKey && !m.session.points.length) S.magic = null;
                paintStatus();
                paintInk();
            };
            if (!answer || answer.ok === false) {
                if (answer && answer.kind === "setup") { paintStatus(); return; }   // the setup window says it
                ws.toast(answer && answer.kind === "busy" ? "One moment: still outlining the last click."
                    : (answer && answer.message) || "Magic select failed.");
                return drop();
            }
            const flags = answer.flags || {};
            if (flags.too_large) { ws.toast("That covers most of the screen: zoom in for a tighter outline."); return drop(); }
            if (!answer.geometry || flags.empty) { ws.toast("Nothing found there. Click nearer its middle, or drag a box around it."); return drop(); }
            const geometry = tidyMagic(toData(answer.geometry));
            m.session.absorb(answer);
            m.geometryPx = answer.geometry;
            if (m.roiKey) {
                const r = rows().find((x) => x.key === m.roiKey);
                if (!r) { S.magic = null; paintInk(); return; }
                if (isLocked(r)) { ws.toast("That ROI is locked. Unlock it to reshape it."); return drop(); }
                S.focus = r.key;
                reshape(r, geometry);
            } else {
                m.geometry = geometry;
                // A new outline drawn: the next mark adds to it (the mode strip says so).
                if (m.session.op === "new") setMagicMode("add");
            }
            // At this zoom the image is read in a window round the click, smaller than the screen: what runs to its
            // edge is cut there.
            if (flags.capped_view && flags.touches_edge) ws.toast("Zoom in for a tighter outline: at this zoom magic select sees only part of the screen.");
            else if (flags.touches_edge) ws.toast("Part of it runs off the screen: zoom out and click again for all of it.");
            paintStatus();
            paintInk();
            if (!m.roiKey) magicName(m);
        }
        /** One ring, tidied as a freehand line is (as few corners as a hand-drawn one); holes and parts kept. */
        function tidyMagic(g) {
            if (g.type !== "Polygon" || g.coordinates.length !== 1) return g;
            return G().polygon(g.coordinates[0].slice(0, -1), gl.unitsPerPixel() * 0.75) || g;
        }
        /** The new outline's form (name, category, Add ROI), open beside it as every drawn shape's is; clicks on the
         *  map go on refining it, and the form comes back with what was typed. */
        function magicName(m) {
            if (!m || !m.geometry || m.roiKey) return;
            if (document.querySelector(".sm-rg-namer")) UI().close();
            namer(m.geometry, { magic: m });
        }
        function magicBack() {
            const m = S.magic;
            if (!m) return;
            m.session.undo();
            if (!m.session.points.length && !m.session.box) {
                // An extension with nothing left of it: the outline as it was before it.
                const base = m.session.base;
                if (base) {
                    const geometry = tidyMagic(toData(base));
                    const r = m.roiKey ? rows().find((x) => x.key === m.roiKey) : null;
                    if (r) reshape(r, geometry); else if (!m.roiKey) m.geometry = geometry;
                    m.geometryPx = base;
                    if (!m.roiKey) { paintInk(); paintStatus(); magicName(m); return; }
                }
                S.magic = null; paintInk(); paintStatus(); return;
            }
            segmentApi().then((Seg) => Seg && magicSend(Seg, m));
        }

        // -- export: every ROI in the list as GeoJSON, in the cells' coordinates ---------------------------------------
        function exportGeojson() {
            const features = rows().filter((r) => r.geometry).map((r) => ({ type: "Feature", geometry: r.geometry,
                // `classification` and `objectType` as QuPath writes them: the import reads a file without a
                // Plexora member as QuPath's, and took every ROI back with no category.
                properties: { name: label(r), category: r.category, color: tint(r), image: r.image,
                    objectType: "annotation", classification: r.category ? { name: r.category } : undefined,
                    cells: r.cells === undefined ? null : r.cells, locked: isLocked(r), used: Boolean(r.used),
                    state: r.kind === "draft" ? "new" : r.kind === "file" ? "not imported yet" : r.edited ? "edited" : "saved" } }));
            if (!features.length) { ws.toast("No outlines to export yet."); return; }
            const doc = { type: "FeatureCollection", name: "ROIs", coordinates: "the cells' X and Y, as in the data", features };
            const blob = new Blob([JSON.stringify(doc, null, 1)], { type: "application/geo+json" });
            const a = h("a", { href: URL.createObjectURL(blob), download: (((ws.view || {}).notebook || {}).title || "notebook").replace(/[^\w.-]+/g, "_") + "_rois.geojson" });
            document.body.append(a);
            a.click();
            setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
            ws.toast("Exported " + plural(features.length, "ROI") + " as GeoJSON.");
        }

        stage.addEventListener("pointerdown", (e) => {
            if (!gl || !S.coords.has(S.image)) return;
            if (e.button !== 0 && e.button !== 1) return;
            stage.focus({ preventScroll: true });
            const [x, y] = local(e);
            const pan = e.button === 1 || spaceHeld;
            const magicPoly = S.tool === "magic" && S.magicTool === "polygon" && magicReady();
            if (!pan && (S.tool === "polygon" || magicPoly)) {
                const p = gl.toData(x, y);
                if (!S.drawing) S.drawing = { kind: "polygon", path: [p], magic: magicPoly, shift: e.shiftKey };
                else {
                    const [fx, fy] = gl.toScreen(S.drawing.path[0][0], S.drawing.path[0][1]);
                    if (S.drawing.path.length >= 3 && Math.hypot(fx - x, fy - y) < 9) { polyDone(S.drawing.path.slice()); return; }
                    S.drawing.path.push(p);
                }
                paintInk();
                paintStatus();
                return;
            }
            stage.setPointerCapture(e.pointerId);
            press = { x, y, sx: x, sy: y, moved: false, kind: "pan" };
            if (pan) return;
            if (S.tool === "freehand") {
                press.kind = "freehand";
                S.drawing = { kind: "lasso", path: [gl.toData(x, y)] };
            } else if (S.tool === "rectangle") {
                press.kind = "rectangle";
                const p = gl.toData(x, y);
                S.drawing = { kind: "rect", start: p, path: [p, p, p, p] };
            } else if (S.tool === "magic" && magicReady()) {
                // Box: a drag is the box. Lasso: a drag round the object. Paint: a drag over it. Click: a click is a
                // point and a drag pans, so moving round never needs a tool change.
                press.shift = e.shiftKey;
                if (S.magicTool === "box") {
                    press.kind = "magicBox";
                    press.start = gl.toData(x, y);
                } else if (S.magicTool === "lasso" || S.magicTool === "paint") {
                    press.kind = "magicStroke";
                    press.stroke = S.magicTool;
                    S.drawing = { kind: S.magicTool === "paint" ? "paint" : "lasso", path: [gl.toData(x, y)],
                        remove: magicRemoving(e.shiftKey) };
                } else {
                    press.magicClick = true;
                }
            } else if (S.tool === "select") {
                const r = editable();
                const corner = r ? cornerAt(r, x, y) : -1;
                if (r && corner >= 0) {
                    press.kind = "corner";
                    press.roi = r;
                    press.corner = corner;
                } else {
                    const hit = roiAt([x, y]);
                    const g = hit && hit.geometry;
                    if (hit && !hit.qc && hit.kind !== "file" && !isLocked(hit) && g && g.type === "Polygon") {
                        press.kind = "move";
                        press.roi = hit;
                        press.origin = gl.toData(x, y);
                    }
                }
            }
        });

        stage.addEventListener("pointermove", (e) => {
            if (!gl) return;
            const [x, y] = local(e);
            if (S.drawing && S.drawing.kind === "polygon") { S.drawing.pointer = gl.toData(x, y); paintInk(); }
            if (!press) {
                // The corners of the picked ROI take the pointer: the cursor says so.
                const r = editable();
                stage.classList.toggle("is-corner", Boolean(r && cornerAt(r, x, y) >= 0));
                return;
            }
            if (Math.hypot(x - press.sx, y - press.sy) > 3) press.moved = true;
            if (press.kind === "freehand") {
                const last = S.drawing.path[S.drawing.path.length - 1];
                const p = gl.toData(x, y);
                const [lx, ly] = gl.toScreen(last[0], last[1]);
                if (Math.hypot(lx - x, ly - y) >= 2) { S.drawing.path.push(p); paintInk(); }
            } else if (press.kind === "magicStroke") {
                const last = S.drawing.path[S.drawing.path.length - 1];
                const [lx, ly] = gl.toScreen(last[0], last[1]);
                if (Math.hypot(lx - x, ly - y) >= 2) { S.drawing.path.push(gl.toData(x, y)); paintInk(); }
            } else if (press.kind === "magicBox") {
                if (!press.moved) return;
                const [ax, ay] = press.start;
                const [bx, by] = gl.toData(x, y);
                S.drawing = { kind: "rect", start: press.start, path: [[ax, ay], [bx, ay], [bx, by], [ax, by]] };
                paintInk();
            } else if (press.kind === "rectangle") {
                const [ax, ay] = S.drawing.start;
                const [bx, by] = gl.toData(x, y);
                S.drawing.path = [[ax, ay], [bx, ay], [bx, by], [ax, by]];
                paintInk();
            } else if (press.kind === "corner") {
                if (!press.moved) return;
                const ring = press.roi.geometry.coordinates[0].map((p) => p.slice());
                const p = gl.toData(x, y);
                ring[press.corner] = p;
                if (press.corner === 0) ring[ring.length - 1] = p.slice();
                S.editing = { key: press.roi.key, geometry: { type: "Polygon", coordinates: [ring] } };
                paintInk();
            } else if (press.kind === "move") {
                if (!press.moved) return;
                const [px, py] = gl.toData(x, y);
                S.editing = { key: press.roi.key, geometry: moved(press.roi.geometry, px - press.origin[0], py - press.origin[1]) };
                paintInk();
            } else {
                cam().panBy(x - press.x, y - press.y);
                press.x = x;
                press.y = y;
            }
        });

        stage.addEventListener("pointerup", (e) => {
            if (!press) return;
            const was = press;
            press = null;
            if (was.kind === "freehand") {
                const path = S.drawing ? S.drawing.path.slice() : [];
                S.drawing = null;
                if (path.length >= 3 && was.moved) finish(path);
                else paintInk();
                return;
            }
            if (was.kind === "magicBox") {
                S.drawing = null;
                paintInk();
                if (!was.moved) return;   // Box takes drags, not clicks
                const [bx, by] = gl.toData(...local(e));
                const p = toPixel(was.start[0], was.start[1]), q = toPixel(bx, by);
                const box = { x: Math.min(p.x, q.x), y: Math.min(p.y, q.y), width: Math.abs(q.x - p.x), height: Math.abs(q.y - p.y) };
                // A box too small to mean anything on screen is a wobbly click.
                if (box.width >= imagePx(6) && box.height >= imagePx(6)) magicPrompt({ box, shift: was.shift });
                return;
            }
            if (was.kind === "magicStroke") {
                const path = S.drawing ? S.drawing.path.slice() : [];
                S.drawing = null;
                paintInk();
                const Seg = window.PlexoraSegment;
                if (!Seg || !path.length) return;
                // Paint: points along the stroke (a tap: one point). Lasso: its box, the outline kept inside it.
                const px = path.map(([dx, dy]) => { const q = toPixel(dx, dy); return [q.x, q.y]; });
                const prompt = was.stroke === "paint" ? Seg.paintPrompt(px, { spacing: imagePx(24) })
                    : was.moved ? Seg.ringPrompt(px) : null;
                if (prompt) magicPrompt({ ...prompt, shift: was.shift });
                return;
            }
            if (was.kind === "rectangle") {
                const path = S.drawing ? S.drawing.path.slice() : [];
                S.drawing = null;
                if (was.moved) finish(path);
                else paintInk();
                return;
            }
            if ((was.kind === "corner" || was.kind === "move") && was.moved && S.editing) {
                const geometry = S.editing.geometry;
                S.editing = null;
                S.focus = was.roi.key;
                reshape(was.roi, geometry);
                return;
            }
            S.editing = null;
            if (was.moved) { if (was.kind === "pan" && cam().release) cam().release(); paintInk(); }
            else if (was.magicClick) {
                const [dx, dy] = gl.toData(...local(e));
                const q = toPixel(dx, dy);
                magicPrompt({ point: { x: q.x, y: q.y }, shift: was.shift });
            } else pick(local(e));
        });

        stage.addEventListener("dblclick", (e) => {
            if (S.drawing && S.drawing.kind === "polygon" && S.drawing.path.length >= 3) { e.preventDefault(); polyDone(S.drawing.path.slice()); }
        });

        // The main viewer's keys (roiTools.js keyDown): V P F R for the tools, Enter closes a polygon, Backspace takes
        // back its last corner, else Backspace or Delete deletes the picked ROI; 0 fits.
        // On the whole sheet, as the viewer's keys work wherever the focus is on its page: never in a text field, a
        // menu or the namer.
        sheet.el.addEventListener("keydown", (e) => {
            const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
            if (typing || e.defaultPrevented || document.querySelector(".sm-rg-namer, .sm-ui-pop, .sm-menu")) return;
            // Space pans over the map; on a button of the list it is that button's own.
            if (e.key === " ") { if (canvasBox.contains(e.target)) { spaceHeld = true; stage.dataset.pan = "1"; e.preventDefault(); } return; }
            if (e.metaKey || e.ctrlKey || e.altKey) return;
            const poly = S.drawing && S.drawing.kind === "polygon" ? S.drawing : null;
            if (S.magic && !poly && (e.key === "Enter" || e.key === "Backspace")) {
                e.preventDefault();
                if (e.key === "Enter") magicName(S.magic); else magicBack();
                return;
            }
            if (e.key === "Enter" && poly) {
                e.preventDefault();
                if (poly.path.length >= 3) polyDone(poly.path.slice());
                return;
            }
            if (e.key === "Backspace" && poly) {
                e.preventDefault();
                poly.path.pop();
                if (!poly.path.length) S.drawing = null;
                paintInk();
                paintStatus();
                return;
            }
            if ((e.key === "Delete" || e.key === "Backspace") && S.focus) {
                const r = rows().find((x) => x.key === S.focus);
                if (r) { e.preventDefault(); remove(r); }
                return;
            }
            const key = e.key.toLowerCase();
            const tool = { v: "select", p: "polygon", f: "freehand", r: "rectangle", e: "magic" }[key];
            if (tool) { e.preventDefault(); setTool(tool); }
            else if (key === "0" && gl) cam().fit(true);
        });
        sheet.el.addEventListener("keyup", (e) => { if (e.key === " ") { spaceHeld = false; delete stage.dataset.pan; } });

        // Undo and redo anywhere on the sheet but in a text field.
        sheet.el.addEventListener("keydown", (e) => {
            if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "z") return;
            if (/^(INPUT|TEXTAREA)$/.test(e.target.tagName)) return;
            e.preventDefault();
            e.stopPropagation();
            if (e.shiftKey) redoLast(); else undoLast();
        });

        /** A polygon closed: drawn, an ROI; with magic select, its box prompts and the outline is kept inside it. */
        function polyDone(path) {
            const d = S.drawing;
            if (!d || !d.magic) { finish(path); return; }
            S.drawing = null;
            paintInk();
            paintStatus();
            const Seg = window.PlexoraSegment;
            const prompt = Seg && Seg.ringPrompt(path.map(([dx, dy]) => { const q = toPixel(dx, dy); return [q.x, q.y]; }));
            if (prompt) magicPrompt({ ...prompt, shift: d.shift });
        }

        function pick(at) {
            const hit = roiAt(at);
            S.focus = hit ? hit.key : null;
            recolor();
            paintInk();
            paintSide();
            if (hit) {
                const node = side.querySelector(".sm-rg-row.is-on");
                if (node) node.scrollIntoView({ block: "nearest" });
            }
        }

        function finish(path) {
            S.drawing = null;
            const geometry = G().polygon(path, gl.unitsPerPixel() * 1.2);
            paintInk();
            if (!geometry) { ws.toast("Too small to be an ROI."); return; }
            settle(geometry);
        }

        /** A closed outline, from any tool: the redraw it was for, or a new ROI to name. */
        function settle(geometry) {
            if (S.redraw) {
                const r = rows().find((x) => x.key === S.redraw);
                S.redraw = null;
                if (r) reshape(r, geometry);
                setTool("select");
                return;
            }
            namer(geometry);
        }

        /** Name a closed shape: by the shape, on the map, with the count already there. */
        function namer(geometry, opts) {
            // Magic select's outline: what was typed is kept on it while clicks refine it, and Add takes its latest.
            const m = (opts && opts.magic) || null;
            const xy = (S.coords.get(S.image) || {}).xy;
            const cells = xy ? G().countInside(xy, geometry) : null;
            let category = (m && m.category) || W.lastCategory || ((S.setup.categories || []).find((c) => !c.qc) || {}).label || "Region";
            const name = h("input.sm-input", { type: "text", value: (m && m.name) || "", placeholder: freeName(category),
                spellcheck: "false", "aria-label": "ROI name" });
            if (m) name.addEventListener("input", () => { m.name = name.value; });
            const catBtn = h("button.sm-rg-catbtn", { type: "button", "aria-haspopup": "dialog" });
            const paintCat = () => {
                if (m) m.category = category;
                name.placeholder = freeName(category);
                catBtn.innerHTML = "";
                catBtn.append(h("span.sm-rg-swatch", { style: { background: colorOf(category) } }), h("span", null, category), icon("chevD", "xs"));
            };
            paintCat();
            const add = () => {
                const chosen = name.value.trim() || freeName(category);
                const shape = m ? m.geometry : geometry;
                UI().close();
                if (m) { S.magic = null; paintStatus(); }
                addDraft(shape, chosen, category);
                stage.focus({ preventScroll: true });
            };
            catBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                const list = h("div.sm-rg-catlist");
                const labels = [...new Set([...(S.setup.categories || []).filter((c) => !c.qc).map((c) => c.label),
                    ...rows().filter((r) => !r.qc).map((r) => r.category)].filter(Boolean))];
                labels.forEach((c) => list.append(h("button.sm-rg-cat" + (c === category ? ".is-on" : ""), { type: "button",
                    onclick: () => { category = c; paintCat(); list.remove(); name.focus(); } },
                h("span.sm-rg-swatch", { style: { background: colorOf(c) } }), h("span", null, c))));
                const fresh = h("input.sm-input", { type: "text", placeholder: "New category", spellcheck: "false", "aria-label": "New category" });
                fresh.addEventListener("keydown", (k) => {
                    if (k.key === "Enter" && fresh.value.trim()) { k.preventDefault(); k.stopPropagation(); category = fresh.value.trim(); paintCat(); list.remove(); name.focus(); }
                });
                list.append(fresh);
                const old = pop.querySelector(".sm-rg-catlist");
                if (old) old.remove();
                else { catBtn.after(list); fresh.focus({ preventScroll: true }); }
            });
            name.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
            const pop = h("div.sm-rg-namer", { role: "dialog", "aria-label": "Name the new ROI" },
                h("div.sm-rg-namer-head", null, h("strong", null, "New ROI"),
                    h("span", null, cells === null ? "" : plural(cells, "cell") + " inside")),
                m ? h("p.sm-rg-namer-note", null, "To change it first, pick Extend or Subtract at the top of the map and mark the part.") : null,
                h("label.sm-rg-field", null, h("span", null, "Name"), name),
                h("div.sm-rg-field", null, h("span", null, "Category"), catBtn),
                h("div.sm-rg-namer-actions", null,
                    button("Discard", { class: "sm-btn-sm", onclick: () => { UI().close(); if (m) { S.magic = null; paintStatus(); } paintInk(); } }),
                    button("Add ROI", { class: "sm-btn-sm", kind: "primary", icon: "plus", onclick: add })));
            // Anchored at the shape's right edge.
            const b = G().bounds(geometry);
            const [sx, sy] = gl.toScreen(b[2], (b[1] + b[3]) / 2);
            const anchor = h("span.sm-rg-anchor", { style: { left: Math.min(stage.clientWidth - 8, Math.max(8, sx)) + "px", top: Math.max(8, Math.min(stage.clientHeight - 8, sy)) + "px" } });
            stage.parentNode.append(anchor);
            // The shape stays drawn while it is named (magic select's is drawn as its outline being made).
            if (!m) S.pending = geometry;
            UI().float(anchor, pop, { width: 260, onClose: () => { anchor.remove(); if (!m) S.pending = null; paintInk(); } });
            setTimeout(() => name.focus(), 0);
            paintInk();
        }

        load();
        return api;
    }

    return { open, get current() { return current; }, hasWork: (id) => { const w = kept.get(id); return Boolean(w && (w.drafts.size || w.staged.size || w.edits.size || w.deleted.size)); } };
})();
