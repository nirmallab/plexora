// Regions: every region of the notebook's images on one sheet, whatever made it.
//
// One surface for the three ways in -- regions drawn in the viewer, drawn here over the cells, read from a QuPath
// or OMERO file -- because they end in one record: the project's ROI store, which the viewer shows too. The
// viewer's regions are in the list as the sheet opens; nothing has to be imported from Plexora. The sheet edits
// a working copy (drafts, renames, deletions, the regions left out); nothing is written until Save, which goes
// through `/regions/save` (server/regionwrite.py) and runs the Regions step.
//
// Left: the regions of the image on the map, ticked when the step uses them. Right: the image's cells (WebGL, every
// cell) with the outlines over them; the lasso and polygon draw new ones. Save, at the top right, saves them and
// labels the cells in one go. The list is grouped by the column each category is saved in: one column holds one
// category per cell, so two categories that share cells in it are shown in red and settled first (a column of its
// own, or an outline trimmed; server/regionoverlap.py finds them).
// A single-image notebook shows no image controls. Unsaved work survives closing the sheet, a reload and a trip to
// the viewer: it is kept per notebook, for the tab, until saved or discarded (`workOf`, `keepWork`).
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
    // Unsaved work per notebook: the sheet can close (Escape, Back) without losing a drawing. It is written to the
    // tab's storage too, so a reload or a trip to the viewer finds it again. What cannot be written there (undo) is
    // left out.
    const kept = new Map();
    const WORK_KEY = "plexora:scimap-roi-work:";
    const pack = (k, v) => (v instanceof Map ? { $map: [...v] } : v instanceof Set ? { $set: [...v] } : v);
    const unpack = (k, v) => (v && v.$map ? new Map(v.$map) : v && v.$set ? new Set(v.$set) : v);
    const pending = (W) => Boolean(W.unsaved || W.outline);
    /** A notebook's unsaved work: this page's, or what the tab kept from before. */
    function workOf(nbId) {
        if (!kept.has(nbId)) {
            const W = blank();
            try {
                Object.assign(W, JSON.parse(window.sessionStorage.getItem(WORK_KEY + nbId) || "null", unpack));
                // A file still being read when the page went is not read any more.
                W.files.forEach((f, token) => { if (f.reading) W.files.delete(token); });
            } catch (err) { /* nothing kept */ }
            kept.set(nbId, W);
        }
        return kept.get(nbId);
    }
    const moved = new Set();
    let workTimer = null;
    /** Keep a notebook's unsaved work for the tab, soon (a burst of edits is one write). */
    function keepWork(nbId) {
        moved.add(nbId);
        if (!workTimer) workTimer = setTimeout(flushWork, 300);
    }
    function flushWork() {
        clearTimeout(workTimer);
        workTimer = null;
        moved.forEach((nbId) => {
            const W = workOf(nbId);
            W.unkept = false;
            try {
                window.sessionStorage.removeItem(WORK_KEY + nbId);
                if (!pending(W) && !W.files.size) return;
            } catch (err) { return; }
            const rest = Object.assign({}, W, { undo: [], redo: [] });
            for (const files of [W.files, new Map()]) {
                try {
                    window.sessionStorage.setItem(WORK_KEY + nbId, JSON.stringify(Object.assign(rest, { files }), pack));
                    return;
                } catch (err) { /* too large with the files being added: try without */ }
            }
            W.unkept = true;   // this page only: leaving asks first
        });
        moved.clear();
    }
    window.addEventListener("pagehide", flushWork);

    // Closing the tab is the one way out that loses the work, so the browser asks. A reload, a link or the viewer is
    // not asked about, since the work is there again after it: `stay` is called as one of those starts.
    let staying = 0;
    function stay() { staying = Date.now(); }
    window.addEventListener("beforeunload", (e) => {
        if (window.ScimapRegionSheet !== face) return;   // the page's scripts were loaded again since
        flushWork();
        const back = Date.now() - staying < 2000;
        if (![...kept.values()].some((W) => pending(W) && (W.unkept || !back))) return;
        e.preventDefault();
        e.returnValue = "";
    });
    if (window.navigation && window.navigation.addEventListener) {
        window.navigation.addEventListener("navigate", (e) => {
            if (e.navigationType === "reload" || (e.destination && !e.destination.sameDocument)) stay();
        });
    }
    window.addEventListener("keydown", (e) => {
        if (e.key === "F5" || ((e.metaKey || e.ctrlKey) && String(e.key).toLowerCase() === "r")) stay();
    }, true);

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
            skip: null, label: null, seq: 0,
            // The column a category is saved in, by category, where changed here ("" is the main one).
            columns: new Map(), lastColumn: null, undo: [], redo: [],
            // Whether any of it is not saved yet, and an outline whose box was open as the sheet closed.
            unsaved: false, outline: null,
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
    const AS_ROIS = "__rois__"; // "ROIs" picked: kept, or the cell types would come back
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
        if (W.label || W.columns.size) return true;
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
        const o = Object.assign({}, options);
        if (current) { current.go(o.mode); return current; }
        if (!(ws.view.working || {}).exists) { ws.toast("Prepare the data first; ROIs label its cells."); return null; }

        const nbId = ws.notebookId;
        const W = workOf(nbId);
        if (W.outline) o.image = W.outline.image;
        const L = ledgerOf(nbId);
        const nbPath = "/api/notebooks/" + encodeURIComponent(nbId);
        const S = { setup: null, image: null, view: "list", search: "", source: "all", focus: null, hover: null,
            tool: o.mode === "draw" ? "freehand" : "select", coords: new Map(), counts: new Map(), loaded: new Set(),
            outlines: new Map(), drawing: null, redraw: null, seq: 0, saving: false, error: null,
            base: new Map(), info: null, colorBy: "", colorData: new Map(), colorSeq: 0, point: readPoint(), cmap: readCmap(),
            mode: readMode(),
            // Hidden on this map only (the eye: a viewing aid, as in the viewer's panel; nothing saved).
            hideRoi: new Set(), hideCat: new Set(),
            // Categories sharing cells in one column, as the server found them, and the ROIs in them by key.
            clash: [], bad: new Map(), before: new Set(), quiet: false, dropped: null, magic: null, magicMode: "new", magicTool: "box" };

        // -- the frame: head, list, map ----------------------------------------------------------------------------
        const title = window.ScimapSheet.title(icon("map", "sm"), "ROIs", "",
            ws.compass("regions", { before: () => close() }));
        const shut = h("button.sm-icon-btn.sm-sheet-x", { type: "button", "aria-label": "Close ROIs",
            "data-tooltip": "Close, keep the changes for later  Esc", onclick: () => close() }, icon("x"));
        const state = h("button.sm-rg-state", { type: "button", hidden: true, onclick: () => { if (S.clash.length) showClash(S.clash[0]); } });
        const saveBtn = button("Save", { kind: "primary", class: "sm-rg-save", onclick: () => save() });
        // Beside the title while there is work from before this opening that is still not saved.
        const waiting = h("span.sm-rg-tag.is-unsaved", { hidden: true, "data-tooltip": "Changes from before, not saved yet" }, "Not saved");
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
        // Point size and Opacity: off the map until asked for, from the button under the zooms.
        const barSize = h("div.sm-rg-dock.is-right", { hidden: true });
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
            zb("sliders", "Point size and opacity", (e) => {
                barSize.hidden = !barSize.hidden;
                e.currentTarget.setAttribute("aria-expanded", String(!barSize.hidden));
            }),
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
            head: [title, waiting, h("span.sm-spacer"), state, saveBtn, shut],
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
                clearTimeout(clashTimer);
                // An outline whose box this very click closed is kept too: its box opens again with the sheet.
                const m = S.magic;
                if (S.dropped && Date.now() - S.dropped.at < 700) W.outline = { geometry: S.dropped.geometry, image: S.dropped.image };
                else if (m && m.geometry && !m.roiKey) W.outline = { geometry: m.geometry, image: S.image };
                keepWork(nbId);
                if (ws.markRois) ws.markRois();
                if (!S.quiet && !S.saving && !ws.destroyed && pending(W)) leftNote();
            },
        });
        const api = { go, close, reload, save, get image() { return S.image; }, get dirty() { return S.setup ? dirty(W, S.setup) : false; } };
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
            const wand = S.tool === "magic";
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
            // Magic select stays in hand from image to image.
            if (wand && S.tool === "select") setTool("magic");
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

        /** `how.quiet`: closed for the trip to the viewer, which opens it again; nothing is said. */
        function close(how) { S.quiet = Boolean(how && how.quiet); sheet.close(); }

        /** Closed with work not saved: said, with the save one click away. */
        function leftNote() {
            const count = W.drafts.size + W.staged.size + W.edits.size + (W.outline ? 1 : 0);
            const ready = S.setup && !W.outline && !S.clash.length;
            ws.toast((count ? plural(count, "ROI") : "ROI changes") + " not saved yet.", ready
                ? { label: rows().some((r) => r.used) ? "Save and label" : "Save", ms: 8000, run: () => (current ? current.save() : saveAll()) }
                : { label: "Open ROIs", ms: 8000, run: () => open(ws) });
        }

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
            // Changes to ROIs deleted elsewhere since have nothing left to change.
            const there = new Set(L.setup.regions.map((r) => r.project + "|" + r.id));
            [...W.edits.keys(), ...W.deleted].forEach((k) => { if (!there.has(k)) { W.edits.delete(k); W.deleted.delete(k); } });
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
                if (S.reopened) S.before = new Set([...W.drafts.keys(), ...W.staged.keys(), ...W.edits.keys()]);
                noteWork();
                const picked = O_image();
                paintSide();
                checkClash();
                paintDock();
                loadInfo();
                const outline = W.outline;
                if (picked) showImage(picked).then(() => {
                    countEvery();
                    if (outline && current === api && S.image === outline.image) namer(outline.geometry);
                });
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
            checkClash();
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
            // Never chosen here: the cell types, so there is something to draw around.
            const by = kept === AS_ROIS ? "" : kept || (S.info && S.info.types) || "";
            if (by && !S.colorBy && S.info) setColorBy(by, { quiet: true });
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
            if (!S.byKey) return [];   // the map can be touched before the ROIs are read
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

        // -- the column each category is saved in ---------------------------------------------------------------------
        const mainColumn = () => W.label || S.setup.label;
        const qcColumn = () => mainColumn() + "_qc";
        function columnOf(category) {
            if (W.columns.has(category)) return W.columns.get(category) || mainColumn();
            return (S.setup.columns || {})[category] || mainColumn();
        }
        /** The columns in use, the main one first. */
        function columnsUsed() {
            return [...new Set([mainColumn(), ...plainCategories().map(columnOf)])];
        }
        /** The category a new ROI starts in: the last one used, else the last of this image, else the first. */
        function nextCategory() {
            const all = plainCategories();
            if (all.includes(W.lastCategory)) return W.lastCategory;
            const near = here().filter((r) => !r.qc && all.includes(r.category)).pop();
            return near ? near.category : all[0] || "";
        }
        function plainCategories() {
            return [...new Set([...(S.setup.categories || []).filter((c) => !c.qc).map((c) => c.label),
                ...rows().filter((r) => !r.qc).map((r) => r.category)].filter(Boolean))];
        }
        /** A category typed by hand: the one there is, whatever its case (the ROI store has one of each). */
        function knownCategory(text) {
            const t = String(text || "").trim();
            return plainCategories().find((c) => c.toLowerCase() === t.toLowerCase()) || t;
        }
        /** The data's own columns, which labels can be added to: cells outside the ROIs keep what they have there. */
        const dataColumns = () => (S.setup.data_columns || []);
        const isData = (column) => dataColumns().some((c) => c.name === column);
        const cleanColumn = (text) => String(text || "").replace(/[/\\]+/g, "_").trim();
        /** Why a new column cannot have this name, or null. */
        function columnProblem(name) {
            const taken = new Set(S.setup.taken || []);
            const ends = ["", "_name", "_id"];
            if (ends.some((e) => taken.has(name + e))) return "The data already has a column named " + name + ".";
            const mine = new Set([qcColumn(), ...columnsUsed().flatMap((c) => ends.map((e) => c + e))]);
            return ends.some((e) => mine.has(name + e)) ? name + " is already in use here." : null;
        }
        function freeColumn(category) {
            const stem = mainColumn() + "_" + cleanColumn(category).replace(/\s+/g, "_");
            let name = stem, i = 2;
            while (columnProblem(name)) { name = stem + "_" + i; i += 1; }
            return name;
        }
        function putColumn(category, column) {
            const v = column === mainColumn() ? "" : column;
            if (v === ((S.setup.columns || {})[category] || "")) W.columns.delete(category); else W.columns.set(category, v);
        }
        function saveIn(category, column) {
            if (column === columnOf(category)) return;
            const was = new Map(W.columns);
            act("save " + category + " in " + column, () => { putColumn(category, column); W.lastColumn = column; },
                () => { W.columns = new Map(was); });
        }
        function renameColumn(column, text) {
            const name = cleanColumn(text);
            if (!name || name === column) { paintSide(); return; }
            const no = columnProblem(name);
            if (no) { ws.toast(no); paintSide(); return; }
            const label = W.label, was = new Map(W.columns), moved = plainCategories().filter((c) => columnOf(c) === column);
            act("rename column " + column, () => {
                if (column === (label || S.setup.label)) W.label = name === S.setup.label ? null : name;
                else moved.forEach((c) => putColumn(c, name));
            }, () => { W.label = label; W.columns = new Map(was); });
        }
        /** Every category's column that is not the main one, as the step keeps it. `extra`: one not saved yet. */
        function columnMap(extra) {
            const out = {};
            const put = (category, column) => { if (column !== mainColumn()) out[category] = column; else delete out[category]; };
            [...new Set([...plainCategories(), ...Object.keys(S.setup.columns || {})])].forEach((c) => put(c, columnOf(c)));
            if (extra) put(extra.category, extra.column);
            return out;
        }

        // -- overlaps: two categories sharing cells in one column -------------------------------------------------------
        /** Whether Save has something to save, or cells to label for the first time. */
        function needsRun() {
            return Boolean(S.setup) && (dirty(W, S.setup) || (!S.setup.labeled && rows().some((r) => r.used)));
        }
        const askOverlaps = (payload) => json(nbPath + "/regions/overlaps", { method: "POST",
            headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }).then((a) => a.overlaps);
        let clashTimer = null, clashSeq = 0;
        /** Ask the server which categories share cells, were this saved now: over every image, at full detail. Asked
         *  only when an image has two categories in one column. A notebook opened and not changed is left alone. */
        function checkClash() {
            clearTimeout(clashTimer);
            const mine = ++clashSeq;
            const seen = new Map();
            const possible = needsRun() && rows().some((r) => {
                if (!r.used || r.qc) return false;
                const k = r.project + "\0" + columnOf(r.category);
                if (!seen.has(k)) seen.set(k, r.category);
                return seen.get(k) !== r.category;
            });
            if (!possible) { setClash([]); return; }
            paintHead();
            clashTimer = setTimeout(async () => {
                let found;
                try { found = await askOverlaps(body()); } catch (err) { return; }   // Save checks again, and says why
                if (current === api && mine === clashSeq) setClash(found);
            }, 250);
        }
        function setClash(found) {
            const same = JSON.stringify(found) === JSON.stringify(S.clash);
            S.clash = found;
            S.bad = new Map();
            found.forEach((p) => p.images.forEach((i) => i.rois.forEach(([a, b]) => {
                [[a, b], [b, a]].forEach(([k, other]) => { if (!S.bad.has(k)) S.bad.set(k, []); S.bad.get(k).push(other); });
            })));
            paintHead();
            if (same) return;
            if (S.view === "list") paintSide();
            paintInk();
        }
        /** The first place a pair overlaps, on the map and in the list. */
        function showClash(pair) {
            const at = pair.images[0];
            const r = rows().find((x) => x.key === at.rois[0][0]);
            if (!r) return;
            S.view = "list";
            if (!S.folds) S.folds = new Map();
            S.folds.set(foldKey(r.image, r.category), true);
            focusRegion(r);
        }
        async function trimStored(r) {
            try {
                const answer = await json(nbPath + "/regions/trim", { method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(Object.assign(body(), { image: r.image, key: r.key })) });
                reshape(r, answer.geometry);
            } catch (err) { ws.toast(err.message); }
        }
        const overlapWords = (pair) => pair.a + " overlaps " + pair.b;
        /** Above the list: each pair of categories sharing cells, and its fixes. */
        function clashCard() {
            if (!S.clash.length) return null;
            return h("section.sm-rg-clash", { role: "status" },
                h("header", null, icon("warning", "xs"), h("strong", null, plural(S.clash.length, "overlap") + " to fix"),
                    h("span", null, "A column holds one category per cell")),
                h("div.sm-rg-clash-list", null, S.clash.map((p) => h("div.sm-rg-clash-row", null,
                    h("div.sm-rg-clash-what", null, h("strong", null, overlapWords(p)),
                        h("span", null, plural(p.cells, "cell") + (S.single ? "" : " on " + plural(p.images.length, "image")))),
                    h("div.sm-rg-clash-fix", null,
                        button("Save " + p.a + " to its own column", { class: "sm-btn-sm", onclick: () => saveIn(p.a, freeColumn(p.a)) }),
                        button("Show", { class: "sm-btn-sm", kind: "quiet", onclick: () => showClash(p) }))))));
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
        /** The work as it is now, kept for the tab, and the dot on the notebook's ROIs button. */
        function noteWork() {
            W.unsaved = dirty(W, S.setup);
            keepWork(nbId);
            if (ws.markRois) ws.markRois();
        }
        function changed() {
            noteWork();
            title.setSub(subline());
            S.error = null;
            paintSide();
            keepFocus();
            recolor();
            paintInk();
            paintBars();
            checkClash();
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
            // A name that was only its category and a number ("Tumor 2") follows it: one in Stroma read "Tumor 2".
            const own = String(r.name || "");
            const name = own.startsWith(r.category + " ") && /^\d+$/.test(own.slice(r.category.length + 1)) ? freeName(category) : r.name;
            S.folds = (S.folds || new Map()).set(foldKey(r.image, category), true);
            if (r.kind === "draft" || r.kind === "file") {
                const map = r.kind === "draft" ? W.drafts : W.staged;
                const was = r.category;
                act("change category", () => { Object.assign(map.get(r.key), { category, name, color: colorOf(category) }); },
                    () => { Object.assign(map.get(r.key), { category: was, name: r.name, color: colorOf(was) }); });
            } else {
                const was = W.edits.get(r.key);
                act("change category", () => { W.edits.set(r.key, Object.assign({}, was, { category }, name !== r.name ? { name } : null)); },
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

        function addDraft(geometry, category, column) {
            const xy = (S.coords.get(S.image) || {}).xy;
            W.seq += 1;
            const key = "new:" + W.seq + ":" + Date.now().toString(36);
            const name = freeName(category);
            const draft = { key, id: key, project: projectOf(S.image), image: S.image, name, category,
                color: W.catColor.get(category) || colorOf(category), geometry, cells: xy ? G().countInside(xy, geometry) : null };
            const was = new Map(W.columns);
            act("add " + name, () => { W.drafts.set(key, draft); putColumn(category, column); },
                () => { W.drafts.delete(key); W.columns = new Map(was); });
            S.focus = key;
            W.lastCategory = category;
            W.lastColumn = column;
            if (!S.folds) S.folds = new Map();
            S.folds.set(foldKey(S.image, category), true);
            changed();
        }

        // -- the side: list, import ------------------------------------------------------------------------
        function paintSide() {
            if (!S.setup) return;
            // The tools draw into the list: shown with it, not over an import.
            drawSlot.hidden = S.view !== "list";
            // What had the focus here is painted anew: the search field gets it back with its caret; after a button (a
            // fold, a row) it goes to the map, whose keys (the tools, undo) would otherwise be dead until it is clicked.
            const at = side.contains(document.activeElement) ? document.activeElement : null;
            const caret = at && at.closest(".sm-rg-search") ? [at.selectionStart, at.selectionEnd] : null;
            side.innerHTML = "";
            if (S.view === "import") paintImport();
            else paintList();
            paintHead();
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
            const clash = clashCard();
            if (clash) side.append(clash);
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
                // By the column each category is saved in, quality control last. Each category folds; its ROIs are under
                // it, each one on or off by itself.
                const columnFor = (r) => (r.qc ? qcColumn() : columnOf(r.category));
                [...columnsUsed(), qcColumn()].forEach((column) => {
                    const held = shown.filter((r) => columnFor(r) === column);
                    if (!held.length) return;
                    list.append(columnHead(column, held, pick));
                    categories(held).forEach(catRows);
                });
                function catRows([category, members]) {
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
                }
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

        /** A column's line above its categories: every ROI in it on or off, its name, and renaming it. */
        function columnHead(column, members, pick) {
            const stored = members.filter((r) => r.kind === "stored");
            const used = stored.filter((r) => r.used).length;
            const qc = members[0].qc;
            const box = !pick || !stored.length ? h("span.sm-rg-gap") : Kit().checkbox({ label: "Use every ROI in " + column,
                checked: used === stored.length, mixed: used > 0 && used < stored.length, onChange: (on) => setUsed(stored, on) }).node;
            const name = h("code.sm-rg-colname", null, column);
            const node = h("div.sm-rg-group.is-column", { role: "listitem" }, box,
                h("span.sm-rg-group-label", null, "Column"), name, h("span.sm-spacer"),
                // A column of the data keeps its name.
                qc || isData(column) ? null : rowAction("rename", "Rename the column", () => editColumn(name, column)));
            return node;
        }
        function editColumn(name, column) {
            editInline(name, column, "Column name", (v) => renameColumn(column, v));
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
                o.members[0].qc ? null : { label: "Save to another column", icon: "table", onSelect: () => pickColumn(more, o.category) },
                { label: locked ? "Unlock all ROIs" : "Lock all ROIs", icon: "lock", onSelect: () => setCatLock(o.image, o.category, !locked) },
            ].filter(Boolean)), ".sm-rg-more");
            const free = o.members.filter((r) => !isLocked(r));
            return [more,
                trashBtn("Delete every ROI of " + o.category, () => removeMany(o.members, o.category),
                    free.length ? null : (locked ? o.category + " is locked" : "Every ROI of " + o.category + " is locked")),
                eyeBtn(hidden, "every ROI of " + o.category, () => toggleHidden(S.hideCat, catKey(o.image, o.category)))];
        }

        const tipped = (node, tip) => { node.dataset.tooltip = tip; return node; };
        const nameOf = (key) => { const r = rows().find((x) => x.key === key); return r ? label(r) : "another ROI"; };

        function row(r, pick, display) {
            const on = S.focus === r.key;
            const color = tint(r);
            // A new region is used: its tick is shown, fixed, so every row lines up and reads the same.
            const box = !pick ? h("span.sm-rg-gap")
                : r.kind === "stored" ? Kit().checkbox({ label: "Use " + label(r), checked: r.used, onChange: (v) => setUsed([r], v) }).node
                : Kit().checkbox({ label: label(r) + " is used", checked: true, disabled: true }).node;
            const over = S.bad.get(r.key);
            const tag = over ? h("span.sm-rg-tag.is-bad", { "data-tooltip": "Shares cells with " + over.map(nameOf).join(", ") }, "Overlaps")
                : S.before.has(r.key) ? h("span.sm-rg-tag.is-unsaved", { "data-tooltip": "From before, not saved yet" }, "Not saved")
                : r.kind === "draft" ? h("span.sm-rg-tag.is-new", null, "New")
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
            const node = h("div.sm-rg-row.is-child" + (on ? ".is-on" : "") + (r.used ? "" : ".is-off") + (isHidden(r) ? ".is-hidden" : "") + (over ? ".is-bad" : ""), { role: "listitem", tabindex: "-1",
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

        /** A name turned into its field: Enter or a click away keeps it, Escape does not. */
        function editInline(node, value, aria, save, placeholder) {
            const field = h("input.sm-rg-rename", { type: "text", value, spellcheck: "false", "aria-label": aria, placeholder: placeholder || null });
            node.replaceWith(field);
            field.focus();
            field.select();
            let ended = false;
            const finish = (keep) => {
                if (ended) return;
                ended = true;
                if (keep && field.value.trim() !== value) save(field.value);
                else paintSide();
            };
            field.addEventListener("keydown", (e) => {
                if (e.key === "Enter") { e.preventDefault(); finish(true); }
                if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); }
            });
            field.addEventListener("blur", () => finish(true));
        }
        function editName(node, r) {
            editInline(node.querySelector(".sm-rg-name"), r.name || "", "ROI name", (v) => rename(r, v), r.category);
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
                if (S.bad.has(r.key)) items.push({ label: "Trim the overlap", icon: "scissors", onSelect: () => trimStored(r) });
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

        /** A short list to pick from, and a field for a new one. `items`: {value, label, note?, color?}. */
        function pickOrAdd(anchor, items, value, o, take) {
            const field = h("input.sm-input", { type: "text", value: o.fresh || "", placeholder: o.placeholder, spellcheck: "false",
                "aria-label": o.placeholder });
            const choose = (v) => { UI().close(); take(v); };
            const add = () => { if (field.value.trim()) choose(field.value.trim()); };
            field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
            UI().float(anchor, h("div.sm-rg-catpop", null,
                h("div.sm-rg-catpop-list", null, choices(items, value, choose)),
                h("div.sm-rg-catpop-new", null, field, button("Add", { class: "sm-btn-sm", onclick: add }))), { width: 280, align: "end" });
        }
        function choice(it, on, onclick) {
            return h("button.sm-rg-cat" + (on ? ".is-on" : ""), { type: "button", onclick },
                it.color ? h("span.sm-rg-swatch", { style: { background: it.color } }) : null,
                h("span.sm-rg-cat-name", null, it.label), it.note ? h("span.sm-rg-cat-note", null, it.note) : null);
        }
        /** The rows of a menu, with a heading over the first of each group. */
        function choices(items, value, take) {
            let group = null;
            return items.flatMap((it) => {
                const row = choice(it, it.value === value, () => take(it.value));
                if (!it.group || it.group === group) return [row];
                group = it.group;
                return [h("div.sm-rg-cat-head", null, group), row];
            });
        }
        /** The categories, each with its column where there is more than one; the columns, each with its categories. */
        function categoryItems() {
            const many = columnsUsed().length > 1;
            return plainCategories().map((c) => ({ value: c, label: c, color: catTint(c), note: many ? columnOf(c) : null }));
        }
        function columnItems() {
            const used = columnsUsed();
            return [...used.map((c) => ({ value: c, label: c, note: plainCategories().filter((k) => columnOf(k) === c).join(", ") })),
                ...dataColumns().filter((c) => !used.includes(c.name)).map((c) => ({ value: c.name, label: c.name, group: "Already in your data",
                    note: c.values.join(", ") + (c.n > c.values.length ? "…" : "") }))];
        }
        function pickCategory(anchor, value, take) {
            pickOrAdd(anchor, categoryItems(), value, { placeholder: "New category" }, (c) => take(knownCategory(c)));
        }
        function pickColumn(anchor, category) {
            pickOrAdd(anchor, columnItems(), columnOf(category), { placeholder: "New column", fresh: freeColumn(category) }, (v) => {
                const name = cleanColumn(v);
                const no = columnsUsed().includes(name) || isData(name) ? null : columnProblem(name);
                if (no) ws.toast(no); else saveIn(category, name);
            });
        }

        /** What Save writes, in words: "2 new", "1 deleted". */
        function changeWords() {
            const sum = { new: 0, edited: 0, deleted: 0, off: 0, on: 0 };
            changesByImage().forEach((c) => {
                sum.new += c.drawn + [...c.files.values()].reduce((a, b) => a + b, 0);
                sum.edited += c.edited;
                sum.deleted += c.deleted;
                sum.off += c.off;
                sum.on += c.on;
            });
            return [sum.new ? n(sum.new) + " new" : null, sum.edited ? n(sum.edited) + " edited" : null,
                sum.deleted ? n(sum.deleted) + " deleted" : null, sum.off ? n(sum.off) + " left out" : null,
                sum.on ? n(sum.on) + " used again" : null].filter(Boolean);
        }

        /** Beside Save: what it has to do, or what it waits for. */
        function paintHead() {
            const need = needsRun(), bad = S.clash.length;
            const step = Boolean(S.setup && S.setup.labeled);
            let words = "";
            if (S.saving) words = "Saving…";
            else if (S.error) words = "Not saved";
            else if (bad) words = plural(bad, "overlap") + " to fix";
            else if (need) words = [...(step || W.deleted.size ? changeWords() : []), "cells not labeled yet"].join(" · ");
            else if (step) words = "Cells labeled";
            state.hidden = !words;
            state.textContent = words.charAt(0).toUpperCase() + words.slice(1);
            state.className = "sm-rg-state" + (bad || S.error ? ".is-bad" : need ? "" : ".is-ok").replace(".", " ");
            state.disabled = !bad;
            waiting.hidden = !(S.reopened && S.setup && dirty(W, S.setup)) || Boolean(S.saving || S.error);
            // Quiet, not disabled, with nothing to save: an outline still being made is finished by it.
            saveBtn.disabled = Boolean(S.saving) || !S.setup;
            saveBtn.classList.toggle("is-waiting", Boolean(bad) || !need);
            saveBtn.dataset.tooltip = bad ? "Fix the overlaps first" : need ? "Save the ROIs and label the cells" : "Nothing to save";
        }

        function paintFoot(foot, all, pick) {
            foot.innerHTML = "";
            const off = all.filter((r) => !r.used).length;
            const has = dirty(W, S.setup);
            // The list shows one image; Save covers every image, so the sum says how many it reaches.
            const reach = new Set(all.filter((r) => r.used).map((r) => r.image)).size;
            const words = [plural(all.length - off, "ROI") + " used" + (S.single || reach < 2 ? "" : " on " + plural(reach, "image"))];
            if (off) words.push(off + " left out");
            foot.hidden = !all.length && !has;
            foot.append(...[h("div.sm-rg-foot-sum", null, h("span", null, words.join(" · ")),
                W.deleted.size ? h("span.sm-rg-foot-note", null, plural(W.deleted.size, "ROI") + " deleted, in the viewer too") : null,
                S.error ? h("span.sm-rg-err", { role: "alert" }, S.error) : null),
            has ? button("Discard changes", { class: "sm-btn-sm", kind: "quiet", onclick: () => discard() }) : null].filter(Boolean));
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
                    h("p", null, "QuPath (.geojson) or OMERO (.csv)")));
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
            const body = h("div.sm-rg-files" + (W.files.size ? "" : ".is-empty"));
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
            W.files.set(token, { token, key: token, name: file.name, reading: true, ticked: new Set(), regions: [] });
            paintSide();
            const form = new FormData();
            form.append("file", file, file.name);
            try {
                const answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/regions/import/parse",
                    { method: "POST", body: form });
                const f = answer.file;
                W.files.delete(token);
                // A file over several images is a card an image: each is placed on its own.
                const parts = (f.parts || []).length ? f.parts : [{ match: f.match }];
                const entries = parts.map((part) => {
                    const own = part.ids ? f.regions.filter((r) => part.ids.includes(r.id)) : f.regions;
                    const entry = { token: f.file, key: f.file + (part.image ? "|" + part.image : ""), name: f.name, tool: f.tool,
                        said: part.image || null, regions: own, skipped: part.image ? {} : f.skipped || {},
                        image: part.match || (S.single ? (S.setup.images[0] || {}).name : null), scale: 1, offset: [0, 0],
                        ticked: new Set(own.map((r) => r.id)), preview: null };
                    W.files.set(entry.key, entry);
                    return entry;
                });
                paintSide();
                for (const entry of entries) if (entry.image) await preview(entry);
            } catch (err) {
                W.files.set(token, { token, key: token, name: file.name, error: err.message, ticked: new Set(), regions: [] });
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
                f.preview.off = (answer.preview.off || []).filter((id) => f.regions.some((r) => r.id === id));
                f.error = null;
            } catch (err) {
                if (mine !== f.previewing) return;
                f.preview = null;
                f.error = err.message;
            }
            if (S.view === "import") paintSide();
            // Files read one after another: only the image on screen is zoomed to its own ROIs.
            const show = () => { paintInk(); if (f.image === S.image) zoomToFile(f); };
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
                onclick: () => { W.files.delete(f.key); paintSide(); paintInk(); } }, icon("x"));
            if (f.error && !f.regions.length) {
                return h("div.sm-rg-file.is-err", null, h("div.sm-rg-file-head", null, icon("warning", "sm"),
                    h("strong", null, f.name), remove), h("p", null, f.error));
            }
            const skipped = Object.entries(f.skipped || {}).map(([k, v]) => v + " " + (k === "no area" ? "with no area (a line or a point)" : k)).join(", ");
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
                    (f.regions.length === 1 ? "This ROI falls" : off.length + " of " + f.regions.length + " ROIs fall") + " mostly off this image. Check the image and the scale.")
                : f.error ? h("p.sm-rg-filewarn", null, icon("warning", "xs"), f.error) : null;
            // Rarely needed: open by itself once an ROI falls off the image, or a value was changed.
            const moved = f.scale !== 1 || f.offset[0] !== 0 || f.offset[1] !== 0;
            const adjust = f.image ? Kit().fold({ label: "Adjust position", open: f.adjust === undefined ? Boolean(off.length || moved) : f.adjust,
                onToggle: (v) => { f.adjust = v; },
                content: () => h("div.sm-rg-place", null,
                    h("label", null, h("span", { "data-tooltip": "File pixels per image pixel: 0.5 when the file was drawn on a half-size image" }, "Scale"), scale),
                    h("label", null, h("span", null, "Offset"), h("span.sm-rg-pair", null, ox, oy))) }).node : null;
            const list = h("div.sm-rg-filelist", null, f.regions.map((r) => {
                const box = Kit().checkbox({ label: "Add " + (r.name || r.category), checked: f.ticked.has(r.id),
                    onChange: (v) => { if (v) f.ticked.add(r.id); else f.ticked.delete(r.id); paintSide(); paintInk(); } });
                const cells = p && p.cells ? p.cells[r.id] : undefined;
                return h("div.sm-rg-filerow" + (off.includes(r.id) ? ".is-off" : ""), null, box.node,
                    h("span.sm-rg-swatch", { style: { background: colorOf(r.category || r.name || "Imported") } }),
                    h("span.sm-rg-text", null, h("span.sm-rg-name", null, r.name || r.category || r.id),
                        h("span.sm-rg-sub", null, r.name && r.category !== r.name ? r.category : "")),
                    h("span.sm-rg-count" + (cells === undefined ? ".is-none" : ""), null, cells === undefined ? "–" : n(cells)));
            }));
            return h("div.sm-rg-file", null,
                h("div.sm-rg-file-head", null, icon("file", "sm"), h("strong", { title: f.name }, f.name),
                    h("span.sm-rg-tag.is-file", null, SOURCES[f.tool] || f.tool), remove),
                h("p.sm-rg-file-meta", null, (f.said ? f.said + " · " : "") + plural(f.regions.length, "ROI") + (skipped ? " · skipped " + skipped : "")),
                h("div.sm-rg-place", null,
                    h("label", { "data-cue": f.image ? null : "image" }, h("span", null, "Image"), where.node)),
                warn, adjust, list);
        }

        function stageFiles() {
            const added = [];
            W.files.forEach((f) => {
                if (!f.image || !f.ticked.size || !f.preview) return;
                const matrix = f.preview.matrix;
                f.regions.filter((r) => f.ticked.has(r.id) && !(f.preview.off || []).includes(r.id)).forEach((r) => {
                    const key = "file:" + f.token + ":" + r.id;
                    const category = r.category || r.name || "Imported";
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

        // -- save --------------------------------------------------------------------------------------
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

        /** The save, as the server reads it. `extra`: an ROI not added yet ({geometry, category, column}), for a check. */
        function body(extra) {
            const create = [];
            W.drafts.forEach((d) => create.push({ key: d.key, image: d.image, name: d.name, category: d.category, geometry: d.geometry,
                color: W.catColor.get(d.category) || colorOf(d.category), locked: d.locked || undefined }));
            if (extra) create.push({ key: "pending", image: S.image, name: "", category: extra.category, geometry: extra.geometry });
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
            if (extra || W.columns.size) {
                step.columns = columnMap(extra);
                step.added = [...new Set(Object.values(step.columns))].filter(isData);
            }
            return { create, change, delete: del, categories: [...cats.values()], files: [...files.values()], step,
                // Every ROI deleted or left out: there is nothing to label.
                run: Boolean(extra) || rows().some((r) => r.used) };
        }

        /**
         * Save: the ROIs saved and the cells labeled, in one go; with nothing changed, it does nothing. An outline
         * still being made (a polygon with three corners, a magic outline, one whose box this click closed) comes
         * first: its box opens. Overlaps wait too: the first one is shown.
         */
        function save() {
            if (!S.setup || S.saving) return;
            const poly = S.drawing && S.drawing.kind === "polygon" ? S.drawing : null;
            if (poly && poly.path.length >= 3) { polyDone(poly.path.slice()); return; }
            if (S.magic && S.magic.geometry && !S.magic.roiKey) { magicName(S.magic); return; }
            if (S.dropped && Date.now() - S.dropped.at < 700) {
                // This click closed the new ROI's box. Named and sharing no cell, it is added and saved; else it is asked again.
                const d = S.dropped;
                if (!d.category || d.over || d.image !== S.image) { bringBack(); return; }
                S.dropped = null;
                addDraft(d.geometry, knownCategory(d.category), d.column);
            }
            if (S.view === "import" && [...W.files.values()].some((f) => f.ticked.size)) {
                ws.toast("Add the file's ROIs first, or remove the file.");
                return;
            }
            if (S.clash.length) { showClash(S.clash[0]); return; }
            if (!needsRun()) return;
            saveAll();
        }

        /** From the sheet, or from the note after it closed (then nothing of the sheet is painted). */
        async function saveAll() {
            if (S.saving) return;
            const here_ = () => current === api;
            S.saving = true;
            S.error = null;
            if (here_()) paintSide();
            try {
                const answer = await json("/api/notebooks/" + encodeURIComponent(nbId) + "/regions/save", {
                    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign(body(), { check: true })) });
                if (answer.overlaps) {
                    S.saving = false;
                    if (!here_()) { open(ws); ws.toast("Not saved: fix the overlap first."); return; }
                    setClash(answer.overlaps);
                    showClash(S.clash[0]);
                    return;
                }
                Object.assign(W, blank());
                keepWork(nbId);
                if (window.ScimapRegions) window.ScimapRegions.reset();
                const wrote = Object.values(answer.saved || {}).reduce((s, x) => s + x.created.length + x.changed.length + x.deleted.length, 0);
                if (current) current.close({ quiet: true });
                ws.apply(answer.view);
                if (ws.markRois) ws.markRois();
                if (answer.cell) { if (ws.follow) ws.follow.goTo(answer.cell); else { ws.select(answer.cell); ws.focusCell(answer.cell, true); } }
                const ran = answer.ran && answer.ran.error ? " " + answer.ran.error : answer.ran ? " Labeling the cells…" : "";
                ws.toast((wrote ? "ROIs saved." : "Choices saved.") + ran,
                    wrote ? { label: "Undo", run: () => window.ScimapRegions.undoSave(ws) } : null);
            } catch (err) {
                S.saving = false;
                if (!here_()) { ws.toast("ROIs not saved: " + err.message, { label: "Open ROIs", ms: 8000, run: () => open(ws) }); return; }
                S.error = err.message;
                S.view = "list";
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
            const focused = picked();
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
            if (!quiet) writeColor(nbId, S.colorBy || AS_ROIS);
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
        const BY_ROI = AS_ROIS;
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
        // With a drawing tool in hand the next ROI is being looked for: the one just added does not fade the rest.
        const picked = () => S.tool !== "select" && S.tool !== "magic" ? null
            : rows().find((r) => r.key === S.focus && r.image === S.image && r.geometry);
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
            // The part two categories share, in red.
            const shapeOf = (key) => {
                const r = here.find((x) => x.key === key);
                return r && (S.editing && S.editing.key === key ? S.editing.geometry : r.geometry);
            };
            const shared = (a, b) => {
                if (!a || !b) return;
                g.save();
                trace(a);
                g.clip("evenodd");
                trace(b);
                g.fillStyle = "rgba(217, 45, 32, 0.45)";
                g.fill("evenodd");
                g.restore();
            };
            S.clash.forEach((p) => p.images.forEach((i) => i.rois.forEach(([a, b]) => shared(shapeOf(a), shapeOf(b)))));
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
            // A closed shape waiting to be added.
            if (S.pending) {
                trace(S.pending);
                g.fillStyle = "rgba(2, 132, 199, 0.12)";
                g.fill("evenodd");
                g.strokeStyle = "#0284c7";
                g.lineWidth = 2;
                g.stroke();
            }
            // Where it shares cells with an ROI of another category.
            if (S.pendingOver) S.pendingOver.keys.forEach((k) => shared(S.pendingOver.shape(), shapeOf(k)));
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
            if (S.focus) recolor();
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
                    // The version the viewer page loads (client/templates/index.html): a cached older bar has no onDone.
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
                    host: drawHost, glyph: (name) => icon(FA_ICONS[name] || name, "sm"), onTool: (id) => setTool(id) });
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
                    h("span.sm-rg-key", null, S.magic && S.magic.geometry && !S.magic.roiKey ? "Enter adds it · Esc drops it"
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
            const cat = (S.magicMode !== "new" && r && r.category) || (m && m.category) || nextCategory();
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
        /** The new outline's box (category, column, Add ROI), open beside it as every drawn shape's is; clicks on the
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

        /** The last outline whose box was closed without an answer, opened again. */
        function bringBack() {
            const d = S.dropped;
            S.dropped = null;
            if (!d) return;
            if (d.image !== S.image) showImage(d.image).then(() => namer(d.geometry, d)); else namer(d.geometry, d);
        }

        /**
         * A closed shape, beside it on the map: its category first, then the column that category is saved in. It is
         * named for its category (renamed in the list). A cell it shares with another category in that column is said at
         * once, in red, with the fixes; Add ROI waits for one of them.
         */
        function namer(geometry, opts) {
            // Magic select's outline: what was chosen is kept on it while clicks refine it, and Add takes its latest.
            const m = (opts && opts.magic) || null;
            const first = plainCategories();
            let category = (m && m.category) || (opts && opts.category && knownCategory(opts.category)) || nextCategory();
            const startColumn = (c) => (first.includes(c) ? columnOf(c) : W.lastColumn && columnsUsed().includes(W.lastColumn) ? W.lastColumn : mainColumn());
            let column = (m && m.column) || (opts && opts.column) || startColumn(category);
            let typing = !category, typed = "", list = null, over = null, checking = false, seq = 0, addNext = false, settled = false, problem = null;
            const head = h("span.sm-rg-namer-count");
            const catRow = h("div.sm-rg-namer-pick"), colRow = h("div.sm-rg-namer-pick"), colNote = h("div");
            const catLink = h("button.sm-rg-namer-link", { type: "button", onclick: () => (typing ? backToList() : newCategory()) });
            const note = h("div.sm-rg-namer-over", { role: "status" });
            const addBtn = button("Add ROI", { kind: "primary", onclick: () => add() });
            const shape = () => (m ? m.geometry : geometry);

            /** Is any other category's ROI of this column near enough to share a cell? */
            function near() {
                const b = G().bounds(shape());
                return here().some((r) => {
                    if (!r.used || r.qc || !r.geometry || r.category === category) return false;
                    if ((columnOf(r.category)) !== column) return false;
                    const c = G().bounds(r.geometry);
                    return c && c[0] < b[2] && b[0] < c[2] && c[1] < b[3] && b[1] < c[3];
                });
            }
            async function check() {
                const mine = ++seq;
                over = null;
                problem = null;
                checking = Boolean(category) && near();
                paint();
                if (!checking) { if (addNext) add(); return; }
                try {
                    const found = await askOverlaps(Object.assign(body({ geometry: shape(), category, column }), { images: [S.image] }));
                    if (mine !== seq || settled) return;
                    const with_ = [];
                    found.forEach((p) => p.images.forEach((i) => i.rois.forEach(([a, b, cells]) => {
                        if (a === "pending" || b === "pending") with_.push([a === "pending" ? b : a, cells]);
                    })));
                    over = with_.length ? { keys: with_.map((x) => x[0]), cells: with_.reduce((s, x) => s + x[1], 0) } : null;
                } catch (err) {
                    if (mine !== seq || settled) return;   // Save checks the whole again
                }
                checking = false;
                paint();
                if (addNext && !over) add();
                addNext = false;
            }
            function setCategory(c) {
                category = knownCategory(c);
                column = startColumn(category);
                typing = false;
                typed = "";
                list = null;
                keep();
                check();
                pop.focus({ preventScroll: true });
            }
            function setColumn(c) {
                const name = cleanColumn(c);
                const no = !name || columnsUsed().includes(name) || isData(name) ? null : columnProblem(name);
                if (!name || no) { problem = no; paint(); return; }
                column = name;
                list = null;
                keep();
                check();
                pop.focus({ preventScroll: true });
            }
            const keep = () => { if (m) { m.category = category; m.column = column; paintStatus(); } };

            /** A menu under its field, over the rest of the box: opening it moves nothing. Its last line makes a new one. */
            function menuOf(items, value, take, foot) {
                const rowsOf = choices(items, value, take);
                rowsOf.forEach((row) => {
                    if (row.matches("button")) row.append(h("span.sm-rg-cat-tick", null, row.classList.contains("is-on") ? icon("check", "xs") : null));
                });
                const menu = h("div.sm-rg-menu", null, h("div.sm-rg-menu-list", null, rowsOf), h("div.sm-rg-menu-foot", null, foot));
                menu.addEventListener("keydown", (e) => {
                    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
                    e.preventDefault();
                    const all = [...menu.querySelectorAll("button, input")], at = all.indexOf(document.activeElement);
                    all[(at + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus();
                });
                return menu;
            }
            function columnFoot() {
                const field = h("input.sm-input", { type: "text", spellcheck: "false", "aria-label": "New column", placeholder: "New column",
                    value: freeColumn(category || "new") });
                field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); setColumn(field.value); } });
                return [field, button("Add column", { class: "sm-btn-sm", onclick: () => setColumn(field.value) })];
            }
            function toggleList(which) {
                // A name typed and not entered yet is taken first.
                if (typing && typed.trim()) setCategory(typed);
                list = list === which ? null : which;
                paint();
                const on = list && pop.querySelector(".sm-rg-menu .is-on, .sm-rg-menu button");
                if (on) on.focus({ preventScroll: true });
            }
            function newCategory() { typing = true; typed = ""; list = null; paint(); }
            function backToList() { typing = false; typed = ""; paint(); pop.focus({ preventScroll: true }); }

            // The box stays where it opened. Only a note of cells shared makes it taller, and that is eased in.
            let shown = {}, moving = null;
            const still = () => !pop.isConnected || !pop.animate || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            function paint() {
                const tall = still() ? 0 : pop.offsetHeight;
                if (moving) moving.cancel();
                render();
                if (floated) floated.place();
                const menu = pop.querySelector(".sm-rg-menu");
                if (menu) menu.classList.toggle("is-up", menu.getBoundingClientRect().bottom > window.innerHeight - 8);
                const now = pop.offsetHeight;
                if (!tall || now === tall) return;
                pop.classList.add("is-moving");
                moving = pop.animate([{ height: tall + "px" }, { height: now + "px" }], { duration: 260, easing: "cubic-bezier(0.16, 1, 0.3, 1)" });
                moving.onfinish = moving.oncancel = () => pop.classList.remove("is-moving");
            }
            function render() {
                const fresh = (key, value) => { const is = key in shown && shown[key] !== value; shown[key] = value; return is ? ".is-fresh" : ""; };
                const newCat = fresh("category", category), newCol = fresh("column", column), newList = fresh("list", list);
                const xy = (S.coords.get(S.image) || {}).xy;
                const count = xy ? G().countInside(xy, shape()) : null;
                head.replaceChildren(...(count === null ? [] : count === 0 ? ["No cells inside"] : [h("b", null, n(count)), count === 1 ? " cell" : " cells"]));
                catLink.hidden = typing && !first.length;
                catLink.replaceChildren(...(typing ? ["Choose existing"] : [icon("plus", "xs"), "New category"]));
                if (typing) {
                    const field = h("input.sm-input.sm-rg-bigfield", { type: "text", value: typed, placeholder: "Name the category", spellcheck: "false", "aria-label": "New category" });
                    field.addEventListener("keydown", (e) => {
                        if (e.key === "Enter" && field.value.trim()) { e.preventDefault(); e.stopPropagation(); setCategory(field.value); }
                    });
                    field.addEventListener("input", () => { typed = field.value; addBtn.disabled = !typed.trim(); });
                    catRow.replaceChildren(field);
                    setTimeout(() => { if (field.isConnected && !list) field.focus({ preventScroll: true }); }, 0);
                } else {
                    catRow.replaceChildren(h("button.sm-rg-catbtn.is-big", { type: "button", "aria-haspopup": "listbox", "aria-expanded": String(list === "category"),
                        "aria-label": "Category: " + category, onclick: () => toggleList("category") },
                    h("span.sm-rg-swatch", { style: { background: catTint(category) } }), h("span.sm-rg-namer-word" + newCat, { "data-tooltip": category.length > 18 ? category : null }, category), icon("chevD", "xs")));
                }
                if (list === "category") {
                    catRow.append(freshList(menuOf(categoryItems(), category, setCategory,
                        h("button.sm-rg-cat.is-add", { type: "button", onclick: newCategory }, icon("plus", "xs"), h("span.sm-rg-cat-name", null, "New category"))), newList));
                }
                const others = rows().filter((r) => !r.qc && r.category === category).length;
                const moves = category && others && column !== columnOf(category);
                colRow.replaceChildren(
                    h("button.sm-rg-catbtn" + (over ? ".is-bad" : ""), { type: "button", "aria-haspopup": "listbox", "aria-expanded": String(list === "column"),
                        "aria-label": "Save labels to data column " + column, onclick: () => toggleList("column") },
                    icon("table", "xs"), h("span.sm-rg-namer-word" + newCol, null, column), icon("chevD", "xs")));
                if (list === "column") colRow.append(freshList(menuOf(columnItems(), column, setColumn, columnFoot()), newList));
                colNote.replaceChildren(...[
                    moves ? h("p.sm-rg-namer-note", null, "Moves " + (others === 1 ? "the other " + category + " ROI" : "all " + n(others) + " other " + category + " ROIs") + " there too.") : null,
                    isData(column) ? h("p.sm-rg-namer-note", null, "Cells outside your ROIs keep their label.") : null,
                    problem ? h("p.sm-rg-namer-note.is-bad", null, problem) : null].filter(Boolean));
                note.hidden = !over;
                note.replaceChildren();
                if (over) {
                    const names = over.keys.map(nameOf);
                    const said = names.length > 2 ? names.slice(0, 2).join(", ") + " and " + (names.length - 2) + " more" : names.join(" and ");
                    note.append(h("strong", null, plural(over.cells, "cell") + (over.cells === 1 ? " is" : " are") + " already in " + said),
                        h("div.sm-rg-namer-fix", null,
                            tipped(button("New column", { class: "sm-btn-sm", onclick: () => setColumn(freeColumn(category)) }), "Save " + category + " to " + freeColumn(category)),
                            tipped(button("Trim", { class: "sm-btn-sm", onclick: () => trim() }), "Cut it back to their edge"),
                            tipped(button("Edit outline", { class: "sm-btn-sm", onclick: () => { put(); setTool("select"); } }), "Keep it and drag its corners")));
                }
                addBtn.disabled = (typing ? !typed.trim() : !category) || Boolean(over);
                S.pendingOver = over ? { keys: over.keys, shape } : null;
                paintInk();
            }
            function freshList(node, is) { if (is) node.classList.add("is-fresh"); return node; }
            async function trim() {
                try {
                    const answer = await json(nbPath + "/regions/trim", { method: "POST", headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(Object.assign(body({ geometry: shape(), category, column }), { image: S.image, key: "pending" })) });
                    if (settled) return;
                    if (m) { m.geometry = answer.geometry; m.geometryPx = pxGeometry(answer.geometry); }
                    else { geometry = answer.geometry; S.pending = geometry; }
                    check();
                } catch (err) { problem = err.message; paint(); }
            }
            /** Into the list, as it is. */
            function put() {
                settled = true;
                W.outline = null;
                const g = shape();
                UI().close();
                // The next mark starts a new ROI, as this one did.
                if (m) { S.magic = null; setMagicMode("new"); }
                addDraft(g, category, column);
                stage.focus({ preventScroll: true });
            }
            function add() {
                const field = typing && catRow.querySelector("input");
                if (field && field.value.trim()) { addNext = true; setCategory(field.value); return; }
                if (!category || over || settled) return;
                if (checking) { addNext = true; return; }
                put();
            }
            const pop = h("div.sm-rg-namer", { role: "dialog", "aria-label": "New ROI", tabindex: "-1" },
                h("div.sm-rg-namer-head", null, h("span", null, "New ROI"), head),
                m ? h("p.sm-rg-namer-note", null, "To change it first, pick Extend or Subtract at the top of the map and mark the part.") : null,
                h("div.sm-rg-namer-field", null, h("div.sm-rg-namer-label", null, h("span", null, "Category"), catLink), catRow),
                h("div.sm-rg-namer-field", null, h("div.sm-rg-namer-label", null,
                    h("span", { "data-tooltip": "Every cell inside gets the category in this column" }, "Save labels to data column")), colRow, colNote),
                note,
                h("div.sm-rg-namer-actions", null,
                    button("Discard", { kind: "quiet", onclick: () => { settled = true; W.outline = null; noteWork(); UI().close(); if (m) { S.magic = null; paintStatus(); } paintInk(); } }),
                    addBtn));
            pop.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === pop) { e.preventDefault(); add(); } });
            // A click in the box beside an open menu closes the menu.
            pop.addEventListener("pointerdown", (e) => { if (list && !e.target.closest(".sm-rg-namer-pick")) { list = null; paint(); } });
            // Beside the shape, clear of it where there is room: on its right, else on its left. Placed once, with room
            // kept under it for the note of shared cells, so nothing done in the box moves it.
            const WIDE = 304, b = G().bounds(geometry), anchor = h("span.sm-rg-anchor");
            stage.parentNode.append(anchor);
            let placed = null;
            function beside() {
                const size = window.innerWidth + "x" + window.innerHeight;
                if (placed && placed.size === size) return placed;
                const r = stage.getBoundingClientRect(), [ax, ay] = gl.toScreen(b[0], b[1]), [bx, by] = gl.toScreen(b[2], b[3]);
                const x0 = r.left + Math.min(ax, bx), x1 = r.left + Math.max(ax, bx), mid = r.top + (ay + by) / 2;
                const right = x1 + 12 + WIDE <= r.right - 8, left = !right && x0 - 12 - WIDE >= r.left + 8;
                const top = Math.max(r.top + 8, Math.min(mid - 90, window.innerHeight - 8 - pop.offsetHeight - 78));
                pop.style.setProperty("--from", (left ? "100% " : "0 ") + Math.round(Math.max(0, Math.min(pop.offsetHeight, mid - top))) + "px");
                placed = { size, top, left: right ? x1 + 12 : left ? x0 - 12 - WIDE : r.right - 8 - WIDE };
                return placed;
            }
            // The shape stays drawn while its box is open (magic select's is drawn as its outline being made).
            if (!m) S.pending = geometry;
            S.dropped = null;
            let floated = null;
            const image = S.image;
            render();
            // The page going now, with the box open, keeps the outline as closing the sheet does.
            if (!m) { W.outline = { geometry, image }; noteWork(); }
            floated = UI().float(anchor, pop, { width: WIDE, at: beside, onEscape: () => {
                if (list) { list = null; paint(); pop.focus({ preventScroll: true }); return true; }
                if (typing && first.length) { backToList(); return true; }
                return false;
            }, onClose: () => {
                anchor.remove();
                S.pendingOver = null;
                if (!m) S.pending = null;
                paintInk();
                // Closed by a click elsewhere or Escape: the drawing can be had back.
                if (!settled && !m) {
                    settled = true;
                    W.outline = null;
                    noteWork();
                    S.dropped = { geometry, image, category: typing ? typed.trim() : category, column, over: Boolean(over), at: Date.now() };
                    ws.toast("The ROI was not added.", { label: "Bring it back", run: () => bringBack() });
                }
            } });
            check();
            if (!typing) setTimeout(() => pop.focus({ preventScroll: true }), 0);
        }

        load();
        return api;
    }

    /** `hasWork`: whether a notebook has ROI work not saved; `stay`: a navigation that keeps it is starting. */
    const face = { open, get current() { return current; }, hasWork: (id) => pending(workOf(id)), stay };
    return face;
})();
