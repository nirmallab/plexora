// An embedding to select cells on, in the notebook and in a window over the
// tissue.
//
// One controller, two skins: `theme: "light"` is a UMAP step's result on the
// notebook page (a toolbar above the plot, an Annotate panel beside it);
// `theme: "glass"` is the floating window in the viewer (its head holds the
// two menus, a footer under the plot holds the count, Highlight / Dim others /
// Only and Annotate). Inside the plot both are the same: a column of tools on
// the left (Navigate, Lasso, Polygon, Brush, Eraser, add / take away, Undo,
// Redo, Clear), zoom and the point size on the right, the legend at the
// bottom right -- a group list that hides and shows groups, or a scale.
//
// Every cell is drawn (scimapScatterGL.js) and every tool tests every cell,
// not a sample. The data comes once, as binary (server/embedding.py): the
// coordinates, each cell's identity in the viewer (project + mask label), and
// a colour column when it is chosen.
//
// The selection is not this view's. It lives in core's selection
// (services/cellSelection.js), keyed by project and mask label, with its Undo
// history, so the tissue (Cell Explorer draws it), the other view and the
// next page all see the same cells, and Undo steps back whichever of them
// made the change. A tool here writes it; a change made elsewhere is read
// back into the plot.
//
// View data's Spatial tab uses it read-only (`readOnly`, `dataId`: one data
// object, a subset or All cells): no Annotate, no labels, no saved
// selections; selecting still works and still goes to core's selection.
// `outlines` draws the image's ROIs over a tissue map; `inspect` shows a card
// for the cell under the pointer (a click pins it).
//
// Depends on nothing of the notebook page, so the viewer can load it alone
// (with scimapPicker.js for its menus).
window.ScimapEmbed = (function () {
    "use strict";

    const MISSING = 0xFFFF;
    // A continuous colour's maps (viridis, magma, ...) are scimapColormaps.js's,
    // shared with the ROIs sheet and the plot sidebar.
    const CM = () => window.ScimapColormaps;
    const SETTINGS_KEY = "plexora:scimap-embed:settings";
    const kept = new Map();
    const dataCache = new Map();

    /** Every frame read so far: an image just linked (ScimapTissue.linked) is read again, not answered from here. */
    function forgetFrames() {
        for (const key of Array.from(dataCache.keys())) if (key.includes("|frame|")) dataCache.delete(key);
    }
    if (window.ScimapTissue && window.ScimapTissue.onLinked) window.ScimapTissue.onLinked(forgetFrames);

    // -- small helpers ------------------------------------------------------

    function h(tag, attrs, ...children) {
        const [name, ...classes] = tag.split(".");
        const node = document.createElement(name || "div");
        if (classes.length) node.className = classes.join(" ");
        for (const [k, v] of Object.entries(attrs || {})) {
            if (v === null || v === undefined || v === false) continue;
            if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
            else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
            else if (k === "value") node.value = v;
            else node.setAttribute(k, v === true ? "" : v);
        }
        children.flat(Infinity).forEach((c) => {
            if (c === null || c === undefined || c === false) return;
            node.append(c instanceof Node ? c : document.createTextNode(String(c)));
        });
        return node;
    }

    /** `node.append` that skips null: append(null) writes the text "null". */
    function append(node, ...children) {
        node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
        return node;
    }

    const ICONS = {
        navigate: '<path d="M5 3l14 7-6 2-2 6-6-15Z" stroke-linejoin="round"/>',
        lasso: '<path d="M6 5c4-3 12-2 13 4s-6 9-11 8-5-9-2-12Z" stroke-dasharray="2.5 3"/>',
        polygon: '<path d="M5 9 12 4l7 5-3 10H8L5 9Z" stroke-linejoin="round"/><circle cx="5" cy="9" r="1.4" fill="currentColor"/><circle cx="12" cy="4" r="1.4" fill="currentColor"/><circle cx="19" cy="9" r="1.4" fill="currentColor"/>',
        brush: '<path d="M18 3 9 12M7 14c-2 0-3 2-3 4 0 1-1 2-2 2 2 1 6 1 7-2 1-1 1-3-2-4Z"/>',
        eraser: '<path d="m14 4 6 6-9 9H6l-3-3 11-12ZM9 9l6 6M11 19h9" stroke-linejoin="round"/>',
        add: '<path d="M12 6v12M6 12h12"/>',
        sub: '<path d="M6 12h12"/>',
        undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
        redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
        clear: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
        more: '<circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
        plus: '<path d="M12 5v14M5 12h14"/>',
        minus: '<path d="M5 12h14"/>',
        fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
        dots: '<circle cx="6" cy="16" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="13" r="2.4" fill="currentColor" stroke="none"/><circle cx="18.5" cy="9" r="3.4" fill="currentColor" stroke="none"/>',
        eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
        eyeOff: '<path d="M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4M6.6 6.6C3.9 8.3 2 12 2 12s3.6 7 10 7a9.6 9.6 0 0 0 4.3-1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
        tag: '<path d="M3 12V4h8l10 10-8 8L3 12Z" stroke-linejoin="round"/><circle cx="7.5" cy="7.5" r="1.4" fill="currentColor"/>',
        help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17v.5"/>',
        external: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
        // View in tissue's mark, the notebook's own (scimapIcons.js `image`).
        image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
        download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
        // Fullscreen as arrows out (in to leave it): the corners are Fit's, and the two sit in one group.
        full: '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
        unfull: '<path d="M20 4l-6 6M14 4v6h6M4 20l6-6M10 20v-6H4"/>',
        x: '<path d="M6 6l12 12M18 6 6 18"/>',
        chevD: '<path d="m6 9 6 6 6-6"/>',
        chevR: '<path d="m9 6 6 6-6 6"/>',
        bars: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
        bookmark: '<path d="M5 3h14v18l-7-5-7 5V3Z" stroke-linejoin="round"/>',
        layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z" stroke-linejoin="round"/><path d="m3 13 9 5 9-5"/>',
        embed: '<path d="M4 4v16h16"/><circle cx="9" cy="14" r="1.2" fill="currentColor"/><circle cx="13" cy="9" r="1.2" fill="currentColor"/><circle cx="17" cy="12" r="1.2" fill="currentColor"/>',
    };

    /** A category legend into `legend` (an `.sm-emb-legend`): the column as a
     *  fold button, an eye that hides or shows every group, then a row per
     *  group with its swatch, count and share. The UMAP's, and the tissue
     *  map's beside it (scimapFigures.js), so the two read the same.
     *  `meta`: {column, categories, colors, counts, missing}; `o`: {n, hidden
     *  (a Set of codes), collapsed, glass, onFold(), onAll(codes to hide),
     *  sel}. `sel` ({counts: per code, the last for no value; total}): a
     *  selection, so each row reads what of it is in that group, and the
     *  groups it has none of are dimmed. */
    function fillLegend(legend, meta, o) {
        legend.removeAttribute("data-tip");
        // The last paint's pickers: each parks a popover on <body> and listens on document.
        (legend.smPickers || []).forEach((p) => p.destroy && p.destroy());
        legend.smPickers = [];
        const pick = typeof o.onColor === "function" && typeof ColorSwatchPicker === "function";
        const hidden = o.hidden || new Set();
        const collapsed = Boolean(o.collapsed);
        const codes = meta.categories.map((_, i) => i);
        if (meta.missing) codes.push(MISSING);
        const anyHidden = hidden.size > 0;
        const head = h("div.sm-emb-legend-head", null,
            h("button.sm-emb-legend-title", { type: "button", "aria-expanded": String(!collapsed),
                "data-tip": collapsed ? "Show the legend" : "Fold the legend",
                onclick: () => o.onFold && o.onFold() },
            icon(collapsed ? "chevR" : "chevD", 10), h("span", null, meta.column)),
            h("button.sm-emb-legend-all", { type: "button", "data-tip": anyHidden ? "Show every group" : "Hide every group",
                "aria-label": anyHidden ? "Show every group" : "Hide every group",
                onclick: () => o.onAll && o.onAll(anyHidden ? [] : codes) }, icon(anyHidden ? "eyeOff" : "eye", 13)));
        legend.append(head);
        const sel = o.sel && o.sel.total > 0 ? o.sel : null;
        legend.classList.toggle("has-sel", Boolean(sel));
        if (sel) legend.append(h("div.sm-emb-legend-sel", null, h("strong", null, fmt(sel.total) + " selected"),
            h("span", null, " of " + fmt(o.n || 0))));
        if (collapsed) return;
        // Clustering's suggested names (ScimapUi.names): muted beside each id, said once to be inferred.
        // The legend's own names (the server's, for the data object it draws), else the page's lookup on the main data.
        const N = window.ScimapUi && window.ScimapUi.names;
        const own = Boolean(N && Array.isArray(meta.names) && meta.names.some(Boolean));
        const index = own ? new Map(meta.categories.map((c, i) => [c, i])) : null;
        const nameOf = own ? (cat) => {
            const i = index.has(cat) ? index.get(cat) : -1;
            const named = i >= 0 ? meta.names[i] : null;
            if (!named) return null;
            // The page's record (its candidates for the hover) only when it says the same name.
            const rec = N.of(meta.column, meta.data)(cat);
            return rec && rec.name === named ? rec : { name: named, top: [] };
        } : (N && N.has(meta.column, meta.data) ? N.of(meta.column, meta.data) : null);
        legend.classList.toggle("has-names", Boolean(nameOf));
        if (nameOf) legend.append(N.inferred("is-legend"));
        const list = h("div.sm-emb-legend-list", { role: "listbox", "aria-multiselectable": "true", "aria-label": "Groups shown" });
        codes.forEach((code) => {
            const name = code === MISSING ? "No value" : meta.categories[code];
            const all = code === MISSING ? meta.missing : (meta.counts ? meta.counts[code] : 0);
            const inSel = sel ? sel.counts[code === MISSING ? meta.categories.length : code] || 0 : 0;
            const count = sel ? inSel : all;
            const color = code === MISSING ? (o.glass ? "#78829a" : "#c9ced8") : meta.colors[code];
            const off = hidden.has(code);
            const empty = sel && !inSel;
            list.append(h("div.sm-emb-legend-row" + (off ? ".is-off" : "") + (empty ? ".is-empty" : ""), { role: "option",
                "aria-selected": String(!off), "data-code": String(code),
                title: sel ? name + ": " + fmt(inSel) + " of the " + fmt(sel.total) + " selected, " + fmt(all) + " in all" : name },
            pick && code !== MISSING ? swatchPicker(legend, color, name, (hex) => o.onColor(code, hex))
                : h("span.sm-emb-swatch", { style: { background: color } }), h("span.sm-emb-legend-name", null, name,
                nameOf && code !== MISSING ? N.tag(nameOf(name), { focusable: false }) : null),
            h("span.sm-emb-legend-n", null, fmt(count)), h("span.sm-emb-legend-p", null, pct(count, sel ? sel.total : o.n || 0))));
        });
        if (codes.length > LEGEND_SEARCH) {
            // Many groups: a search over their names, kept across repaints (a colour, a selection).
            const filter = () => {
                const q = (legend.smQuery || "").trim().toLowerCase();
                list.querySelectorAll(".sm-emb-legend-row").forEach((row) => {
                    row.hidden = Boolean(q) && !row.textContent.toLowerCase().includes(q);
                });
            };
            const search = h("input.sm-emb-legend-search", { type: "search", placeholder: "Search " + codes.length + " groups",
                "aria-label": "Search the groups", value: legend.smQuery || "", spellcheck: "false", autocomplete: "off" });
            search.addEventListener("input", () => { legend.smQuery = search.value; filter(); });
            search.addEventListener("keydown", (e) => e.stopPropagation());
            legend.append(search);
            filter();
        }
        legend.append(list);
    }

    //: Past this many groups a legend has a search.
    const LEGEND_SEARCH = 12;
    /** The least a cell's dot is over an image, in CSS pixels (times the Point size control): zoomed out to a
     *  whole tissue a cell is under a pixel, and a dot that small reads as nothing over bright stain. */
    const IMAGE_DOT_FLOOR = 5;
    /** Over an image a dot is at least this share of the mean spacing between cells on screen, so it keeps
     *  about the size of the cell under it as one zooms in (up to the 18 px every dot stops at). */
    const IMAGE_DOT_FILL = 0.7;

    //: The picker's one-click colours: SCIMAP Pro's Okabe-Ito, then a grey (palette.py), then black and white.
    const PICK_PRESETS = [
        { label: "Blue", hex: "#0072b2" }, { label: "Orange", hex: "#c68800" }, { label: "Green", hex: "#009e73" },
        { label: "Pink", hex: "#cc79a7" }, { label: "Sky blue", hex: "#4a9ccb" }, { label: "Vermilion", hex: "#d55e00" },
        { label: "Olive", hex: "#9f9728" }, { label: "Grey", hex: "#606060" }, { label: "Red", hex: "#d62728" },
        { label: "Purple", hex: "#aa40fc" }, { label: "Brown", hex: "#8c564b" }, { label: "Black", hex: "#000000" },
        { label: "White", hex: "#ffffff" },
    ];

    /** A legend swatch that opens core's colour picker (ColorSwatchPicker, as everywhere in Plexora). */
    function swatchPicker(legend, color, name, onChange) {
        // The picker is made on the first click, not with the row: each one parks a popover on <body> and listens
        // on document, and a legend of 200 groups made and destroyed 200 of them on every selection change.
        const mount = h("span.sm-emb-swatch-pick.color-swatch-mount");
        const title = "Colour for " + name;
        const stand = h("button.channel-color-swatch", { type: "button", title, "aria-label": title,
            "aria-haspopup": "true", "aria-expanded": "false", style: { "--swatch-color": color } });
        stand.style.setProperty("--swatch-color", color);
        stand.addEventListener("click", (e) => {
            e.stopPropagation();
            const now = stand.style.getPropertyValue("--swatch-color") || color;
            const picker = new ColorSwatchPicker(mount, { value: now, presets: PICK_PRESETS, title, onChange });
            legend.smPickers.push(picker);
            picker.open();
        }, { once: true });
        mount.append(stand);
        return mount;
    }

    function icon(name, size) {
        const span = document.createElement("span");
        span.className = "sm-emb-ico";
        span.setAttribute("aria-hidden", "true");
        span.innerHTML = '<svg viewBox="0 0 24 24" width="' + (size || 15) + '" height="' + (size || 15) +
            '" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">' + (ICONS[name] || "") + "</svg>";
        return span;
    }

    const fmt = (n) => Number(n || 0).toLocaleString("en-US");
    const pct = (part, whole) => {
        if (!whole) return "0%";
        const v = (100 * part) / whole;
        return (v >= 10 || v === 0 ? v.toFixed(1) : v < 0.1 ? v.toFixed(2) : v.toFixed(1)) + "%";
    };
    const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
    const MOD = isMac ? "⌘" : "Ctrl+";
    const ALT = isMac ? "⌥" : "Alt";

    function hex(color) {
        const m = /^#?([0-9a-f]{6})$/i.exec(String(color || "").trim());
        if (!m) return [150, 156, 168];
        const v = parseInt(m[1], 16);
        return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
    }

    function defaultBase() {
        const root = document.getElementById("sm_workspace");
        if (root && root.dataset.base) return root.dataset.base;
        return typeof window.plexoraUrl === "function" ? window.plexoraUrl("/plugins/scimap") : "/plugins/scimap";
    }

    function readSettings() {
        try {
            return Object.assign({ pointScale: 1, brush: 18, tool: "lasso", panel: true, legend: true },
                JSON.parse(window.localStorage.getItem(SETTINGS_KEY) || "{}"));
        } catch (err) {
            return { pointScale: 1, brush: 18, tool: "lasso", panel: true, legend: true };
        }
    }

    function writeSettings(settings) {
        try { window.localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch (err) { /* this page only */ }
    }

    // -- the data, binary --------------------------------------------------

    function unpack(buffer) {
        const view = new DataView(buffer);
        const magic = String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3));
        if (magic !== "PXB1") throw new Error("Unexpected answer from the server.");
        const length = view.getUint32(4, true);
        const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 8, length)));
        const start = 8 + length;
        const arrays = {};
        const types = { float32: Float32Array, uint16: Uint16Array, uint32: Uint32Array, uint8: Uint8Array, int32: Int32Array };
        (meta.arrays || []).forEach((a) => {
            const Type = types[a.dtype];
            arrays[a.name] = Type ? new Type(buffer, start + a.offset, a.length) : null;
        });
        return { meta, arrays };
    }

    class Data {
        /** `cell`: the step whose data is read (BEGINNER-R5-01: a step run on
         *  a subset draws from the subset's file), else the notebook's All cells. */
        constructor(base, notebookId, cell, dataId) {
            this.base = base.replace(/\/$/, "");
            this.nb = "/api/notebooks/" + encodeURIComponent(notebookId);
            this.cell = cell || null;
            // View data reads one data object (a subset) by its id; "main" is
            // All cells, the same as naming none.
            this.dataId = dataId && dataId !== "main" ? String(dataId) : null;
            const on = [];
            if (cell) on.push("cell=" + encodeURIComponent(cell));
            if (this.dataId) on.push("data=" + encodeURIComponent(this.dataId));
            this.on = on.join("&");
            this.key = this.nb + (cell ? "@" + cell : "") + (this.dataId ? "#" + this.dataId : "");
        }

        /** `path` with the step named, after any query it already has. */
        at(path) {
            if (!this.on) return this.nb + path;
            return this.nb + path + (path.includes("?") ? "&" : "?") + this.on;
        }

        async json(path, init) {
            const response = await fetch(this.base + path, init);
            let body = null;
            try { body = await response.json(); } catch (err) { body = null; }
            if (!response.ok || !body || body.success === false) {
                throw new Error((body && body.message) || ("The server answered " + response.status));
            }
            return body;
        }

        async bin(path) {
            const response = await fetch(this.base + path);
            if (!response.ok) {
                let message = "The server answered " + response.status;
                try { message = (await response.json()).message || message; } catch (err) { /* keep */ }
                throw new Error(message);
            }
            return unpack(await response.arrayBuffer());
        }

        cached(key, stamp, load) {
            const hit = dataCache.get(key);
            if (hit && hit.stamp === stamp) return hit.promise;
            const promise = load().catch((err) => { dataCache.delete(key); throw err; });
            dataCache.set(key, { stamp, promise });
            if (dataCache.size > 24) dataCache.delete(dataCache.keys().next().value);
            return promise;
        }

        post(path, body) {
            // The write routes take no data object: a label or a selection
            // drawn on a subset would land on All cells' rows.
            if (this.dataId) return Promise.reject(new Error("This view only reads its data."));
            const sent = Object.assign({}, body || {});
            if (this.cell && sent.cell === undefined) sent.cell = this.cell;
            return this.json(this.nb + path, { method: "POST", headers: { "Content-Type": "application/json" },
                                               body: JSON.stringify(sent) });
        }

        info() { return this.json(this.at("/embedding")).then((a) => a.embedding); }
        /** Two coordinates per cell: an embedding's two dimensions, or the
         *  cells' positions (`spatial`), one image's when `image` is named. */
        coords(key, stamp, where) {
            const w = where || {};
            const q = "key=" + encodeURIComponent(key) + (w.dims ? "&dims=" + w.dims.join(",") : "")
                + (w.image ? "&image=" + encodeURIComponent(w.image) : "");
            return this.cached(this.key + "|xy|" + q, stamp, () => this.bin(this.at("/embedding/coords?" + q)));
        }
        identity(stamp) {
            return this.cached(this.key + "|id", stamp, () => this.bin(this.at("/embedding/identity")));
        }
        /** Where one image's pixels sit under the cells, its channels and their windows (server/tissue.py), or
         *  `{none, link}` saying why there is no image. */
        frame(image, stamp) {
            const q = "image=" + encodeURIComponent(image || "");
            return this.cached(this.key + "|frame|" + q, stamp, () => this.json(this.at("/tissue/frame?" + q))
                .then((a) => a.frame));
        }
        /** One tile of a channel, and of the mask's labels: the URL OpenSeadragon asks for. */
        tileUrl(frame, level, x, y, channel) {
            return this.base + this.nb + "/tissue/tile/" + encodeURIComponent(frame.project) + "/" + level + "/" + x
                + "_" + y + ".webp?ch=" + encodeURIComponent(channel) + "&c=" + encodeURIComponent(frame.version);
        }
        labelUrl(frame, level, x, y) {
            return this.base + this.nb + "/tissue/labels/" + encodeURIComponent(frame.project) + "/" + level + "/" + x
                + "_" + y + ".png?c=" + encodeURIComponent(frame.version);
        }
        /** Neighbors of one image as row pairs: within `radius` or each cell's `knn` nearest, a pair of kinds of
         *  `column` when `a` and `b` are named (an Image overlay's edges). */
        edges(image, spec, stamp) {
            const q = "image=" + encodeURIComponent(image || "") + "&column=" + encodeURIComponent(spec.column || "")
                + "&a=" + encodeURIComponent(spec.a || "") + "&b=" + encodeURIComponent(spec.b || "")
                + (spec.knn ? "&knn=" + encodeURIComponent(spec.knn) : "&radius=" + encodeURIComponent(spec.radius || ""));
            return this.cached(this.key + "|edges|" + q, stamp, () => this.bin(this.at("/embedding/edges.bin?" + q)));
        }
        /** Each cell of one image joined to its nearest cell of `target` (an Image overlay's links). */
        links(image, spec, stamp) {
            const q = "image=" + encodeURIComponent(image || "") + "&column=" + encodeURIComponent(spec.column || "")
                + "&source=" + encodeURIComponent(spec.source || "") + "&target=" + encodeURIComponent(spec.target || "");
            return this.cached(this.key + "|links|" + q, stamp, () => this.bin(this.at("/embedding/links.bin?" + q)));
        }
        color(column, stamp, layer) {
            const q = "column=" + encodeURIComponent(column) + (layer ? "&layer=" + encodeURIComponent(layer) : "");
            return this.cached(this.key + "|c|" + q, stamp, () => this.bin(this.at("/embedding/color?" + q)));
        }
        label(body) { return this.post("/labels", body).then((a) => a.labels); }
        undo() { return this.post("/labels/undo").then((a) => a.labels); }
        overlay(column) { return this.post("/overlay", { column }); }
        saveSelection(body) { return this.post("/selections", body).then((a) => a.saved); }
        /** One row's obs `columns` (View data's table window, one row long),
         *  as {index, <column>: value}. */
        row(index, columns) {
            return this.json(this.nb + "/dataview/table", { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ data: this.dataId || "main", block: "obs", start: index, stop: index + 1, columns }) })
                .then((a) => {
                    const w = a.window || {};
                    const values = (w.rows || w.values || [])[0] || [];
                    const out = { index: (w.index || [])[0] };
                    (w.columns || []).forEach((name, k) => { out[name] = values[k]; });
                    return out;
                });
        }
    }

    /** The outer rings and holes of a GeoJSON Polygon or MultiPolygon, for
     *  the viewer, which loads this file without scimapRegionGeom.js. */
    function rings(geometry) {
        const G = window.ScimapRegionGeom;
        if (G && G.rings) return G.rings(geometry);
        if (!geometry) return [];
        if (geometry.type === "Polygon") return geometry.coordinates || [];
        if (geometry.type === "MultiPolygon") return [].concat(...(geometry.coordinates || []));
        return [];
    }

    /** A number short enough for the hover card. */
    /** Round values between `lo` and `hi` for a log legend: 1, 2, 5 times a power of ten (1, 3 or the powers
     *  alone when there are more than five), as figures.log_ticks does for the plots. */
    function logTicks(lo, hi) {
        lo = Math.max(0, lo);
        if (!(hi > lo)) return [];
        const first = Math.floor(Math.log10(Math.max(lo, hi / 100, 1e-3)));
        const last = Math.ceil(Math.log10(hi));
        const within = (steps) => {
            const out = [];
            for (let k = first; k <= last; k += 1) {
                steps.forEach((m) => { const t = Number((m * Math.pow(10, k)).toPrecision(6)); if (t >= lo && t <= hi) out.push(t); });
            }
            return out;
        };
        let ticks = within([1, 2, 5]);
        if (ticks.length > 5) ticks = within([1, 3]);
        if (ticks.length > 5) ticks = within([1]);
        return ticks;
    }

    function tickText(v) {
        return v >= 1 ? Math.round(v).toLocaleString("en-US") : String(Number(v.toPrecision(2)));
    }

    function fmtValue(v) {
        if (!(v === v)) return "No value";
        const a = Math.abs(v);
        if (a >= 1000) return Math.round(v).toLocaleString("en-US");
        if (a >= 100) return v.toFixed(1);
        if (a >= 1 || a === 0) return v.toFixed(2);
        return v.toPrecision(3);
    }

    /** A round length (1, 2 or 5 times a power of ten) at most `most`. */
    function niceLength(most) {
        if (!(most > 0) || !isFinite(most)) return 0;
        const p = Math.pow(10, Math.floor(Math.log10(most)));
        const f = most / p;
        return (f >= 5 ? 5 : f >= 2 ? 2 : 1) * p;
    }

    function fmtLength(v) {
        return v >= 1000 && v % 1000 === 0 && v >= 10000 ? (v / 1000) + "k" : String(Math.round(v * 1000) / 1000);
    }

    /** Bins along the longer side of a heat surface, the blur in bins, the score at which colour starts (a
     *  score near 0 says nothing) and the score at full colour. */
    //: The colours a channel takes when the image opens, in order: the nuclear stain blue (the main viewer's
    //: first), then colours apart from it and each other on black.
    const IMAGE_COLORS = ["#3d7bff", "#22e07a", "#ff4d4d", "#ffd23d", "#e64dff", "#2de2e6"];

    const HEAT_BINS = 160;
    const HEAT_SIGMA = 2.2;
    const HEAT_FROM = 0.5;
    const HEAT_FULL = 3;

    function blur(grid, nx, ny, sigma) {
        const r = Math.max(1, Math.ceil(sigma * 3));
        const k = new Float32Array(2 * r + 1);
        for (let i = -r; i <= r; i += 1) k[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma));
        const tmp = new Float32Array(grid.length);
        const out = new Float32Array(grid.length);
        for (let y = 0; y < ny; y += 1) {
            for (let x = 0; x < nx; x += 1) {
                let s = 0;
                for (let i = -r; i <= r; i += 1) {
                    const xx = x + i;
                    if (xx >= 0 && xx < nx) s += grid[y * nx + xx] * k[i + r];
                }
                tmp[y * nx + x] = s;
            }
        }
        for (let y = 0; y < ny; y += 1) {
            for (let x = 0; x < nx; x += 1) {
                let s = 0;
                for (let i = -r; i <= r; i += 1) {
                    const yy = y + i;
                    if (yy >= 0 && yy < ny) s += tmp[yy * nx + x] * k[i + r];
                }
                out[y * nx + x] = s;
            }
        }
        return out;
    }

    /** A smooth surface of one score per cell over the cells drawn (`xy` interleaved, NaN where a cell is not
     *  drawn): the mean score of each bin, both sums blurred, coloured blue (low) to red (high) through clear
     *  at 0, and faded where few cells are. `{image, x0, y0, bin, nx, ny}` or null when nothing is scored. */
    function heatSurface(xy, n, extent, values) {
        const [x0, x1, y0, y1] = extent;
        const span = Math.max(x1 - x0, y1 - y0);
        if (!(span > 0) || !values || !n) return null;
        const bin = span / HEAT_BINS;
        const nx = Math.max(1, Math.ceil((x1 - x0) / bin) + 1);
        const ny = Math.max(1, Math.ceil((y1 - y0) / bin) + 1);
        const sum = new Float32Array(nx * ny);
        const count = new Float32Array(nx * ny);
        let scored = 0;
        for (let i = 0, p = 0; i < n; i += 1, p += 2) {
            const x = xy[p];
            const y = xy[p + 1];
            const v = values[i];
            if (!(x === x) || !(y === y) || !(v === v) || !isFinite(v)) continue;
            const j = Math.min(ny - 1, Math.floor((y - y0) / bin)) * nx + Math.min(nx - 1, Math.floor((x - x0) / bin));
            sum[j] += v;
            count[j] += 1;
            scored += 1;
        }
        if (!scored) return null;
        const s = blur(sum, nx, ny, HEAT_SIGMA);
        const c = blur(count, nx, ny, HEAT_SIGMA);
        // Faded out where the blurred cell count drops below a third of a typical bin inside the tissue.
        const filled = Array.from(c).filter((v) => v > 1e-3).sort((a, b) => a - b);
        const typical = filled.length ? filled[Math.floor(filled.length / 2)] : 1;
        const canvas = document.createElement("canvas");
        canvas.width = nx;
        canvas.height = ny;
        const g = canvas.getContext("2d");
        const img = g.createImageData(nx, ny);
        const hot = [215, 48, 39];
        const cold = [49, 104, 180];
        for (let j = 0; j < nx * ny; j += 1) {
            if (c[j] <= 1e-3) continue;
            const z = s[j] / c[j];
            const t = Math.max(0, Math.min(1, (Math.abs(z) - HEAT_FROM) / (HEAT_FULL - HEAT_FROM)));
            if (t <= 0) continue;
            const fade = Math.min(1, c[j] / (typical / 3));
            const rgb = z >= 0 ? hot : cold;
            const q = j * 4;
            img.data[q] = rgb[0];
            img.data[q + 1] = rgb[1];
            img.data[q + 2] = rgb[2];
            img.data[q + 3] = Math.round(255 * 0.85 * Math.pow(t, 0.75) * fade);
        }
        g.putImageData(img, 0, 0);
        return { image: canvas, x0, y0, bin, nx, ny };
    }

    /** What the image viewer is to show, as a map shows it: `view` (the box on screen in image pixels), `channels`
     *  [{name, color, window}] and `cells` (none | centroids | outlines | filled). The Embed, the ROIs and the Subsets
     *  map share it. */
    function viewNoteOf(gl, canvas, frame, channels, cells) {
        const note = {};
        if (frame && !frame.none && frame.transform && gl && gl.n) {
            const [ax, bx, ay, by] = frame.transform;
            const w = canvas.clientWidth || 1, hh = canvas.clientHeight || 1;
            const [x0, y0] = gl.toData(0, 0);
            const [x1, y1] = gl.toData(w, hh);
            const X = [ax * x0 + bx, ax * x1 + bx], Y = [ay * y0 + by, ay * y1 + by];
            if (X.concat(Y).every(Number.isFinite)) {
                note.view = { x: Math.min(X[0], X[1]), y: Math.min(Y[0], Y[1]), width: Math.abs(X[1] - X[0]), height: Math.abs(Y[1] - Y[0]) };
            }
        }
        if (channels) {
            note.channels = channels.filter((c) => c.visible !== false).map((c) => Object.assign({ name: c.name, color: c.color },
                c.lo !== null && c.lo !== undefined && c.hi !== null && c.hi !== undefined ? { window: [c.lo, c.hi] } : {}));
        }
        if (cells) note.cells = cells;
        return note;
    }

    function bitmaskBase64(rows) {
        const bytes = new Uint8Array((rows.length + 7) >> 3);
        for (let i = 0; i < rows.length; i += 1) if (rows[i]) bytes[i >> 3] |= 1 << (i & 7);
        let text = "";
        for (let i = 0; i < bytes.length; i += 0x8000) {
            text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
        }
        return btoa(text);
    }

    const TOOLS = [
        ["navigate", "Navigate", "V", "drag to pan, scroll to zoom"],
        ["lasso", "Lasso", "L", "hold ⇧ to add, " + ALT + " to take away"],
        ["polygon", "Polygon", "P", "click points; Enter or the first point closes"],
        ["brush", "Brush", "B", "paint cells in; [ and ] resize"],
        ["eraser", "Eraser", "E", "paint cells out; [ and ] resize"],
    ];

    // -- the controller ------------------------------------------------------

    class Embed {
        constructor(options) {
            this.o = Object.assign({ theme: "light", base: defaultBase() }, options || {});
            this.data = new Data(this.o.base, this.o.notebookId, this.o.cell, this.o.dataId);
            this.glass = this.o.theme === "glass";
            // View data's Spatial tab: look and select, never write. The
            // selection still goes to core's bus (it is temporary there).
            this.readOnly = Boolean(this.o.readOnly);
            // Bumped whenever the selected rows change, so onSelection can
            // say whether they did.
            this.selVersion = 0;
            this.sentVersion = -1;
            this.settings = readSettings();
            // The image under the cells: its channels (kept when the image changes); `none`, what its frame said
            // when it has no picture (`{image, picture: false, none, link, project}`); `said`, the image whose
            // reason was last said.
            this.imageState = { channels: [], none: null, said: null };
            this.tissue = null;
            // A view's scatter spec (C5): which coordinates (an embedding, or
            // the cells' positions in one image), the colour and its layer,
            // the point size. The same spec the download draws from (A9b).
            this.scatter = this.o.scatter || null;
            const sc = this.scatter || {};
            // `cmap`: the colour map a number column is drawn with, kept where
            // the point size is (the view's spec, else this page's settings).
            this.state = { info: null, key: sc.key || this.o.key || null, column: sc.color || this.o.color || null,
                           image: sc.image || null, layer: sc.layer || null, cmap: sc.cmap || this.o.cmap || null,
                           error: null, loading: true };
            // "Select cells" (owner D5): the tools stay folded until asked
            // for; zoom and pan work either way.
            this.selecting = Boolean(this.glass);
            this.rows = null;
            this.region = null;
            this.lassos = [];
            this.tool = TOOLS.some((t) => t[0] === this.settings.tool) ? this.settings.tool : "lasso";
            this.pickTool = this.tool === "navigate" ? "lasso" : this.tool;
            if (!this.selecting) this.tool = "navigate";
            this.op = "new";
            this.hidden = new Map();
            this.live = { press: null, poly: null, hover: null };
            this.ownRev = -1;
            this.labelState = { text: "", column: null, newName: "", overwrite: false, busy: false };
            // In the notebook the Annotate panel lives in the plot sidebar
            // (scimapInspector.js), which takes it with attachPanel().
            this.external = !this.readOnly && Boolean(this.o.onAnnotate) && !this.glass;
            this.panelOpen = !this.readOnly && !this.glass && !this.external && this.settings.panel !== false;
            // ROI outlines over a tissue map (`o.outlines`), per image.
            this.roi = { on: this.settings.rois !== false, image: null, features: null, cache: new Map(), seq: 0 };
            // The hover card (`o.inspect`): the point under the pointer, its
            // grid index, and the cell ids already read.
            this.inspect = { hit: -1, pinned: false, ids: new Map(), timer: 0, frame: 0 };
            this.grid = null;
            this.root = h("div.sm-emb" + (this.glass ? ".is-glass" : ".is-light"));
            this.onBus = (e) => this.fromBus(e && e.detail);
            this.onMode = () => this.applyStyle();
            this.onRegion = () => this.applyRegion();
            // A colour picked anywhere in the notebook (ScimapColors): this map's groups follow.
            this.onColors = (e) => this.takeColor(e && e.detail);
            window.addEventListener("scimap:colors", this.onColors);
            // An image linked from anywhere on the page (ScimapWorkflow.linkImage): this map shows it without a reload.
            this.unlinked = window.ScimapTissue && window.ScimapTissue.onLinked
                ? window.ScimapTissue.onLinked(() => this.relinked()) : null;
            window.addEventListener("plexora:cells-selected", this.onBus);
            window.addEventListener("plexora:cells-selection-mode", this.onMode);
            window.addEventListener("plexora:cells-region", this.onRegion);
            this.build();
            this.load();
        }

        bus() { return window.PlexoraCellSelection || null; }

        saveSettings(patch) {
            Object.assign(this.settings, patch);
            writeSettings(this.settings);
        }

        // -- skeleton ---------------------------------------------------------

        iconButton(name, label, onclick, extra) {
            const button = h("button.sm-emb-ib" + (extra || ""), { type: "button", "aria-label": label, "data-tip": label,
                onclick }, icon(name));
            return button;
        }

        build() {
            const P = window.ScimapPicker;
            this.canvas = h("canvas.sm-emb-gl", { "aria-label": "Embedding: every cell, colored", role: "img" });
            this.overlay = h("canvas.sm-emb-overlay", { "aria-hidden": "true" });
            // A smooth surface of a per-cell score under the cells (a Hotspots map's `scatter.heat`).
            this.heatCanvas = h("canvas.sm-emb-heat", { "aria-hidden": "true" });
            this.heatKey = h("div.sm-emb-heatkey", { hidden: true, "aria-label": "Hotspot score: blue low, red high" },
                h("span.sm-emb-heatkey-label", null, "Hotspot score"),
                h("span.sm-emb-heatkey-row", null, h("span", null, "−3"), h("span.sm-emb-heatkey-bar"), h("span", null, "+3")));
            // Under the selection's own ink, so a lasso is drawn over the ROIs.
            this.roiCanvas = this.o.outlines ? h("canvas.sm-emb-rois", { "aria-hidden": "true" }) : null;
            this.roiButton = this.o.outlines ? h("button.sm-emb-btn.sm-emb-roi-toggle", { type: "button", hidden: true,
                "aria-pressed": String(this.roi.on), "data-tip": "Show or hide the ROI outlines",
                onclick: () => this.setRois(!this.roi.on) }, "ROIs") : null;
            this.card = this.o.inspect ? h("div.sm-emb-inspect", { hidden: true, role: "status" }) : null;
            this.regionChip = h("div.sm-emb-region", { hidden: true });
            this.message = h("div.sm-emb-message", null, "Reading the embedding…");
            this.legend = h("div.sm-emb-legend", { hidden: true });
            this.buildRail();
            this.buildZoom();
            // "Select cells" (D5): one button over the plot opens the tools.
            this.selectButton = this.glass ? null : h("button.sm-emb-select.sm-glass", { type: "button", "aria-expanded": "false",
                "data-tip": "Lasso, polygon, brush; add, take away, undo", onclick: () => this.setSelecting(!this.selecting) },
            icon("lasso", 13), h("span", null, "Select cells"));
            // The image under the cells (scimapTissue.js), never in the floating window: that one sits over the
            // main viewer's own image.
            this.osdHost = this.glass ? null : h("div.sm-emb-osd", { "aria-hidden": "true" });
            this.plot = h("div.sm-emb-plot", { tabindex: "0", "aria-label": this.plotLabel() }, this.osdHost,
                this.heatCanvas, this.canvas,
                this.roiCanvas, this.overlay, this.heatKey, this.selectButton, this.rail, this.zoom, this.dock, this.glass ? this.legend : null, this.regionChip,
                this.card, this.message);
            this.tipNode = h("div.sm-emb-tip", { role: "tooltip", hidden: true });
            this.toast = h("div.sm-emb-toast", { hidden: true, role: "status" });

            const pickerTheme = this.glass ? "glass" : "light";
            this.colorPicker = P.create({ theme: pickerTheme, ariaLabel: "Color by", title: "Color by",
                className: "sm-emb-pick is-color", searchPlaceholder: "Search columns and markers", accordion: true,
                emptyText: "No column matches", menuWidth: 260, icon: icon("layers", 14),
                onChange: (value) => this.setColumn(value) });
            this.keyPicker = P.create({ theme: pickerTheme, ariaLabel: "Embedding", title: "Embedding",
                className: "sm-emb-pick is-key", searchPlaceholder: "Search embeddings", menuWidth: 200,
                icon: icon("embed", 14), onChange: (value) => this.setKey(value) });
            this.colorSelect = this.colorPicker.root;
            this.keySelect = this.keyPicker.root;
            this.modeSeg = h("div.sm-emb-seg", { role: "radiogroup", "aria-label": "How the selection shows" });

            if (this.glass) {
                this.countNode = h("div.sm-emb-count");
                this.annotateButton = this.readOnly ? null : h("button.sm-emb-annotate", { type: "button", "aria-haspopup": "menu",
                    onclick: (e) => this.annotateMenu(e.currentTarget) }, icon("tag", 13), h("span.sm-emb-annotate-text", null, "Annotate"),
                    h("span.sm-emb-annotate-rule"), icon("chevD", 11));
                this.clearButton = this.iconButton("x", "Clear the selection", () => this.clear(), ".is-clear");
                this.foot = append(h("div.sm-emb-foot"), h("span.sm-emb-accent"), this.countNode, h("span.sm-emb-spacer"),
                    this.roiButton, this.modeSeg, this.annotateButton, this.clearButton);
                this.root.append(this.plot, this.foot, this.toast, this.tipNode);
            } else {
                this.selPill = h("div.sm-emb-pill", { hidden: true });
                this.plot.append(this.selPill);
                // Read-only: no Annotate panel and no way to open one.
                this.panel = this.readOnly ? null : h("aside.sm-emb-panel", { "aria-label": "Annotate" });
                this.panelToggle = this.readOnly ? null : this.iconButton("tag", this.external ? "Annotate, in the sidebar (A)" : "Annotate panel (A)",
                    () => (this.external ? this.o.onAnnotate() : this.togglePanel()), ".is-box");
                const help = this.iconButton("help", "How to select", (e) => this.showHelp(e.currentTarget));
                // Read-only, onOpenInViewer opens one cell from the hover card
                // instead (openCell), so the bar does not offer the window.
                // View in tissue reads as one control across the notebook: outlined, the image mark (`.sm-view-tissue`).
                const openViewer = this.o.onOpenInViewer && !this.readOnly ? h("button.sm-emb-btn.sm-view-tissue", { type: "button",
                    "data-tip": "This embedding in a window over the tissue; a selection there shows on the image",
                    onclick: () => this.o.onOpenInViewer(this.handoff()) }, icon("image", 14), "View in tissue") : null;
                this.downloadButton = this.iconButton("download", "Download the figure", (e) => this.o.download && this.o.download(e.currentTarget), ".is-box");
                this.keyField = h("span.sm-emb-keyfield", { hidden: true }, this.keySelect);
                // A map that may show its image (`imageToggle`: View data's Spatial): the cells alone or over the
                // image, the one choice every map offers (ScimapTissue.imageChoice): disabled, with why and
                // "Link an image…", on an image with no picture.
                this.imageMode = this.o.imageToggle && window.ScimapUi && window.ScimapTissue && window.ScimapTissue.imageChoice
                    ? window.ScimapTissue.imageChoice({ value: this.scatter && this.scatter.overlay ? "overlay" : "map",
                        onChange: (v) => {
                            this.setScatter(Object.assign({}, this.scatter, { overlay: v === "overlay" ? {} : null }));
                            if (this.o.onImageMode) this.o.onImageMode(v);
                        } })
                    : null;
                // The image a tissue map shows, picked on the plot (one image for every map).
                this.imageField = h("span.sm-emb-imagefield", { hidden: true });
                // Beside the notebook's plot sidebar (external), how the
                // selection shows, Annotate and Download are the sidebar's. Color
                // by stays here too: the sidebar shows it only once the plot is
                // selected, and the column is the first thing a UMAP is read by.
                this.bar = this.external
                    ? h("div.sm-emb-bar.is-lean", null, h("span.sm-emb-bar-label", null, "Color by"), this.colorSelect,
                        this.imageField, this.keyField, this.roiButton, help, h("span.sm-emb-spacer"), openViewer)
                    : h("div.sm-emb-bar", null, h("span.sm-emb-bar-label", null, "Color by"), this.colorSelect,
                        this.imageField, this.imageMode ? this.imageMode.node : null, this.imageMode ? this.imageMode.linkNode : null, this.keyField, this.roiButton, this.modeSeg, help, h("span.sm-emb-spacer"), openViewer,
                        this.panelToggle, this.o.download ? this.downloadButton : null);
                // Beside the plot, never on it (owner, 2026-12-09): the legend and, for many images, the images,
                // as sections that fold (scimapSideCol.js). Inside the plot are only the image's channels and the
                // view's own controls. The legend's extras (a distance map's Linear / Log) go under it.
                this.side = window.ScimapSideCol ? window.ScimapSideCol.create({ key: this.o.notebookId, open: "legend",
                    sections: [{ id: "images", title: "Images" }, { id: "legend", title: "Legend", body: this.legend }],
                    onResize: () => this.resize() }) : null;
                this.legendSec = this.side ? this.side.section("legend") : null;
                this.imagesSec = this.side ? this.side.section("images") : null;
                if (this.imagesSec) this.imagesSec.setHidden(true);
                this.legendCol = this.legendSec ? this.legendSec.body : h("div.sm-emb-legcol", null, this.legend);
                this.body = h("div.sm-emb-body" + (this.panelOpen ? "" : ".is-closed"), null,
                    h("div.sm-emb-stage", null, h("div.sm-emb-row", null, this.plot, this.side ? this.side.root : this.legendCol)),
                    this.external || !this.panel ? null : h("div.sm-emb-panel-wrap", null, this.panel));
                append(this.root, this.bar, this.body, this.toast, this.tipNode);
                this.paintPanelToggle();
            }
            this.paintMode();
            this.paintTools();
            this.paintSelecting();
            this.paintSelectButton();
            this.wirePlot();
            this.wireKeys();
            this.wireTips();
            this.wireLegend();
            if (typeof ResizeObserver === "function") {
                this.sizes = new ResizeObserver(() => this.resize());
                this.sizes.observe(this.plot);
            }
        }

        buildRail() {
            this.toolButtons = {};
            this.rail = h("div.sm-emb-rail.sm-glass.is-active", { role: "toolbar", "aria-label": "Selection tools", "aria-orientation": "vertical" });
            TOOLS.forEach(([id, name, key, how]) => {
                const b = h("button.sm-emb-tool.is-pick", { type: "button", "aria-label": name + " (" + key + ")",
                    "data-tip": name + "|" + key + "|" + how, "aria-pressed": "false",
                    onclick: () => { this.setTool(id); this.rail.classList.remove("is-open"); } }, icon(id));
                this.toolButtons[id] = b;
            });
            this.moreButton = h("button.sm-emb-tool.is-more", { type: "button", "aria-label": "More tools",
                "data-tip": "More tools", onclick: () => this.rail.classList.toggle("is-open") }, icon("more"));
            this.addButton = h("button.sm-emb-tool.is-op", { type: "button", "aria-label": "Add to the selection",
                "data-tip": "Add to the selection|⇧|or hold Shift while drawing", "aria-pressed": "false",
                onclick: () => this.setOp(this.op === "add" ? "new" : "add") }, icon("add"));
            this.subButton = h("button.sm-emb-tool.is-op", { type: "button", "aria-label": "Take from the selection",
                "data-tip": "Take from the selection|" + ALT + "|or hold " + ALT + " while drawing", "aria-pressed": "false",
                onclick: () => this.setOp(this.op === "sub" ? "new" : "sub") }, icon("sub"));
            this.undoButton = h("button.sm-emb-tool", { type: "button", "aria-label": "Undo", "data-tip": "Undo|" + MOD + "Z",
                onclick: () => this.undo() }, icon("undo"));
            this.redoButton = h("button.sm-emb-tool", { type: "button", "aria-label": "Redo", "data-tip": "Redo|⇧" + MOD + "Z",
                onclick: () => this.redo() }, icon("redo"));
            this.railClear = h("button.sm-emb-tool.is-clear", { type: "button", "aria-label": "Clear the selection",
                "data-tip": "Clear the selection", onclick: () => this.clear() }, icon("clear"));
            append(this.rail, TOOLS.map((t) => this.toolButtons[t[0]]), this.moreButton, h("span.sm-emb-rule"),
                this.addButton, this.subButton, h("span.sm-emb-rule"), this.undoButton, this.redoButton, this.railClear);
        }

        buildZoom() {
            const z = (name, label, fn) => h("button.sm-emb-zoom", { type: "button", "aria-label": label, "data-tip": label,
                onclick: fn }, icon(name, 14));
            // `dock: true` (View data's Spatial tab): the display settings stay open, named, at the bottom right
            // (owner 2026-12-04, as the ROI sheet's). A step's map and the glass window fold them behind one button.
            const docked = Boolean(this.o.dock) && !this.glass;
            this.sizeButton = docked ? null : z("dots", "Point size", (e) => this.showSize(e.currentTarget));
            // With the view's own buttons, on the map (owner, 2026-12-09): the map in the image viewer as it is here
            // (its colours, the groups shown, the cells chosen, where it looks, the image's channels and cells), and
            // full screen. No share from the window that already floats over the viewer.
            this.shareButton = this.glass ? null : z("external", "Open in the image viewer|as shown here", () => this.shareToViewer());
            if (this.shareButton) this.shareButton.hidden = this.state.key !== "spatial";
            this.fullButton = z("full", "Fullscreen|F", () => this.toggleFull());
            this.zoom = h("div.sm-emb-zooms.sm-glass", null,
                z("plus", "Zoom in|+", () => this.gl && this.camera().zoomBy(1.5)),
                z("minus", "Zoom out|−", () => this.gl && this.camera().zoomBy(1 / 1.5)),
                z("fit", "Fit|0|or double-click", () => this.gl && this.camera().fit(true)),
                this.sizeButton, this.shareButton, this.fullButton);
            this.dock = !docked ? null : h("div.sm-emb-dock.sm-glass", { role: "group", "aria-label": "Display" },
                this.sliderRow("Point size", 0.3, 3, 0.1, this.pointScale(), "×", (v) => this.setPointScale(v)),
                this.sliderRow("Opacity", 0.1, 1, 0.05, this.opacity(), "", (v) => this.setOpacity(v)),
                this.cmapRow = this.cmapControl("dock"),
                this.brushRow = this.sliderRow("Brush", 4, 80, 2, this.settings.brush, "px", (v) => this.saveSettings({ brush: v })));
            if (this.brushRow) this.brushRow.hidden = true;
            // The colour map only while a number colours the cells.
            if (this.cmapRow) this.cmapRow.hidden = true;
        }

        /** The colour map's swatches with their name: a row of the dock (`where`
         *  "dock") or of the Display popover ("pop"). Null without the maps. */
        cmapControl(where) {
            const cm = CM();
            if (!cm) return null;
            const strip = cm.strip({ value: this.cmapName(), tip: "data-tip", onChange: (name) => this.setCmap(name) });
            if (where === "dock") this.dockStrip = strip;
            else this.popStrip = strip;
            return where === "dock"
                ? h("div.sm-emb-dock-row.sm-emb-cmap-row", null, h("span.sm-emb-dock-label", null, "Color map"), strip.node)
                : h("div.sm-emb-range-row.sm-emb-cmap-row", null, h("span", null, "Color map"), strip.node);
        }

        /** The colour map a number column is drawn with: the view's choice
         *  (or its owner's, `onCmap`), else this page's, else viridis. */
        cmapName() {
            const cm = CM();
            if (!cm) return "viridis";
            if (this.scatter || this.o.onCmap) return cm.name(this.state.cmap);
            return cm.name(this.state.cmap || this.settings.cmap);
        }

        /** Is the colour a number (a marker, a score), drawn with a colour map? */
        isContinuous() {
            return Boolean(this.colorMeta && this.colorMeta.kind !== "category");
        }

        /** A view's spec asking for a number's colours on a log scale (`scatter.scale: "log"`, a distance):
         *  the cells are coloured by log1p, the legend still reads in real units. Off for every other view. */
        logScale() {
            return Boolean(this.scatter && this.scatter.scale === "log" && this.isContinuous());
        }

        /** 256 RGB steps of the chosen map; a grey ramp if the maps are not loaded. */
        rampLut() {
            const cm = CM();
            if (cm) return cm.lut(this.cmapName());
            if (!this.greyLut) {
                this.greyLut = new Uint8Array(256 * 3);
                for (let i = 0; i < 768; i += 1) this.greyLut[i] = Math.floor(i / 3);
            }
            return this.greyLut;
        }

        rampStops() {
            return CM() ? CM().stops(this.cmapName()) : ["#000000", "#ffffff"];
        }

        /** Choose the colour map: the cells and the legend repaint once, and
         *  the plot sidebar follows (`sm-emb-display`). */
        setCmap(name) {
            const cm = CM();
            const next = cm ? cm.name(name) : null;
            if (!next || next === this.cmapName()) return;
            this.state.cmap = next;
            if (this.scatter) this.scatter = Object.assign({}, this.scatter, { cmap: next });
            else if (!this.o.onCmap) this.saveSettings({ cmap: next });
            this.paintColors();
            this.paintLegend();
            this.paintCmap();
            if (this.o.onCmap) this.o.onCmap(next);
            this.announce();
        }

        /** The map's controls show the chosen map, only while a number colours the cells; the Color by
         *  menu's marker ramps draw it too. */
        paintCmap() {
            const name = this.cmapName();
            const on = this.isContinuous();
            if (this.dockStrip) this.dockStrip.set(name);
            if (this.popStrip) this.popStrip.set(name);
            if (this.cmapRow) this.cmapRow.hidden = !on;
            if (this.lastGroups && this.lastRamp !== name) {
                this.lastRamp = name;
                const ramp = this.rampStops();
                this.lastGroups = this.lastGroups.map((g) => Object.assign({}, g,
                    { items: g.items.map((it) => (it.ramp ? Object.assign({}, it, { ramp }) : it)) }));
                this.colorPicker.setGroups(this.lastGroups);
                this.colorPicker.setValue(this.state.column);
            }
        }

        /** Tell the plot sidebar what this plot is coloured by and with which map
         *  (the step's bar is this plot's own; the sidebar follows it). */
        announce() {
            this.root.dispatchEvent(new CustomEvent("sm-emb-display", {
                detail: { column: this.state.column, cmap: this.cmapName(), continuous: this.isContinuous() } }));
        }

        /** One named slider of the display dock: core's slider (views/slider.js), a number field without it. */
        sliderRow(label, min, max, step, value, unit, onInput) {
            const mount = h("div.sm-emb-slider");
            if (typeof window.PlexoraSlider === "function") {
                new window.PlexoraSlider(mount, { min, max, step, value, unit, label,
                    onInput: (v) => onInput(Number(v)), onChange: (v) => onInput(Number(v)) });
            } else {
                mount.append(h("input.sm-emb-input", { type: "number", min, max, step, value, "aria-label": label,
                    onchange: (e) => onInput(Math.min(max, Math.max(min, Number(e.target.value) || value))) }));
            }
            // Core's slider names itself; the fallback field needs its name beside it.
            return h("div.sm-emb-dock-row", null, typeof window.PlexoraSlider === "function" ? null : h("span.sm-emb-dock-label", null, label), mount);
        }

        // -- tools, ops, modes ------------------------------------------------

        setTool(id) {
            if (this.live.poly) this.cancelLive();
            if (id !== "navigate" && !this.selecting && this.selectButton) {
                this.selecting = true;
                this.paintSelecting();
            }
            this.tool = id;
            if (id !== "navigate") this.pickTool = id;
            this.saveSettings({ tool: id });
            this.paintTools();
            this.paintOverlay();
            // The brush's size is a display setting only while there is a brush.
            if (this.brushRow) this.brushRow.hidden = !(id === "brush" || id === "eraser");
        }

        /** Open or fold the selection tools (D5). Folded, a drag pans. */
        setSelecting(on) {
            this.selecting = Boolean(on);
            if (this.live.poly) this.cancelLive();
            this.tool = this.selecting ? (this.pickTool || "lasso") : "navigate";
            this.paintSelecting();
            this.paintTools();
            this.paintOverlay();
        }

        /** "Select cells" only where a selection is of use: not over an Image overlay, which shows a result on
         *  the image (owner, 2026-12-09). An image with no picture shows the map: cells can be selected on it. */
        paintSelectButton() {
            if (!this.selectButton) return;
            const off = this.showsImage();
            this.selectButton.hidden = off;
            if (off && this.selecting) this.setSelecting(false);
        }

        paintSelecting() {
            if (!this.selectButton) return;
            this.rail.hidden = !this.selecting;
            this.root.classList.toggle("is-selecting", this.selecting);
            this.selectButton.setAttribute("aria-expanded", String(this.selecting));
            this.selectButton.classList.toggle("is-on", this.selecting);
            this.selectButton.lastChild.textContent = this.selecting ? "Done" : "Select cells";
        }

        isSpatial() {
            return this.state.key === "spatial";
        }

        // -- the image under the cells (scimapTissue.js) --------------------------------------------------------

        /** What the map's own handlers move: the image's camera while one is shown (the cells follow it), else
         *  the cells' own. */
        camera() {
            return this.tissue ? this.tissue.camera : this.gl;
        }

        /** Whether the image shown has a picture under its cells (ScimapTissue.pictureOf): what its frame said,
         *  else what `/embedding` said of it. */
        picture() {
            const image = this.state.image || "";
            const none = this.imageState.none;
            if (none && none.image === image) return none;
            return window.ScimapTissue && window.ScimapTissue.pictureOf
                ? window.ScimapTissue.pictureOf(this.state.info, image) : { picture: true };
        }

        /** The view asks for its image (`scatter.overlay`) and the image shown has a picture to show. */
        showsImage() {
            return Boolean(this.scatter && this.scatter.overlay) && this.picture().picture !== false;
        }

        /** The Image choice (`imageMode`) and Select cells follow the image shown. */
        paintImageChoice() {
            if (this.imageMode) {
                this.imageMode.set(this.scatter && this.scatter.overlay ? "overlay" : "map");
                this.imageMode.setPicture(this.picture());
            }
            this.paintSelectButton();
        }

        /** Why the view's image is not under its cells, said once per image: on the map's toast, with "Link an
         *  image…" where linking one gives it a picture. Where the map has the Image choice, its tooltip says it. */
        sayNoPicture(state) {
            const image = this.state.image || "";
            if (this.imageMode || !state || state.picture !== false || this.imageState.said === image) return;
            this.imageState.said = image;
            const T = window.ScimapTissue;
            this.flash(state.none, T && T.canLink && T.canLink(state)
                ? [h("button.sm-emb-link", { type: "button", onclick: () => T.askLink(state) }, "Link an image…")] : null, 9000);
        }

        /** An image was just linked (ScimapTissue.linked): read which images have a picture again, and show it. */
        async relinked() {
            if (!this.state.info || !this.gl) return;
            try {
                const info = await this.data.info();
                if (this.state.info) this.state.info.pictures = info.pictures;
            } catch (err) { return; }
            this.imageState.none = null;
            this.imageState.said = null;
            this.closeImage(false);
            this.paintImageChoice();
            this.syncImage();
        }

        /** An image is shown under a map of positions whose view asks for one (`scatter.overlay`) and has a picture;
         *  a map that does not ask never reads a tile. */
        wantsImage() {
            return Boolean(this.osdHost && this.isSpatial() && this.showsImage()
                && window.ScimapTissue && window.ScimapTissue.supported());
        }

        /** The channels shown on `frame`: the ones shown before that this image has too (moving between images
         *  keeps them), else the view's, else the nuclear stain. */
        imageChannels(frame) {
            const have = new Set(frame.channels || []);
            const before = (this.imageState.channels || []).filter((c) => have.has(c.name));
            if (before.length) return before;
            const named = ((this.scatter && this.scatter.overlay && this.scatter.overlay.channels) || [])
                .filter((n) => have.has(n));
            const names = named.length ? named : [frame.nuclear || (frame.channels || [])[0]].filter(Boolean);
            // A marker's own stain under its values (a colour scale on the cells): grey, so the scale is the colour.
            const underScale = named.length === 1 && this.scatter.overlay.legend === "scale";
            return names.slice(0, 6).map((name, k) => ({ name, visible: true,
                color: underScale ? "#d9d9d9" : IMAGE_COLORS[k % IMAGE_COLORS.length] }));
        }

        /** Open, switch or close the image to match the view and the image chosen. */
        async syncImage() {
            const seq = (this.imageSeq = (this.imageSeq || 0) + 1);
            this.paintImageChoice();
            if (this.state.info && this.isSpatial() && this.scatter && this.scatter.overlay) this.sayNoPicture(this.picture());
            if (!this.wantsImage() || !this.state.info) { this.closeImage(false); return; }
            const image = this.state.image || "";
            if (this.tissue && this.tissueImage === image) { this.tissue.follow(); return; }
            let frame = null;
            try {
                frame = await this.data.frame(image, this.state.info.stamp);
            } catch (err) {
                frame = null;
                if (seq === this.imageSeq) this.flash(err.message || "The image could not be read; the cells are drawn on their own.");
            }
            if (seq !== this.imageSeq || !this.gl) return;
            const parked = this.parked && this.parked.image === image ? this.parked.view : null;
            this.parked = null;
            this.closeImage(false);
            if (frame && frame.none) {
                // No picture after all (the frame knows more than /embedding: a file moved, cells that do not
                // line up): the map is shown, and the Image choice says why.
                this.imageState.none = Object.assign({ image }, window.ScimapTissue.pictureOf(frame));
                this.paintImageChoice();
                this.sayNoPicture(this.imageState.none);
                if (this.imageMode) this.flash(this.imageState.none.none);
                return;
            }
            if (!frame) return;
            this.tissue = window.ScimapTissue.create({
                host: this.osdHost, frame, gl: () => this.gl,
                tileUrl: (level, x, y, channel) => this.data.tileUrl(frame, level, x, y, channel),
                labelUrl: (level, x, y) => this.data.labelUrl(frame, level, x, y),
                onMoving: (on) => this.root.classList.toggle("is-moving", on),
                onView: () => this.placeDots(),
            });
            this.tissueImage = image;
            this.gl.setStyle({ floor: IMAGE_DOT_FLOOR, fill: IMAGE_DOT_FILL });
            this.root.classList.add("has-image");
            this.imageState.channels = this.imageChannels(frame);
            this.tissue.setChannels(this.imageState.channels);
            this.channelControls().set(frame, this.imageState.channels);
            this.paintLayerBar();
            this.paintCellsOnImage();
            this.loadLinks();
            if (parked) requestAnimationFrame(() => this.tissue && this.tissue.setView(parked));
        }

        /** Take the image away; `park` keeps where it was looking, for when the map is shown again. */
        closeImage(park) {
            if (!this.tissue) return;
            this.parked = park ? { image: this.tissueImage, view: this.tissue.view() } : null;
            this.tissue.close();
            this.tissue = null;
            this.tissueImage = null;
            this.root.classList.remove("has-image", "is-moving");
            this.links = null;
            if (this.chanUi) this.chanUi.hide();
            if (this.layerBar) this.layerBar.hidden = true;
            if (this.canvas) this.canvas.style.visibility = "";
            if (this.gl) { this.gl.setStyle({ floor: 0, fill: 0 }); this.gl.fit(false); }
        }

        /** The map as drawn now, image included, as a PNG: composed from its canvases (the image's tiles, the
         *  heat surface, the cells, the ROIs, the links and the scale bar), never from the page, so no control
         *  is in it. At the screen's resolution. Resolves to a Blob. */
        exportPng() {
            const w = this.plot.clientWidth, hgt = this.plot.clientHeight;
            const dpr = window.devicePixelRatio || 1;
            const out = document.createElement("canvas");
            out.width = Math.max(1, Math.round(w * dpr));
            out.height = Math.max(1, Math.round(hgt * dpr));
            const g = out.getContext("2d");
            g.fillStyle = this.tissue ? "#000" : "#fff";
            g.fillRect(0, 0, out.width, out.height);
            // The cells drawn in this task, so the WebGL canvas still holds them when it is read.
            if (this.gl) this.gl.draw();
            this.paintOverlay();
            const layers = [this.tissue && this.tissue.canvas(), this.heatCanvas,
                            this.canvas && this.canvas.style.visibility !== "hidden" ? this.canvas : null,
                            this.roiCanvas, this.overlay];
            layers.forEach((c) => { if (c && c.width && c.height) g.drawImage(c, 0, 0, out.width, out.height); });
            return new Promise((resolve) => out.toBlob((blob) => resolve(blob), "image/png"));
        }

        /** The images of a multi-image dataset, a section of the column beside a tissue map (scimapImageNav.js):
         *  it changes the one image every map shows, in place of the bar's picker. The number beside each is its
         *  cells. */
        async paintImageNav(images) {
            const info = this.state.info;
            const pick = window.ScimapImagePick;
            const many = images.length > 1;
            this.imagesSec.setHidden(!many);
            if (!many) return;
            if (!this.nav) {
                this.nav = window.ScimapImageNav.create({ notebookId: this.o.notebookId, bare: true,
                    display: (v) => pick.display(v), onPick: (v) => pick.set(v), onCount: (t) => this.imagesSec.setCount(t) });
                this.imagesSec.body.append(this.nav.root);
            }
            this.nav.set({ images, current: this.state.image, metric: this.navMetric || null, metricLabel: "Cells" });
            const column = info && info.image_column;
            if (!column || this.navCounts === info.stamp) return;
            this.navCounts = info.stamp;
            try {
                const got = await this.data.color(column, info.stamp);
                const metric = {};
                (got.meta.categories || []).forEach((v, k) => { metric[v] = (got.meta.counts || [])[k] || 0; });
                this.navMetric = metric;
                if (this.nav) this.nav.set({ images, current: this.state.image, metric, metricLabel: "Cells" });
            } catch (err) { this.navCounts = null; /* the list works without its numbers */ }
        }

        /** The image's channel cluster (scimapChannels.js), made once, top right of the plot. */
        channelControls() {
            if (!this.chanUi) {
                this.chanUi = window.ScimapChannels ? window.ScimapChannels.create({
                    onChange: (list) => {
                        this.imageState.channels = list;
                        if (this.tissue) this.tissue.setChannels(list);
                    },
                }) : { set() {}, hide() {}, destroy() {}, root: null };
                if (this.chanUi.root) this.plot.append(this.chanUi.root);
            }
            return this.chanUi;
        }

        /** The view's Image overlay descriptor (views.overlay_spec), with its defaults. */
        overlaySpec() {
            const ov = Object.assign({}, (this.scatter && this.scatter.overlay) || {}, this.overlayLocal || {});
            return { mask: ov.mask || "outlines", show: ov.show || "both", links: ov.links || null,
                     edges: ov.edges || null, range: ov.range || null };
        }

        /** How the cells show over the image, set on the viewer (the bottom bar) or in the sidebar: `mask`
         *  (centroids, outlines, filled) or `show` (both, image, overlay). A repaint on the page; the caller keeps
         *  it as the view's (onOverlay). */
        setOverlayOpt(key, value, quiet) {
            if (key !== "mask" && key !== "show") return;
            this.overlayLocal = Object.assign({}, this.overlayLocal || {}, { [key]: value });
            this.paintCellsOnImage();
            this.paintLayerBar();
            if (!quiet && this.o.onOverlay) this.o.onOverlay(key, value);
        }

        /** Bottom centre of the plot, glass: the cells as dots, outlines or fills (when the image has a mask),
         *  then the image and the cells, each on or off. */
        paintLayerBar() {
            if (!this.plot || this.glass) return;
            if (!this.tissue) { if (this.layerBar) this.layerBar.hidden = true; return; }
            const ov = this.overlaySpec();
            // The one layer bar of every map over an image (ScimapTissue.cellsBar).
            if (!this.layerUi) {
                this.layerUi = window.ScimapTissue.cellsBar({ mode: ov.mask, show: ov.show, toggles: true,
                    onMode: (v) => this.setOverlayOpt("mask", v), onShow: (v) => this.setOverlayOpt("show", v) });
                this.layerBar = this.layerUi.node;
                this.plot.append(this.layerBar);
            }
            this.layerUi.set({ mask: Boolean(this.tissue.frame.mask), image: true, mode: ov.mask,
                               show: ["image", "overlay"].includes(ov.show) ? ov.show : "both" });
            // The scale bar keeps clear of the bar: drawn again now that it is placed.
            this.paintOverlay();
        }

        imageCellsSoon() {
            if (!this.tissue || this.imageCellsFrame) return;
            this.imageCellsFrame = requestAnimationFrame(() => {
                this.imageCellsFrame = 0;
                this.paintCellsOnImage();
            });
        }

        /** The image's mask coloured as the map's cells are now: outlines or fills by mask label, the unselected
         *  faded when there is a selection; or no mask (dots, or the image alone). */
        paintCellsOnImage() {
            const t = this.tissue;
            if (!t || !this.identity) return;
            const ov = this.overlaySpec();
            const cells = ov.show !== "image";
            t.setShowImage(ov.show !== "overlay");
            const masked = cells && ov.mask !== "centroids" && t.frame.mask;
            const code = this.identity.projects.indexOf(t.frame.project);
            if (masked && code >= 0 && this.lastRgba) {
                const selected = this.count1() > 0;
                t.setCells(window.ScimapTissue.lookup(this.identity, code, this.lastRgba, selected ? this.rows : null,
                                                      selected ? 0.18 : null));
                t.setMask({ mode: ov.mask });
            } else {
                t.setMask({ mode: "none" });
            }
            this.placeDots();
        }

        /** The cells' dots under an image: hidden when the image is shown alone, or once the mask draws each
         *  cell large enough to read (its outline or fill is the cell, a dot over it only hides it). */
        placeDots() {
            if (!this.canvas) return;
            const t = this.tissue;
            let hide = false;
            if (t) {
                const ov = this.overlaySpec();
                const code = this.identity ? this.identity.projects.indexOf(t.frame.project) : -1;
                // Outlines or Filled: the mask is each cell at every zoom, the dots never over it.
                hide = ov.show === "image" || (ov.mask !== "centroids" && t.frame.mask && code >= 0);
            }
            const value = hide ? "hidden" : "";
            if (this.canvas.style.visibility !== value) this.canvas.style.visibility = value;
        }

        /** An Image overlay's lines: links (Spatial distance: each cell to its nearest cell of the kind measured
         *  to) or edges (Cell-cell interaction: the chosen pair's neighbors). */
        async loadLinks() {
            const ov = this.tissue ? this.overlaySpec() : {};
            const spec = ov.links || ov.edges || null;
            const seq = (this.linksSeq = (this.linksSeq || 0) + 1);
            if (!spec || !this.state.info) { this.links = null; this.paintOverlay(); return; }
            try {
                const read = ov.links ? this.data.links.bind(this.data) : this.data.edges.bind(this.data);
                const got = await read(this.state.image || "", spec, this.state.info.stamp);
                if (seq !== this.linksSeq) return;
                this.links = { pairs: got.arrays.pairs, cut: Boolean(got.meta.cut) };
            } catch (err) {
                this.links = null;
            }
            this.paintOverlay();
        }

        /** The links on screen, once cells are far enough apart to tell one line from another; culled to the
         *  view and capped, so a zoomed-out tissue never draws 400,000 lines. */
        paintLinks(g, w, hgt) {
            const links = this.links;
            if (!links || !this.gl || !this.tissue || this.tissue.pixelZoom() < 0.15) return;
            const xy = this.gl.xy;
            const pairs = links.pairs;
            const CAP = 30000;
            g.save();
            g.lineWidth = 1;
            g.strokeStyle = "rgba(255,255,255,0.7)";
            g.beginPath();
            let drawn = 0;
            for (let k = 0; k < pairs.length && drawn < CAP; k += 2) {
                const i = pairs[k], j = pairs[k + 1];
                const a = this.gl.toScreen(xy[2 * i], xy[2 * i + 1]);
                const b = this.gl.toScreen(xy[2 * j], xy[2 * j + 1]);
                if ((a[0] < 0 && b[0] < 0) || (a[0] > w && b[0] > w) || (a[1] < 0 && b[1] < 0) || (a[1] > hgt && b[1] > hgt)) continue;
                g.moveTo(a[0], a[1]);
                g.lineTo(b[0], b[1]);
                drawn += 1;
            }
            g.stroke();
            g.restore();
        }

        plotLabel() {
            return this.isSpatial() ? "Tissue map: every cell where it is" : "Scatter plot: every cell";
        }

        pointScale() {
            return this.scatter && this.scatter.points ? Number(this.scatter.points) : this.settings.pointScale;
        }

        /** The opacity set by hand (0.1 to 1), kept where the point size is:
         *  with a view's spec, else in this page's settings. Null: the skin's own. */
        chosenOpacity() {
            const v = Number(this.scatter && this.scatter.opacity !== undefined ? this.scatter.opacity : this.settings.opacity);
            return v >= 0.1 && v <= 1 ? v : null;
        }

        opacity() {
            const chosen = this.chosenOpacity();
            return chosen === null ? Math.round(((this.glass ? 230 : 215) / 255) * 100) / 100 : chosen;
        }

        setOpacity(value) {
            const v = Math.max(0.1, Math.min(1, Number(value) || 1));
            if (this.scatter) this.scatter = Object.assign({}, this.scatter, { opacity: v });
            else this.saveSettings({ opacity: v });
            // A slider drag sends many values; one repaint per frame.
            cancelAnimationFrame(this.opacityFrame || 0);
            this.opacityFrame = requestAnimationFrame(() => this.paintColors());
            if (this.o.onOpacity) this.o.onOpacity(v);
        }

        setOp(op) {
            this.op = op;
            this.paintTools();
        }

        paintTools() {
            Object.entries(this.toolButtons).forEach(([id, b]) => {
                b.setAttribute("aria-pressed", String(this.tool === id));
                b.classList.toggle("is-on", this.tool === id);
            });
            this.addButton.classList.toggle("is-on", this.op === "add");
            this.subButton.classList.toggle("is-on", this.op === "sub");
            this.addButton.setAttribute("aria-pressed", String(this.op === "add"));
            this.subButton.setAttribute("aria-pressed", String(this.op === "sub"));
            this.plot.dataset.tool = this.tool;
            this.paintHistory();
        }

        paintHistory() {
            const bus = this.bus();
            this.undoButton.disabled = !(bus && bus.canUndo && bus.canUndo());
            this.redoButton.disabled = !(bus && bus.canRedo && bus.canRedo());
            const k = this.selected || 0;
            this.railClear.disabled = !k;
            if (this.clearButton) this.clearButton.disabled = !k;
        }

        paintMode() {
            const mode = this.bus() ? this.bus().mode() : "dim";
            this.modeSeg.textContent = "";
            const labels = [["highlight", "Highlight", "H"], ["dim", "Dim others", "D"], ["only", "Only", "O"]];
            labels.forEach(([id, text, short], i) => this.modeSeg.append(h("button", { type: "button", role: "radio",
                "aria-checked": String(mode === id), "data-tip": i === 0 ? "Selected cells drawn over the rest" :
                    i === 1 ? "Everything else darkened" : "Only the selected cells",
                onclick: () => { if (this.bus()) this.bus().setMode(id); } },
            i === 0 ? icon("eye", 13) : null, h("span.sm-emb-seg-long", null, text), h("span.sm-emb-seg-short", null, short))));
        }

        // -- loading ----------------------------------------------------------

        async load() {
            try {
                const info = await this.data.info();
                this.state.info = info;
                if (this.isSpatial()) {
                    if (!info.positions) throw new Error("This data has no cell positions to draw.");
                } else if (this.scatter && this.state.key) {
                    if (!info.embeddings.some((e) => e.key === this.state.key)) {
                        throw new Error("The working file has no " + this.state.key + " yet. Run the step first.");
                    }
                } else {
                    if (!info.embeddings.length) throw new Error("This notebook has no embedding yet. Add a UMAP step and run it.");
                    if (!this.state.key || !info.embeddings.some((e) => e.key === this.state.key)) {
                        this.state.key = info.embeddings[0].key;
                    }
                }
                const all = this.columns();
                // A view's spec names its colour, or none: the page draws what
                // the download draws (A9b), and a colour picked here is kept.
                // (a stored result's column, `distance:Tumor`, is read as it is).
                const fromSpec = this.scatter && (!this.state.column || this.state.column.includes(":"));
                if (!fromSpec && (!this.state.column || !all.includes(this.state.column))) {
                    // A step's result (a clustering) before a column made by
                    // labelling: the first is what an embedding is read by.
                    const made = new Set(info.label_columns || []);
                    const steps = info.columns.labels.filter((c) => !made.has(c));
                    this.state.column = steps[steps.length - 1] || info.columns.labels[0] || info.columns.metadata[0] || all[0] || null;
                }
                this.paintSelects();
                const [xy, identity] = await Promise.all([
                    this.data.coords(this.state.key, info.stamp, this.where()), this.data.identity(info.stamp)]);
                this.identity = { projects: identity.meta.projects, codes: identity.arrays.codes, labels: identity.arrays.labels };
                this.totals = new Uint32Array(this.identity.projects.length);
                for (let i = 0; i < this.identity.codes.length; i += 1) {
                    const c = this.identity.codes[i];
                    if (c < this.totals.length) this.totals[c] += 1;
                }
                if (!this.gl) {
                    this.gl = window.ScimapScatterGL.create(this.canvas);
                    this.gl.onView = () => { this.paintHeat(); this.paintOverlay(); this.paintRois(); this.placeCard(); };
                    // What the cells are drawn in is what the image's mask is coloured from: every colour, opacity
                    // or selection the map draws reaches the mask too (one lookup a frame, only with an image).
                    const setColors = this.gl.setColors.bind(this.gl);
                    const setFlags = this.gl.setFlags.bind(this.gl);
                    this.gl.setColors = (rgba) => { this.lastRgba = rgba; setColors(rgba); this.imageCellsSoon(); };
                    this.gl.setFlags = (flags, any) => { setFlags(flags, any); this.imageCellsSoon(); };
                }
                this.coordMeta = xy.meta;
                this.gl.setPoints(xy.arrays.xy, xy.meta.extent, Boolean(xy.meta.y_down), xy.meta.frame);
                this.gl.setStyle({ scale: this.pointScale() });
                this.rows = new Uint8Array(this.gl.n);
                this.applyStyle();
                await this.applyColor();
                this.state.loading = false;
                this.message.hidden = true;
                if (this.bus()) await this.bus().ready();
                this.fromBus(null, true);
                this.applyRegion();
                this.paintAll();
                this.loadOutlines();
                this.loadHeat();
                this.syncImage();
            } catch (err) {
                this.state.error = err.message;
                this.message.textContent = err.message;
                this.message.hidden = false;
                this.message.classList.add("is-error");
            }
        }

        columns() {
            const c = (this.state.info && this.state.info.columns) || {};
            return [].concat(c.labels || [], c.metadata || [], c.markers || [], c.numbers || []);
        }

        paintSelects() {
            const info = this.state.info;
            const c = info.columns;
            const made = new Set(info.label_columns || []);
            // A number's ramp in the menu is drawn with the chosen colour map.
            const ramp = this.rampStops();
            const groups = [
                { title: "Labels", items: (c.labels || []).map((v) => ({ value: v, label: v, mono: true, hint: made.has(v) ? "labels" : "" })) },
                // Numbers (areas, scores) sit with the samples and metadata.
                { title: "Samples and metadata", items: (c.metadata || []).map((v) => ({ value: v, label: v, mono: true }))
                    .concat((c.numbers || []).map((v) => ({ value: v, label: v, mono: true, ramp }))) },
                { title: "Markers", items: (c.markers || []).map((v) => ({ value: v, label: v, mono: true, ramp })) },
            ];
            this.colorPicker.setGroups(groups);
            this.lastGroups = groups;
            this.lastRamp = this.cmapName();
            this.colorPicker.setValue(this.state.column);
            this.paintImageField();
            this.keyPicker.setGroups([{ title: null, items: info.embeddings.map((e) => ({ value: e.key, label: e.label })) }]);
            this.keyPicker.setValue(this.state.key);
            if (this.keyField) this.keyField.hidden = Boolean(this.scatter) || info.embeddings.length < 2;
            // The plot sidebar's own Color by may have been drawn before the
            // columns were read; it refills on this.
            this.root.dispatchEvent(new CustomEvent("sm-emb-columns"));
        }

        async setKey(key) {
            if (key === this.state.key || !this.gl) return;
            this.state.key = key;
            this.lassos = [];
            const xy = await this.data.coords(key, this.state.info.stamp, this.where());
            this.coordMeta = xy.meta;
            this.hideCard(true);
            this.gl.setPoints(xy.arrays.xy, xy.meta.extent, Boolean(xy.meta.y_down), xy.meta.frame);
            this.gl.setFlags(this.flags(), this.count1() > 0);
            await this.applyColor();
            this.paintOverlay();
            this.loadOutlines();
            if (this.o.onKey) this.o.onKey(key);
        }

        /** Which dimensions, and for positions which image. */
        where() {
            const sc = this.scatter || {};
            return { dims: sc.dims && (sc.dims[0] !== 0 || sc.dims[1] !== 1) ? sc.dims : null,
                     image: this.isSpatial() ? this.state.image : null };
        }

        /** A new spec for the same view (another image, colour, point size):
         *  only what changed is read again. */
        async setScatter(spec) {
            if (!spec) return;
            const before = this.scatter || {};
            this.scatter = spec;
            this.overlayLocal = null;
            this.paintSelectButton();
            this.paintImageField();
            if (this.state.loading || !this.gl) {
                Object.assign(this.state, { key: spec.key, column: spec.color || this.state.column,
                                            image: spec.image || null, layer: spec.layer || null,
                                            cmap: spec.cmap || null });
                return;
            }
            const moved = spec.key !== before.key || (spec.image || null) !== (before.image || null)
                || String(spec.dims || "") !== String(before.dims || "");
            if (moved) {
                this.state.key = spec.key;
                this.state.image = spec.image || null;
                this.lassos = [];
                const xy = await this.data.coords(spec.key, this.state.info.stamp, this.where());
                this.coordMeta = xy.meta;
                this.hideCard(true);
                this.gl.setPoints(xy.arrays.xy, xy.meta.extent, Boolean(xy.meta.y_down), xy.meta.frame);
                this.gl.setFlags(this.flags(), this.count1() > 0);
                this.plot.setAttribute("aria-label", this.plotLabel());
                this.loadOutlines();
                // The images' list marks the image now shown (painted above with the one before).
                this.paintImageField();
            }
            // A new colour or layer in the spec is taken; the colour is read
            // again only if it is not what is drawn already (a colour picked on
            // this plot comes back in the view's spec: one redraw, not two).
            if ((spec.color || null) !== (before.color || null) || (spec.layer || null) !== (before.layer || null)) {
                this.state.layer = spec.layer || null;
                if (spec.color) {
                    this.state.column = spec.color;
                    this.colorPicker.setValue(spec.color);
                }
            }
            const cmapWas = this.cmapName();
            this.state.cmap = spec.cmap || null;
            const recolor = this.colorKey() !== this.drawnColor;
            const recmap = this.cmapName() !== cmapWas;
            const rescale = (spec.scale || null) !== (before.scale || null);
            if (recolor) {
                await this.applyColor();
            } else if (spec.opacity !== before.opacity || recmap || rescale) {
                this.paintColors();
                if (recmap) { this.paintLegend(); this.paintCmap(); this.announce(); } else if (rescale) this.paintLegend();
            }
            if (Number(spec.points || 1) !== Number(before.points || 1)) this.gl.setStyle({ scale: this.pointScale() });
            this.paintAll();
            if (moved || ((spec.heat || {}).column || null) !== ((before.heat || {}).column || null)) this.loadHeat();
            if (moved || Boolean(spec.overlay) !== Boolean(before.overlay)) {
                this.syncImage();
            } else if (this.tissue && JSON.stringify(spec.overlay) !== JSON.stringify(before.overlay)) {
                if (((spec.overlay || {}).focus || null) !== ((before.overlay || {}).focus || null)) this.paintColors();
                this.paintCellsOnImage();
                const lines = (x) => JSON.stringify([(x.overlay || {}).links, (x.overlay || {}).edges]);
                if (lines(spec) !== lines(before)) this.loadLinks();
            }
        }

        // -- the heat surface (a Hotspots map's `scatter.heat`) ------------------

        /** Reads the per-cell score the spec names and bins it over the image drawn: the mean score of the
         *  cells in each bin, smoothed (Gaussian, both sums blurred, so empty space stays empty). */
        async loadHeat() {
            const column = ((this.scatter || {}).heat || {}).column || null;
            const seq = (this.heatSeq = (this.heatSeq || 0) + 1);
            this.heat = null;
            if (column && this.gl && this.state.info) {
                try {
                    const got = await this.data.color(column, this.state.info.stamp, null);
                    if (seq !== this.heatSeq) return;
                    this.heat = heatSurface(this.gl.xy, this.gl.n, this.gl.extent, got.arrays.values);
                } catch (err) {
                    if (seq !== this.heatSeq) return;
                    this.heat = null;
                }
            }
            this.heatKey.hidden = !this.heat;
            this.paintHeat();
        }

        paintHeat() {
            const canvas = this.heatCanvas;
            if (!canvas) return;
            const dpr = window.devicePixelRatio || 1;
            const w = canvas.clientWidth;
            const hgt = canvas.clientHeight;
            if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(hgt * dpr)) {
                canvas.width = Math.round(w * dpr);
                canvas.height = Math.round(hgt * dpr);
            }
            const g = canvas.getContext("2d");
            g.setTransform(dpr, 0, 0, dpr, 0, 0);
            g.clearRect(0, 0, w, hgt);
            const heat = this.heat;
            if (!heat || !this.gl || this.state.loading) return;
            // Bin (0, 0)'s corner and the far corner, on screen: a y-down map flips nothing, a y-up one does.
            const [ax, ay] = this.gl.toScreen(heat.x0, heat.y0);
            const [bx, by] = this.gl.toScreen(heat.x0 + heat.nx * heat.bin, heat.y0 + heat.ny * heat.bin);
            g.save();
            g.imageSmoothingEnabled = true;
            g.imageSmoothingQuality = "high";
            g.translate(ax, ay);
            g.scale((bx - ax) / heat.nx, (by - ay) / heat.ny);
            g.drawImage(heat.image, 0, 0);
            g.restore();
        }

        /** The image picker on the plot (scimapImagePick.js): one image for
         *  every tissue map of the notebook. Hidden with one image. */
        paintImageField() {
            if (this.shareButton) this.shareButton.hidden = !this.isSpatial();
            if (!this.imageField) return;
            this.imageField.textContent = "";
            const info = this.state.info;
            const images = this.isSpatial() && info && info.positions ? info.positions.images || [] : [];
            const pick = window.ScimapImagePick;
            if (this.imagesSec && window.ScimapImageNav && pick) {
                // The images are a section of the column beside the map.
                this.imageField.hidden = true;
                this.paintImageNav(images);
                return;
            }
            const node = images.length > 1 && pick ? pick.control({ choices: images }) : null;
            if (node) this.imageField.append(node);
            this.imageField.hidden = !node;
        }

        /** Colour by `column`. The one owner of the plot's Color by: its own
         *  menu and the plot sidebar's both call this, and both show what it
         *  draws (`sm-emb-display`). The same column again draws nothing. */
        async setColumn(column) {
            if (!this.gl) return;
            if (column === this.state.column && this.drawnColor === this.colorKey()) return;
            this.state.column = column;
            this.colorPicker.setValue(column);
            await this.applyColor();
            this.paintAll();
            if (this.o.onColor) this.o.onColor(column, this.colorMeta);
        }

        /** What a colour is read as: the column, and the layer when it is the spec's own column. */
        colorLayer(column) {
            return column && column === (this.scatter && this.scatter.color) ? this.state.layer : null;
        }

        colorKey() {
            const column = this.state.column || "";
            return column + "|" + (this.colorLayer(column) || "");
        }

        async applyColor() {
            const column = this.state.column;
            this.colorMeta = null;
            this.colorValues = null;
            this.drawnColor = this.colorKey();
            if (column) {
                const got = await this.data.color(column, this.state.info.stamp, this.colorLayer(column));
                this.colorMeta = got.meta;
                this.colorValues = got.arrays.values;
            }
            this.paintColors();
            this.paintLegend();
            this.paintCmap();
            this.announce();
            // A card left open reads the new colour's value.
            if (this.card && !this.card.hidden && this.inspect.hit >= 0) this.showCard(this.inspect.hit, this.inspect.pinned);
        }

        hiddenSet() {
            const key = this.state.column || "";
            if (!this.hidden.has(key)) this.hidden.set(key, new Set());
            return this.hidden.get(key);
        }

        /** Colours from the column, with hidden groups not drawn. */
        paintColors() {
            if (!this.gl) return;
            const n = this.gl.n;
            const rgba = new Uint8Array(n * 4);
            const meta = this.colorMeta;
            const values = this.colorValues;
            const base = this.glass ? 230 : 215;
            const chosen = this.chosenOpacity();
            const alpha = chosen === null ? base : Math.max(1, Math.min(255, Math.round(chosen * 255)));
            // Cells with no value stay as much fainter than the rest as they
            // were at the default opacity.
            const noneAlpha = Math.round((110 * alpha) / base);
            const nanAlpha = Math.round((90 * alpha) / base);
            const none = this.glass ? [120, 130, 146] : [201, 206, 216];
            let shown = null;
            if (meta && meta.kind === "category") {
                const table = meta.colors.map(hex);
                const hidden = this.hiddenSet();
                const off = new Uint8Array(65536);
                hidden.forEach((code) => { off[code] = 1; });
                if (hidden.size) shown = new Uint8Array(n);
                // `focus` (Name groups' preview): one group in its colour, every other cell a faint grey, so the
                // group is read against the whole tissue.
                // An Image overlay's `focus`: a group clicked on another plot ("Show … on the image").
                const ovFocus = this.scatter && this.scatter.overlay ? this.scatter.overlay.focus : null;
                const want = ovFocus !== null && ovFocus !== undefined ? ovFocus : (this.o ? this.o.focus : undefined);
                const focus = want !== undefined && want !== null
                    ? (meta.categories || []).map(String).indexOf(String(want)) : -1;
                const faint = [211, 217, 226];
                const faintAlpha = Math.round(alpha * 0.5);
                for (let i = 0, o = 0; i < n; i += 1, o += 4) {
                    const code = values[i];
                    if (off[code]) continue;
                    if (shown) shown[i] = 1;
                    if (focus >= 0 && code !== focus) {
                        rgba[o] = faint[0]; rgba[o + 1] = faint[1]; rgba[o + 2] = faint[2]; rgba[o + 3] = faintAlpha;
                        continue;
                    }
                    const c = code === MISSING ? none : table[code] || none;
                    rgba[o] = c[0]; rgba[o + 1] = c[1]; rgba[o + 2] = c[2];
                    rgba[o + 3] = code === MISSING ? noneAlpha : alpha;
                }
            } else if (meta) {
                // On a log scale (a distance) each value is placed by log1p, from 0 up.
                const log = Boolean(this.scatter && this.scatter.scale === "log");
                const at = log ? (v) => Math.log1p(v > 0 ? v : 0) : (v) => v;
                const lo = at(meta.range[0]);
                const hi = at(meta.range[1]);
                const span = hi > lo ? hi - lo : 1;
                const lut = this.rampLut();
                for (let i = 0, o = 0; i < n; i += 1, o += 4) {
                    const v = values[i];
                    if (!(v === v)) { rgba[o] = none[0]; rgba[o + 1] = none[1]; rgba[o + 2] = none[2]; rgba[o + 3] = nanAlpha; continue; }
                    const k = Math.max(0, Math.min(255, Math.round(((at(v) - lo) / span) * 255))) * 3;
                    rgba[o] = lut[k]; rgba[o + 1] = lut[k + 1]; rgba[o + 2] = lut[k + 2]; rgba[o + 3] = alpha;
                }
            } else {
                for (let o = 0; o < n * 4; o += 4) { rgba[o] = 78; rgba[o + 1] = 121; rgba[o + 2] = 167; rgba[o + 3] = alpha; }
            }
            this.gl.setShown(shown);
            this.gl.setColors(rgba);
        }

        applyStyle() {
            this.paintMode();
            if (!this.gl) return;
            const mode = this.bus() ? this.bus().mode() : "dim";
            if (!this.glass) {
                const ink = [43, 50, 75, 245];
                if (mode === "highlight") this.gl.setStyle({ sel: ink, rest: 1, selOwn: false });
                else if (mode === "only") this.gl.setStyle({ sel: ink, rest: 0.04, selOwn: true });
                else this.gl.setStyle({ sel: ink, rest: 0.22, selOwn: false });
            } else {
                const white = [255, 255, 255, 255];
                if (mode === "highlight") this.gl.setStyle({ sel: white, rest: 1, selOwn: false });
                else if (mode === "only") this.gl.setStyle({ sel: white, rest: 0.06, selOwn: true });
                else this.gl.setStyle({ sel: white, rest: 0.22, selOwn: false });
            }
        }

        // -- the selection: rows here, project + mask label in core ------------

        count1() {
            if (!this.rows) return 0;
            let k = 0;
            for (let i = 0; i < this.rows.length; i += 1) k += this.rows[i];
            return k;
        }

        flags() {
            const out = new Uint8Array(this.rows.length);
            for (let i = 0; i < out.length; i += 1) out[i] = this.rows[i] | (this.region && this.region[i] ? 2 : 0);
            return out;
        }

        /** Rows of this file whose (project, label) is in `byProject`. */
        rowsFor(byProject) {
            const { projects, codes, labels } = this.identity;
            const out = new Uint8Array(codes.length);
            projects.forEach((name, index) => {
                const ids = byProject[name];
                if (!ids || !ids.length) return;
                const max = ids[ids.length - 1];
                if (max < 64 * 1024 * 1024) {
                    const mark = new Uint8Array(max + 1);
                    for (let i = 0; i < ids.length; i += 1) mark[ids[i]] = 1;
                    for (let i = 0; i < codes.length; i += 1) {
                        if (codes[i] === index && labels[i] <= max && mark[labels[i]]) out[i] = 1;
                    }
                } else {
                    const set = new Set(ids);
                    for (let i = 0; i < codes.length; i += 1) if (codes[i] === index && set.has(labels[i])) out[i] = 1;
                }
            });
            return out;
        }

        fromBus(detail, initial) {
            const bus = this.bus();
            if (!bus || !this.identity || !this.rows) { this.paintHistory(); return; }
            // Our own write: core announces it before `set` returns.
            if (this.publishing || (detail && detail.rev === this.ownRev)) { this.paintHistory(); return; }
            const sel = bus.current();
            const mine = this.identity.projects;
            if (!sel || !(sel.scope || []).some((p) => mine.includes(p))) {
                if (!initial || sel) this.rows.fill(0);
            } else {
                this.rows = this.rowsFor(sel.projects || {});
            }
            if (!initial) this.lassos = [];
            this.selVersion += 1;
            this.gl.setFlags(this.flags(), this.count1() > 0);
            this.paintAll();
        }

        publish() {
            const bus = this.bus();
            if (!bus) return;
            const { projects, codes, labels } = this.identity;
            const counts = new Uint32Array(projects.length);
            let total = 0;
            for (let i = 0; i < this.rows.length; i += 1) {
                if (this.rows[i] && codes[i] < projects.length && labels[i]) { counts[codes[i]] += 1; total += 1; }
            }
            this.publishing = true;
            try {
                if (!total) {
                    // Nothing left selected: no selection, so the tissue is as it was.
                    this.ownRev = bus.clear({ source: "scimap:" + this.o.notebookId });
                    return;
                }
                const arrays = projects.map((_, k) => new Uint32Array(counts[k]));
                const fill = new Uint32Array(projects.length);
                for (let i = 0; i < this.rows.length; i += 1) {
                    const c = codes[i];
                    if (this.rows[i] && c < projects.length && labels[i]) arrays[c][fill[c]++] = labels[i];
                }
                const byProject = {};
                projects.forEach((name, k) => { byProject[name] = arrays[k]; });
                this.ownRev = bus.set(byProject, { scope: projects, source: "scimap:" + this.o.notebookId,
                                                   label: (this.state.info && this.state.info.title) || "Embedding" });
            } finally {
                this.publishing = false;
                this.paintHistory();
            }
        }

        clear() {
            if (!this.rows || !this.selected) return;
            this.cancelLive();
            const bus = this.bus();
            if (bus) bus.clear({ source: "scimap:" + this.o.notebookId });
            else {
                this.rows.fill(0);
                this.selVersion += 1;
                this.gl.setFlags(this.flags(), false);
                this.paintAll();
            }
        }

        /** The selected rows of this data, in order (an Int32Array of row
         *  indices into the coordinates, identity and colour arrays). */
        selectedRows() {
            if (!this.rows) return new Int32Array(0);
            const out = new Int32Array(this.count1());
            for (let i = 0, k = 0; i < this.rows.length; i += 1) if (this.rows[i]) out[k++] = i;
            return out;
        }

        undo() {
            this.cancelLive();
            if (this.bus() && this.bus().undo) this.bus().undo();
        }

        redo() {
            this.cancelLive();
            if (this.bus() && this.bus().redo) this.bus().redo();
        }

        /** Apply what a tool caught: replace, add or take away. */
        combine(inside, op, outline) {
            let caught = 0;
            for (let i = 0; i < inside.length; i += 1) caught += inside[i];
            if (op === "new" && !caught) {
                // A shape over empty space never wipes a selection.
                this.paintOverlay();
                if (this.selected) this.flash("No cells inside; the selection is unchanged.", null, 2500, true);
                return;
            }
            if (op === "new") {
                this.rows = inside;
                this.lassos = outline ? [{ op: "add", poly: outline }] : [];
            } else if (op === "add") {
                for (let i = 0; i < inside.length; i += 1) if (inside[i]) this.rows[i] = 1;
                if (outline) this.lassos.push({ op, poly: outline });
            } else {
                for (let i = 0; i < inside.length; i += 1) if (inside[i]) this.rows[i] = 0;
                if (outline) this.lassos.push({ op, poly: outline });
            }
            if (this.lassos.length > 24) this.lassos.shift();
            this.selVersion += 1;
            this.gl.setFlags(this.flags(), this.count1() > 0);
            this.publish();
            this.paintAll();
        }

        /** Select (or add) every cell of a legend group. */
        selectGroup(code, add) {
            if (!this.colorValues) return;
            const inside = new Uint8Array(this.rows.length);
            const values = this.colorValues;
            for (let i = 0; i < inside.length; i += 1) if (values[i] === code) inside[i] = 1;
            this.combine(inside, add ? "add" : "new", null);
        }

        applyRegion() {
            const bus = this.bus();
            const region = bus ? bus.region() : null;
            if (!this.identity || !this.gl) return;
            if (region && this.identity.projects.includes(region.project)) {
                this.region = this.rowsFor({ [region.project]: region.ids });
                let k = 0;
                for (let i = 0; i < this.region.length; i += 1) k += this.region[i];
                this.regionInfo = { name: region.name, count: k, project: region.project, ids: region.ids };
            } else {
                this.region = null;
                this.regionInfo = null;
            }
            this.gl.setFlags(this.flags(), this.count1() > 0);
            this.paintRegion();
        }

        // -- pointer: tools, pan, zoom -----------------------------------------

        local(e) {
            const r = this.overlay.getBoundingClientRect();
            return [e.clientX - r.left, e.clientY - r.top];
        }

        opFor(e) {
            if (this.tool === "eraser") return "sub";
            if (e && e.altKey) return "sub";
            if (e && e.shiftKey) return "add";
            if (this.tool === "brush") return this.op === "sub" ? "sub" : "add";
            return this.op;
        }

        cancelLive() {
            this.live.press = null;
            this.live.poly = null;
            this.paintOverlay();
        }

        closePolygon(e) {
            const poly = this.live.poly;
            this.live.poly = null;
            if (!poly || poly.pts.length < 3) { this.paintOverlay(); return; }
            const screen = poly.pts.map(([x, y]) => this.gl.toScreen(x, y));
            const op = e && (e.altKey || e.shiftKey) ? this.opFor(e) : poly.op;
            this.combine(this.gl.inside(screen), op, poly.pts);
        }

        wirePlot() {
            let space = false;
            this.plot.addEventListener("keydown", (e) => { if (e.code === "Space") { space = true; e.preventDefault(); } });
            this.plot.addEventListener("keyup", (e) => { if (e.code === "Space") space = false; });
            this.plot.addEventListener("contextmenu", (e) => e.preventDefault());
            this.plot.addEventListener("pointerdown", (e) => {
                if (!this.gl || this.state.loading) return;
                if (e.target.closest("button, a, select, input, .sm-emb-legend, .sm-emb-pill, .sm-emb-region, .sm-emb-inspect")) return;
                this.plot.focus({ preventScroll: true });
                this.hideTip();
                const pan = e.button === 1 || e.button === 2 || space || (this.tool === "navigate" && e.button === 0);
                if (!pan && e.button !== 0) return;
                e.preventDefault();
                const p = this.local(e);
                if (this.card && !this.inspect.pinned) this.hideCard(false);
                if (!pan && this.tool === "polygon") {
                    const poly = this.live.poly;
                    if (poly && poly.pts.length >= 3) {
                        const first = this.gl.toScreen(poly.pts[0][0], poly.pts[0][1]);
                        if (Math.hypot(first[0] - p[0], first[1] - p[1]) < 9) { this.closePolygon(e); return; }
                    }
                    if (!poly) this.live.poly = { op: this.opFor(e), pts: [] };
                    this.live.poly.pts.push(this.gl.toData(p[0], p[1]));
                    this.paintOverlay();
                    return;
                }
                this.plot.setPointerCapture(e.pointerId);
                // `start` and `moved`: a press that never moved is a click,
                // which pins the hover card (o.inspect).
                this.live.press = { pan, op: this.opFor(e), last: p, path: [p], tool: this.tool, start: p, moved: 0,
                                    button: e.button };
                this.plot.classList.toggle("is-panning", pan);
                if (!pan && (this.tool === "brush" || this.tool === "eraser")) this.paintOverlay();
            });
            this.plot.addEventListener("pointermove", (e) => {
                const p = this.local(e);
                this.live.hover = p;
                const press = this.live.press;
                if (!press) {
                    if (this.tool === "brush" || this.tool === "eraser" || this.live.poly) this.paintOverlay();
                    // Over the cells only (not the tools, the legend or the
                    // card), and never while a polygon is being placed.
                    if (this.card && !this.inspect.pinned) {
                        if (!this.live.poly && (e.target === this.canvas || e.target === this.plot)) this.hoverAt(p);
                        else this.hideCard(false);
                    }
                    return;
                }
                press.moved = Math.max(press.moved, Math.hypot(p[0] - press.start[0], p[1] - press.start[1]));
                if (press.pan) {
                    this.camera().panBy(p[0] - press.last[0], p[1] - press.last[1]);
                    press.last = p;
                    return;
                }
                const last = press.path[press.path.length - 1];
                if (Math.hypot(p[0] - last[0], p[1] - last[1]) < 2) return;
                press.path.push(p);
                this.paintOverlay();
            });
            this.plot.addEventListener("pointerleave", () => {
                this.live.hover = null;
                if (!this.live.press) this.paintOverlay();
                if (this.card && !this.inspect.pinned) this.hideCard(false);
            });
            const up = () => {
                const done = this.live.press;
                if (!done) return;
                this.live.press = null;
                this.plot.classList.remove("is-panning");
                // A click (no drag) with Navigate or the Lasso (clickAt). A
                // polygon's clicks place its points and never come here.
                const click = done.button === 0 && done.moved < 4;
                if (click && (done.tool === "navigate" || done.tool === "lasso")) this.clickAt(done.start);
                if (done.pan) { if (this.camera().release) this.camera().release(); this.paintOverlay(); return; }
                if (done.tool === "brush" || done.tool === "eraser") {
                    const caught = this.gl.stroke(done.path, this.settings.brush);
                    // Read-only, a brush click that touches no cell clears, as a click does.
                    if (this.readOnly && click && !caught.some((v) => v)) { this.clear(); return; }
                    this.combine(caught, done.op, null);
                    return;
                }
                // A click, or a scribble too small to be a shape: never a change.
                if (done.path.length < 4) { this.paintOverlay(); return; }
                const polygon = done.path.map(([x, y]) => this.gl.toData(x, y));
                this.combine(this.gl.inside(done.path), done.op, polygon);
            };
            this.plot.addEventListener("pointerup", up);
            this.plot.addEventListener("pointercancel", () => this.cancelLive());
            this.plot.addEventListener("wheel", (e) => {
                if (!this.gl) return;
                e.preventDefault();
                const p = this.local(e);
                this.camera().zoomAt(p[0], p[1], Math.exp(-e.deltaY * 0.0015));
            }, { passive: false });
            this.plot.addEventListener("dblclick", (e) => {
                if (!this.gl || e.target.closest("button, .sm-emb-legend, .sm-emb-pill, .sm-emb-inspect")) return;
                if (this.tool === "polygon") { this.closePolygon(e); return; }
                this.camera().fit(true);
            });
        }

        wireKeys() {
            this.root.addEventListener("keydown", (e) => {
                if (e.target.closest("input, textarea, select, [contenteditable]")) return;
                const mod = e.metaKey || e.ctrlKey;
                const key = e.key;
                if (mod && (key === "z" || key === "Z")) {
                    e.preventDefault();
                    if (e.shiftKey) this.redo(); else this.undo();
                    return;
                }
                if (mod && (key === "y" || key === "Y")) { e.preventDefault(); this.redo(); return; }
                if (mod || e.altKey) return;
                if (key === "Escape") {
                    // Cancels what is in hand; never clears the selection.
                    if (this.pop) { this.closePop(); e.preventDefault(); return; }
                    if (this.live.press || this.live.poly) { this.cancelLive(); e.preventDefault(); return; }
                    if (this.card && this.inspect.pinned) { this.hideCard(true); e.preventDefault(); return; }
                    if (this.rail.classList.contains("is-open")) { this.rail.classList.remove("is-open"); return; }
                    if (this.isFull()) { this.toggleFull(false); e.preventDefault(); }
                    return;
                }
                if (key === "Enter" && this.live.poly) { e.preventDefault(); this.closePolygon(e); return; }
                if (key === "Backspace" && this.live.poly) {
                    e.preventDefault();
                    this.live.poly.pts.pop();
                    if (!this.live.poly.pts.length) this.live.poly = null;
                    this.paintOverlay();
                    return;
                }
                const tool = { v: "navigate", l: "lasso", p: "polygon", b: "brush", e: "eraser" }[key.toLowerCase()];
                if (tool && !e.shiftKey) { this.setTool(tool); e.preventDefault(); return; }
                if (key === "[" || key === "]") {
                    const brush = Math.max(4, Math.min(80, this.settings.brush + (key === "]" ? 4 : -4)));
                    this.saveSettings({ brush });
                    this.paintOverlay();
                    return;
                }
                if ((key === "+" || key === "=") && this.gl) { this.camera().zoomBy(1.5); return; }
                if ((key === "-" || key === "_") && this.gl) { this.camera().zoomBy(1 / 1.5); return; }
                if (key === "0" && this.gl) { this.camera().fit(true); return; }
                if (!this.glass && !this.readOnly && (key === "a" || key === "A")) {
                    if (this.external) this.o.onAnnotate(); else this.togglePanel();
                    return;
                }
                if (!this.glass && (key === "f" || key === "F")) { this.toggleFull(); }
            });
        }

        // -- tooltips: name, shortcut, how ---------------------------------------

        wireTips() {
            let timer = 0;
            this.root.addEventListener("pointerover", (e) => {
                const target = e.target.closest("[data-tip]");
                if (!target || !this.root.contains(target)) return;
                clearTimeout(timer);
                timer = setTimeout(() => this.showTip(target), this.tipNode.hidden ? 380 : 40);
            });
            this.root.addEventListener("pointerout", (e) => {
                const target = e.target.closest("[data-tip]");
                if (!target || (e.relatedTarget && target.contains(e.relatedTarget))) return;
                clearTimeout(timer);
                timer = setTimeout(() => this.hideTip(), 80);
            });
            this.root.addEventListener("pointerdown", () => { clearTimeout(timer); this.hideTip(); }, true);
            this.root.addEventListener("focusin", (e) => {
                if (e.target.matches && e.target.matches("[data-tip]:focus-visible")) this.showTip(e.target);
            });
            this.root.addEventListener("focusout", () => this.hideTip());
        }

        showTip(target) {
            if (!target.isConnected || target.closest(".sm-emb-rail.is-dragging")) return;
            const [name, key, how] = String(target.dataset.tip).split("|");
            const tip = this.tipNode;
            tip.textContent = "";
            append(tip, h("span", null, name), key ? h("kbd", null, key) : null, how ? h("span.sm-emb-tip-how", null, " · " + how) : null);
            tip.hidden = false;
            const r = target.getBoundingClientRect();
            const box = this.root.getBoundingClientRect();
            const t = tip.getBoundingClientRect();
            const inRail = target.closest(".sm-emb-rail");
            let left;
            let top;
            if (inRail) {
                left = r.right - box.left + 8;
                top = r.top - box.top + (r.height - t.height) / 2;
            } else {
                left = r.left - box.left + (r.width - t.width) / 2;
                top = r.bottom - box.top + 6;
                if (top + t.height > box.height - 4) top = r.top - box.top - t.height - 6;
            }
            tip.style.left = Math.max(4, Math.min(box.width - t.width - 4, left)) + "px";
            tip.style.top = Math.max(4, top) + "px";
        }

        hideTip() {
            this.tipNode.hidden = true;
        }

        // -- the overlay: kept outlines, the shape in hand, the brush ring ------

        paintOverlay() {
            const canvas = this.overlay;
            const dpr = window.devicePixelRatio || 1;
            const w = canvas.clientWidth;
            const hgt = canvas.clientHeight;
            if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(hgt * dpr)) {
                canvas.width = Math.round(w * dpr);
                canvas.height = Math.round(hgt * dpr);
            }
            const g = canvas.getContext("2d");
            g.setTransform(dpr, 0, 0, dpr, 0, 0);
            g.clearRect(0, 0, w, hgt);
            if (!this.gl || this.state.loading) return;
            if (this.links) this.paintLinks(g, w, hgt);
            this.paintScale(g, w, hgt);
            const ink = this.glass ? "#ffffff" : "#2b324b";
            const accent = this.glass ? "#38bdf8" : "#0284c7";
            const red = this.glass ? "#ff8a80" : "#b42318";
            const path = (points, close) => {
                g.beginPath();
                g.moveTo(points[0][0], points[0][1]);
                points.slice(1).forEach(([x, y]) => g.lineTo(x, y));
                if (close) g.closePath();
            };
            const shape = (points, stroke, fill, dash) => {
                if (points.length < 2) return;
                path(points, true);
                g.setLineDash(dash);
                g.lineWidth = 1.4;
                g.strokeStyle = stroke;
                g.fillStyle = fill;
                g.fill();
                g.stroke();
            };
            this.lassos.forEach((l) => {
                const pts = l.poly.map(([x, y]) => this.gl.toScreen(x, y));
                if (l.op === "sub") shape(pts, red, "rgba(255,255,255,0.12)", [3, 3]);
                else shape(pts, ink, this.glass ? "rgba(255,255,255,0.04)" : "rgba(43,50,75,0.05)", [5, 4]);
            });
            const press = this.live.press;
            const brushing = this.tool === "brush" || this.tool === "eraser";
            if (press && !press.pan && press.path.length) {
                const sub = press.op === "sub";
                if (press.tool === "brush" || press.tool === "eraser") {
                    path(press.path, false);
                    g.setLineDash([]);
                    g.lineCap = "round";
                    g.lineJoin = "round";
                    g.lineWidth = this.settings.brush * 2;
                    g.strokeStyle = sub ? "rgba(214,69,69,0.22)" : (this.glass ? "rgba(56,189,248,0.25)" : "rgba(2,132,199,0.2)");
                    g.stroke();
                } else if (press.path.length > 1) {
                    path(press.path, false);
                    g.setLineDash([4, 3]);
                    g.lineWidth = 1.5;
                    g.strokeStyle = sub ? red : ink;
                    g.stroke();
                }
            }
            const poly = this.live.poly;
            if (poly && poly.pts.length) {
                const pts = poly.pts.map(([x, y]) => this.gl.toScreen(x, y));
                const sub = poly.op === "sub";
                const color = sub ? red : accent;
                path(pts, false);
                g.setLineDash([]);
                g.lineWidth = 1.5;
                g.strokeStyle = color;
                g.fillStyle = sub ? "rgba(214,69,69,0.06)" : (this.glass ? "rgba(56,189,248,0.07)" : "rgba(2,132,199,0.06)");
                if (pts.length > 2) g.fill();
                g.stroke();
                if (this.live.hover) {
                    g.beginPath();
                    g.moveTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
                    g.lineTo(this.live.hover[0], this.live.hover[1]);
                    g.setLineDash([4, 3]);
                    g.stroke();
                }
                pts.forEach(([x, y], i) => {
                    g.beginPath();
                    g.setLineDash([]);
                    g.arc(x, y, i === 0 ? 5 : 2.6, 0, Math.PI * 2);
                    if (i === 0) { g.strokeStyle = ink; g.lineWidth = 1.5; g.stroke(); } else { g.fillStyle = color; g.fill(); }
                });
            }
            if (brushing && this.live.hover) {
                g.beginPath();
                g.setLineDash([]);
                g.arc(this.live.hover[0], this.live.hover[1], this.settings.brush, 0, Math.PI * 2);
                g.lineWidth = 1.3;
                g.strokeStyle = this.tool === "eraser" ? red : ink;
                g.stroke();
            }
        }

        /** A scale bar under the cells (µm when the size of a unit is known,
         *  else the data's own unit), and the axis names of a PCA. */
        paintScale(g, w, hgt) {
            const meta = this.coordMeta || {};
            const dark = this.glass || Boolean(this.tissue);
            const inkText = dark ? "rgba(255,255,255,0.86)" : "#3d4560";
            g.save();
            g.font = "500 11.5px " + (getComputedStyle(this.root).fontFamily || "sans-serif");
            g.fillStyle = inkText;
            if (meta.key === "spatial") {
                const per = Number(meta.microns_per_unit) || 0;
                const unitsPerPx = this.gl.unitsPerPixel();
                const scale = per ? unitsPerPx * per : unitsPerPx; // µm (or units) per CSS pixel
                const bar = niceLength(scale * 110);
                const px = bar / scale;
                if (px > 8 && isFinite(px)) {
                    // Bottom right: the selection pill holds the bottom left; beside the display dock when it is there.
                    // Over an image, bottom left: the layers hold the bottom centre and there is no selection.
                    const left = Boolean(this.tissue);
                    const x1 = left ? 16 + px : w - 16 - (this.dock && this.dock.offsetWidth ? this.dock.offsetWidth + 12 : 0);
                    // Above the layers when the plot is too narrow for both on one line.
                    const layers = this.layerBar && !this.layerBar.hidden ? this.layerBar : null;
                    // The bar is centred by a transform, which offsetLeft leaves out: where it is on screen.
                    const at = layers ? layers.getBoundingClientRect().left - this.plot.getBoundingClientRect().left : Infinity;
                    const meets = left && layers && x1 + 56 > at;
                    const y0 = hgt - 14 - (meets ? layers.offsetHeight + 10 : 0);
                    g.fillStyle = dark ? "rgba(255,255,255,0.9)" : "#2b324b";
                    g.fillRect(x1 - px, y0 - 3, px, 3);
                    g.fillStyle = inkText;
                    g.textBaseline = "bottom";
                    g.textAlign = left ? "left" : "right";
                    g.fillText(fmtLength(bar) + " " + (per ? "µm" : meta.unit || "px"), left ? x1 - px : x1, y0 - 6);
                    g.textAlign = "left";
                }
            }
            const axes = this.scatter && this.scatter.axes;
            if (axes && axes.length === 2) {
                g.textBaseline = "bottom";
                g.textAlign = "center";
                g.fillText(axes[0], w / 2, hgt - 6);
                g.translate(14, hgt / 2);
                g.rotate(-Math.PI / 2);
                g.textBaseline = "middle";
                g.fillText(axes[1], 0, 0);
            }
            g.restore();
        }

        // -- painting the rest ---------------------------------------------------

        paintAll() {
            if (!this.identity) return;
            const n = this.rows ? this.rows.length : 0;
            const k = this.count1();
            const perImage = new Uint32Array(this.identity.projects.length);
            for (let i = 0; i < n; i += 1) if (this.rows[i]) perImage[this.identity.codes[i]] += 1;
            this.perImage = perImage;
            this.selected = k;
            this.root.classList.toggle("has-selection", k > 0);
            const images = Array.from(perImage).filter(Boolean).length;
            if (this.countNode) {
                this.countNode.textContent = "";
                if (k) {
                    append(this.countNode, h("strong", null, fmt(k) + " cells"),
                        h("span", null, pct(k, n) + (this.identity.projects.length > 1 ? " · " + images + (images === 1 ? " image" : " images") : "")));
                } else {
                    this.countNode.append(h("span.sm-emb-empty", null, "No cells selected"));
                }
                if (this.annotateButton) this.annotateButton.disabled = !k;
            }
            if (this.selPill) {
                this.selPill.hidden = !k;
                this.selPill.textContent = "";
                if (k) {
                    append(this.selPill, h("span.sm-emb-pill-key"), h("strong", null, fmt(k) + " cells"),
                        h("span.sm-emb-muted", null, pct(k, n)),
                        h("button.sm-emb-pill-x", { type: "button", "aria-label": "Clear the selection", "data-tip": "Clear the selection",
                            onclick: () => this.clear() }, icon("x", 11)));
                }
            }
            this.paintHistory();
            if (!this.glass) this.paintPanel();
            else if (this.popView === "label") this.paintAnnotate(this.pop.body, true);
            this.paintOverlay();
            this.paintRegion();
            // The legend reads what is in the selection: redrawn when it changed.
            if (this.colorMeta && this.legendSel !== this.selVersion) this.paintLegend();
            if (this.o.onSelection) {
                // `rows` (selectedRows) is read only by a caller that wants it;
                // `changed` says whether the rows differ from the last call.
                const changed = this.selVersion !== this.sentVersion;
                this.sentVersion = this.selVersion;
                let rows = null;
                const self = this;
                this.o.onSelection({ count: k, total: n, perImage, projects: this.identity.projects, changed,
                                     version: this.selVersion,
                                     get rows() { if (!rows) rows = self.selectedRows(); return rows; } });
            }
        }

        // -- the legend -------------------------------------------------------

        paintLegend() {
            const meta = this.colorMeta;
            const legend = this.legend;
            legend.textContent = "";
            legend.hidden = !meta;
            if (this.legendSec) this.legendSec.setHidden(!meta);
            else if (this.legendCol) this.legendCol.hidden = !meta;
            if (!meta) return;
            // In the column the section folds the legend; elsewhere (the glass window) its own title does.
            const collapsed = !this.legendSec && this.settings.legend === false;
            if (this.legendSec) {
                this.legendSec.setTitle(meta.column);
                this.legendSec.setCount(meta.kind === "category" ? meta.categories.length + (meta.missing ? 1 : 0) : "");
                this.legendSec.setActions([]);
            }
            legend.classList.toggle("is-collapsed", collapsed);
            legend.classList.toggle("is-scale", meta.kind !== "category");
            const n = this.gl ? this.gl.n : 0;
            if (meta.kind !== "category") {
                const lo = meta.range[0];
                const hi = meta.range[1];
                const digits = Math.abs(hi - lo) >= 10 ? 1 : 2;
                const log = this.logScale();
                legend.setAttribute("data-tip", meta.column + "|" + "|" + (meta.marker ? "marker, " : "") + "1st–99th percentile"
                    + (log ? ", log scale" : ""));
                const means = this.selectionMeans();
                legend.classList.toggle("has-sel", Boolean(means));
                const ramp = h("span.sm-emb-ramp", { "data-cmap": this.cmapName(),
                    style: { background: "linear-gradient(90deg," + this.rampStops().join(",") + ")" } });
                if (log) logTicks(lo, hi).forEach((t) => {
                    // Placed by log1p, labelled in real units; the two ends are labelled beside the ramp.
                    const at = (Math.log1p(t) - Math.log1p(Math.max(0, lo))) / ((Math.log1p(hi) - Math.log1p(Math.max(0, lo))) || 1);
                    if (at > 0.12 && at < 0.88) ramp.append(h("span.sm-emb-tick", { style: { left: (at * 100).toFixed(1) + "%" } }, tickText(t)));
                });
                ramp.classList.toggle("has-ticks", ramp.children.length > 0);
                append(legend, h("span.sm-emb-scale-name", null, meta.column),
                    h("span.sm-emb-scale-end", null, lo.toFixed(digits)),
                    ramp,
                    h("span.sm-emb-scale-end", null, hi.toFixed(digits)),
                    means ? h("span.sm-emb-scale-sel", null, h("strong", null, fmt(means.count) + " selected"),
                        " · mean " + fmtValue(means.selected) + " · all " + fmtValue(means.all)) : null);
                this.legendSel = this.selVersion;
                return;
            }
            this.legendSel = this.selVersion;
            const colors = !this.glass && window.ScimapColors;
            fillLegend(legend, meta, {
                n, hidden: this.hiddenSet(), collapsed, glass: this.glass, sel: this.selectionByGroup(),
                onFold: () => { this.saveSettings({ legend: collapsed }); this.paintLegend(); },
                onAll: (codes) => this.setHidden(codes),
                onColor: colors ? (code, hex) => colors.save(meta.column, meta.categories[code], hex, this.root) : null,
            });
            if (this.legendSec) {
                // The section's header is the legend's title; its hide-or-show-all eye goes beside it.
                const head = legend.querySelector(".sm-emb-legend-head");
                const all = head && head.querySelector(".sm-emb-legend-all");
                this.legendSec.setActions(all ? [all] : []);
                if (head) head.remove();
            }
        }

        /** `{column, category, color}`: a group's new colour, on the map at once; the legend's own picker
         *  already shows it. */
        takeColor(detail) {
            const meta = this.colorMeta;
            if (!detail || !meta || meta.kind !== "category" || meta.column !== detail.column) return;
            const code = meta.categories.indexOf(detail.category);
            if (code < 0 || meta.colors[code] === detail.color) return;
            meta.colors[code] = detail.color;
            this.paintColors();
            const swatch = this.legend.querySelector('.sm-emb-legend-row[data-code="' + code + '"] .sm-emb-swatch');
            if (swatch) swatch.style.background = detail.color;
            // A row whose picker was never opened shows its stand-in swatch.
            const stand = this.legend.querySelector('.sm-emb-legend-row[data-code="' + code + '"] .channel-color-swatch');
            if (stand) stand.style.setProperty("--swatch-color", detail.color);
            (this.legend.smPickers || []).forEach((p) => {
                if (p.title === "Colour for " + detail.category && p.setValue) p.setValue(detail.color);
            });
        }

        /** The selected cells per group of the category colour (the last
         *  count is those with no value): {counts, total}, or null with no
         *  selection. One pass over the rows; kept until the selection or
         *  the colour changes. */
        selectionByGroup() {
            const meta = this.colorMeta;
            const values = this.colorValues;
            if (!meta || meta.kind !== "category" || !values || !this.rows || !this.count1()) return null;
            const hit = this.selGroups;
            if (hit && hit.version === this.selVersion && hit.values === values && hit.rows === this.rows) return hit.out;
            const size = meta.categories.length;
            const counts = new Uint32Array(size + 1);
            const rows = this.rows;
            let total = 0;
            for (let i = 0; i < rows.length; i += 1) {
                if (!rows[i]) continue;
                const code = values[i];
                counts[code < size ? code : size] += 1;
                total += 1;
            }
            const out = { counts, total };
            this.selGroups = { version: this.selVersion, values, rows, out };
            return out;
        }

        /** For a number colour: the mean of the selected cells and of all,
         *  over the cells with a value; null with no selection. */
        selectionMeans() {
            const meta = this.colorMeta;
            const values = this.colorValues;
            if (!meta || meta.kind === "category" || !values || !this.rows || !this.count1()) return null;
            if (!this.allMean || this.allMean.values !== values) {
                let s = 0;
                let c = 0;
                for (let i = 0; i < values.length; i += 1) { const v = values[i]; if (v === v) { s += v; c += 1; } }
                this.allMean = { values, mean: c ? s / c : NaN };
            }
            let s = 0;
            let c = 0;
            let k = 0;
            const rows = this.rows;
            for (let i = 0; i < rows.length; i += 1) {
                if (!rows[i]) continue;
                k += 1;
                const v = values[i];
                if (v === v) { s += v; c += 1; }
            }
            return { count: k, selected: c ? s / c : NaN, all: this.allMean.mean };
        }

        setHidden(codes) {
            const set = this.hiddenSet();
            set.clear();
            codes.forEach((c) => set.add(c));
            this.paintColors();
            this.paintLegend();
        }

        /** WP19: only the named groups for a moment (an "In your result"
         *  sentence hovered); null puts the legend's own choice back. */
        spotlight(names) {
            const meta = this.colorMeta;
            if (!names) {
                if (this.spotSaved) {
                    const keep = this.spotSaved;
                    this.spotSaved = null;
                    this.setHidden(Array.from(keep));
                }
                return;
            }
            if (!meta || meta.kind !== "category" || !meta.categories) return;
            const want = names.map((n) => String(n).toLowerCase());
            const off = [];
            meta.categories.forEach((c, k) => { if (!want.includes(String(c).toLowerCase())) off.push(k); });
            if (off.length === meta.categories.length) return; // none of them is on this plot
            if (!this.spotSaved) this.spotSaved = new Set(this.hiddenSet());
            this.setHidden(off);
        }

        /** Click a group to hide or show it; drag over groups to do the same to
         *  each; Alt-click shows only that group; double-click selects it. */
        wireLegend() {
            let drag = null;
            const rowAt = (e) => {
                const node = document.elementFromPoint(e.clientX, e.clientY);
                const row = node && node.closest && node.closest(".sm-emb-legend-row");
                return row && this.legend.contains(row) ? row : null;
            };
            const setRow = (row, show) => {
                const code = Number(row.dataset.code);
                const set = this.hiddenSet();
                if (show) set.delete(code); else set.add(code);
                row.classList.toggle("is-off", !show);
                row.setAttribute("aria-selected", String(show));
            };
            const flush = () => {
                cancelAnimationFrame(this.legendFrame || 0);
                this.legendFrame = requestAnimationFrame(() => { this.paintColors(); this.paintLegendHead(); });
            };
            this.legend.addEventListener("pointerdown", (e) => {
                const row = e.target.closest(".sm-emb-legend-row");
                // The swatch opens the colour picker; the rest of the row shows or hides the group.
                if (!row || e.button !== 0 || e.target.closest(".sm-emb-swatch-pick")) return;
                e.preventDefault();
                e.stopPropagation();
                const code = Number(row.dataset.code);
                const set = this.hiddenSet();
                if (e.altKey) {
                    const all = Array.from(this.legend.querySelectorAll(".sm-emb-legend-row")).map((r) => Number(r.dataset.code));
                    const solo = set.size === all.length - 1 && !set.has(code);
                    this.setHidden(solo ? [] : all.filter((c) => c !== code));
                    return;
                }
                drag = { show: set.has(code), seen: new Set([row]) };
                setRow(row, drag.show);
                flush();
                this.legend.setPointerCapture(e.pointerId);
            });
            this.legend.addEventListener("pointermove", (e) => {
                if (!drag) return;
                const row = rowAt(e);
                if (!row || drag.seen.has(row)) return;
                drag.seen.add(row);
                setRow(row, drag.show);
                flush();
            });
            const end = () => { drag = null; };
            this.legend.addEventListener("pointerup", end);
            this.legend.addEventListener("pointercancel", end);
            this.legend.addEventListener("dblclick", (e) => {
                const row = e.target.closest(".sm-emb-legend-row");
                if (!row || e.target.closest(".sm-emb-swatch-pick")) return;
                const code = Number(row.dataset.code);
                // The two clicks of a double-click toggled the group twice; it
                // is shown again, then its cells are selected.
                this.hiddenSet().delete(code);
                this.paintColors();
                this.paintLegend();
                this.selectGroup(code, e.shiftKey);
            });
        }

        paintLegendHead() {
            const all = this.legend.querySelector(".sm-emb-legend-all");
            if (!all) return;
            const any = this.hiddenSet().size > 0;
            all.textContent = "";
            all.append(icon(any ? "eyeOff" : "eye", 13));
            all.dataset.tip = any ? "Show every group" : "Hide every group";
            all.setAttribute("aria-label", all.dataset.tip);
            all.onclick = () => {
                const codes = Array.from(this.legend.querySelectorAll(".sm-emb-legend-row")).map((r) => Number(r.dataset.code));
                this.setHidden(this.hiddenSet().size ? [] : codes);
            };
        }

        paintRegion() {
            const info = this.regionInfo;
            this.regionChip.hidden = !info;
            this.regionChip.textContent = "";
            if (!info) return;
            this.regionChip.append(h("span.sm-emb-region-dot"), "In " + info.name + " · " + fmt(info.count) + " cells ",
                h("button", { type: "button", onclick: () => this.useRegion() }, "Use as selection"));
        }

        useRegion() {
            const info = this.regionInfo;
            if (!info || !this.bus()) return;
            this.bus().set({ [info.project]: info.ids }, { scope: [info.project], source: "region", label: info.name });
            // Now the selection: shown as one, not as the gold hint.
            this.bus().setRegion(null);
        }

        // -- ROI outlines over a tissue map (o.outlines) -------------------------

        /** The image whose ROIs a tissue map can show: the one it is drawn
         *  for, or the only one there is. */
        outlineImage() {
            if (!this.isSpatial()) return null;
            if (this.state.image) return this.state.image;
            const positions = this.state.info && this.state.info.positions;
            const images = (positions && positions.images) || [];
            return images.length === 1 ? images[0] : null;
        }

        /** Read the outlines of the image on show (once per image), then draw
         *  them. `o.outlines` true reads the ROI sheet's route; a function is
         *  called with the image and answers that route's `outlines`. */
        async loadOutlines() {
            if (!this.roiCanvas) return;
            const image = this.outlineImage();
            const mine = ++this.roi.seq;
            this.roi.image = image;
            this.roi.features = image ? this.roi.cache.get(image) || null : null;
            if (image && !this.roi.features) {
                let got = null;
                try {
                    got = typeof this.o.outlines === "function" ? await this.o.outlines(image)
                        : (await this.data.json(this.data.nb + "/regions/outlines?image=" + encodeURIComponent(image))).outlines;
                } catch (err) {
                    got = null; // an image without ROIs, or one the ROIs cannot be placed on: nothing to draw
                }
                if (mine !== this.roi.seq) return;
                const colors = new Map();
                const qc = new Set();
                ((got && got.categories) || []).forEach((c) => { colors.set(c.id, c.color); if (c.qc) qc.add(c.id); });
                // QC regions are left out: they mark what to drop, not where the cells are.
                const features = ((got && got.features) || []).filter((f) => f && f.geometry && !qc.has(f.category_id))
                    .map((f) => ({ geometry: f.geometry, color: colors.get(f.category_id) || null, name: f.name || "" }));
                this.roi.cache.set(image, features);
                if (this.roi.cache.size > 12) this.roi.cache.delete(this.roi.cache.keys().next().value);
                this.roi.features = features;
            }
            this.paintRoiButton();
            this.paintRois();
        }

        paintRoiButton() {
            if (!this.roiButton) return;
            const has = Boolean(this.isSpatial() && this.roi.features && this.roi.features.length);
            this.roiButton.hidden = !has;
            this.roiButton.classList.toggle("is-on", this.roi.on);
            this.roiButton.setAttribute("aria-pressed", String(this.roi.on));
        }

        setRois(on) {
            this.roi.on = Boolean(on);
            this.saveSettings({ rois: this.roi.on });
            this.paintRoiButton();
            this.paintRois();
        }

        /** Thin outlines in their category's colour (a neutral ink without
         *  one), on their own canvas: redrawn on a pan or zoom, never on a
         *  pointer move. */
        paintRois() {
            const canvas = this.roiCanvas;
            if (!canvas) return;
            const dpr = window.devicePixelRatio || 1;
            const w = canvas.clientWidth;
            const hgt = canvas.clientHeight;
            if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(hgt * dpr)) {
                canvas.width = Math.round(w * dpr);
                canvas.height = Math.round(hgt * dpr);
            }
            const g = canvas.getContext("2d");
            g.setTransform(dpr, 0, 0, dpr, 0, 0);
            g.clearRect(0, 0, w, hgt);
            const list = this.roi.features;
            if (!this.roi.on || !list || !list.length || !this.gl || this.state.loading || !this.isSpatial()) return;
            if (this.outlineImage() !== this.roi.image) return;
            const neutral = this.glass ? "rgba(255,255,255,0.78)" : "#4b5568";
            g.lineWidth = 1.2;
            g.lineJoin = "round";
            list.forEach((f) => {
                g.beginPath();
                rings(f.geometry).forEach((ring) => {
                    ring.forEach(([x, y], i) => {
                        const [sx, sy] = this.gl.toScreen(x, y);
                        if (i) g.lineTo(sx, sy); else g.moveTo(sx, sy);
                    });
                    g.closePath();
                });
                g.strokeStyle = f.color || neutral;
                g.stroke();
            });
        }

        // -- the hover card (o.inspect) ------------------------------------------

        /** A bucket grid over the coordinates drawn, built on the first hover
         *  after they load: rows sorted by bucket (a counting sort), so the
         *  nearest point is found among a few buckets, not every cell. */
        gridIndex() {
            const gl = this.gl;
            if (this.grid && this.grid.xy === gl.xy) return this.grid;
            const xy = gl.xy;
            const n = gl.n;
            const [x0, x1, y0, y1] = gl.extent;
            // About four cells a bucket on average.
            const side = Math.max(1, Math.min(2048, Math.ceil(Math.sqrt(n / 4))));
            const cw = Math.max((x1 - x0) / side, 1e-9);
            const ch = Math.max((y1 - y0) / side, 1e-9);
            const buckets = side * side;
            const of = new Int32Array(n);
            const start = new Int32Array(buckets + 1);
            for (let i = 0, p = 0; i < n; i += 1, p += 2) {
                const x = xy[p];
                const y = xy[p + 1];
                if (!(x === x) || !(y === y)) { of[i] = -1; continue; }
                const gx = Math.min(side - 1, Math.max(0, Math.floor((x - x0) / cw)));
                const gy = Math.min(side - 1, Math.max(0, Math.floor((y - y0) / ch)));
                const b = gy * side + gx;
                of[i] = b;
                start[b + 1] += 1;
            }
            for (let b = 0; b < buckets; b += 1) start[b + 1] += start[b];
            const order = new Int32Array(start[buckets]);
            const fill = start.slice(0, buckets);
            for (let i = 0; i < n; i += 1) { const b = of[i]; if (b >= 0) order[fill[b]++] = i; }
            this.grid = { xy, side, x0, y0, cw, ch, start, order };
            return this.grid;
        }

        /** The row of the drawn point nearest the CSS pixel (`px`, `py`),
         *  within `radius` CSS pixels; -1 for none. Hidden groups are skipped,
         *  and with Only, the cells not selected. */
        nearest(px, py, radius) {
            const gl = this.gl;
            if (!gl || !gl.n || !gl.xy) return -1;
            const grid = this.gridIndex();
            const [dx, dy] = gl.toData(px, py);
            const r = (radius || 8) * gl.unitsPerPixel();
            const { xy, side, x0, y0, cw, ch, start, order } = grid;
            const clamp = (v) => Math.min(side - 1, Math.max(0, v));
            const gx0 = clamp(Math.floor((dx - r - x0) / cw));
            const gx1 = clamp(Math.floor((dx + r - x0) / cw));
            const gy0 = clamp(Math.floor((dy - r - y0) / ch));
            const gy1 = clamp(Math.floor((dy + r - y0) / ch));
            if (dx + r < x0 || dy + r < y0 || dx - r > x0 + cw * side || dy - r > y0 + ch * side) return -1;
            const shown = gl.shown;
            const onlySelected = gl.hasSelection && gl.style.selOwn && this.rows;
            let best = -1;
            let bestD = r * r;
            for (let gy = gy0; gy <= gy1; gy += 1) {
                for (let gx = gx0; gx <= gx1; gx += 1) {
                    const b = gy * side + gx;
                    for (let k = start[b]; k < start[b + 1]; k += 1) {
                        const i = order[k];
                        if (shown && !shown[i]) continue;
                        if (onlySelected && !this.rows[i]) continue;
                        const ex = xy[2 * i] - dx;
                        const ey = xy[2 * i + 1] - dy;
                        const d = ex * ex + ey * ey;
                        if (d <= bestD) { bestD = d; best = i; }
                    }
                }
            }
            return best;
        }

        /** The pointer moved over the cells: one lookup a frame. */
        hoverAt(p) {
            this.inspect.at = p;
            if (this.inspect.frame) return;
            this.inspect.frame = requestAnimationFrame(() => {
                this.inspect.frame = 0;
                if (!this.gl || this.state.loading || this.inspect.pinned || this.live.press || !this.inspect.at) return;
                const hit = this.nearest(this.inspect.at[0], this.inspect.at[1], 8);
                if (hit < 0) this.hideCard(false);
                else if (hit !== this.inspect.hit || this.card.hidden) this.showCard(hit, false);
            });
        }

        /** A click on the plot at CSS pixel `p`: on a cell, pin its card
         *  (o.inspect); on empty space, put a pinned card away and, read-only,
         *  clear the selection (the plot is the way out, not the pill's ×).
         *  Answers the row clicked, or -1. */
        clickAt(p) {
            if (!this.gl || this.state.loading) return -1;
            const hit = this.card || this.readOnly ? this.nearest(p[0], p[1], 8) : -1;
            if (this.card && hit >= 0) this.showCard(hit, true);
            else if (this.card) this.hideCard(true);
            if (this.readOnly && hit < 0) this.clear();
            return hit;
        }

        hideCard(unpin) {
            if (!this.card) return;
            if (unpin) this.inspect.pinned = false;
            if (this.inspect.pinned) return;
            clearTimeout(this.inspect.timer);
            this.inspect.hit = -1;
            this.card.hidden = true;
            this.card.classList.remove("is-pinned");
        }

        /** The image a row is of: the one drawn, else its project's name. */
        imageOf(i) {
            if (this.isSpatial() && this.state.image) return this.state.image;
            const id = this.identity;
            if (!id) return null;
            return id.projects[id.codes[i]] || null;
        }

        /** The row's value in the colour shown: {column, text, swatch, detail}. */
        valueOf(i) {
            const meta = this.colorMeta;
            const values = this.colorValues;
            if (!meta || !values) return null;
            if (meta.kind === "category") {
                const code = values[i];
                const missing = code === MISSING || code >= meta.categories.length;
                return { column: meta.column, text: missing ? "No value" : meta.categories[code],
                         swatch: missing ? null : meta.colors[code], detail: null };
            }
            const layer = this.state.layer && this.state.column === (this.scatter && this.scatter.color) ? this.state.layer : null;
            const detail = [meta.marker ? "marker" : null, layer].filter(Boolean).join(", ");
            return { column: meta.column, text: fmtValue(values[i]), swatch: null, detail: detail || null };
        }

        /** What the viewer needs to go to a row's cell. */
        cellRef(i) {
            const xy = this.gl && this.gl.xy;
            const spatial = this.isSpatial() && xy;
            const id = this.identity;
            const project = id ? id.projects[id.codes[i]] || null : null;
            const cell = this.inspect.ids.get(this.data.key + "|" + i);
            return { image: this.imageOf(i), row: i, x: spatial ? xy[2 * i] : null, y: spatial ? xy[2 * i + 1] : null,
                     project, label: id && id.labels[i] ? id.labels[i] : null, cell: cell || null,
                     dataId: this.data.dataId || "main" };
        }

        /** The card for row `i`: its image, its value in the colour shown,
         *  its cell id when the data has one; pinned, View in tissue. */
        showCard(i, pinned) {
            const card = this.card;
            if (!card) return;
            this.inspect.hit = i;
            this.inspect.pinned = Boolean(pinned);
            card.textContent = "";
            const image = this.imageOf(i);
            const v = this.valueOf(i);
            const idNode = h("div.sm-emb-inspect-id");
            const open = this.openCellHandler();
            append(card,
                h("div.sm-emb-inspect-head", null, h("strong.sm-emb-inspect-image", null, image || "Cell"),
                    pinned ? h("button.sm-emb-inspect-x", { type: "button", "aria-label": "Close", onclick: () => this.hideCard(true) },
                        icon("x", 11)) : null),
                v ? h("div.sm-emb-inspect-row", null,
                    v.swatch ? h("span.sm-emb-swatch", { style: { background: v.swatch } }) : null,
                    h("span.sm-emb-inspect-k", null, v.column + (v.detail ? " (" + v.detail + ")" : "")),
                    h("span.sm-emb-inspect-v", null, v.text)) : null,
                idNode,
                pinned && open ? h("button.sm-emb-inspect-open.sm-view-tissue", { type: "button", onclick: () => open(this.cellRef(i)) },
                    icon("image", 13), h("span", null, "View in tissue")) : null);
            card.classList.toggle("is-pinned", Boolean(pinned));
            card.hidden = false;
            this.placeCard();
            this.fillCellId(i, idNode);
        }

        /** Read-only, the card's View in tissue is `o.onOpenInViewer`; on a
         *  step's view that name already opens the window over the tissue,
         *  so there it is `o.onOpenCell`. */
        openCellHandler() {
            return this.o.onOpenCell || (this.readOnly ? this.o.onOpenInViewer : null) || null;
        }

        /** The cell id, read as one row of the data a little after the
         *  pointer rests (kept, so a cell is read once). Only when the data
         *  has a cell id column and the row can be named in View data's table. */
        fillCellId(i, node) {
            const info = this.state.info || {};
            const column = info.cell_column;
            clearTimeout(this.inspect.timer);
            // A step's own data (cell) has no data id the table could be asked by.
            if (!column || (this.data.cell && !this.data.dataId)) return;
            const key = this.data.key + "|" + i;
            const put = (text) => {
                if (this.inspect.hit !== i || !node.isConnected || !text) return;
                node.textContent = "";
                append(node, h("span.sm-emb-inspect-k", null, "Cell"), h("span.sm-emb-inspect-v", null, text));
                this.placeCard();
            };
            if (this.inspect.ids.has(key)) { put(this.inspect.ids.get(key)); return; }
            this.inspect.timer = setTimeout(async () => {
                let text = "";
                try {
                    const row = await this.data.row(i, [column]);
                    const value = row[column];
                    text = value === null || value === undefined ? "" : String(value);
                } catch (err) {
                    text = ""; // kept as nothing: the card is complete without it
                }
                this.inspect.ids.set(key, text);
                if (this.inspect.ids.size > 2000) this.inspect.ids.delete(this.inspect.ids.keys().next().value);
                put(text);
            }, 120);
        }

        /** Beside its point, inside the plot; out of sight when the point is. */
        placeCard() {
            const card = this.card;
            const i = this.inspect.hit;
            if (!card || i < 0 || !this.gl || !this.gl.xy) return;
            const [sx, sy] = this.gl.toScreen(this.gl.xy[2 * i], this.gl.xy[2 * i + 1]);
            const w = this.plot.clientWidth;
            const hgt = this.plot.clientHeight;
            const away = !(sx >= 0 && sy >= 0 && sx <= w && sy <= hgt);
            card.classList.toggle("is-away", away);
            if (away) return;
            const cw = card.offsetWidth;
            const chh = card.offsetHeight;
            let left = sx + 12;
            let top = sy + 12;
            if (left + cw > w - 6) left = sx - cw - 12;
            if (top + chh > hgt - 6) top = sy - chh - 12;
            card.style.left = Math.max(6, left) + "px";
            card.style.top = Math.max(6, top) + "px";
        }

        // -- popovers inside the view -------------------------------------------

        /** A small card anchored to `anchor`, inside this view. */
        showPop(anchor, view, build, placement) {
            if (this.pop && this.popView === view && this.pop.anchor === anchor) { this.closePop(); return null; }
            this.closePop();
            const body = h("div.sm-emb-pop-body");
            const card = h("div.sm-emb-pop", { role: "dialog" }, body);
            this.root.append(card);
            this.pop = { card, body, anchor };
            this.popView = view;
            build(body);
            this.placePop(placement);
            this.onPopOutside = (e) => {
                if (card.contains(e.target) || anchor.contains(e.target)) return;
                if (e.target.closest && e.target.closest(".sm-pick-menu")) return;
                this.closePop();
            };
            setTimeout(() => document.addEventListener("pointerdown", this.onPopOutside, true), 0);
            return body;
        }

        placePop(placement) {
            if (!this.pop) return;
            const { card, anchor } = this.pop;
            const box = this.root.getBoundingClientRect();
            const r = anchor.getBoundingClientRect();
            const c = card.getBoundingClientRect();
            let left;
            let top;
            if (placement === "left") {
                left = r.left - box.left - c.width - 8;
                top = r.top - box.top;
            } else if (placement === "above" || r.bottom - box.top + c.height + 8 > box.height) {
                left = r.right - box.left - c.width;
                top = r.top - box.top - c.height - 6;
            } else {
                left = r.left - box.left;
                top = r.bottom - box.top + 6;
            }
            card.style.left = Math.max(6, Math.min(box.width - c.width - 6, left)) + "px";
            card.style.top = Math.max(6, top) + "px";
            this.pop.placement = placement;
        }

        closePop() {
            if (!this.pop) return;
            document.removeEventListener("pointerdown", this.onPopOutside, true);
            const card = this.pop.card;
            card.classList.add("is-leaving");
            setTimeout(() => card.remove(), 100);
            this.pop = null;
            this.popView = null;
        }

        showHelp(anchor) {
            this.showPop(anchor, "help", (body) => append(body, h("div.sm-emb-pop-title", null, "Selecting cells"),
                h("p.sm-emb-pop-text", null, "Draw round cells with the Lasso; hold ⇧ to add to the selection, " + ALT +
                    " to take away. Polygon places points; Brush and Eraser paint cells in and out."),
                h("p.sm-emb-pop-text", null, "Scroll zooms, right-drag (or Navigate) pans, double-click fits. " + MOD +
                    "Z undoes, Esc cancels a shape in progress. In the legend, click a group to hide it, drag over groups, " +
                    ALT + "-click to show one alone, double-click to select it." +
                    (this.readOnly ? " A click on empty space clears the selection." : "")),
                h("p.sm-emb-pop-text", null, "The selection is shared with the viewer and every other view of these cells.")));
        }

        showSize(anchor) {
            this.showPop(anchor, "size", (body) => {
                // Core's one slider (views/slider.js): rail, fill, thumb and
                // a typeable number; a plain number field where it is absent.
                const row = (label, min, max, step, value, unit, onInput) => {
                    const mount = h("div.sm-emb-slider");
                    if (typeof window.PlexoraSlider === "function") {
                        new window.PlexoraSlider(mount, { min, max, step, value, unit, label,
                            onInput: (v) => onInput(Number(v)), onChange: (v) => onInput(Number(v)) });
                    } else {
                        mount.append(h("input.sm-emb-input", { type: "number", min, max, step, value, "aria-label": label,
                            onchange: (e) => onInput(Math.min(max, Math.max(min, Number(e.target.value) || value))) }));
                    }
                    // The core slider names itself; the fallback field needs a name beside it.
                    return h("div.sm-emb-range-row", null, mount.querySelector("input[type=number]:only-child") ? h("span", null, label) : null, mount);
                };
                this.popStrip = null;
                append(body, h("div.sm-emb-pop-title", null, "Display"),
                    row("Point size", 0.3, 3, 0.1, this.pointScale(), "×", (v) => this.setPointScale(v)),
                    row("Opacity", 0.1, 1, 0.05, this.opacity(), "", (v) => this.setOpacity(v)),
                    // The colour map only while a number colours the cells.
                    this.isContinuous() ? this.cmapControl("pop") : null,
                    row("Brush", 4, 80, 2, this.settings.brush, "px", (v) => {
                        this.saveSettings({ brush: v });
                    }));
            }, "left");
        }

        // -- annotate ---------------------------------------------------------

        labelColumns() {
            return (this.state.info && this.state.info.label_columns) || [];
        }

        async labelTarget() {
            const ls = this.labelState;
            const columns = this.labelColumns();
            if (!ls.column && !ls.newName && columns.length) ls.column = columns[columns.length - 1];
            const isNew = !ls.column || !columns.includes(ls.column);
            let already = 0;
            let categories = [];
            let colors = [];
            let counts = [];
            if (!isNew) {
                const got = await this.data.color(ls.column, this.state.info.stamp);
                categories = got.meta.categories || [];
                colors = got.meta.colors || [];
                counts = got.meta.counts || [];
                const v = got.arrays.values;
                for (let i = 0; i < this.rows.length; i += 1) if (this.rows[i] && v[i] !== MISSING) already += 1;
            }
            return { isNew, already, categories, colors, counts };
        }

        async submitLabel() {
            if (this.readOnly) return;
            const ls = this.labelState;
            const column = ls.column || ls.newName;
            if (!column) { this.flash("Name a column first."); return; }
            if (!ls.text.trim()) { this.flash("Choose or type a label first."); return; }
            if (!this.selected) { this.flash("Select some cells first."); return; }
            const isNew = !this.labelColumns().includes(column);
            ls.busy = true;
            this.repaintAnnotate();
            try {
                const out = await this.data.label({ column, label: ls.text.trim(), overwrite: ls.overwrite, new: isNew,
                                                    cells: bitmaskBase64(this.rows) });
                ls.column = column;
                ls.newName = "";
                await this.refreshInfo();
                if (this.state.column === column) await this.applyColor();
                if (this.glass) this.closePop();
                this.showSaved(out);
                if (this.o.onLabeled) this.o.onLabeled(out);
            } catch (err) {
                this.flash(err.message);
            } finally {
                ls.busy = false;
                this.repaintAnnotate();
            }
        }

        async undoLabel() {
            if (this.readOnly) return;
            try {
                const out = await this.data.undo();
                await this.refreshInfo();
                if (this.labelState.column === out.column && out.removed) this.labelState.column = null;
                if (this.state.column === out.column) {
                    if (out.removed) this.state.column = null;
                    await this.applyColor();
                }
                this.paintSelects();
                this.flash("Undone: " + out.column + (out.removed ? " removed." : " as it was."), null, 5000, true);
                this.repaintAnnotate();
                if (this.o.onLabeled) this.o.onLabeled(out);
            } catch (err) {
                this.flash(err.message);
            }
        }

        async refreshInfo() {
            const info = await this.data.info();
            this.state.info = info;
            this.paintSelects();
        }

        showSaved(out) {
            const message = h("span", null, h("strong", null, fmt(out.labelled) + " cells labeled " + out.label),
                h("span.sm-emb-muted", null, " in " + out.column),
                out.kept ? h("span.sm-emb-muted", null, " · " + fmt(out.kept) + " kept their label") : null);
            this.flash(message, [h("button.sm-emb-link", { type: "button", onclick: () => this.undoLabel() }, "Undo")], 9000, true);
        }

        flash(message, actions, ms, ok) {
            const host = this.toast;
            host.textContent = "";
            host.classList.toggle("is-error", !ok);
            append(host, h("span.sm-emb-toast-icon", { "aria-hidden": "true" }, ok ? "✓" : "!"), message,
                h("span.sm-emb-spacer"), ...(actions || []));
            host.hidden = false;
            clearTimeout(this.toastTimer);
            this.toastTimer = setTimeout(() => { host.hidden = true; }, ms || 5000);
        }

        /** What the viewer's window needs to open this same view. */
        handoff() {
            return { notebook_id: this.o.notebookId, cell: this.o.cell || null, key: this.state.key, color: this.state.column };
        }

        /** This map in the image viewer (scimapWorkspace.openMapInViewer): what to colour by (a category column,
         *  the groups shown, the cells chosen) and, kept for the viewer page, where it looks and the image's look. */
        async shareToViewer() {
            const ws = window.__scimap;
            if (!ws || !ws.openMapInViewer) return;
            const meta = this.colorMeta;
            const body = {};
            if (this.state.image) body.image = this.state.image;
            if (this.o.dataId) body.data_id = this.o.dataId;
            if (meta && meta.kind === "category" && this.state.column) {
                body.column = this.state.column;
                const hidden = this.hiddenSet();
                if (hidden.size) body.focus = meta.categories.filter((_, i) => !hidden.has(i)).map(String);
            }
            if (this.rows && this.count1() > 0) { body.cells = bitmaskBase64(this.rows); body.selection = true; }
            ws.openMapInViewer(this.o.cell || null, body, await this.viewNote());
        }

        /** Where the map looks, in the image's pixels, and the image's channels and cells as shown. */
        async viewNote() {
            const gl = this.gl;
            if (!gl || !gl.n || !this.canvas) return {};
            let frame = this.tissue ? this.tissue.frame : null;
            if (!frame) {
                try { frame = await this.data.frame(this.state.image || "", this.state.info && this.state.info.stamp); } catch (err) { frame = null; }
            }
            return viewNoteOf(gl, this.canvas, frame, this.tissue ? this.imageState.channels : null,
                this.tissue ? (this.overlaySpec().show === "image" ? "none" : this.overlaySpec().mask) : null);
        }

        repaintAnnotate() {
            if (!this.glass) this.paintPanel();
            else if (this.popView === "label" && this.pop) this.paintAnnotate(this.pop.body, true);
        }

        // The notebook's Annotate panel.
        paintPanel() {
            if (!this.panel || !this.identity) return;
            const panel = this.panel;
            if (!panel.firstChild) {
                this.panelForm = h("div.sm-emb-form");
                this.panelMore = h("div.sm-emb-panel-more");
                if (this.external) append(panel, this.panelForm, this.panelMore);
                else {
                    append(panel, h("div.sm-emb-panel-head", null, icon("tag", 15), h("strong", null, "Annotate"),
                        h("span.sm-emb-spacer"), this.iconButton("x", "Close (A)", () => this.togglePanel(false))),
                    this.panelForm, h("span.sm-emb-spacer"), this.panelMore);
                }
            }
            this.paintAnnotate(this.panelForm, false);
            const k = this.selected || 0;
            this.panelMore.textContent = "";
            const composition = h("button.sm-emb-row-btn", { type: "button", disabled: !k || null,
                onclick: (e) => this.showComposition(e.currentTarget, "left") }, icon("bars", 13), h("span", null, "What's in the selection"),
            h("span.sm-emb-spacer"), h("span.sm-emb-muted", null, k ? this.compositionHint() : ""), icon("chevR", 10));
            const save = h("button.sm-emb-row-btn", { type: "button", disabled: !k || null,
                onclick: (e) => this.showSave(e.currentTarget, "left") }, icon("bookmark", 13), h("span", null, "Save as a selection"));
            append(this.panelMore, composition, save);
        }

        compositionHint() {
            const parts = [];
            const meta = this.colorMeta;
            if (meta && meta.kind === "category") {
                const seen = new Set();
                for (let i = 0; i < this.rows.length && seen.size < 99; i += 1) if (this.rows[i]) seen.add(this.colorValues[i]);
                parts.push(seen.size + (seen.size === 1 ? " group" : " groups"));
            }
            const images = this.perImage ? Array.from(this.perImage).filter(Boolean).length : 0;
            if (this.identity.projects.length > 1) parts.push(images + (images === 1 ? " image" : " images"));
            return parts.join(" · ");
        }

        /** The label form: label, column, the counts, overwrite, the button. */
        async paintAnnotate(host, compact) {
            if (!host || !this.identity) return;
            const token = (this.annotateToken = (this.annotateToken || 0) + 1);
            const ls = this.labelState;
            const target = await this.labelTarget().catch(() => ({ isNew: true, already: 0, categories: [], colors: [], counts: [] }));
            if (token !== this.annotateToken) return;
            const k = this.selected || 0;
            const columns = this.labelColumns();
            if (target.isNew && !ls.newName && !ls.column) ls.newName = "cell_label";
            const columnValue = ls.column || ls.newName;
            const P = window.ScimapPicker;
            const theme = this.glass ? "glass" : "light";
            const labelPicker = P.create({ theme, ariaLabel: "Label", placeholder: "Type a new label or pick one",
                className: "sm-emb-field", searchPlaceholder: "Search or type a new label", menuWidth: 240,
                value: ls.text || null, emptyText: "Type to create a label",
                groups: [{ title: target.categories.length ? "In " + columnValue : null, items: target.categories.map((c, i) => ({
                    value: c, label: c, swatch: target.colors[i], hint: target.counts[i] !== undefined ? fmt(target.counts[i]) : "" })) }],
                create: (q) => "+ Create “" + q + "”",
                onChange: (value) => { ls.text = value; this.repaintAnnotate(); } });
            if (ls.text && !target.categories.includes(ls.text)) labelPicker.label.textContent = ls.text;
            const columnItems = columns.map((c) => ({ value: c, label: c, mono: true }));
            if (!columns.includes(columnValue) && columnValue) columnItems.push({ value: columnValue, label: columnValue, mono: true, hint: "new" });
            const columnPicker = P.create({ theme, ariaLabel: "Column", className: "sm-emb-field", mono: true,
                searchPlaceholder: "Search or name a new column", menuWidth: 240, value: columnValue,
                groups: [{ title: null, items: columnItems }], emptyText: "Type to name a new column",
                create: (q) => "+ New column “" + q + "”",
                onChange: (value, item, created) => {
                    if (created || !columns.includes(value)) { ls.column = null; ls.newName = value; } else { ls.column = value; ls.newName = ""; }
                    ls.overwrite = false;
                    this.repaintAnnotate();
                } });
            if (!target.isNew) {
                const chip = h("span.sm-emb-chip", null, target.categories.length + (target.categories.length === 1 ? " label" : " labels"));
                columnPicker.tail.hidden = false;
                columnPicker.tail.append(chip);
            } else if (columnValue) {
                columnPicker.tail.hidden = false;
                columnPicker.tail.append(h("span.sm-emb-chip", null, "new"));
            }
            const fresh = Math.max(0, k - target.already);
            const willLabel = ls.overwrite ? k : fresh;
            const counts = h("div.sm-emb-counts", null,
                h("div.sm-emb-counts-row", null, h("span.sm-emb-swatch.is-new"), h("span", null, "Not labeled yet"),
                    h("span.sm-emb-spacer"), h("strong", null, fmt(fresh))),
                h("div.sm-emb-counts-row", null, h("span.sm-emb-swatch.is-old"), h("span", null, "Already labeled"),
                    h("span.sm-emb-spacer"), h("strong", null, fmt(target.already))));
            const overwrite = target.already ? h("label.sm-emb-check", null,
                h("input", { type: "checkbox", checked: ls.overwrite || null,
                    onchange: (e) => { ls.overwrite = e.target.checked; this.repaintAnnotate(); } }),
                h("span.sm-emb-check-box", { "aria-hidden": "true" }),
                h("span", null, "Overwrite existing labels")) : null;
            const waits = (window.ScimapApi && window.ScimapApi.needs && window.ScimapApi.needs.labels) || "";
            const go = h("button.sm-emb-primary", { type: "button", disabled: waits || ls.busy || !k || willLabel <= 0 || !ls.text || null,
                onclick: () => this.submitLabel() },
            ls.busy ? "Labeling…" : !k ? "Select cells to label" : "Label " + fmt(willLabel) + (willLabel === 1 ? " cell" : " cells"));
            const note = waits ? h("span.sm-emb-note", null, waits)
                : k && target.already && !ls.overwrite
                ? h("span.sm-emb-note", null, fmt(target.already) + " keep their label. Tick Overwrite to relabel all " + fmt(k) + ".")
                : !k ? h("span.sm-emb-note", null, "Draw around cells in the plot first. Saved labels stay when the selection is cleared.") : null;
            host.textContent = "";
            if (compact) host.append(h("div.sm-emb-pop-title", null, "Label " + fmt(k) + " cells"));
            append(host,
                h("label.sm-emb-form-row", null, h("span.sm-emb-form-label", null, "Label"), labelPicker.root),
                h("label.sm-emb-form-row", null, h("span.sm-emb-form-label", null, "Column"), columnPicker.root),
                counts, overwrite, go, note);
            if (this.pop && this.popView === "label") this.placePop(this.pop.placement);
        }

        annotateMenu(anchor) {
            if (this.readOnly) return;
            this.showPop(anchor, "menu", (body) => {
                body.classList.add("is-menu");
                const item = (name, text, fn) => h("button.sm-emb-menu-item", { type: "button", onclick: fn }, icon(name, 13), h("span", null, text));
                append(body,
                    item("tag", "Label these cells…", () => this.openLabel(anchor)),
                    item("bars", "What's in the selection", () => this.showComposition(anchor, "above")),
                    item("bookmark", "Save as a selection…", () => this.showSave(anchor, "above")),
                    h("div.sm-emb-pop-note", null, "Saved labels are kept in the data; clearing the selection never touches them."));
            }, "above");
        }

        openLabel(anchor) {
            if (this.readOnly) return;
            this.closePop();
            this.showPop(anchor, "label", (body) => this.paintAnnotate(body, true), "above");
            setTimeout(() => this.placePop("above"), 30);
        }

        showComposition(anchor, placement) {
            if (this.glass) this.closePop();
            this.showPop(anchor, "composition", (body) => {
                body.classList.add("is-wide");
                append(body, h("div.sm-emb-pop-title", null, fmt(this.selected) + " cells selected"));
                const meta = this.colorMeta;
                if (meta && meta.kind === "category" && this.selected) {
                    const counts = new Uint32Array(meta.categories.length + 1);
                    for (let i = 0; i < this.rows.length; i += 1) {
                        if (!this.rows[i]) continue;
                        const v = this.colorValues[i];
                        counts[v === MISSING ? meta.categories.length : v] += 1;
                    }
                    const order = Array.from(counts.keys()).filter((i) => counts[i]).sort((a, b) => counts[b] - counts[a]).slice(0, 12);
                    body.append(h("div.sm-emb-pop-group", null, "By " + meta.column));
                    order.forEach((i) => {
                        const name = i === meta.categories.length ? "No value" : meta.categories[i];
                        const share = counts[i] / this.selected;
                        body.append(h("div.sm-emb-bar-row", null,
                            h("span.sm-emb-swatch", { style: { background: i === meta.categories.length ? "#9aa3b2" : meta.colors[i] } }),
                            h("span.sm-emb-bar-name", null, name),
                            h("span.sm-emb-bar-track", null, h("span", { style: { width: (share * 100).toFixed(1) + "%",
                                background: i === meta.categories.length ? "#9aa3b2" : meta.colors[i] } })),
                            h("span.sm-emb-bar-v", null, pct(counts[i], this.selected))));
                    });
                }
                if (this.identity.projects.length) {
                    body.append(h("div.sm-emb-pop-group", null, "By image"));
                    this.identity.projects.forEach((p, i) => {
                        if (!this.perImage[i] && this.identity.projects.length > 6) return;
                        body.append(h("div.sm-emb-kv", null, h("span", null, p),
                            h("span", null, fmt(this.perImage[i]) + " · " + pct(this.perImage[i], this.totals[i]))));
                    });
                }
            }, placement);
        }

        showSave(anchor, placement) {
            if (this.readOnly) return;
            if (this.glass) this.closePop();
            const stamp = new Date();
            const two = (v) => String(v).padStart(2, "0");
            const suggested = "embedding_" + two(stamp.getMonth() + 1) + two(stamp.getDate()) + "_" + two(stamp.getHours()) + two(stamp.getMinutes());
            this.showPop(anchor, "save", (body) => {
                const input = h("input.sm-emb-input", { value: suggested, "aria-label": "Selection name",
                    onkeydown: (e) => { if (e.key === "Enter") go.click(); } });
                const go = h("button.sm-emb-primary", { type: "button", onclick: async () => {
                    const name = input.value.trim();
                    if (!name) return;
                    go.disabled = true;
                    go.textContent = "Saving…";
                    try {
                        const saved = await this.data.saveSelection({ name, cells: bitmaskBase64(this.rows) });
                        this.closePop();
                        const total = saved.reduce((s, x) => s + x.n, 0);
                        this.flash(h("span", null, h("strong", null, "Saved " + (saved[0] ? saved[0].name : name)), h("span.sm-emb-muted", null, " · " + fmt(total) +
                            " cells on " + saved.length + (saved.length === 1 ? " image" : " images"))), null, 6000, true);
                    } catch (err) {
                        go.disabled = false;
                        go.textContent = "Save";
                        this.flash(err.message);
                    }
                } }, "Save");
                append(body, h("div.sm-emb-pop-title", null, "Save " + fmt(this.selected) + " cells as a selection"), input,
                    h("p.sm-emb-pop-text", null, "Kept with each image's saved selections, for later steps, the viewer and agents. Letters, digits, _ . and -."), go);
                setTimeout(() => { input.focus(); input.select(); }, 30);
            }, placement);
        }

        // -- notebook: the sidebar's Annotate, the step's view bar -------------

        /** The Annotate panel, drawn into `host` (the plot sidebar). */
        attachPanel(host) {
            if (!this.panel || !host) return;
            this.panel.classList.add("is-external");
            host.append(this.panel);
            this.paintPanel();
            // The sidebar is put on the page after its sections are built.
            requestAnimationFrame(() => this.paintPanel());
        }

        detachPanel(host) {
            if (this.panel && (!host || this.panel.parentNode === host)) this.panel.remove();
        }

        /** The step's view switch before Color by, Customize before the rest. */
        setBarExtras(leading, trailing) {
            if (!this.bar) return;
            (this.barExtras || []).forEach((node) => node.remove());
            this.barExtras = [];
            if (leading) {
                const lead = h("span.sm-emb-lead", null, leading);
                this.bar.prepend(lead);
                this.barExtras.push(lead);
            }
            (trailing || []).forEach((node) => {
                const before = this.panelToggle && this.panelToggle.parentNode === this.bar ? this.panelToggle : this.fullButton;
                this.bar.insertBefore(node, before && before.parentNode === this.bar ? before : null);
                this.barExtras.push(node);
            });
        }

        /** Nodes under the legend, beside the plot (a distance map's Linear / Log): the scale they set is the
         *  legend's. Without a legend column (the glass window) they go in the bar. None by default. */
        setLegendExtras(nodes) {
            (this.legendExtras || []).forEach((node) => node.remove());
            this.legendExtras = (nodes || []).filter(Boolean);
            const before = this.fullButton && this.bar && this.fullButton.parentNode === this.bar ? this.fullButton : null;
            this.legendExtras.forEach((node) => {
                if (this.legendCol) this.legendCol.append(node);
                else if (this.bar) this.bar.insertBefore(node, before);
            });
        }

        /** The Color by choices, grouped as the plot's own picker shows them. */
        colorGroups() {
            return (this.colorPicker && this.colorPicker.groups) || this.lastGroups || [];
        }

        setPointScale(value) {
            if (this.scatter) this.scatter = Object.assign({}, this.scatter, { points: value });
            else this.saveSettings({ pointScale: value });
            if (this.gl) this.gl.setStyle({ scale: value });
            // Kept with the view, so the download draws the same size (A9b).
            if (this.o.onPoints) this.o.onPoints(value);
        }

        // -- notebook: panel, fullscreen ----------------------------------------

        togglePanel(force) {
            if (!this.body) return;
            this.panelOpen = force === undefined ? !this.panelOpen : Boolean(force);
            this.saveSettings({ panel: this.panelOpen });
            this.body.classList.toggle("is-closed", !this.panelOpen);
            this.paintPanelToggle();
            if (this.panelOpen) this.paintPanel();
            const start = performance.now();
            const follow = () => { this.resize(); if (performance.now() - start < 320) requestAnimationFrame(follow); };
            requestAnimationFrame(follow);
        }

        paintPanelToggle() {
            if (!this.panelToggle) return;
            this.panelToggle.classList.toggle("is-on", this.panelOpen);
            this.panelToggle.setAttribute("aria-pressed", String(this.panelOpen));
        }

        isFull() {
            return this.root.classList.contains("is-full");
        }

        toggleFull(force) {
            if (this.glass) return;
            const on = force === undefined ? !this.isFull() : Boolean(force);
            this.root.classList.toggle("is-full", on);
            if (this.fullButton) {
                this.fullButton.textContent = "";
                this.fullButton.append(icon(on ? "unfull" : "full", 14));
                this.fullButton.dataset.tip = on ? "Exit fullscreen|Esc" : "Fullscreen|F";
                this.fullButton.setAttribute("aria-label", on ? "Exit fullscreen" : "Fullscreen");
            }
            // Escape leaves full screen wherever the focus is, and only that: a sheet under the map stays open.
            if (on && !this.fullKey) {
                this.fullKey = (e) => {
                    if (e.key !== "Escape" || e.defaultPrevented || !this.isFull()) return;
                    if (document.querySelector(".sm-ui-pop, .sm-dialog, .sm-menu, .color-swatch-popover.is-open")) return;
                    e.preventDefault();
                    e.stopPropagation();
                    this.toggleFull(false);
                };
                document.addEventListener("keydown", this.fullKey);
            } else if (!on && this.fullKey) {
                document.removeEventListener("keydown", this.fullKey);
                this.fullKey = null;
            }
            if (on) {
                this.placeholder = h("div.sm-emb-placeholder", { style: { height: this.root.offsetHeight + "px" } });
                this.root.before(this.placeholder);
                document.body.append(this.root);
                this.plot.focus({ preventScroll: true });
            } else if (this.placeholder) {
                this.placeholder.replaceWith(this.root);
                this.placeholder = null;
            }
            // The cells framed again at the new size, both ways: a larger copy of the same view is not what
            // fullscreen is for (owner 2026-12-07).
            requestAnimationFrame(() => { this.resize(); if (this.gl) this.camera().fit(false); });
        }

        resize() {
            if (this.gl) { this.gl.redraw(); this.paintOverlay(); this.paintRois(); }
            if (this.tissue) this.tissue.resize();
            const r = this.plot.getBoundingClientRect();
            this.root.classList.toggle("is-compact", r.height > 0 && (r.height < 380 || r.width < 360));
            this.root.classList.toggle("is-narrow", this.root.offsetWidth > 0 && this.root.offsetWidth < 440);
            if (this.pop) this.placePop(this.pop.placement);
        }

        destroy() {
            window.removeEventListener("plexora:cells-selected", this.onBus);
            window.removeEventListener("plexora:cells-selection-mode", this.onMode);
            window.removeEventListener("plexora:cells-region", this.onRegion);
            window.removeEventListener("scimap:colors", this.onColors);
            if (this.unlinked) { this.unlinked(); this.unlinked = null; }
            if (this.fullKey) { document.removeEventListener("keydown", this.fullKey); this.fullKey = null; }
            (this.legend.smPickers || []).forEach((p) => p.destroy && p.destroy());
            this.closePop();
            clearTimeout(this.inspect.timer);
            cancelAnimationFrame(this.inspect.frame || 0);
            cancelAnimationFrame(this.opacityFrame || 0);
            cancelAnimationFrame(this.imageCellsFrame || 0);
            this.roi.seq += 1;
            if (this.sizes) this.sizes.disconnect();
            this.imageSeq = (this.imageSeq || 0) + 1;
            this.closeImage(false);
            if (this.chanUi) this.chanUi.destroy();
            if (this.nav) this.nav.destroy();
            if (this.gl) this.gl.destroy();
            this.gl = null;
            this.colorPicker.destroy();
            this.keyPicker.destroy();
            if (this.placeholder) this.placeholder.remove();
            this.root.remove();
        }
    }

    /** The controller for `key`, kept across re-renders of its step. */
    function mount(host, key, options) {
        let embed = key ? kept.get(key) : null;
        if (!embed) {
            embed = new Embed(options);
            if (key) {
                kept.set(key, embed);
                if (kept.size > 6) {
                    for (const [k, e] of kept) {
                        if (!e.root.isConnected && k !== key) { e.destroy(); kept.delete(k); break; }
                    }
                }
            }
        } else {
            Object.assign(embed.o, { onViewInTissue: options.onViewInTissue, onOpenInViewer: options.onOpenInViewer,
                                     onColor: options.onColor, onLabeled: options.onLabeled, download: options.download,
                                     onPoints: options.onPoints, onAnnotate: options.onAnnotate || embed.o.onAnnotate,
                                     onOpacity: options.onOpacity, onCmap: options.onCmap, onOpenCell: options.onOpenCell,
                                     onSelection: options.onSelection || embed.o.onSelection });
            if (options.scatter) embed.setScatter(options.scatter);
        }
        if (options.leading || options.trailing) embed.setBarExtras(options.leading, options.trailing);
        if (options.legendExtras || embed.legendExtras) embed.setLegendExtras(options.legendExtras);
        // A view in fullscreen stays on the page body until it leaves it.
        if (!embed.isFull()) host.append(embed.root);
        if (embed.parked && !embed.tissue && embed.gl) embed.syncImage();
        requestAnimationFrame(() => {
            embed.resize();
            // A kept map off the page lets its image go (an OpenSeadragon viewer keeps a frame loop and its
            // tiles); it comes back where it was when the map is shown again. After the frame, so a notebook
            // drawn again mounts every map before any is judged gone.
            for (const other of kept.values()) {
                if (other.tissue && !other.root.isConnected) other.closeImage(true);
            }
        });
        return embed;
    }

    function forget(prefix) {
        for (const [k, e] of kept) {
            if (k.startsWith(prefix)) { e.destroy(); kept.delete(k); }
        }
    }

    return { Embed, Data, mount, forget, create: (options) => new Embed(options), unpack, bitmaskBase64, fillLegend,
             IMAGE_DOTS: { floor: IMAGE_DOT_FLOOR, fill: IMAGE_DOT_FILL }, viewNoteOf };
})();
